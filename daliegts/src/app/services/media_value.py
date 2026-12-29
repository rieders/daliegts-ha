"""Preisquellen für die Sammlung ohne KI-Zwang (v0.38.30).

Reihenfolge je Art, danach erst die KI (services/valuation.py):
* Tonträger: Discogs (niedrigstes Angebot, Zahl der Angebote, mit Token Preisvorschlag zum Zustand).
* Buch: Google Books saleInfo zur ISBN.
* Video: eBay Browse API, Median der aktuellen Festpreis-Angebote zum Barcode (nur mit eigenem Schlüssel).
Jede Quelle liefert eine Estimate oder einen Grund im Klartext, warum es nicht ging.
"""
from __future__ import annotations

import asyncio
import statistics
import time
from datetime import datetime

import httpx
from sqlalchemy.orm import Session, object_session

from ..models import Item
from .providers import ProviderError

MARKET_SOURCES = ("discogs", "google", "ebay")
SERVICE_OF = {"tontraeger": "discogs", "buch": "google", "video": "ebay"}
# Mindestabstand zweier Anfragen je Dienst in Sekunden (Discogs: 60/min mit, 25/min ohne Token, je Wert bis zu 3 Anfragen)
INTERVALS = {"discogs": 3.0, "discogs_anon": 7.5, "google": 1.0, "ebay": 1.0, "ki": 4.5}


class Throttle:
    """Ratenbegrenzung je Dienst – gemeinsam für Sammelschätzung und Einzelabruf."""

    def __init__(self, sleep=asyncio.sleep, clock=time.monotonic):
        self.next_at: dict[str, float] = {}
        self.sleep, self.clock = sleep, clock

    async def wait(self, service: str) -> None:
        now = self.clock()
        at = max(now, self.next_at.get(service, 0.0))
        self.next_at[service] = at + INTERVALS.get(service, 1.0)  # vor dem Warten reservieren: Reihenfolge bleibt auch parallel
        if at > now:
            await self.sleep(at - now)


THROTTLE = Throttle()


def _codes(item: Item) -> list[str]:
    from .collection import valid_barcodes

    return valid_barcodes([c.code for c in item.codes])


async def _discogs(db: Session, item: Item, conf: dict, client):
    from .collection import record_of_item
    from .providers.music import Discogs
    from .valuation import Estimate

    if not conf.get("discogs", True):
        return None, "Discogs ist ausgeschaltet"
    rec = record_of_item(db, item.id)
    if rec is None:
        return None, "Discogs: kein Tonträger"
    dc = Discogs(conf, client)
    await THROTTLE.wait("discogs" if dc.token else "discogs_anon")
    rid = rec.discogs_id
    if not rid:
        codes = _codes(item)
        if not codes:
            return None, "Discogs: weder Discogs-ID noch Barcode hinterlegt"
        if not dc.token:
            return None, "Discogs: ohne Discogs-ID geht die Barcode-Suche nur mit Token (Verwaltung › Sammlung)"
        hits = await dc.search(barcode=codes[0], limit=5)
        if not hits:
            return None, "Discogs: Barcode nicht gefunden"
        rid = hits[0].discogs_id
    m = await dc.market(rid, rec.media_condition)
    low, sug = m["lowest"], m["suggested"]
    value = sug if sug is not None else low
    if value is None:
        return None, "Discogs: derzeit kein Angebot"
    lo, hi = (min(low, value), max(low, value)) if low is not None else (value, value)
    est = Estimate(value, lo, hi, "discogs", f"Release {rid}", f"Preisvorschlag für Zustand {rec.media_condition}" if sug is not None else "niedrigstes Angebot")
    est.offers, est.market = m["for_sale"], m
    return est, ""


async def _google(db: Session, item: Item, conf: dict, client):
    from .collection import book_of_item
    from .providers.books import GoogleBooks
    from .valuation import Estimate

    book = book_of_item(db, item.id)
    if book is None or not book.isbn13:
        return None, "Google Books: keine ISBN hinterlegt"
    await THROTTLE.wait("google")
    p = await GoogleBooks(conf, client).price(book.isbn13)
    if not p:
        return None, "Google Books: kein Preis zu dieser ISBN"
    return Estimate(round(p["low"], 2), round(p["low"], 2), round(p["high"], 2), "google", f"ISBN {book.isbn13}",
                    "Ladenpreis des E-Books, gebraucht meist weniger" if p["ebook"] else "Neupreis, gebraucht meist weniger"), ""


async def _ebay(db: Session, item: Item, conf: dict, client):
    from .providers.ebay import Ebay
    from .valuation import Estimate

    eb = Ebay(conf, client)
    if not eb.active:
        return None, "eBay: kein Schlüssel eingetragen (Verwaltung › Sammlung)"
    codes = _codes(item)
    if not codes:
        return None, "eBay: kein Barcode hinterlegt"
    await THROTTLE.wait("ebay")
    prices = await eb.offers(codes[0])
    if not prices:
        return None, "eBay: derzeit kein Angebot zu diesem Barcode"
    med = round(statistics.median(prices), 2)
    est = Estimate(med, round(prices[0], 2), med, "ebay", f"Barcode {codes[0]}", "Median der Angebote ohne Versand – verkauft wird oft günstiger")
    est.offers = len(prices)
    return est, ""


async def market_estimate(db: Session, item: Item, client: httpx.AsyncClient | None = None, skip: dict | None = None):
    """(Estimate | None, Grund). skip: Dienst -> Grund; ein Dienst am Limit wird für den Rest der Sammelschätzung übersprungen."""
    from . import collection_market
    from .providers import sammlung as cfg

    service = SERVICE_OF[item.kind]
    if skip and service in skip:
        return None, skip[service]
    fn = {"discogs": _discogs, "google": _google, "ebay": _ebay}[service]
    own = client is None
    client = client or collection_market.new_client()
    try:
        return await fn(db, item, cfg.load(db), client)
    except ProviderError as e:
        msg = str(e).rstrip(".")
        if skip is not None and ("limit" in msg.lower() or "zu viele" in msg.lower()):
            skip[service] = msg
        return None, msg
    finally:
        if own:
            await client.aclose()


def mirror(item: Item, market: dict | None = None) -> None:
    """Wert am Artikel in Buch bzw. Tonträger nachziehen (Videos lesen ihn direkt vom Artikel)."""
    from .collection import apply_market, book_of_item, record_of_item

    db = object_session(item)
    if db is None:
        return
    if item.kind == "buch" and (b := book_of_item(db, item.id)):
        b.market_value, b.market_currency = item.collector_value, "EUR"
        b.market_checked_at = datetime.now().replace(microsecond=0) if item.collector_value is not None else None
    elif item.kind == "tontraeger" and market and (r := record_of_item(db, item.id)):
        apply_market(r, market["lowest"], market["suggested"], market["currency"], market["for_sale"], " ".join(market.get("notes") or []))
