"""„Barcodes prüfen“, Abschnitt „Barcode passt nicht zur Pressung“ (v0.37.2).

Ein gültiger Barcode kann trotzdem an der falschen Platte hängen (früher: stilles Umhängen in add_item_code oder ein
Fehl-Scan – z. B. trug „Bochum“ (Amiga-Lizenz, ohne Barcode) den EAN von „Led Zeppelin II“). Erkannt wird das nur
über den Online-Abgleich: die Barcodes der Pressung laut Discogs (Kennungen „Barcode“) bzw. MusicBrainz.

- abrufen (run_job): je Pressung einmal, Ergebnis im Cache (Einstellung „collection.pressing_barcodes“, 30 Tage),
  Anfragelimits wie im Platten-Scan (MusicBrainz 1/s in der Provider-Klasse, Discogs mit Pause), abbrechbar.
- auswerten (evaluate): nur aus dem Cache, ohne Netz; ändert nichts. Entfernt wird nur einzeln per Knopf.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Item, ItemCode, MediaRecord
from ..security import get_setting, set_setting
from . import audit, gtin
from .collection import barcode_variants, record_name
from .items import reindex
from .providers import ProviderError
from .providers import sammlung as cfg
from .providers.music import Discogs, MusicBrainz

log = logging.getLogger("lagerwerk")

CACHE_KEY = "collection.pressing_barcodes"
MAX_AGE = timedelta(days=30)
SOURCE_NAMES = {"discogs": "Discogs", "musicbrainz": "MusicBrainz"}


# ------------------------------------------------------------------ Cache
def load_cache(db: Session) -> dict:
    return dict(get_setting(db, CACHE_KEY, {}) or {})


def _key(source: str, ident: str) -> str:
    return f"{source}:{ident}"


def _fresh(entry: dict | None, now: datetime | None = None) -> bool:
    """Gültiger Cache-Eintrag: ohne Fehler und nicht älter als 30 Tage (Fehler werden beim nächsten Lauf neu versucht)."""
    if not entry or entry.get("error"):
        return False
    try:
        return (now or datetime.now()) - datetime.fromisoformat(entry.get("at") or "") < MAX_AGE
    except ValueError:
        return False


def _sources(rec: MediaRecord, conf: dict) -> list[tuple[str, str]]:
    out = []
    if rec.discogs_id and conf.get("discogs", True):
        out.append(("discogs", str(rec.discogs_id)))
    if rec.musicbrainz_id and conf.get("musicbrainz", True):
        out.append(("musicbrainz", str(rec.musicbrainz_id)))
    return out


def _candidates(db: Session) -> list[tuple[MediaRecord, list[ItemCode]]]:
    """Tonträger mit mindestens einem gültigen Barcode (ungültige zeigt der andere Abschnitt)."""
    rows = db.execute(select(MediaRecord, ItemCode).join(ItemCode, ItemCode.item_id == MediaRecord.item_id)
                      .join(Item, Item.id == MediaRecord.item_id).where(Item.kind == "tontraeger")
                      .order_by(MediaRecord.artist_sort, MediaRecord.album, ItemCode.id)).all()
    by_rec: dict[int, tuple[MediaRecord, list[ItemCode]]] = {}
    for rec, code in rows:
        if gtin.is_valid(code.code):
            by_rec.setdefault(rec.id, (rec, []))[1].append(code)
    return list(by_rec.values())


def to_fetch(db: Session, conf: dict | None = None, everything: bool = False) -> list[tuple[str, str]]:
    """Pressungen, deren Barcodes (noch) nicht frisch im Cache sind; everything: alle neu abrufen."""
    conf = conf if conf is not None else cfg.load(db)
    cache, now = load_cache(db), datetime.now()
    out: list[tuple[str, str]] = []
    for rec, _codes in _candidates(db):
        for s in _sources(rec, conf):
            if s not in out and (everything or not _fresh(cache.get(_key(*s)), now)):
                out.append(s)
    return out


# ------------------------------------------------------------------ Auswertung (nur Cache, ändert nichts)
def evaluate(db: Session, conf: dict | None = None) -> dict:
    """{"findings": [...], "checked", "pending", "no_ids", "errors": [...]} – Findings je gespeichertem Barcode:
    kind „mismatch“ (Barcode nicht unter denen der Pressung) oder „no_barcode“ (Pressung hat laut Datenbank keinen)."""
    conf = conf if conf is not None else cfg.load(db)
    cache = load_cache(db)
    findings, errors = [], []
    checked = pending = no_ids = 0
    for rec, codes in _candidates(db):
        srcs = _sources(rec, conf)
        if not srcs:
            no_ids += 1
            continue
        known = {s: cache[_key(*s)] for s in srcs if _key(*s) in cache and not cache[_key(*s)].get("error")}
        for s in srcs:
            e = cache.get(_key(*s))
            if e and e.get("error"):
                errors.append(f"{record_name(rec)}: {e['error']}")
        if not known:
            pending += 1
            continue
        checked += 1
        per_source = {src: list(e.get("barcodes") or []) for (src, _i), e in known.items()}
        pressing = {v for bs in per_source.values() for b in bs for v in barcode_variants(b)}
        for c in codes:
            if pressing and set(barcode_variants(c.code)) & pressing:
                continue
            findings.append({"code_id": c.id, "code": c.code, "pretty": gtin.pretty(c.code), "record_id": rec.id,
                             "name": record_name(rec), "year": rec.year, "url": f"/sammlung/tontraeger/{rec.id}",
                             "kind": "mismatch" if pressing else "no_barcode",
                             "pressing": [{"source": SOURCE_NAMES[src], "barcodes": [gtin.pretty(b) for b in bs]}
                                          for src, bs in per_source.items()]})
    return {"findings": findings, "checked": checked, "pending": pending, "no_ids": no_ids, "errors": errors}


def remove_code(db: Session, code_id: int, user_id: int | None) -> dict | None:
    """Einen Barcode entfernen – nur, wenn er laut Auswertung nicht zur Pressung passt. Gibt den Fund zurück."""
    hit = next((f for f in evaluate(db)["findings"] if f["code_id"] == code_id), None)
    if hit is None:
        return None
    code = db.get(ItemCode, code_id)
    item = db.get(Item, code.item_id)
    db.delete(code)
    db.flush()
    if item is not None:
        db.expire(item, ["codes"])
        reindex(db, item)
    why = "Pressung hat keinen Barcode" if hit["kind"] == "no_barcode" else "Barcode nicht unter denen der Pressung"
    audit.log(db, user_id, "delete", "item_code", code_id, f"Barcodes prüfen: {hit['code']} von {hit['name']} entfernt ({why})",
              {"code": [hit["code"], None], "pressing": hit["pressing"]})
    return hit


# ------------------------------------------------------------------ Abruf (Hintergrund, abbrechbar)
async def fetch_one(conf: dict, client, source: str, ident: str) -> dict:
    """Barcodes einer Pressung holen -> Cache-Eintrag {"barcodes": [...], "at"} bzw. {"error", "at"}."""
    at = datetime.now().isoformat(timespec="seconds")
    try:
        if source == "discogs":
            bcs = await Discogs(conf, client).pressing_barcodes(ident)
        else:
            bcs = await MusicBrainz(conf, client).pressing_barcodes(ident)
    except ProviderError as e:
        return {"error": str(e)[:200], "at": at}
    return {"barcodes": bcs, "at": at}


def _store(key: str, entry: dict) -> None:
    from .. import db as dbmod

    with dbmod.session_scope() as db:
        cache = load_cache(db)
        cache[key] = entry
        set_setting(db, CACHE_KEY, cache)


async def run_job(pairs: list[tuple[str, str]], st: dict, conf: dict, client=None, discogs_delay: float | None = None) -> dict:
    """Pressungen nacheinander abrufen; st: Fortschritt (total/done/errors/cancel/finished). Jeder Abruf wird sofort
    gespeichert – ein Abbruch verliert nichts. Discogs: 1 Anfrage/s mit Token, sonst alle 2,5 s (25/min);
    bei „Anfragelimit“ eine Minute Pause und einmal neu."""
    from .collection_market import new_client

    delay = discogs_delay if discogs_delay is not None else (1.0 if (conf.get("discogs_token") or "").strip() else 2.5)
    st.update({"total": len(pairs), "done": 0, "errors": 0, "messages": [], "finished": False, "cancelled": False})
    own = client is None
    client = client or new_client()
    try:
        for source, ident in pairs:
            if st.get("cancel"):
                st["cancelled"] = True
                break
            entry = await fetch_one(conf, client, source, ident)
            if "Anfragelimit" in (entry.get("error") or ""):
                await asyncio.sleep(60)
                entry = await fetch_one(conf, client, source, ident)
            _store(_key(source, ident), entry)
            if entry.get("error"):
                st["errors"] += 1
                st["messages"] = (st["messages"] + [f"{SOURCE_NAMES[source]} {ident}: {entry['error']}"])[-10:]
            st["done"] += 1
            if source == "discogs" and delay:
                await asyncio.sleep(delay)
    finally:
        if own:
            await client.aclose()
        st["finished"] = True
    return st


JOBS: dict[str, dict] = {}


def running_job() -> str | None:
    return next((k for k, v in JOBS.items() if not v.get("finished")), None)


def start_job(pairs: list[tuple[str, str]], conf: dict) -> str:
    """Nur ein Abgleich gleichzeitig; ein laufender wird zurückgegeben statt einen zweiten zu starten."""
    job = running_job()
    if job:
        return job
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"total": len(pairs), "done": 0, "errors": 0, "messages": [], "finished": False}
    for old in list(JOBS)[:-5]:
        JOBS.pop(old, None)

    async def _run():
        try:
            await run_job(pairs, JOBS[job_id], conf)
        except Exception:
            log.exception("Barcode-Abgleich fehlgeschlagen")
            JOBS[job_id]["finished"] = True

    asyncio.get_running_loop().create_task(_run())
    return job_id
