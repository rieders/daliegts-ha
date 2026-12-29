"""Sammlung, Abteilung Videos (v0.38.27): Seiten /sammlung/videos/… und REST-API /api/v1/collection/videos/…

Rechte wie bei Tonträgern und Büchern: Lesen = Artikel lesen, Anlegen = Artikel anlegen, Ändern/Löschen = Artikel bearbeiten.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import VIDEO_MEDIUMS, Location, VideoRecord
from ..security import check, require
from ..services import collection as col
from ..services import collection_market as market
from ..services import gtin, video_lookup, videos, vision
from ..services import record_scan as rscan
from ..services.codes import CodeConflict, resolve
from ..services.locations import TreeCache
from ..services.providers import ProviderError
from ..services.providers import sammlung as cfg
from ..services.providers.video import Tmdb
from ..web import flash, redirect, render
from .collection_api import _bad_code_warning, _covers, _dup_mode, _filter_location, _location_id, _page, _photo, _strict, delete_and_commit

router = APIRouter()
API = "/api/v1/collection/videos"
CONDITIONS = ("neu/versiegelt", "sehr gut", "gut", "gebraucht", "mangelhaft")


def _video(db: Session, video_id: int) -> VideoRecord:
    v = db.get(VideoRecord, video_id)
    if v is None:
        raise HTTPException(404, "Video nicht gefunden")
    return v


# ------------------------------------------------------------------ Seiten
def _form_ctx(db: Session, **kw) -> dict:
    return {"VIDEO_MEDIUMS": VIDEO_MEDIUMS, "CONDITIONS": CONDITIONS, "has_tmdb": bool(cfg.load(db).get("tmdb_key")),
            "vision_active": vision.active(db), "vision_provider": vision.load_config(db)["provider"], "foto": False, **kw}


@router.get("/sammlung/videos/neu")
def video_new(request: Request, barcode: str = "", ort: str = "", foto: str = "", titel: str = "", db: Session = Depends(get_db),
              ctx=Depends(require("items", 3))):
    forms = gtin.storage_forms(barcode) if re.fullmatch(r"[0-9 \-]+", barcode.strip()) else []
    return render(request, "video_form.html", _form_ctx(db, video=None, data={"barcode": forms[0] if forms else barcode, "title": titel, "medium": "DVD"},
                                                        preset_location=ort, covers={}, foto=foto == "1"))


@router.get("/sammlung/videos/scannen")
def video_scan_page(request: Request, ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    from .scan import cam_autostart

    return render(request, "video_scan.html", _form_ctx(db, preset_location=ort, cam_autostart=cam_autostart(db)))


@router.get("/sammlung/videos/{video_id}")
def video_detail(video_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    from ..services.wled import resolve_targets

    v = _video(db, video_id)
    tc = TreeCache(db)
    loc = col.location_of(v.item)
    others = []
    for o in videos.copies_of(db, v):
        at = col.location_of(o.item)
        others.append({"url": f"/sammlung/videos/{o.id}", "medium": VIDEO_MEDIUMS.get(o.medium, o.medium), "edition": o.edition, "code": o.item.code,
                       "same": o.medium == v.medium, "location": tc.path(at.id) if at else ""})
    return render(request, "video_detail.html", {
        "v": v, "item": v.item, "name": videos.video_name(v), "covers": col.covers_of(db, v.item_id), "loc": loc, "loc_path": tc.path(loc.id) if loc else "",
        "others": others, "VIDEO_MEDIUMS": VIDEO_MEDIUMS, "ebay": videos.ebay_url(v), "vision_active": vision.active(db),
        "has_lights": bool(loc and resolve_targets(db, loc)), "lot": next((x for x in v.item.lots if x.status not in ("lost", "used")), None)})


@router.get("/sammlung/videos/{video_id}/bearbeiten")
def video_edit(video_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    v = _video(db, video_id)
    data = videos.video_json(db, v, TreeCache(db))
    data["barcode"] = next((c.code for c in v.item.codes if gtin.is_valid(c.code)), "")
    loc = col.location_of(v.item)
    return render(request, "video_form.html", _form_ctx(db, video=v, data=data, preset_location=loc.code if loc else "", covers=data["covers"]))


@router.post("/sammlung/videos/{video_id}/loeschen")
def video_delete_page(video_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    v = _video(db, video_id)
    name = videos.video_name(v)
    delete_and_commit(db, v.item, ctx.user_id)
    flash(request, f"„{name}“ gelöscht.")
    return redirect("/sammlung?art=videos")


# ------------------------------------------------------------------ API: Online-Suche, Foto
@router.get(API, tags=["Sammlung"])
def video_list(q: str = "", medium: str = "", genre: str = "", year: int | None = None, series: str = "", digitized: str = "", location: str = "",
               limit: int = 50, offset: int = 0, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    limit, offset = _page(limit, offset)
    rows = videos.query(db, col.Filters(q=q, medium=medium, genre=genre, year=year, series=series, digitized=digitized,
                                        location_id=_filter_location(db, location)))
    tc = TreeCache(db)
    return {"total": len(rows), "limit": limit, "offset": offset, "videos": [videos.video_json(db, v, tc) for v in rows[offset:offset + limit]]}


@router.get(API + "/search", tags=["Sammlung"])
async def video_search(title: str = "", year: int | None = None, barcode: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Online-Suche nach Titel (TMDb) oder Barcode (UPCitemdb, dann TMDb) – speichert nichts."""
    code = (rscan.storage_codes(barcode) or [""])[0]
    if not code and not title.strip():
        raise HTTPException(400, f"„{barcode}“ ist kein gültiger Barcode." if barcode.strip() else "Titel oder Barcode angeben.")
    async with market.new_client() as client:
        return await video_lookup.lookup(cfg.load(db), client, code, title.strip(), year)


@router.get(API + "/details", tags=["Sammlung"])
async def video_details(id: str, type: str = "movie", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    if not id.isdigit() or type not in ("movie", "tv"):
        raise HTTPException(400, "Ungültiger TMDb-Eintrag.")
    async with market.new_client() as client:
        try:
            return {"hit": await Tmdb(cfg.load(db), client).details(type, id)}
        except ProviderError as e:
            raise HTTPException(502, str(e)) from e


@router.post(API + "/vision", tags=["Sammlung"])
async def video_vision(front: UploadFile | None = File(None), back: UploadFile | None = File(None), db: Session = Depends(get_db),
                       ctx=Depends(require("items", 3))):
    """„Per Foto erkennen“, Schritt 1: Hülle mit der eingestellten KI lesen. Die Fotos werden nicht gespeichert."""
    if not vision.active(db):
        raise HTTPException(400, "Die KI-Erkennung ist nicht eingerichtet (Verwaltung › Info-Provider › Bilderkennung).")
    images = {"front": await _photo(front), "back": await _photo(back)}
    if not images["front"]:
        raise HTTPException(400, "Bitte ein Foto der Vorderseite aufnehmen.")
    try:
        return {"read": await video_lookup.read_cover(images, vision.load_config(db))}
    except vision.VisionError as e:
        raise HTTPException(502, str(e)) from e


class VisionMatch(BaseModel):
    fields: dict = {}


@router.post(API + "/vision/match", tags=["Sammlung"])
async def video_vision_match(body: VisionMatch, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """Schritt 2: gelesener Titel -> TMDb; ohne Titel über den Barcode."""
    f = body.fields
    code = (rscan.storage_codes(str(f.get("barcode") or "")) or [""])[0]
    async with market.new_client() as client:
        return await video_lookup.lookup(cfg.load(db), client, code, col._str(f.get("title"), 300), col._int(f.get("year")), known=f)


# ------------------------------------------------------------------ API: Serien-Scan
class VideoScan(BaseModel):
    """Ein Scan von „Videos scannen“. code: Barcode, Lagerort-Etikett oder Titel. take=True: hit übernehmen und speichern."""
    code: str = ""
    scanned: str = ""
    title: str = ""
    year: int | None = None
    take: bool = False
    hit: dict = {}
    location: str = ""
    medium: str = ""
    condition: str = ""
    auto_save: bool = True
    duplicate: str = ""  # „new“: Rückfrage ist beantwortet, eigenes Exemplar anlegen
    other: bool = False  # „Das ist ein anderes Video“: der Barcode hängt am falschen
    move_code: str = ""  # yes | no


def _scan_dup(db: Session, v: VideoRecord, why: str, tc: TreeCache, hit: dict | None = None) -> dict:
    return {"status": "duplicate", "video": videos.summary(db, v, tc), "reason": why, "by": videos.dup_kind(why), "hit": hit or {}, "notes": []}


async def _scan_save(db: Session, ctx, body: VideoScan, hit: dict, barcode: str, client, tc: TreeCache) -> dict:
    check(ctx, "items", 3)
    notes: list[str] = []
    data = dict(hit)
    if str(hit.get("source")) == "tmdb" and str(hit.get("id") or "").isdigit():
        try:
            data = {**hit, **{k: x for k, x in (await Tmdb(cfg.load(db), client).details(hit.get("tmdb_type") or "movie", str(hit["id"]))).items() if x}}
        except ProviderError as e:  # Titel und Jahr aus der Suche reichen zum Speichern
            notes.append(str(e))
            data["tmdb_id"] = hit["id"]
    cover = data.get("cover_front") or data.get("thumb") or ""
    data = {k: x for k, x in data.items() if k in videos.FIELDS and x not in (None, "")}
    data["medium"] = body.medium if body.medium in VIDEO_MEDIUMS else videos.map_medium(data.get("medium"), "DVD")
    if body.condition:
        data["condition"] = body.condition
    if barcode:
        data["barcode"] = barcode
    holder, held = None, []
    if body.duplicate != "new":
        v, why = videos.match_duplicate(db, data, barcode=not body.other)
        if v is None and not body.other:
            v, why = videos.video_sibling(db, data)
        if v is not None:
            return {**_scan_dup(db, v, why, tc, hit), "notes": notes}
    if body.other:
        holder, held = videos.code_holder(db, [barcode] if barcode else [])
        if holder is not None and body.move_code not in ("yes", "no"):
            return {"status": "move_code", "message": _move_text(holder, held, data["title"]), "hit": hit, "notes": notes}
        if holder is not None:
            data.pop("barcode", None)  # bleibt beim anderen bzw. zieht gleich um
    covers = await _covers({}, {"front": cover})
    v, _ = videos.upsert(db, data, ctx.user_id, _location_id(db, body.location), covers, duplicate="new")
    videos.settle_other(db, v, holder, held, body.move_code == "yes", ctx.user_id)
    db.commit()
    return {"status": "saved", "video": videos.summary(db, v, tc), "notes": notes}


def _move_text(holder: VideoRecord, codes, title: str) -> str:
    shown = ", ".join(dict.fromkeys(gtin.pretty(c.code) for c in codes))
    return f"Barcode {shown} hängt an »{videos.video_label(holder)}«. »{title or 'Diesem Video'}« zuordnen und dort entfernen?"


@router.post(API + "/scan", tags=["Sammlung"])
async def video_scan(body: VideoScan, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """status: saved · duplicate (by: barcode | id | medium) · choose · none · move_code · location (Etikett eines Lagerorts)."""
    tc = TreeCache(db)
    _location_id(db, body.location)  # falschen Lagerort sofort melden
    codes = rscan.storage_codes(body.scanned) or rscan.storage_codes(body.code)
    barcode = codes[0] if codes else ""
    async with market.new_client() as client:
        if body.take:
            if not col._str(body.hit.get("title")):
                raise HTTPException(400, "Titel fehlt.")
            return await _scan_save(db, ctx, body, body.hit, barcode, client, tc)
        raw, title = rscan.strip_ctrl(body.code), body.title.strip()
        if raw and not rscan.storage_codes(raw):
            r = resolve(db, raw)
            if r.kind == "location":
                loc = db.get(Location, r.id)
                return {"status": "location", "location": loc.code, "id": loc.id, "children": len(loc.children), "path": tc.path(loc.id), "notes": []}
            if rscan.is_barcode(raw):
                raise HTTPException(400, f"„{raw}“ ist kein gültiger Barcode (Prüfziffer) – bitte noch einmal scannen.")
            title = title or raw
        if not barcode and not title:
            raise HTTPException(400, "Barcode oder Titel angeben.")
        if barcode and body.duplicate != "new" and not body.other:
            v, why = videos.match_barcode(db, [barcode])
            if v is not None:
                return _scan_dup(db, v, why, tc)
        found = await video_lookup.lookup(cfg.load(db), client, barcode, title, body.year)
        if not found["hits"]:
            return {"status": "none", **found}
        if body.auto_save and found["sure"]:
            res = await _scan_save(db, ctx, body, found["hits"][0], barcode, client, tc)
            return {**res, "notes": [*found["notes"], *res["notes"]]}
        return {"status": "choose", **found}


# ------------------------------------------------------------------ API: Datensätze
@router.get(API + "/{video_id}", tags=["Sammlung"])
def video_get(video_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    return videos.video_json(db, _video(db, video_id), TreeCache(db))


@router.post(API, tags=["Sammlung"])
async def video_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Video anlegen oder ändern (Formularfelder wie GET /videos/{id}, dazu barcode, location, cover_front/_back/_foto als Datei,
    cover_front_url). Mit id: ändern. duplicate wie bei Tonträgern: fehlt/„update“, „new“, „ask“ (409, auch bei gleichem Film auf
    anderem Medium: by = „medium“), „other“ (Barcode hängt am falschen Video: 409 code_owner, dann move_code=yes|no)."""
    f = await request.form()
    mode = _dup_mode(f.get("duplicate"))
    vid = col._int(f.get("id"))
    data = {k: f[k] for k in (*videos.FIELDS, "barcode") if k in f and isinstance(f[k], str)}
    warnings: list[str] = []
    bad = col.invalid_barcodes(data.get("barcode"))
    if bad and _strict(f.get("strict")):
        raise HTTPException(400, f"„{bad[0]}“ ist kein gültiger Barcode (EAN-8, UPC-A oder EAN-13 mit richtiger Prüfziffer).")
    if bad:
        warnings = [_bad_code_warning("Barcode", b) for b in bad]
        data.pop("barcode")
    tc = TreeCache(db)
    holder, held = None, []
    if vid is None:
        dup, why = (None, "") if mode == "new" else videos.match_duplicate(db, data, barcode=mode != "other")
        if dup is None and mode == "ask":
            dup, why = videos.video_sibling(db, data)
        if dup is None or mode in ("ask", "other"):
            check(ctx, "items", 3)
        if dup is not None and mode in ("ask", "other"):
            return JSONResponse(status_code=409, content={
                "status": "duplicate", "existing": videos.video_json(db, dup, tc), "reason": why, "by": videos.dup_kind(why),
                "copies": 1 + sum(1 for x in videos.copies_of(db, dup) if x.medium == dup.medium),
                "detail": f"Schon in der Sammlung: {videos.video_label(dup)} ({why})."})
        if mode == "other":
            holder, held = videos.code_holder(db, data.get("barcode"))
            move = f.get("move_code")
            if holder is not None and move not in ("yes", "no"):
                return JSONResponse(status_code=409, content={"status": "code_owner", "existing": videos.video_json(db, holder, tc),
                                                              "detail": _move_text(holder, held, str(data.get("title") or ""))})
            if holder is not None:
                data.pop("barcode", None)
    location = f.get("location")
    loc_id = _location_id(db, location if isinstance(location, str) else None)
    ups = {r: x for r in ("front", "back", "foto") if (x := f.get(f"cover_{r}")) is not None and not isinstance(x, str)}
    urls = {r: x for r in ("front", "back") if isinstance(x := f.get(f"cover_{r}_url"), str)}
    try:
        v, created = videos.upsert(db, data, ctx.user_id, loc_id, await _covers(ups, urls), video_id=vid, category_id=col._int(f.get("category_id")),
                                   duplicate="new" if mode in ("new", "other") else "update")
        videos.settle_other(db, v, holder, held, f.get("move_code") == "yes", ctx.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except CodeConflict as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    db.commit()
    col.cleanup_replaced(db)
    out = {"ok": True, "created": created, "video": videos.video_json(db, v, TreeCache(db))}
    return {**out, "warnings": warnings} if warnings else out


@router.delete(API + "/{video_id}", tags=["Sammlung"])
def video_delete(video_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    v = _video(db, video_id)
    name = videos.video_name(v)
    n = delete_and_commit(db, v.item, ctx.user_id)
    return {"ok": True, "deleted": video_id, "name": name, "files_removed": n}
