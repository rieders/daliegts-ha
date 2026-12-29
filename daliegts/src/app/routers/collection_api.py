"""REST-API der Sammlung (v0.33): /api/v1/collection/records (Tonträger) und /api/v1/collection/books (Bücher).

Authentifizierung wie die übrige API (Sitzung oder „Authorization: Bearer <token>“). Lesen: Artikel lesen;
Anlegen: Artikel anlegen; Aktualisieren/Marktwert/Löschen: Artikel bearbeiten.
"""
from __future__ import annotations

import asyncio
import json
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import BookRecord, Item, Location, MediaRecord, StockLot
from ..security import check, require
from ..services import collection as col
from ..services import collection_market as market
from ..services import cover_warp, gtin
from ..services import sales_stats as sstats
from ..services import record_scan as rscan
from ..services.codes import CodeConflict, resolve
from ..services.locations import TreeCache
from ..services.providers import ProviderError
from ..services.providers import books as bookprov
from ..services.providers import music
from ..services.providers import sammlung as cfg
from .items import resolve_location

router = APIRouter(prefix="/api/v1/collection", tags=["Sammlung"])


def _dup_mode(value: str | None) -> str:
    """duplicate (v0.35): fehlt/„update“ = wie bisher (Dublette aktualisieren), „new“ = weiteres Exemplar,
    „ask“ = bei Dublette nichts speichern, sondern 409 mit dem vorhandenen Medium."""
    v = (value or "update").strip().lower()
    if v not in ("update", "new", "ask", "other"):
        raise HTTPException(400, "duplicate muss „update“, „new“, „ask“ oder „other“ sein.")
    return v


def _dup_conflict(existing: dict, copies: int, name: str, reason: str = "") -> JSONResponse:
    """reason (v0.37.1): warum es als Dublette gilt – „gleicher Barcode …“, „gleiche Discogs-ID …“ usw.
    by (v0.37.2): „barcode“ -> Rückfrage bietet „Das ist eine andere LP“ an; „id“ = wirklich dieselbe Pressung."""
    why = f" ({reason})" if reason else ""
    return JSONResponse(status_code=409, content={
        "status": "duplicate", "existing": existing, "copies": copies, "reason": reason, "by": col.dup_kind(reason),
        "detail": f"Dieses Medium gibt es schon in der Sammlung: {name}{why}. Nochmal hinzufügen?"})


def _strict(value: str | None) -> bool:
    """strict=1 schickt nur das Web-Formular: ungültiger Barcode/ISBN -> 400. Die API verwirft ihn und warnt (v0.37.1)."""
    return (value or "").strip().lower() in ("1", "true", "ja", "yes")


def _bad_code_warning(what: str, value) -> str:
    return f"{what} „{str(value).strip()}“ ungültig (Prüfziffer/Länge) – nicht übernommen"


def dup_label_record(rec: MediaRecord) -> str:
    extra = ", ".join(str(p) for p in (rec.year, rec.medium) if p)
    return col.record_name(rec) + (f" ({extra})" if extra else "")


def dup_label_book(b: BookRecord) -> str:
    authors = col.split_authors(b.authors)
    return " – ".join(p for p in (b.title or b.item.name, ", ".join(authors)) if p)


def _page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, 500)), max(0, offset)


def _location_id(db: Session, value) -> int | None:
    try:
        return resolve_location(db, value)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


def _filter_location(db: Session, value: str) -> int | None:
    return _location_id(db, value) if value else None


async def _covers(uploads: dict[str, UploadFile | None], urls: dict[str, str | None]) -> dict[str, str]:
    """Hochgeladene Dateien haben Vorrang vor Bild-Adressen aus der Online-Suche."""
    from .items import _download_image

    out = {}
    for role, up in uploads.items():
        if up is not None and getattr(up, "filename", ""):
            path = col.store_cover_bytes(await up.read(), up.filename)
            if path:
                out[role] = path
    for role, url in urls.items():
        if url and role not in out:
            path = await asyncio.to_thread(_download_image, url)
            if path:
                out[role] = path
    return out


# ------------------------------------------------------------------ Art automatisch erkennen (v0.38.28)
class DetectIn(BaseModel):
    code: str
    fresh: bool = False  # True: auch bei bekanntem Code nachschlagen („Nochmal hinzufügen“)


@router.post("/detect")
async def detect_code(body: DetectIn, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Gescannter Code: Tonträger, Buch oder Video? Speichert nichts. status: known (schon in DaLiegt’s, mit url) · location · label
    (Tüten-Etikett) · found (Vorschläge; kind = die eine sichere Art oder leer). Kein gültiger EAN/UPC/ISBN: 400."""
    from ..services import media_detect as md

    code = rscan.strip_ctrl(body.code)
    tc = TreeCache(db)
    if not body.fresh:
        r = next((x for c in dict.fromkeys([code, *rscan.storage_codes(code)]) if (x := resolve(db, c)).kind != "unknown"), None)
        if r is not None:
            return _known(db, r, tc)
    if not md.is_media_code(code):
        raise HTTPException(400, f"„{code[:60]}“ ist kein gültiger Barcode (EAN, UPC, ISBN) – bitte noch einmal scannen.")
    async with market.new_client() as client:
        return {"status": "found", **await md.detect(cfg.load(db), client, code)}


def _known(db: Session, r, tc: TreeCache) -> dict:
    if r.kind == "location":
        loc = db.get(Location, r.id)
        return {"status": "location", "location": {"id": loc.id, "code": loc.code, "name": loc.name, "path": tc.path(loc.id), "children": len(loc.children)}}
    if r.kind == "label":
        return {"status": "label"}
    if r.kind in ("order", "project"):
        return {"status": "known", "name": r.code, "url": f"/{'auftraege' if r.kind == 'order' else 'projekte'}/{r.id}", "location": "", "media": False}
    item = db.get(StockLot, r.id).item if r.kind == "lot" else db.get(Item, r.id)
    loc, url = col.location_of(item), col.detail_url(db, item)
    return {"status": "known", "item_id": item.id, "name": item.name, "url": url or f"/artikel/{item.id}", "location": tc.path(loc.id) if loc else "", "media": bool(url)}


# ------------------------------------------------------------------ Tonträger
@router.get("/records")
def records(q: str = "", artist: str = "", medium: str = "", genre: str = "", year: int | None = None, digitized: str = "",
            location: str = "", limit: int = 50, offset: int = 0, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    limit, offset = _page(limit, offset)
    rows = col.query_records(db, col.Filters(q=q, artist=artist, medium=medium, genre=genre, year=year, digitized=digitized,
                                             location_id=_filter_location(db, location)))
    tc = TreeCache(db)
    return {"total": len(rows), "limit": limit, "offset": offset, "records": [col.record_json(db, r, tc) for r in rows[offset:offset + limit]]}


@router.get("/records/search")
async def records_search(artist: str = "", album: str = "", barcode: str = "", catno: str = "", format: str = "", q: str = "",
                         db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Online-Suche („Online suchen“ beim Anlegen von Hand) nach Interpret + Album oder Barcode/Katalognummer – speichert
    nichts. Gleiche Logik wie „Platten scannen“ (record_scan.lookup): Barcode säubern, alle Schreibweisen, Discogs zuerst.
    Antwort: {hits, notes, query, message}; ein Barcode-Feld, das kein Barcode ist, gilt als Katalognummer."""
    _raw, code, catno = rscan.parse_query(barcode, catno)
    artist, album = rscan.strip_ctrl(artist), rscan.strip_ctrl(album)
    text = rscan.strip_ctrl(q)[:200]  # v0.38.29: Freitext, z. B. „U2 Achtung Baby“
    if not any((artist, album, code, catno, text)):
        raise HTTPException(400, "Interpret/Album, Barcode oder Katalognummer angeben.")
    async with market.new_client() as client:
        return await rscan.lookup(cfg.load(db), client, barcode=code, catno=catno, artist=artist, album=album,
                                  fmt=format.strip(), **({"text": text} if text else {}))


@router.get("/records/release")
async def records_release(source: str, id: str, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Vollständige Daten eines Treffers (inkl. Titelliste und Cover-Adressen) – speichert nichts."""
    conf = cfg.load(db)
    try:
        async with market.new_client() as client:
            return {"hit": await music.release_details(conf, source, id, client)}
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e


class RecordScanIn(BaseModel):
    """Ein Scan der Seite „Platten scannen“. Suche: code (Barcode oder Kat.-Nr.), catno, artist/album.
    Auswahl übernehmen: mbid und/oder discogs_id. scanned = ursprünglich gescannter Barcode (wird mitgespeichert,
    auch wenn danach über die Katalognummer gesucht wurde). Dazu die Serien-Einstellungen."""
    code: str = ""
    scanned: str = ""
    catno: str = ""
    artist: str = ""
    album: str = ""
    mbid: str = ""
    discogs_id: str = ""
    location: str = ""
    medium: str = ""
    media_condition: str = ""
    sleeve_condition: str = ""
    auto_save: bool = True
    duplicate: str = ""  # „new“ (v0.35): „Nochmal hinzufügen“ – Dublettenprüfung überspringen, weiteres Exemplar anlegen
    other: bool = False  # v0.37.2 „Das ist eine andere LP“: Barcode-Dublette übergehen (gleiche Discogs-/MB-ID zählt weiter)
    move_code: str = ""  # v0.37.2 Antwort auf „Barcode hängt an …“: „yes“ = umhängen, „no“ = hier ohne Barcode speichern


def _scan_dup(db: Session, rec: MediaRecord, tc: TreeCache, reason: str) -> dict:
    msg = "Diese Platte ist schon in der Sammlung" + (f" ({reason})." if reason else ".")
    return {"status": "duplicate", "record": rscan.record_summary(db, rec, tc), "message": msg, "reason": reason,
            "by": col.dup_kind(reason), "hits": [], "notes": []}


def _move_question(holder: MediaRecord, codes, title: str) -> str:
    shown = ", ".join(dict.fromkeys(gtin.pretty(c.code) for c in codes))
    return f"Barcode {shown} hängt an »{col.record_name(holder)}«. {title} zuordnen und bei »{col.record_name(holder)}« entfernen?"


def _finish_other(db: Session, rec: MediaRecord, holder: MediaRecord | None, codes, move: str, user_id) -> list[str]:
    """Nach dem Speichern einer „anderen LP“: Barcode umhängen (yes) oder beim alten lassen (no); Paar merken."""
    if holder is None or holder.id == rec.id:
        return []
    moved = col.move_record_codes(db, codes, holder, rec, user_id) if move == "yes" else []
    col.remember_not_duplicate(db, "record", holder.id, rec.id, codes[0].code if codes else "")
    return moved


async def _scan_save(db: Session, ctx, body: RecordScanIn, client, tc: TreeCache) -> dict:
    """Release-Daten holen, auf Dublette prüfen, mit den Serien-Einstellungen anlegen."""
    check(ctx, "items", 3)
    # v0.37.1: gescannter Code und Barcode aus den Release-Daten gleich geprüft – nur gültige EAN/UPC (storage_codes)
    scanned = list(dict.fromkeys(rscan.clean_code(c) for c in (body.code, body.scanned) if rscan.valid_barcode(c)))
    try:
        details, notes = await rscan.release(cfg.load(db), client, mbid=body.mbid.strip(), discogs_id=body.discogs_id.strip())
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e
    again = body.duplicate == "new"
    codes = [v for b in [*scanned, details.get("barcode") or ""] for v in rscan.storage_codes(b)]
    if not again:
        dup, why = col.match_record_duplicate(db, {**details, "barcode": codes})
        if dup is not None and body.other and col.dup_kind(why) == "id":
            # v0.37.3: die richtige Platte ist schon da (z. B. per Foto angelegt, ohne Barcode) – Barcode dorthin umhängen?
            holder, held = col.code_holder(db, codes, item_id=dup.item_id)
            if holder is not None:
                return {"status": "move_existing", "record": rscan.record_summary(db, dup, tc),
                        "holder": rscan.record_summary(db, holder, tc), "code": held[0].code,
                        "message": str(col.CodeOwnedElsewhere(holder, held, dup)), "hits": [], "notes": notes}
        if dup is not None and (not body.other or col.dup_kind(why) == "id"):  # andere LP: nur gleiche Pressung zählt
            return {**_scan_dup(db, dup, tc, why), "notes": notes}
    holder, held = col.code_holder(db, codes) if body.other and not again else (None, [])
    if holder is not None and body.move_code not in ("yes", "no"):  # erst fragen, nichts speichern
        title = " – ".join(p for p in (details.get("artist"), details.get("album")) if p) or "Dieser Platte"
        return {"status": "move_code", "holder": rscan.record_summary(db, holder, tc), "codes": [gtin.pretty(c.code) for c in held],
                "message": _move_question(holder, held, f"»{title}«" if title != "Dieser Platte" else title),
                "retry": {"mbid": body.mbid, "discogs_id": body.discogs_id or details.get("discogs_id") or "", "scanned": body.scanned,
                          "code": body.code}, "hits": [], "notes": notes}
    loc_id = _location_id(db, body.location)
    data = rscan.record_data(details, rscan.series_settings(body.model_dump()), scanned)
    if holder is not None and body.move_code == "no":
        data["barcode"] = []  # „Nein, nur hier ohne Barcode speichern“
    covers = await _covers({}, {"front": details.get("cover_front"), "back": details.get("cover_back")})
    rec, created = col.upsert_record(db, data, ctx.user_id, loc_id, covers, duplicate="new" if (again or body.other) else "update")
    moved = _finish_other(db, rec, holder, held, body.move_code, ctx.user_id) if body.other else []
    db.commit()
    if moved:
        notes = [*notes, f"Barcode {', '.join(gtin.pretty(m) for m in moved)} von »{col.record_name(holder)}« hierher umgehängt."]
    return {"status": "saved", "created": created, "record": rscan.record_summary(db, rec, tc), "hits": [], "notes": notes}


@router.post("/records/scan")
async def records_scan(body: RecordScanIn, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Platten scannen (Serien-Erfassung). Antwort „status“:
    saved (angelegt) · duplicate (schon vorhanden, mit Link) · choose (Treffer zur Auswahl) · none (nichts gefunden)
    · location (Lagerort-Etikett gescannt: gilt ab jetzt für die Serie)."""
    tc = TreeCache(db)
    _location_id(db, body.location)  # falschen Lagerort sofort melden, nicht erst nach der Online-Suche
    async with market.new_client() as client:
        if body.mbid or body.discogs_id:
            return await _scan_save(db, ctx, body, client, tc)
        raw, barcode, catno = rscan.parse_query(body.code, body.catno)  # Steuerzeichen weg; fast nur Ziffern -> Ziffern
        scanned = rscan.clean_code(body.scanned) if rscan.is_barcode(body.scanned) else ""
        if raw and (not barcode or re.search(r"[A-Za-z]", raw)):  # „L-00012“ ist ein Lagerort, kein Barcode
            r = resolve(db, raw)
            if r.kind == "location":  # Lagerort-Etikett gescannt -> Lagerort der Serie
                loc = db.get(Location, r.id)
                return {"status": "location", "location": loc.code, "id": loc.id, "children": len(loc.children), "path": tc.path(loc.id), "hits": [], "notes": []}
        if not (barcode or catno or body.artist.strip() or body.album.strip()):
            raise HTTPException(400, "Barcode, Katalognummer oder Interpret/Album angeben.")
        if (barcode or scanned) and body.duplicate != "new" and not body.other:
            dup, why = col.match_record_ids(db, [v for b in (barcode, scanned) for v in rscan.storage_codes(b)])
            if dup is not None:
                return _scan_dup(db, dup, tc, why)
        found = await rscan.lookup(cfg.load(db), client, barcode=barcode, catno=catno, artist=body.artist.strip(),
                                   album=body.album.strip())
        hits, notes, query = found["hits"], found["notes"], found["query"]
        if not hits:
            return {"status": "none", **found}
        if len(hits) == 1 and body.auto_save:
            h = hits[0]
            pick = body.model_copy(update={"mbid": h.get("musicbrainz_id") or "", "discogs_id": h.get("discogs_id") or "", "code": barcode,
                                           "scanned": scanned})
            res = await _scan_save(db, ctx, pick, client, tc)
            return {**res, "notes": list(dict.fromkeys(notes + res["notes"])), "query": query}
        return {"status": "choose", "hits": hits, "notes": notes, "query": query}


# ------------------------------------------------------------------ Platte per Foto erkennen (v0.36)
MAX_PHOTO_BYTES = 15 * 1024 * 1024  # der Browser verkleinert vorher auf 1568 px


async def _photo(up: UploadFile | None) -> bytes:
    if up is None or not getattr(up, "filename", ""):
        return b""
    data = await up.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Foto zu groß (höchstens 15 MB).")
    return data


@router.post("/records/vision")
async def records_vision(front: UploadFile | None = File(None), back: UploadFile | None = File(None), label: UploadFile | None = File(None),
                         db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """Schritt 1 „Per Foto erkennen“: 1–3 Fotos (Vorderseite Pflicht) -> von der KI gelesene Angaben mit Sicherheit je Feld,
    Trackliste und Cover-Ecken. Speichert nichts; die Fotos werden nur im Speicher an die gewählte KI-API (Anthropic oder Gemini) gegeben."""
    from ..services import record_vision as rv
    from ..services import vision

    if not vision.active(db):
        raise HTTPException(400, "Die KI-Erkennung ist nicht eingerichtet (Verwaltung › Info-Provider › Bilderkennung).")
    images = {"front": await _photo(front), "back": await _photo(back), "label": await _photo(label)}
    if not images["front"]:
        raise HTTPException(400, "Bitte ein Foto der Vorderseite aufnehmen.")
    try:
        read = await rv.read_cover(images, vision.load_config(db))
    except vision.VisionError as e:
        raise HTTPException(502, str(e)) from e
    return {"read": read}


class VisionMatchIn(BaseModel):
    fields: dict = {}
    tracks: list = []
    photo_barcode: str = ""  # v0.37.6: im Browser mit ZXing aus dem Foto gelesen – gilt vor dem KI-Barcode
    hits: list | None = None  # v0.37.6: schon gefundene Treffer nur noch nach Trackliste bewerten (keine neue Suche)


@router.post("/records/vision/match")
async def records_vision_match(body: VisionMatchIn, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """Schritt 2 „Per Foto erkennen“: gelesene Angaben -> bis zu 5 Treffer (Barcode, dann Label + Kat.-Nr., dann
    Interpret + Album), bewertet über den Vergleich der Tracklisten. Speichert nichts; beim Speichern des
    Formulars greift die Dubletten-Rückfrage. photo_barcode (v0.37.6): Barcode aus dem Foto (ZXing) hat Vorrang;
    hits: Treffer der Barcode-Suche, die schon lief, nur noch bewerten. busy: überlastete Quellen (nochmal versuchen)."""
    from ..services import record_vision as rv

    async with market.new_client() as client:
        res = await rv.match(cfg.load(db), client, {"fields": body.fields, "tracks": body.tracks}, photo_barcode=body.photo_barcode,
                             hits=body.hits[:10] if body.hits is not None else None)
    return res


@router.post("/records/market")
def records_market_all(db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Marktwert für die ganze Sammlung im Hintergrund aktualisieren (ältester Stand zuerst)."""
    ids = market.due_records(db, 10_000)
    if not ids:
        return {"ok": False, "job": None, "message": "Kein Tonträger mit Discogs-ID vorhanden."}
    return {"ok": True, "job": market.start_job(ids), "total": len(ids)}


@router.get("/records/market/{job_id}")
def records_market_job(job_id: str, ctx=Depends(require("items", 1))):
    st = market.JOBS.get(job_id)
    if st is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return st


# ------------------------------------------------------------------ Barcodes prüfen: Abgleich mit der Pressung (v0.37.2)
@router.post("/barcodes/abgleich")
def barcodes_check_start(alle: bool = False, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    """Barcodes der Pressungen (Discogs/MusicBrainz) im Hintergrund abrufen – nur, was nicht frisch im Cache ist
    (alle=true: alles neu). Ändert keine Platte; das Ergebnis zeigt Verwaltung › Sammlung › Barcodes prüfen."""
    from ..services import pressing_check as pc

    running = pc.running_job()
    if running:
        return {"ok": True, "job": running, **pc.JOBS[running]}
    pairs = pc.to_fetch(db, everything=alle)
    if not pairs:
        return {"ok": True, "job": None, "total": 0, "message": "Alle Pressungen sind schon abgeglichen."}
    job = pc.start_job(pairs, cfg.load(db))
    return {"ok": True, "job": job, "total": len(pairs)}


@router.get("/barcodes/abgleich/{job_id}")
def barcodes_check_status(job_id: str, ctx=Depends(require("system", 1))):
    from ..services import pressing_check as pc

    st = pc.JOBS.get(job_id)
    if st is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return {k: v for k, v in st.items() if k != "cancel"}


@router.post("/barcodes/abgleich/{job_id}/abbrechen")
def barcodes_check_cancel(job_id: str, ctx=Depends(require("system", 1))):
    from ..services import pressing_check as pc

    st = pc.JOBS.get(job_id)
    if st is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    st["cancel"] = True
    return {"ok": True}


@router.get("/records/{record_id}")
def record(record_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden")
    return col.record_json(db, rec, TreeCache(db))


@router.post("/records")
async def record_save(
    id: int | None = Form(None), artist: str | None = Form(None), album: str | None = Form(None), year: str | None = Form(None),
    genre: str | None = Form(None), label: str | None = Form(None), catalog_no: str | None = Form(None), medium: str | None = Form(None),
    country: str | None = Form(None), musicbrainz_id: str | None = Form(None), discogs_id: str | None = Form(None),
    media_condition: str | None = Form(None), sleeve_condition: str | None = Form(None), digitized: str | None = Form(None),
    digitized_path: str | None = Form(None), barcode: str | None = Form(None), location: str | None = Form(None),
    category_id: int | None = Form(None), tracks: str | None = Form(None),
    cover_front: UploadFile | None = File(None), cover_back: UploadFile | None = File(None),
    cover_inlay: UploadFile | None = File(None), cover_label: UploadFile | None = File(None),
    cover_foto: UploadFile | None = File(None),
    cover_front_url: str | None = Form(None), cover_back_url: str | None = Form(None), duplicate: str | None = Form(None),
    strict: str | None = Form(None), move_code: str | None = Form(None),
    sales_low: str | None = Form(None), sales_median: str | None = Form(None), sales_high: str | None = Form(None),
    sales_currency: str | None = Form(None), sales_last_sold: str | None = Form(None),
    db: Session = Depends(get_db), ctx=Depends(require("items", 2)),
):
    """Tonträger anlegen oder – bei Dublette (oder id) – aktualisieren. Dublette: gleiche MusicBrainz-ID, Discogs-ID oder
    Barcode (12/13 Stellen); Interpret + Album + Jahr nur, wenn die vorhandene Platte keine dieser IDs hat.
    duplicate (v0.35, nur ohne id): fehlt/„update“ = älteste Dublette aktualisieren (wie bisher), „new“ = weiteres
    Exemplar anlegen, „ask“ = bei Dublette 409 {"status": "duplicate", "existing": {...}} und nichts speichern.
    sales_* (v0.37.5, optional): Discogs-Verkaufsstatistik setzen; fehlen alle, bleibt eine gespeicherte unverändert."""
    mode = _dup_mode(duplicate)
    sales = None
    if any(v not in (None, "") for v in (sales_low, sales_median, sales_high)):
        try:
            sales = sstats.clean_input(sales_low, sales_median, sales_high, sales_currency, sales_last_sold)
        except sstats.SalesParseError as e:
            raise HTTPException(400, f"Verkaufsstatistik: {e}") from e
    data = {k: v for k, v in dict(artist=artist, album=album, year=year, genre=genre, label=label, catalog_no=catalog_no, medium=medium,
                                   country=country, musicbrainz_id=musicbrainz_id, discogs_id=discogs_id, media_condition=media_condition,
                                   sleeve_condition=sleeve_condition, digitized=digitized, digitized_path=digitized_path, barcode=barcode,
                                   tracks=tracks).items() if v is not None}
    try:
        col.parse_tracks(data.get("tracks"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    warnings: list[str] = []
    bad = col.invalid_barcodes(data.get("barcode"))
    if bad and _strict(strict):  # Web-Formular: dort kann man korrigieren
        raise HTTPException(400, f"„{bad[0]}“ ist kein gültiger Barcode (EAN-8, UPC-A oder EAN-13 mit richtiger Prüfziffer).")
    if bad:  # API (v0.37.1): Barcode verwerfen, Datensatz trotzdem speichern
        warnings += [_bad_code_warning("Barcode", b) for b in bad]
        data["barcode"] = col.valid_barcodes(data.get("barcode"))
        if not data["barcode"]:
            data.pop("barcode")
    holder, held = None, []
    if id is None:
        dup, why = (None, "") if mode == "new" else col.match_record_duplicate(db, data)
        if dup is not None and mode == "other" and col.dup_kind(why) != "id":  # v0.37.2: „Das ist eine andere LP“
            dup = None
        if dup is not None and mode == "other":  # v0.37.3: richtige Platte schon da -> Barcode dorthin umhängen?
            holder, held = col.code_holder(db, col.valid_barcodes(data.get("barcode")), item_id=dup.item_id)
            if holder is not None:
                check(ctx, "items", 3)
                return JSONResponse(status_code=409, content={
                    "status": "move_existing", "existing": col.record_json(db, dup, TreeCache(db)),
                    "holder": col.record_json(db, holder, TreeCache(db)), "code": held[0].code,
                    "detail": str(col.CodeOwnedElsewhere(holder, held, dup))})
            holder, held = None, []
        if dup is None:
            check(ctx, "items", 3)
        elif mode in ("ask", "other"):
            check(ctx, "items", 3)
            return _dup_conflict(col.record_json(db, dup, TreeCache(db)), len(col.copies_of(db, dup)) + 1, dup_label_record(dup), why)
        if mode == "other":
            holder, held = col.code_holder(db, col.valid_barcodes(data.get("barcode")))
            if holder is not None and move_code == "no":
                data["barcode"] = []  # „Nein, nur hier ohne Barcode speichern“
            if holder is not None and (move_code or "") not in ("yes", "no"):
                title = " – ".join(p for p in (artist, album) if p)
                return JSONResponse(status_code=409, content={
                    "status": "code_owner", "existing": col.record_json(db, holder, TreeCache(db)),
                    "codes": [gtin.pretty(c.code) for c in held],
                    "detail": _move_question(holder, held, f"»{title}«" if title else "Dieser Platte")})
    loc_id = _location_id(db, location)
    covers = await _covers({"front": cover_front, "back": cover_back, "inlay": cover_inlay, "label": cover_label, "foto": cover_foto},
                           {"front": cover_front_url, "back": cover_back_url})
    try:
        rec, created = col.upsert_record(db, data, ctx.user_id, loc_id, covers, record_id=id, category_id=category_id,
                                         duplicate="new" if mode in ("new", "other") else "update")
        if mode == "other":
            _finish_other(db, rec, holder, held, move_code or "", ctx.user_id)
        if sales is not None:
            col.set_sales(db, rec, sales, ctx.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except CodeConflict as e:  # v0.37.1: Barcode eines anderen Mediums wird nicht still umgehängt
        db.rollback()
        raise HTTPException(409, str(e)) from e
    db.commit()
    col.cleanup_replaced(db)
    out = {"ok": True, "created": created, "record": col.record_json(db, rec, TreeCache(db))}
    return {**out, "warnings": warnings} if warnings else out  # ohne Warnung: Antwort genau wie bisher (Vinyl2MP3)


class SalesIn(BaseModel):
    text: str = ""  # eingefügter Block von der Discogs-Release-Seite – oder die Felder:
    low: str | float | None = None
    median: str | float | None = None
    high: str | float | None = None
    currency: str = ""
    last_sold: str = ""


@router.post("/records/{record_id}/sales/parse")
def record_sales_parse(record_id: int, body: SalesIn, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """v0.37.5: eingefügten Text der Discogs-Verkaufsstatistik lesen – Vorschau, speichert nichts. 400 mit Meldung, wenn
    nichts erkannt wird. Fehlt die Währung im Text, wird die des letzten Abrufs (sonst EUR) vorgeschlagen."""
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden.")
    try:
        v = sstats.parse(body.text)
    except sstats.SalesParseError as e:
        raise HTTPException(400, str(e)) from e
    v["currency"] = v["currency"] or rec.market_currency or "EUR"
    return {"ok": True, "sales": sstats.as_json(v)}


@router.post("/records/{record_id}/sales")
def record_sales_save(record_id: int, body: SalesIn, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """v0.37.5: Verkaufsstatistik speichern – aus text (wie /sales/parse) oder den Feldern low/median/high/currency/
    last_sold. Nichts erkannt/unplausibel: 400, nichts gespeichert. Antwort mit dem Tonträger (Marktwert nach Regel)."""
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden.")
    try:
        if body.text.strip():
            v = sstats.parse(body.text)
            v["currency"] = v["currency"] or body.currency.strip().upper() or rec.market_currency or "EUR"
        else:
            v = sstats.clean_input(body.low, body.median, body.high, body.currency, body.last_sold)
    except sstats.SalesParseError as e:
        raise HTTPException(400, str(e)) from e
    col.set_sales(db, rec, v, ctx.user_id)
    db.commit()
    return {"ok": True, "record": col.record_json(db, rec, TreeCache(db))}


@router.delete("/records/{record_id}/sales")
def record_sales_delete(record_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden.")
    col.set_sales(db, rec, None, ctx.user_id)
    db.commit()
    return {"ok": True, "record": col.record_json(db, rec, TreeCache(db))}


class BarcodeIn(BaseModel):
    code: str
    move: bool = False


@router.post("/records/{record_id}/barcode")
def record_barcode(record_id: int, body: BarcodeIn, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """v0.37.3: Barcode einer vorhandenen Platte zuordnen („Das ist Led Zeppelin II“, „Platte aus meiner Sammlung
    wählen“, „Barcode zuordnen“). Hängt er an einem anderen Tonträger: 409 {status: "code_owner", holder, codes, detail}
    – mit move=true bewusst umhängen (Verlauf an beiden Platten, Paar gemerkt). Anderer Besitzer (Artikel, Lagerort): 409.
    Ungültiger Barcode: 400."""
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden.")
    tc = TreeCache(db)
    try:
        res = col.assign_record_barcode(db, rec, body.code, ctx.user_id, move=body.move)
    except col.CodeOwnedElsewhere as e:
        return JSONResponse(status_code=409, content={"status": "code_owner", "holder": col.record_json(db, e.holder, tc),
                                                      "codes": [gtin.pretty(c.code) for c in e.codes], "detail": str(e)})
    except col.CodeConflict as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    src = res["from"]
    return {"ok": True, "record": col.record_json(db, rec, tc), "moved": [gtin.pretty(c) for c in res["moved"]],
            "added": [gtin.pretty(c) for c in res["added"]], "from": col.record_json(db, src, tc) if src else None}


@router.post("/records/{record_id}/market")
async def record_market(record_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden")
    async with market.new_client() as client:
        res = await market.refresh_record(db, rec, client=client)
    db.commit()
    return {**res, "record": col.record_json(db, rec, TreeCache(db))}


def delete_and_commit(db: Session, item, user_id: int | None) -> int:
    """Löschen, committen, danach die nicht mehr benutzten Bilddateien entfernen. Liefert die Zahl gelöschter Dateien."""
    files = col.delete_entry(db, item, user_id)
    db.commit()
    return col.remove_files(files)


@router.delete("/records/{record_id}")
def record_delete(record_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Tonträger löschen – samt Artikel, Bestand, Barcodes, Titelliste und Hüllenbildern (Dateien nur, wenn sie
    kein anderer Datensatz benutzt)."""
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden")
    name = col.record_name(rec)
    n = delete_and_commit(db, rec.item, ctx.user_id)
    return {"ok": True, "deleted": record_id, "name": name, "files_removed": n}


# ------------------------------------------------------------------ Bücher
@router.get("/books")
def books(q: str = "", author: str = "", genre: str = "", series: str = "", language: str = "", read: str = "", location: str = "",
          limit: int = 50, offset: int = 0, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    limit, offset = _page(limit, offset)
    rows = col.query_books(db, col.Filters(q=q, author=author, genre=genre, series=series, language=language, read=read,
                                           location_id=_filter_location(db, location)))
    tc = TreeCache(db)
    return {"total": len(rows), "limit": limit, "offset": offset, "books": [col.book_json(db, b, tc) for b in rows[offset:offset + limit]]}


@router.post("/books/lookup")
async def books_lookup(isbn: str, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Vorschlagsdaten zur ISBN (Quellen in eingestellter Reihenfolge, fehlende Felder ergänzt) – speichert nichts."""
    conf = cfg.load(db)
    i13, _ = col.normalize_isbn(isbn)
    if not i13:
        raise HTTPException(400, f"„{isbn}“ ist keine gültige ISBN.")
    async with market.new_client() as client:
        data, notes = await bookprov.lookup_isbn(conf, i13, client)
    existing = col.find_book_duplicate(db, i13)
    return {"found": data is not None, "book": data, "notes": notes,
            "existing": col.book_json(db, existing, TreeCache(db)) if existing else None}


@router.get("/books/search")
async def books_search(title: str = "", author: str = "", q: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Suche nach Titel + Autor (z. B. ältere Ausgaben ohne ISBN) – speichert nichts."""
    if not title.strip() and not author.strip() and not q.strip():
        raise HTTPException(400, "Titel oder Autor angeben.")
    async with market.new_client() as client:
        hits, notes = await bookprov.search(cfg.load(db), title.strip(), author.strip(), client, **({"text": q.strip()[:200]} if q.strip() else {}))
    return {"hits": hits, "notes": notes}


@router.get("/books/{book_id}")
def book(book_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    b = db.get(BookRecord, book_id)
    if b is None:
        raise HTTPException(404, "Buch nicht gefunden")
    return col.book_json(db, b, TreeCache(db))


@router.post("/books")
async def book_save(
    id: int | None = Form(None), title: str | None = Form(None), subtitle: str | None = Form(None), authors: str | None = Form(None),
    publisher: str | None = Form(None), year: str | None = Form(None), edition: str | None = Form(None), isbn13: str | None = Form(None),
    isbn10: str | None = Form(None), isbn: str | None = Form(None), language: str | None = Form(None), pages: str | None = Form(None),
    series: str | None = Form(None), series_number: str | None = Form(None), genre: str | None = Form(None), binding: str | None = Form(None),
    condition: str | None = Form(None), signed: str | None = Form(None), read: str | None = Form(None),
    market_value: str | None = Form(None), market_currency: str | None = Form(None), location: str | None = Form(None),
    category_id: int | None = Form(None), cover_front: UploadFile | None = File(None), cover_back: UploadFile | None = File(None),
    cover_front_url: str | None = Form(None), cover_back_url: str | None = Form(None), duplicate: str | None = Form(None),
    strict: str | None = Form(None), move_code: str | None = Form(None), db: Session = Depends(get_db), ctx=Depends(require("items", 2)),
):
    """Buch anlegen oder – bei gleicher ISBN-13 (oder id) – aktualisieren. duplicate wie bei POST /records:
    fehlt/„update“ = ältestes Exemplar aktualisieren, „new“ = weiteres Exemplar, „ask“ = bei Dublette 409."""
    mode = _dup_mode(duplicate)
    data = {k: v for k, v in dict(title=title, subtitle=subtitle, authors=authors, publisher=publisher, year=year, edition=edition,
                                   isbn13=isbn13, isbn10=isbn10, isbn=isbn, language=language, pages=pages, series=series,
                                   series_number=series_number, genre=genre, binding=binding, condition=condition, signed=signed, read=read,
                                   market_value=market_value, market_currency=market_currency).items() if v is not None}
    warnings: list[str] = []
    i13, _ = col.normalize_isbn(isbn13 or isbn or isbn10)
    if (isbn13 or isbn or isbn10) and not i13:
        if _strict(strict) or not (title or "").strip():  # Web-Formular; ohne Titel bliebe nichts zu speichern
            raise HTTPException(400, f"„{isbn13 or isbn or isbn10}“ ist keine gültige ISBN.")
        warnings.append(_bad_code_warning("ISBN", isbn13 or isbn or isbn10))  # API (v0.37.1): verwerfen, trotzdem speichern
        for k in ("isbn13", "isbn", "isbn10"):
            data.pop(k, None)
    holder = None
    if id is None:
        dup = None if mode == "new" else col.find_book_duplicate(db, i13)
        if dup is not None and mode == "other":  # v0.37.2 „Das ist ein anderes Buch“: die ISBN hängt am falschen Buch
            holder, dup = dup, None
            if (move_code or "") not in ("yes", "no"):
                check(ctx, "items", 3)
                name = dup_label_book(holder)
                return JSONResponse(status_code=409, content={
                    "status": "code_owner", "existing": col.book_json(db, holder, TreeCache(db)), "codes": [i13],
                    "detail": f"ISBN {i13} hängt an »{name}«. Diesem Buch zuordnen und bei »{name}« entfernen?"})
            if move_code == "no":  # nur hier, ohne ISBN
                for k in ("isbn13", "isbn", "isbn10"):
                    data.pop(k, None)
        if dup is None:
            check(ctx, "items", 3)
        elif mode in ("ask", "other"):
            check(ctx, "items", 3)
            return _dup_conflict(col.book_json(db, dup, TreeCache(db)), len(col.copies_of(db, dup)) + 1, dup_label_book(dup),
                                 f"gleiche ISBN {i13}")
    loc_id = _location_id(db, location)
    covers = await _covers({"front": cover_front, "back": cover_back}, {"front": cover_front_url, "back": cover_back_url})
    try:
        b, created = col.upsert_book(db, data, ctx.user_id, loc_id, covers, book_id=id, category_id=category_id,
                                     duplicate="new" if mode in ("new", "other") else "update")
        if holder is not None and holder.id != b.id:
            if move_code == "yes":
                col.move_book_isbn(db, holder, b, ctx.user_id)
            col.remember_not_duplicate(db, "book", holder.id, b.id, i13 or "")
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    db.commit()
    col.cleanup_replaced(db)
    out = {"ok": True, "created": created, "book": col.book_json(db, b, TreeCache(db))}
    return {**out, "warnings": warnings} if warnings else out


@router.post("/books/{book_id}/market")
async def book_market(book_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    b = db.get(BookRecord, book_id)
    if b is None:
        raise HTTPException(404, "Buch nicht gefunden")
    async with market.new_client() as client:
        res = await market.refresh_book(db, b, client=client)
    db.commit()
    return {**res, "book": col.book_json(db, b, TreeCache(db))}


@router.delete("/books/{book_id}")
def book_delete(book_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Buch löschen – samt Artikel, Bestand, ISBN-Code und Coverbildern."""
    b = db.get(BookRecord, book_id)
    if b is None:
        raise HTTPException(404, "Buch nicht gefunden")
    name = b.title or b.item.name
    n = delete_and_commit(db, b.item, ctx.user_id)
    return {"ok": True, "deleted": book_id, "name": name, "files_removed": n}


# ------------------------------------------------------------------ Cover mit der Handykamera (v0.34.4)
@router.post("/cover/warp")
async def cover_warp_preview(image: UploadFile = File(...), points: str = Form(...), mode: str = Form("square"),
                             width: float | None = Form(None), height: float | None = Form(None),
                             ctx=Depends(require("items", 2))):
    """Foto + vier Eckpunkte ([[x, y], …] in Pixeln des Bildes, width/height = angezeigte Bildgröße) -> entzerrtes
    Cover als WebP. mode: „square“ (1000×1000, LP/CD) oder „free“ (Seitenverhältnis aus den Kantenlängen).
    Speichert nichts – das Ergebnis wird mit dem Formular hochgeladen und ersetzt erst dann ein vorhandenes Cover."""
    data = await image.read(cover_warp.MAX_INPUT_BYTES + 1)
    try:
        pts = json.loads(points)
    except ValueError as e:
        raise HTTPException(400, "Eckpunkte sind kein gültiges JSON.") from e
    size = (width, height) if width and height else None
    try:
        img = await asyncio.to_thread(cover_warp.warp, data, pts, mode != "free", size)
    except cover_warp.WarpError as e:
        raise HTTPException(413 if len(data) > cover_warp.MAX_INPUT_BYTES else 400, str(e)) from e
    out = await asyncio.to_thread(cover_warp.to_webp, img)
    return Response(out, media_type="image/webp", headers={"Cache-Control": "no-store", "X-Cover-Size": f"{img.width}x{img.height}"})
