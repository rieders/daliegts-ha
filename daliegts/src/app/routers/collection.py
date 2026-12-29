"""Sammlung (v0.33): Seite /sammlung mit Umschalter „Tonträger | Bücher“, Detail- und Erfassungsseiten, Einstellungen.

Gespeichert wird über die API (/api/v1/collection/…), damit Handy-Seite, Formulare und eigene Skripte denselben Weg nehmen.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import BOOK_BINDINGS, COVER_ROLES, GRADES, MEDIA_MEDIUMS, VIDEO_MEDIUMS, BookRecord, MediaRecord, VideoRecord
from ..security import get_setting, require, set_setting
from ..services import audit, gtin, videos
from ..services import collection as col
from ..services import collection_market as market
from ..services.infosync import job_status
from ..services.locations import TreeCache
from ..services.providers import sammlung as cfg
from ..services.providers.books import BOOK_MARKET_PROVIDERS
from ..services.providers.music import Discogs
from ..web import flash, redirect, render

router = APIRouter()

VIEWS = {"gruppen": "nach Interpret/Autor", "kacheln": "Cover-Kacheln", "tabelle": "Tabelle"}


def _int(v) -> int | None:
    return int(v) if str(v or "").strip().isdigit() else None


@router.get("/sammlung")
def collection_page(request: Request, art: str = "tontraeger", ansicht: str = "gruppen", q: str = "", medium: str = "", genre: str = "",
                    jahr: str = "", digital: str = "", ort: str = "", reihe: str = "", sprache: str = "", gelesen: str = "", wert: str = "", job: str = "", wjob: str = "",
                    db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    art = art if art in ("buecher", "videos") else "tontraeger"
    ansicht = ansicht if ansicht in VIEWS else "gruppen"
    tc = TreeCache(db)
    f = col.Filters(q=q.strip(), medium=medium, genre=genre, year=_int(jahr), digitized=digital, series=reihe, language=sprache,
                    read=gelesen, location_id=_int(ort), unplaced=ort == "ohne")
    tot = col.totals(db)
    from ..services import vision
    c = {"art": art, "ansicht": ansicht, "views": VIEWS, "q": q, "filters": {"medium": medium, "genre": genre, "jahr": jahr, "digital": digital,
         "ort": ort, "reihe": reihe, "sprache": sprache, "gelesen": gelesen, "wert": wert}, "totals": tot, "tc": tc, "job": job, "wjob": wjob if job_status(wjob) else "",
         "MEDIA_MEDIUMS": MEDIA_MEDIUMS, "VIDEO_MEDIUMS": VIDEO_MEDIUMS, "GRADES": GRADES, "vision_active": vision.active(db)}
    placed = f.location_id or f.unplaced
    if art == "tontraeger":
        all_rows = col.query_records(db, col.Filters())
        rows = col.query_records(db, f) if any((f.q, f.medium, f.genre, f.year, f.digitized, placed)) else all_rows
        c.update(rows=rows, groups=col.group_records(rows),
                 genres=sorted({g.strip() for r in all_rows for g in (r.genre or "").split(",") if g.strip()}),
                 years=sorted({r.year for r in all_rows if r.year}, reverse=True),
                 shown_value=round(sum(r.market_value or 0 for r in rows), 2))
    elif art == "videos":
        all_rows = videos.query(db, col.Filters())
        rows = videos.query(db, f) if any((f.q, f.medium, f.genre, f.year, f.digitized, f.series, placed)) else all_rows
        c.update(rows=rows, groups=videos.group(rows), views={**VIEWS, "gruppen": "nach Titel"},
                 genres=sorted({g.strip() for r in all_rows for g in (r.genre or "").split(",") if g.strip()}),
                 years=sorted({r.year for r in all_rows if r.year}, reverse=True),
                 series=sorted({r.series for r in all_rows if r.series}, key=str.lower),
                 shown_value=round(sum(r.market_value or 0 for r in rows), 2))
    else:
        all_rows = col.query_books(db, col.Filters())
        rows = col.query_books(db, f) if any((f.q, f.genre, f.series, f.language, f.read, placed)) else all_rows
        c.update(rows=rows, groups=col.group_books(rows),
                 genres=sorted({g.strip() for b in all_rows for g in (b.genre or "").split(",") if g.strip()}),
                 series=sorted({b.series for b in all_rows if b.series}, key=str.lower),
                 languages=sorted({b.language for b in all_rows if b.language}),
                 shown_value=round(sum(b.market_value or 0 for b in rows), 2))
    if wert in ("ohne", "mit"):  # v0.38.30
        rows = [r for r in rows if (r.market_value is None) == (wert == "ohne")]
        c.update(rows=rows, groups=(col.group_records if art == "tontraeger" else videos.group if art == "videos" else col.group_books)(rows),
                 shown_value=round(sum(r.market_value or 0 for r in rows), 2))
    c["no_value"] = [r.item_id for r in rows if r.market_value is None]
    c["locations"], c["unplaced_n"] = col.location_options(db, [r.item_id for r in all_rows], tc, f.location_id)
    c["covers"] = {}  # Front-Bild steht in item.image
    c["copy_counts"] = col.copy_counts(db, rows)  # Badge „×2“ (v0.35)
    return render(request, "collection.html", c)


def _copies(db: Session, entry, tc: TreeCache) -> list[dict]:
    """Weitere Exemplare für die Detailseite (v0.35): Link und Lagerort je Exemplar."""
    out = []
    for other in col.copies_of(db, entry):
        loc = col.location_of(other.item)
        kind = "tontraeger" if isinstance(other, MediaRecord) else "buecher"
        out.append({"id": other.id, "url": f"/sammlung/{kind}/{other.id}", "code": other.item.code,
                    "location": tc.path(loc.id) if loc else ""})
    return out


@router.get("/sammlung/scannen")
def collection_scan(request: Request, ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """v0.38.28: gemischten Stapel scannen, die Art (Tonträger, Buch, Video) wird erkannt."""
    from ..services import vision
    from .scan import cam_autostart

    return render(request, "collection_scan.html", {"preset_location": ort, "cam_autostart": cam_autostart(db), "vision_active": vision.active(db)})


# ------------------------------------------------------------------ Tonträger
def _record(db: Session, record_id: int) -> MediaRecord:
    rec = db.get(MediaRecord, record_id)
    if rec is None:
        raise HTTPException(404, "Tonträger nicht gefunden")
    return rec


@router.get("/sammlung/tontraeger/neu")
def record_new(request: Request, barcode: str = "", ort: str = "", foto: str = "", db: Session = Depends(get_db),
               ctx=Depends(require("items", 3))):
    from ..services import vision

    conf = cfg.load(db)
    forms = gtin.storage_forms(barcode) if re.fullmatch(r"[0-9 \-]+", barcode.strip()) else []
    barcode = forms[0] if forms else barcode  # v0.37.1: Code mit Zusatz/GTIN-14 -> eigentlicher EAN/UPC
    return render(request, "record_form.html", {"rec": None, "data": {"barcode": barcode, "medium": "LP", "tracks": []}, "preset_location": ort,
                                                "MEDIA_MEDIUMS": MEDIA_MEDIUMS, "GRADES": GRADES, "COVER_ROLES": COVER_ROLES,
                                                "has_discogs_token": bool(conf.get("discogs_token")), "covers": {},
                                                "vision_active": vision.active(db), "vision_provider": vision.load_config(db)["provider"],
                                                "foto": foto == "1"})


@router.get("/sammlung/tontraeger/scannen")
def records_scan_page(request: Request, ort: str = "", code: str = "", andere: bool = False, db: Session = Depends(get_db),
                      ctx=Depends(require("items", 3))):
    """Platten scannen: Barcodes nacheinander (Handykamera oder USB-Handscanner), Lagerort/Medium/Zustand für die Serie.
    code + andere=1 (v0.37.2, „Falsche Platte?“ auf der Detailseite): diesen Barcode gleich als „andere LP“ nachschlagen."""
    from .scan import cam_autostart

    return render(request, "record_scan.html", {"preset_location": ort, "MEDIA_MEDIUMS": MEDIA_MEDIUMS, "GRADES": GRADES,
                                                "has_discogs_token": bool(cfg.load(db).get("discogs_token")),
                                                "cam_autostart": cam_autostart(db),
                                                "start_code": code.strip()[:40], "start_other": bool(andere and code.strip())})


@router.get("/sammlung/tontraeger/{record_id}")
def record_detail(record_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    rec = _record(db, record_id)
    tc = TreeCache(db)
    sides: dict[str, list] = {}
    for t in rec.tracks:
        sides.setdefault(t.side or "A", []).append(t)
    loc = col.location_of(rec.item)
    from ..services.wled import resolve_targets

    inherited, original = col.inherited_barcodes(db, rec)
    other_lp_code = next((c.code for c in rec.item.codes if gtin.is_valid(c.code)), "")  # v0.37.2 „Falsche Platte?“
    return render(request, "record_detail.html", {"rec": rec, "item": rec.item, "sides": sides, "covers": col.covers_of(db, rec.item_id),
                                                  "other_lp_code": other_lp_code,
                                                  "market_text": col.market_source_text(rec), "sales": col.sales_json(rec),
                                                  "copies": _copies(db, rec, tc), "inherited_codes": inherited, "original": original,
                                                  "loc": loc, "loc_path": tc.path(loc.id) if loc else "", "GRADES": GRADES, "COVER_ROLES": COVER_ROLES,
                                                  "has_lights": bool(loc and resolve_targets(db, loc)),
                                                  "has_token": bool(cfg.load(db).get("discogs_token"))})


@router.get("/sammlung/tontraeger/{record_id}/bearbeiten")
def record_edit(record_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    rec = _record(db, record_id)
    data = col.record_json(db, rec, TreeCache(db))
    # nur eigene, nicht die vom Original; nur gültige (v0.37.1) – alte Pseudo-Codes räumt „Barcodes prüfen“ auf
    data["barcode"] = next((c.code for c in rec.item.codes if gtin.is_valid(c.code)), "")
    loc = col.location_of(rec.item)
    return render(request, "record_form.html", {"rec": rec, "data": data, "preset_location": loc.code if loc else "",
                                                "MEDIA_MEDIUMS": MEDIA_MEDIUMS, "GRADES": GRADES, "COVER_ROLES": COVER_ROLES,
                                                "has_discogs_token": bool(cfg.load(db).get("discogs_token")), "covers": data["covers"]})


@router.post("/sammlung/tontraeger/{record_id}/marktwert")
async def record_market(record_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    rec = _record(db, record_id)
    async with market.new_client() as client:
        res = await market.refresh_record(db, rec, client=client)
    db.commit()
    flash(request, res["message"], "ok" if res["ok"] else "warn")
    for n in res.get("notes") or []:
        flash(request, n, "warn")
    return redirect(f"/sammlung/tontraeger/{rec.id}#markt")


@router.post("/sammlung/tontraeger/{record_id}/verkaufsstatistik/loeschen")
def record_sales_delete(record_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """v0.37.5: eingefügte Discogs-Verkaufsstatistik löschen (Knopf mit Bestätigung)."""
    rec = _record(db, record_id)
    col.set_sales(db, rec, None, ctx.user_id)
    db.commit()
    flash(request, "Verkaufsstatistik gelöscht.")
    return redirect(f"/sammlung/tontraeger/{rec.id}#markt")


@router.post("/sammlung/tontraeger/{record_id}/loeschen")
def record_delete(record_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    from .collection_api import delete_and_commit

    rec = _record(db, record_id)
    name = col.record_name(rec)
    delete_and_commit(db, rec.item, ctx.user_id)
    flash(request, f"„{name}“ gelöscht.")
    return redirect("/sammlung?art=tontraeger")


@router.post("/sammlung/loeschen")
async def bulk_delete(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Mehrfachauswahl in der Sammlungsliste: ausgewählte Tonträger bzw. Bücher löschen (Bestätigung im Browser)."""
    f = await request.form()
    art = f.get("art") if f.get("art") in ("buecher", "videos") else "tontraeger"
    back_to = str(f.get("zurueck") or "")
    back_to = back_to if back_to.startswith("/sammlung") else f"/sammlung?art={art}"
    ids = list(dict.fromkeys(int(x) for x in f.getlist("ids") if str(x).isdigit()))[:2000]
    model = {"buecher": BookRecord, "videos": VideoRecord}.get(art, MediaRecord)
    entries = [e for e in (db.get(model, i) for i in ids) if e is not None]
    if not entries:
        flash(request, "Nichts ausgewählt.", "err")
        return redirect(back_to)
    files: set[str] = set()
    for e in entries:
        files.update(col.delete_entry(db, e.item, ctx.user_id))
    db.commit()
    col.remove_files(sorted(files))
    what = ("Video" if len(entries) == 1 else "Videos") if art == "videos" else ("Buch" if len(entries) == 1 else "Bücher") if art == "buecher" else "Tonträger"
    flash(request, f"{len(entries)} {what} gelöscht.")
    return redirect(back_to)


@router.post("/sammlung/tontraeger/marktwerte")
def records_market_all(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    ids = market.due_records(db, 10_000)
    if not ids:
        flash(request, "Kein Tonträger mit Discogs-ID vorhanden – Marktwerte kommen von Discogs.", "warn")
        return redirect("/sammlung")
    job = market.start_job(ids)
    flash(request, f"Marktwerte für {len(ids)} Tonträger werden im Hintergrund aktualisiert.")
    return redirect(f"/sammlung?job={job}")


# ------------------------------------------------------------------ Bücher
def _book(db: Session, book_id: int) -> BookRecord:
    b = db.get(BookRecord, book_id)
    if b is None:
        raise HTTPException(404, "Buch nicht gefunden")
    return b


@router.get("/sammlung/buecher/neu")
def book_new(request: Request, isbn: str = "", ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    from .scan import cam_autostart

    return render(request, "book_form.html", {"book": None, "data": {"isbn13": col.normalize_isbn(isbn)[0] or "", "authors": []},
                                              "preset_location": ort, "BOOK_BINDINGS": BOOK_BINDINGS, "covers": {},
                                              "cam_autostart": cam_autostart(db)})


@router.get("/sammlung/buecher/{book_id}")
def book_detail(book_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    b = _book(db, book_id)
    tc = TreeCache(db)
    loc = col.location_of(b.item)
    from ..services.wled import resolve_targets

    same_series = []
    if b.series:
        same_series = sorted(db.scalars(select(BookRecord).where(BookRecord.series == b.series)).unique(), key=col.book_order)
    return render(request, "book_detail.html", {"b": b, "item": b.item, "covers": col.covers_of(db, b.item_id), "loc": loc,
                                                "copies": _copies(db, b, tc),
                                                "loc_path": tc.path(loc.id) if loc else "", "same_series": same_series,
                                                "has_lights": bool(loc and resolve_targets(db, loc)),
                                                "market_provider": bool(cfg.load(db).get("book_market"))})


@router.get("/sammlung/buecher/{book_id}/bearbeiten")
def book_edit(book_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    b = _book(db, book_id)
    data = col.book_json(db, b, TreeCache(db))
    loc = col.location_of(b.item)
    return render(request, "book_form.html", {"book": b, "data": data, "preset_location": loc.code if loc else "",
                                              "BOOK_BINDINGS": BOOK_BINDINGS, "covers": data["covers"]})


@router.post("/sammlung/buecher/{book_id}/loeschen")
def book_delete(book_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    from .collection_api import delete_and_commit

    b = _book(db, book_id)
    name = b.title or b.item.name
    delete_and_commit(db, b.item, ctx.user_id)
    flash(request, f"„{name}“ gelöscht.")
    return redirect("/sammlung?art=buecher")


@router.post("/sammlung/buecher/{book_id}/gelesen")
def book_read(book_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    b = _book(db, book_id)
    b.read = not b.read
    audit.log(db, ctx.user_id, "update", "book_record", b.id, f"Buch {b.title}: {'gelesen' if b.read else 'ungelesen'}", {"read": [not b.read, b.read]})
    db.commit()
    return redirect(f"/sammlung/buecher/{b.id}")


# ------------------------------------------------------------------ Einstellungen
@router.get("/admin/sammlung")
def settings_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    conf = cfg.load(db)
    return render(request, "admin_collection.html", {
        "conf": conf, "has_token": bool(conf.get("discogs_token")), "has_google": bool(conf.get("google_key")),
        "has_tmdb": bool(conf.get("tmdb_key")), "has_ebay": bool(conf.get("ebay_app_id") and conf.get("ebay_cert_id")),
        "sources": cfg.BOOK_SOURCES, "market_providers": BOOK_MARKET_PROVIDERS, "last_run": get_setting(db, "collection.last_run"),
        "ratelimit": Discogs.remaining,
    })


@router.post("/admin/sammlung")
async def settings_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    f = await request.form()
    order = [k for k in str(f.get("book_order") or "").split(",") if k in cfg.BOOK_SOURCES]
    try:
        budget = max(1, min(int(f.get("market_budget") or 25), 500))
    except ValueError:
        flash(request, "Bitte eine Zahl für „Tonträger pro Nacht“ eingeben.", "err")
        return redirect("/admin/sammlung")
    contact = str(f.get("contact") or "").strip()[:120] or cfg.DEFAULTS["contact"]
    bm = str(f.get("book_market") or "")
    public = {"musicbrainz": bool(f.get("musicbrainz")), "discogs": bool(f.get("discogs")), "contact": contact,
              "book_order": order or cfg.DEFAULTS["book_order"], "book_sources": {k: bool(f.get(f"src.{k}")) for k in cfg.BOOK_SOURCES},
              "nightly_market": bool(f.get("nightly_market")), "market_budget": budget,
              "upcitemdb": bool(f.get("upcitemdb")), "nightly_videos": bool(f.get("nightly_videos")),
              "book_market": bm if bm in BOOK_MARKET_PROVIDERS else ""}
    secret = dict(get_setting(db, "secret.collection", {}) or {})
    for key in cfg.SECRET_FIELDS:
        val = str(f.get(key) or "").strip()
        if val:
            secret[key] = val[:300]
        if f.get(f"{key}.clear"):
            secret.pop(key, None)
    if public["book_market"]:
        mconf = dict(secret.get("book_market_conf") or {})
        for fld, _ in BOOK_MARKET_PROVIDERS[public["book_market"]].fields:
            val = str(f.get(f"bm.{fld}") or "").strip()
            if val:
                mconf[fld] = val[:300]
        secret["book_market_conf"] = mconf
    set_setting(db, "collection", public)
    set_setting(db, "secret.collection", secret)
    audit.log(db, ctx.user_id, "update", "settings", None, "Sammlungs-Einstellungen geändert")
    db.commit()
    flash(request, "Gespeichert.")
    return redirect("/admin/sammlung")


@router.get("/admin/sammlung/barcodes")
def barcodes_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    """Barcodes prüfen (v0.37.1): Vorschau der ungültigen Codes an Tonträgern/Büchern – ändert nichts."""
    from ..services import pressing_check as pc

    return render(request, "admin_collection_barcodes.html", {
        "bad": col.invalid_media_codes(db), "press": pc.evaluate(db), "to_fetch": len(pc.to_fetch(db)),
        "running": pc.running_job()})


@router.post("/admin/sammlung/barcodes/pressung/{code_id}/entfernen")
def barcodes_remove_mismatch(code_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 4))):
    """Einen Barcode entfernen, der nicht zur Pressung passt (v0.37.2) – einzeln, nach Bestätigung im Browser."""
    from ..services import pressing_check as pc

    hit = pc.remove_code(db, code_id, ctx.user_id)
    if hit is None:
        flash(request, "Dieser Barcode steht nicht (mehr) in der Liste – nichts geändert.", "warn")
    else:
        db.commit()
        flash(request, f"Barcode {hit['pretty']} von „{hit['name']}“ entfernt.")
    return redirect("/admin/sammlung/barcodes#pressung")


@router.post("/admin/sammlung/barcodes")
async def barcodes_remove(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 4))):
    """Ausgewählte ungültige Codes entfernen – erst nach Bestätigung im Browser; vorher wird die Datenbank gesichert."""
    from ..services.backup import backup_database

    f = await request.form()
    ids = [int(v) for v in f.getlist("code_id") if str(v).isdigit()]
    if not ids:
        flash(request, "Nichts ausgewählt.", "err")
        return redirect("/admin/sammlung/barcodes")
    backup = backup_database(label="vor-barcodes-pruefen")
    n = col.remove_invalid_media_codes(db, ids, ctx.user_id)
    db.commit()
    flash(request, f"{n} ungültige Codes entfernt. Sicherung vorher: {backup.name}")
    return redirect("/admin/sammlung/barcodes")


@router.post("/admin/sammlung/test")
async def settings_test(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    """Kurzer Verbindungstest: MusicBrainz, Discogs (mit Token) und die erste Buchquelle."""
    from ..services.providers import ProviderError
    from ..services.providers import books as bookprov
    from ..services.providers.ebay import Ebay
    from ..services.providers.music import MusicBrainz
    from ..services.providers.video import Tmdb

    conf = cfg.load(db)
    msgs = []
    async with market.new_client() as client:
        eb = Ebay(conf, client)
        if eb.active:
            try:
                msgs.append(("ok", f"eBay: {len(await eb.offers('7321921025082'))} Angebote zum Test-Barcode."))
            except ProviderError as e:
                msgs.append(("err", str(e)))
        try:
            n = len(await MusicBrainz(conf, client).search(artist="Kraftwerk", album="Autobahn", limit=3))
            msgs.append(("ok", f"MusicBrainz: {n} Treffer."))
        except ProviderError as e:
            msgs.append(("err", str(e)))
        if conf.get("discogs_token"):
            try:
                n = len(await Discogs(conf, client).search(artist="Kraftwerk", album="Autobahn", limit=3))
                msgs.append(("ok", f"Discogs: {n} Treffer (Restkontingent {Discogs.remaining if Discogs.remaining is not None else '?'})."))
            except ProviderError as e:
                msgs.append(("err", str(e)))
        else:
            msgs.append(("warn", "Discogs: kein Token – Suche und Preisvorschläge sind aus, niedrigstes Angebot geht trotzdem."))
        try:
            data, notes = await bookprov.lookup_isbn(conf, "9783423214124", client)
            msgs.append(("ok" if data else "warn", f"Bücher: {'gefunden über ' + ', '.join(data['sources']) if data else 'nichts gefunden'}."))
            msgs += [("warn", n) for n in notes]
        except ProviderError as e:
            msgs.append(("err", str(e)))
        tmdb = Tmdb(conf, client)
        if tmdb.active:
            try:
                msgs.append(("ok", f"TMDb: {len(await tmdb.search('Matrix'))} Treffer."))
            except ProviderError as e:
                msgs.append(("err", str(e)))
        else:
            msgs.append(("warn", "TMDb: kein Schlüssel – bei Videos gibt es nur den Titel, keine Filmdaten und kein Poster."))
    for kind, m in msgs:
        flash(request, m, kind)
    return redirect("/admin/sammlung")
