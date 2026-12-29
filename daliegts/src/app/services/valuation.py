"""v0.38.11: Altbestand und Zeit-/Sammlerwert – Anzeige am Artikel und Schätzung.

Altbestand = nicht gekauft (geerbt, ausgebaut, DDR-Bestand): kein Einkaufspreis, der Wert ist ein Zeit-/Sammlerwert je
Einheit (Item.collector_value), meist geschätzt (Item.value_meta).

Schätzung (Knopf „Wert schätzen“, Massenaktion, Nachtlauf), Grundlage in dieser Reihenfolge:
1. Gleichwertiges aktuelles Teil bei den aktiven Shops, gesucht über die Parameter (Wert, Bauform, Spannung) –
   Kleinmengenpreis je Stück, brutto. Shops der Stufe „nur Suchlink“ werden nie ausgelesen.
2. KI-Schätzung (eingestellte Bilderkennung, ohne Foto) aus Name, Typ, Herkunft, Zustand – mit kurzer Begründung.
Seltene Alt-/DDR-Teile (Röhren, Spezial-ICs, Relais, Transistoren wie KD607, RFT-Relais nach TGL) bekommen keinen Wert
aus Neuteilen, nur einen KI-Vorschlag zum Bestätigen.

Ergebnis: Spanne (von–bis) + Vorschlagswert, gekennzeichnet „geschätzt“ mit Datum und Quelle. Ein vorhandener Wert wird
nie überschrieben: Einzelschätzung -> Vorschlag, Übernahme mit einem Tipp. Massenaktion/Nachtlauf nur für Artikel ohne
Wert; dort wird nur ein Shop-Wert eines gewöhnlichen Teils direkt eingetragen, alles andere wartet als Vorschlag auf die
Sammelbestätigung (/artikel/wertvorschlaege).
"""
from __future__ import annotations

import asyncio
import logging
import re
import statistics
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Item
from .params import format_si, parse_value

log = logging.getLogger("lagerwerk.zeitwert")

EAST_ORIGINS = ("DDR", "UdSSR", "CSSR")
VAT = 1.19
QUEUE_KEY = "valuation.queue"
TRIED_KEY = "valuation.tried"
RETRY_DAYS = 30
NIGHTLY_BUDGET = 30
SOURCES = {"shop": "Shop-Preis eines gleichwertigen Neuteils", "ki": "KI-Schätzung", "manuell": "eigene Angabe",
           "sammlung": "Marktwert", "discogs": "Discogs", "google": "Google Books", "ebay": "eBay"}
MEDIA_KINDS = ("tontraeger", "buch", "video")
JOB_LIMIT = 15 * 60  # Sekunden je Sammelschätzung der Sammlung, der Rest folgt im Nachtlauf (v0.38.30)

# Seltene Alt-Teile: Bauteilart oder typische Ost-Typbezeichnung
_RARE_WORDS = re.compile(r"röhre|roehre|\btube\b|relais|transistor|thyristor|schaltkreis|\bic\b|mikrocontroller|\bcpu\b|"
                         r"optokoppler|anzeige|nixie|vfd|magnetron|\btgl\b", re.IGNORECASE)
_RARE_TYPES = re.compile(r"\b(?:K[DTUSFY]|S[FSDYAC]|G[CDFS]|[ABCDUV]L?)\s?\d{3,4}[A-Z]?\b|\b(?:E[A-Z]{1,3}|P[A-Z]{1,3})\s?\d{1,4}\b"
                         r"|\bTGL\s?\d", re.IGNORECASE)
_VALUE_IN_TEXT = re.compile(r"(\d+(?:[.,]\d+)?)\s*([pnuµμmkKMG]?)\s*(F|Ω|Ohm|H)\b|\b(\d+)([pnuµμkKMR])(\d+)\b|\b(\d+(?:[.,]\d+)?)([pnuµμ])\b")
_VALUE_PARAMS = re.compile(r"kapazit|capacit|widerstand|resist|induktiv|inductan|^wert$|^value$", re.IGNORECASE)
_VOLT_PARAMS = re.compile(r"spannung|voltage|^u\b", re.IGNORECASE)
_FORM_PARAMS = re.compile(r"bauform|gehäuse|gehaeuse|package|footprint|rastermaß|rastermass", re.IGNORECASE)


# ------------------------------------------------------------------ Anzeige am Artikel
def is_east(item: Item) -> bool:
    return (item.origin or "") in EAST_ORIGINS


def de_money(v: float | None) -> str:
    if v is None:
        return ""
    s = f"{v:.2f}" if v >= 0.1 else f"{v:.3g}"
    return s.replace(".", ",") + " €"


def value_label(item: Item) -> str:
    meta = item.value_meta or {}
    if not meta.get("estimated"):
        return ""
    bits = ["geschätzt"]
    if meta.get("date"):
        try:
            bits.append(date.fromisoformat(meta["date"][:10]).strftime("%d.%m.%Y"))
        except ValueError:
            pass
    src = meta.get("source")
    if src:
        bits.append(SOURCES.get(src, src))
    return ", ".join(bits)


def source_note(item: Item) -> str:
    """Kurzform für die Sammlung (v0.38.30): „Discogs, 3 Angebote, 29.12.2026“."""
    m = item.value_meta or {}
    bits = [SOURCES.get(m.get("source") or "", m.get("source") or "")]
    if m.get("offers"):
        bits.append(f"{m['offers']} Angebot{'e' if m['offers'] != 1 else ''}")
    if m.get("date"):
        try:
            bits.append(date.fromisoformat(m["date"][:10]).strftime("%d.%m.%Y"))
        except ValueError:
            pass
    return ", ".join(b for b in bits if b)


@dataclass
class PriceView:
    legacy: bool
    value: float | None          # Zeit-/Sammlerwert je Einheit
    value_estimated: bool
    value_label: str             # „geschätzt, 19.12.2026, Shop-Preis …“
    purchase: float | None       # Einkaufspreis je Einheit (nie bei Altbestand)
    reorder: float | None        # „Nachkauf ab …“ – günstigste Bezugsquelle je Einheit
    nothing: bool                # gar nichts bekannt und kein Altbestand -> „Kein Preis – Online suchen“
    edit_mode: str               # Direkt-Eingabe: „wert“ (Altbestand) oder „preis“
    stock_value: float | None    # Bestandswert (Einkauf/Shop bzw. Zeitwert bei Altbestand)
    stock_value_kind: str        # einkauf | shop | zeitwert
    suggestion: dict | None      # offener Schätzvorschlag
    suggest_legacy: bool         # Ost-Herkunft ohne Preis, noch nicht als Altbestand markiert


def price_view(item: Item, summary) -> PriceView:
    legacy = bool(item.legacy_stock)
    value = item.collector_value
    meta = item.value_meta or {}
    reorder = summary.best_unit if summary.best else None
    purchase = None if legacy else summary.purchase_price
    qty = item.total_quantity if item.stock_mode == "exact" else 0
    if legacy:
        sv, kind = (round(qty * value, 2) if value is not None and qty else None), "zeitwert"
    else:
        sv, kind = summary.stock_value, ("shop" if summary.estimated else "einkauf")
    nothing = not legacy and purchase is None and reorder is None and value is None
    return PriceView(legacy, value, bool(meta.get("estimated")), value_label(item), purchase, reorder, nothing,
                     "wert" if legacy else "preis", sv, kind, item.value_suggestion,
                     not legacy and is_east(item) and summary.purchase_price is None)


# ------------------------------------------------------------------ Schätzung
@dataclass
class Estimate:
    suggested: float
    low: float
    high: float
    source: str          # shop | ki
    basis: str = ""      # Shops/Teile bzw. Modell
    reason: str = ""
    rare: bool = False
    date: str = ""
    offers: int | None = None    # Zahl der Angebote (Discogs, eBay)
    market: dict | None = None   # Discogs-Rohwerte für den Tonträger

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = d["date"] or datetime.now().replace(microsecond=0).isoformat()
        return d


def item_text(item: Item) -> str:
    return " ".join([item.name or "", item.description or "", item.mpn or "", item.tags or "",
                     item.category.name if item.category else ""])


def is_rare(item: Item) -> bool:
    """Seltenes Alt-/DDR-Teil: Ost-Herkunft oder historischer Hersteller, und Röhre/IC/Relais/Transistor o. Ä."""
    old = is_east(item) or bool((item.historic_manufacturer or "").strip()) or bool(re.search(r"\bTGL\b", item_text(item)))
    if not old:
        return False
    text = item_text(item)
    return bool(_RARE_WORDS.search(text) or _RARE_TYPES.search(" ".join([item.name or "", item.mpn or ""])))


def _param(item: Item, rx: re.Pattern):
    return next((p for p in item.parameters if rx.search(p.name or "")), None)


def main_value(item: Item) -> tuple[float, str] | None:
    """Hauptwert (Kapazität/Widerstand/Induktivität) als (Zahl, Einheit) – aus den Parametern, sonst aus dem Namen."""
    p = _param(item, _VALUE_PARAMS)
    if p is not None:
        v = p.value_num if p.value_num is not None else parse_value(f"{p.value_text}")
        if v:
            unit = (p.unit or "").strip() or ("F" if re.search(r"kapaz|capac", p.name, re.IGNORECASE) else
                                                "Ω" if re.search(r"widerst|resist", p.name, re.IGNORECASE) else "H")
            return v, unit
    for m in _VALUE_IN_TEXT.finditer(item.name or ""):
        if m.group(1):
            v = parse_value(f"{m.group(1)}{m.group(2)}")
            if v:
                return v, "Ω" if m.group(3) in ("Ohm", "Ω") else m.group(3)
    return None


def kind_word(item: Item) -> str:
    """Bauteilart für die Suche: Kategorie, sonst erstes Wort des Namens (ohne Herkunft)."""
    if item.category and item.category.name:
        return item.category.name
    words = [w for w in re.split(r"\s+", item.name or "") if w and w.upper() not in ("DDR", "UDSSR", "CSSR", "RFT")]
    return words[0] if words else ""


def shop_query(item: Item) -> str:
    """Suchbegriff für ein gleichwertiges Neuteil: Art + Wert + Spannung + Bauform (z. B. „Keramikkondensator 68 nF radial“)."""
    parts = [kind_word(item)]
    mv = main_value(item)
    if mv:
        parts.append(format_si(mv[0], mv[1]).replace(",", "."))
    volt = _param(item, _VOLT_PARAMS)
    if volt is not None and (volt.value_text or "").strip():
        parts.append(f"{volt.value_text}{volt.unit or ''}".strip())
    form = _param(item, _FORM_PARAMS)
    if form is not None and (form.value_text or "").strip():
        parts.append(form.value_text.strip())
    elif item.footprint:
        parts.append(item.footprint.name)
    elif re.search(r"\bradial\b|\baxial\b|\bsmd\b", item.name or "", re.IGNORECASE):
        parts.append(re.search(r"\bradial\b|\baxial\b|\bsmd\b", item.name, re.IGNORECASE).group(0))
    q = " ".join(p for p in parts if p)
    if not mv:  # ohne Wert: Typnummer bzw. Name
        q = item.mpn or item.name
    return re.sub(r"\s+", " ", q).strip()


def _values_in(text: str) -> list[float]:
    out = []
    for m in _VALUE_IN_TEXT.finditer(text or ""):
        if m.group(1):
            v = parse_value(f"{m.group(1)}{m.group(2)}")
        elif m.group(4):
            v = parse_value(f"{m.group(4)}{m.group(5)}{m.group(6)}")
        else:
            v = parse_value(f"{m.group(7)}{m.group(8)}")
        if v:
            out.append(v)
    return out


def equivalent(hit, value: float | None) -> bool:
    """Shop-Treffer gleichwertig? Mit bekanntem Hauptwert muss er im Treffer vorkommen (±1 %)."""
    if value is None:
        return True
    text = " ".join([hit.name or "", hit.description or "", hit.mpn or "", hit.sku or ""])
    return any(abs(v - value) <= abs(value) * 0.01 for v in _values_in(text))


def small_qty_gross(hit, usd_eur: float) -> float | None:
    """Kleinmengenpreis je Stück, brutto, in Euro."""
    if not hit.prices:
        return None
    price = min(hit.prices)[1]
    if (hit.currency or "EUR").upper() == "USD":
        price *= usd_eur
    elif (hit.currency or "EUR").upper() != "EUR":
        return None
    if not hit.vat_included:
        price *= VAT
    return round(price, 4)


async def shop_estimate(db: Session, item: Item, client: httpx.AsyncClient | None = None, providers=None) -> Estimate | None:
    from .providers import active_providers, load_config

    _, opts = load_config(db)
    provs = providers if providers is not None else active_providers(db, client)  # nie „nur Suchlink“
    provs = [p for p in provs if p.kind != "link"]
    if not provs:
        return None
    query = shop_query(item)
    mv = main_value(item)
    found: list[tuple[float, str]] = []
    for p in provs:
        try:
            hits = await p.search(query, 8)
        except Exception as e:  # noqa: BLE001 – ein Shop darf ausfallen
            log.info("Zeitwert: %s – %s", p.name, e)
            continue
        for h in hits:
            if not equivalent(h, mv[0] if mv else None):
                continue
            price = small_qty_gross(h, float(opts.get("usd_eur") or 0.9))
            if price:
                found.append((price, f"{p.name} {h.sku}".strip()))
    if not found:
        return None
    prices = sorted(x[0] for x in found)
    basis = "; ".join(dict.fromkeys(b for _, b in sorted(found)[:4]))
    return Estimate(round(statistics.median(prices), 2) or prices[0], prices[0], prices[-1], "shop",
                    f"Suche „{query}“: {basis}", f"Kleinmengenpreis je Stück (brutto) von {len(prices)} gleichwertigen Neuteilen")


def ai_prompt(item: Item) -> str:
    if item.kind == "video":  # v0.38.27: Name und Beschreibung enthalten Titel, Medium, Jahr und Ausgabe
        return ("Schätze den heutigen Gebrauchtwert in Euro für dieses Video aus einer Privatsammlung (Privatverkauf in Deutschland, "
                "z. B. eBay oder Kleinanzeigen, nicht Neupreis; Massenware ist oft nur 1 bis 3 Euro wert):\n"
                f"- Titel: {item.name}\n- Ausgabe: {item.description}\n- Zustand: {item.condition or 'nicht angegeben'}\n"
                "Antworte nur mit JSON: {\"von\": Zahl, \"bis\": Zahl, \"vorschlag\": Zahl, \"begruendung\": \"ein bis zwei kurze Sätze\"}")
    params = ", ".join(f"{p.name}: {p.value_text}{(' ' + p.unit) if p.unit else ''}" for p in item.parameters) or "–"
    facts = {
        "Name": item.name, "Beschreibung": item.description, "Typ/MPN": item.mpn, "Kategorie": item.category.name if item.category else "",
        "Herkunft": item.origin, "Hist. Hersteller": item.historic_manufacturer, "Datumscode": item.date_code,
        "Zustand": item.condition, "Parameter": params, "Einheit": item.unit,
    }
    lines = "\n".join(f"- {k}: {v}" for k, v in facts.items() if v)
    return ("Schätze den heutigen Zeit- bzw. Sammlerwert in Euro JE EINHEIT für dieses gebrauchte/alte Elektronik-Lagerteil "
            "(Privatverkauf in Deutschland, z. B. Kleinanzeigen/eBay, nicht Neupreis):\n"
            f"{lines}\n"
            "Antworte nur mit JSON: {\"von\": Zahl, \"bis\": Zahl, \"vorschlag\": Zahl, \"begruendung\": \"ein bis zwei kurze Sätze\"}")


async def ai_ask(db: Session, prompt: str) -> str | None:
    """KI-Anfrage über die eingestellte Bilderkennung (für Tests ersetzbar). None = keine KI eingerichtet."""
    from . import vision

    conf = vision.load_config(db)
    if not (conf.get("enabled") and conf.get("api_key")):
        return None
    from .media_value import THROTTLE

    await THROTTLE.wait("ki")
    return await vision.ask_text(prompt, conf)


def ai_missing(db: Session) -> str:
    """Warum es keine KI-Schätzung geben kann (v0.38.30), leer = eingerichtet."""
    from . import vision

    conf = vision.load_config(db)
    if not conf.get("enabled"):
        return "KI ist ausgeschaltet (Verwaltung › Info-Provider › Bilderkennung)"
    if not conf.get("api_key"):
        name = vision.PROVIDERS[conf["provider"]]
        return f"KI: kein Zugang zu {name}" if conf["provider"] == "homeassistant" else f"KI: für {name} ist kein Schlüssel hinterlegt (Verwaltung › Info-Provider)"
    return ""


def _num(v) -> float | None:
    try:
        f = float(str(v).replace(",", ".").replace("€", "").strip())
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


async def ai_estimate(db: Session, item: Item, skip: dict | None = None) -> tuple[Estimate | None, str]:
    """(Schätzung oder None, Grund im Klartext). v0.38.30: Der echte Grund geht nicht mehr verloren."""
    from .vision import VisionError, extract_json

    if skip and "ki" in skip:
        return None, skip["ki"]
    try:
        text = await ai_ask(db, ai_prompt(item))
    except VisionError as e:
        log.warning("Wert schätzen, KI (%s): %s", e.kind, e)
        reason = "KI: " + str(e).rstrip(".")
        if skip is not None and e.kind in ("quota", "key", "offline", "tls", "model"):  # der nächste Artikel scheitert genauso
            skip["ki"] = reason
        return None, reason
    except Exception as e:  # noqa: BLE001
        log.exception("Wert schätzen, KI")
        return None, f"KI: unerwarteter Fehler ({type(e).__name__})"
    if not text:
        return None, ai_missing(db) or "KI: keine Antwort"
    try:
        d = extract_json(text)
    except VisionError:
        return None, "KI: Antwort nicht lesbar, bitte noch einmal versuchen"
    lo, hi, sug = _num(d.get("von")), _num(d.get("bis")), _num(d.get("vorschlag"))
    if sug is None and lo is not None and hi is not None:
        sug = round((lo + hi) / 2, 2)
    if sug is None:
        return None, "KI: konnte keinen Wert nennen"
    lo = sug if lo is None else lo
    hi = sug if hi is None else hi
    lo, hi = min(lo, hi, sug), max(lo, hi, sug)
    return Estimate(round(sug, 2), round(lo, 2), round(hi, 2), "ki", "KI", str(d.get("begruendung") or "")[:300]), ""


async def estimate(db: Session, item: Item, client: httpx.AsyncClient | None = None, providers=None, skip: dict | None = None,
                   media_client: httpx.AsyncClient | None = None) -> tuple[Estimate | None, str]:
    """(Schätzung oder None, Hinweis). Sammlung (v0.38.30): erst Discogs/Google Books/eBay, dann die KI."""
    from .media_value import market_estimate

    why = ""
    if item.kind in MEDIA_KINDS:
        rare = False
        est, why = await market_estimate(db, item, media_client, skip)
    else:
        rare = is_rare(item)
        est = None if rare else await shop_estimate(db, item, client, providers)
    if est is None:
        est, ai_why = await ai_estimate(db, item, skip)
    if est is None:
        if item.kind in MEDIA_KINDS:
            return None, f"Keine Schätzung möglich. {why}. {ai_why}."
        if rare:
            return None, f"Seltenes Alt-Teil: kein Wert aus Neuteilen. {ai_why}. Bitte selbst eintragen."
        return None, f"Keine Schätzung möglich: kein gleichwertiges Teil bei den aktiven Shops gefunden. {ai_why}."
    est.rare = rare
    est.date = datetime.now().replace(microsecond=0).isoformat()
    return est, ""


def offer(item: Item, est: Estimate) -> None:
    """Als Vorschlag ablegen (nichts wird überschrieben)."""
    item.value_suggestion = est.to_dict()


def accept(item: Item, value: float | None = None) -> bool:
    """Offenen Vorschlag übernehmen (optional mit geändertem Wert)."""
    s = item.value_suggestion
    if not s:
        return False
    if value is not None and item.kind in MEDIA_KINDS and abs(value - float(s["suggested"])) >= 0.005:
        set_manual(item, value)  # geänderter Vorschlag ist eine eigene Angabe
        item.value_suggestion = None
        return True
    item.collector_value = round(value if value is not None else float(s["suggested"]), 4)
    item.value_meta = {"estimated": True, "source": s.get("source", ""), "date": (s.get("date") or date.today().isoformat())[:10],
                       "low": s.get("low"), "high": s.get("high"), "reason": s.get("reason", ""), "basis": s.get("basis", "")}
    if s.get("offers") is not None:
        item.value_meta = {**item.value_meta, "offers": s["offers"]}
    item.value_suggestion = None
    _mirror(item, s.get("market"))
    return True


def _mirror(item: Item, market: dict | None = None) -> None:
    if item.kind in MEDIA_KINDS:
        from .media_value import mirror

        mirror(item, market)


def set_manual(item: Item, value: float | None, estimated: bool = True) -> None:
    """Wert von Hand (Formular/Direkt-Eingabe). In der Sammlung hat er Vorrang vor allen Preisquellen (v0.38.30)."""
    if value is None:
        item.collector_value, item.value_meta = None, None
        _mirror(item)
        return
    if item.kind in MEDIA_KINDS:
        if item.collector_value is None or abs(item.collector_value - value) >= 1e-9:
            item.collector_value = round(value, 4)
            item.value_meta = {"estimated": estimated, "source": "manuell", "date": date.today().isoformat()}
            item.value_suggestion = None
            _mirror(item)
        return
    if item.collector_value is not None and abs(item.collector_value - value) < 1e-9 and item.value_meta and \
            bool(item.value_meta.get("estimated")) == estimated:
        return  # unverändert: Herkunft behalten
    item.collector_value = round(value, 4)
    item.value_meta = {"estimated": estimated, "source": "manuell", "date": date.today().isoformat()} if estimated else None


def mark_legacy(item: Item, on: bool = True) -> bool:
    """Altbestand setzen/aufheben. Ein vorhandener Wert ohne Herkunft (bisheriger „Sammlerwert“) gilt dann als geschätzt."""
    changed = bool(item.legacy_stock) != on
    item.legacy_stock = on
    if on and item.collector_value is not None and item.value_meta is None:
        item.value_meta = {"estimated": True, "source": "manuell", "date": ""}
    return changed


def refreshable(item: Item) -> bool:
    """Darf eine Preisquelle den Wert direkt setzen? Ohne Wert ja, einen Wert von Hand oder von der KI nie."""
    from .media_value import MARKET_SOURCES

    return item.collector_value is None or (item.value_meta or {}).get("source") in MARKET_SOURCES


def auto_apply(item: Item, est: Estimate) -> str:
    """Massenaktion/Nachtlauf: nur ohne Wert; Shop-Wert eines gewöhnlichen Teils direkt, sonst Vorschlag. -> applied|offered|skipped"""
    if item.collector_value is not None:
        return "skipped"
    offer(item, est)
    if est.source not in ("ki", "manuell") and not est.rare:
        accept(item)
        return "applied"
    return "offered"


# ------------------------------------------------------------------ Massenaktion (Hintergrund, gedrosselt, abbrechbar)
def candidates(db: Session, ids: list[int]) -> list[int]:
    """Nur Artikel ohne Wert und ohne offenen Vorschlag."""
    if not ids:
        return []
    rows = db.execute(select(Item.id, Item.collector_value, Item.value_suggestion).where(Item.id.in_(ids))).all()
    ok = {r.id for r in rows if r.collector_value is None and not r.value_suggestion}
    return [i for i in ids if i in ok]


def _queue(db: Session) -> list[int]:
    from ..security import get_setting

    return [int(x) for x in (get_setting(db, QUEUE_KEY, []) or []) if str(x).isdigit()]


def _set_queue(db: Session, ids: list[int]) -> None:
    from ..security import set_setting

    set_setting(db, QUEUE_KEY, list(dict.fromkeys(ids)))


def _mark_tried(db: Session, iid: int) -> None:
    from ..security import get_setting, set_setting

    tried = dict(get_setting(db, TRIED_KEY, {}) or {})
    tried[str(iid)] = date.today().isoformat()
    set_setting(db, TRIED_KEY, tried)


async def run(item_ids: list[int], st: dict | None = None, delay: float = 1.5, limit: float | None = None) -> dict:
    """Schätzt der Reihe nach; jeder erledigte Artikel verlässt die Warteschlange (Rest setzt der Nachtlauf fort)."""
    import time

    from .. import db as dbmod
    from . import collection_market
    from .infosync import new_client
    from .providers import active_providers

    skip: dict = {}  # Dienste am Limit (v0.38.30)
    started = time.monotonic()
    st = st if st is not None else {"done": 0, "total": len(item_ids), "messages": []}
    res = {"applied": 0, "offered": 0, "none": 0}
    async with new_client() as client, collection_market.new_client() as media_client:
        with dbmod.session_scope() as db:
            provs = [p for p in active_providers(db, client) if p.kind != "link"]
        for n, iid in enumerate(item_ids):
            if st.get("cancel"):
                st["cancelled"] = True
                st["messages"].append(f"Abgebrochen nach {st['done']} von {st['total']} Artikeln – der Rest folgt im Nachtlauf.")
                break
            if limit and time.monotonic() - started > limit:
                st["cancelled"] = True
                st["messages"].append(f"Zeitlimit erreicht nach {st['done']} von {st['total']} – der Rest folgt im Nachtlauf.")
                break
            with dbmod.session_scope() as db:
                item = db.get(Item, iid)
                media = item is not None and item.kind in MEDIA_KINDS
                if item is not None and item.collector_value is None and not item.value_suggestion:
                    est, note = await estimate(db, item, client, provs, skip, media_client)
                    if est is None:
                        res["none"] += 1
                        st["messages"].append(f"{item.name}: {note}")
                    else:
                        how = auto_apply(item, est)
                        res[how if how in res else "none"] += 1
                        if how == "applied":
                            st["messages"].append(f"{item.name}: {de_money(est.suggested)} eingetragen (geschätzt, {de_money(est.low)}–{de_money(est.high)})")
                        elif how == "offered":
                            st["messages"].append(f"{item.name}: Vorschlag {de_money(est.suggested)} ({de_money(est.low)}–{de_money(est.high)}) zum Bestätigen")
                    _mark_tried(db, iid)
                _set_queue(db, [q for q in _queue(db) if q != iid])
            st["done"] += 1
            st["linked"] = res["applied"]
            st["asked"] = res["offered"]
            st["messages"] = st["messages"][-30:]
            if delay and n < len(item_ids) - 1 and not media:  # Sammlung: Ratenbegrenzung je Dienst statt fester Pause
                await asyncio.sleep(delay)
    return res


def start_job(db: Session, item_ids: list[int], label: str = "Wert schätzen", limit: float | None = None) -> tuple[str, int]:
    """Massenaktion starten: nur Artikel ohne Wert; Fortschritt/Abbruch über /jobs/{id} wie die Preissuche."""
    from .infosync import JOBS

    ids = candidates(db, item_ids)
    _set_queue(db, [*_queue(db), *ids])
    db.commit()
    job_id = uuid.uuid4().hex[:12]
    st = JOBS[job_id] = {"total": len(ids), "done": 0, "messages": [], "finished": False, "label": label, "linked": 0, "asked": 0,
                         "cancel": False, "cancelled": False}

    async def _run():
        try:
            await run(ids, st, limit=limit)
        except Exception as e:
            log.exception("Zeitwert-Auftrag")
            st["messages"].append(f"Abgebrochen: {e}")
        finally:
            st["finished"] = True

    asyncio.get_running_loop().create_task(_run())
    return job_id, len(ids)


def nightly_ids(db: Session, budget: int = NIGHTLY_BUDGET, sweep: bool | None = None) -> list[int]:
    """Erst die Warteschlange (abgebrochene Massenaktionen), dann – nur bei eingeschaltetem Info-Provider-Nachtlauf –
    Altbestand ohne Wert (nicht in den letzten 30 Tagen versucht)."""
    from ..security import get_setting
    from .providers import load_config

    tried = get_setting(db, TRIED_KEY, {}) or {}
    cutoff = (date.today() - timedelta(days=RETRY_DAYS)).isoformat()
    queue = candidates(db, _queue(db))
    if sweep is None:
        sweep = bool(load_config(db)[1].get("nightly"))
    if not sweep:
        return queue[:budget]
    rest = [i for i in db.scalars(select(Item.id).where(Item.active.is_(True), Item.legacy_stock.is_(True), Item.collector_value.is_(None))
                                  .order_by(Item.id))
            if i not in queue and (tried.get(str(i)) or "") < cutoff]
    return (queue + candidates(db, rest))[:budget]


def can_estimate(db: Session) -> bool:
    from . import vision
    from .providers import active_providers

    return bool(active_providers(db)) or vision.active(db) or bool(_queue(db))


async def nightly(budget: int = NIGHTLY_BUDGET, delay: float = 2.0) -> dict:
    from .. import db as dbmod

    with dbmod.session_scope() as db:
        if not can_estimate(db):
            return {"skipped": True}
        ids = nightly_ids(db, budget)
    return await run(ids, delay=delay) if ids else {"applied": 0, "offered": 0, "none": 0}


