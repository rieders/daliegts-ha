"""Bauteil erkennen: Tüten-Etikett scannen oder Foto aufnehmen -> Vorschlag prüfen -> anlegen (v0.4)."""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ITEM_KINDS, Attachment
from ..security import require
from ..services import audit, infosync, labelqueue, product_images, recognize, vision
from ..services import stock as stocksvc
from ..services.items import create_item, ensure_category_path, ensure_footprint, ensure_manufacturer, reindex, set_parameters_from_form, store_upload
from ..services.labelparse import parse_label
from ..services.providers import active_providers, load_config
from ..web import flash, flash_label, redirect, render

router = APIRouter()

MAX_PHOTOS = 3


RETRY_TEXT = {"timeout": "Die Fotos sind gespeichert – „Nochmal versuchen“ schickt sie erneut, ohne neues Foto.",
              "overloaded": "Die Fotos sind gespeichert – in einer Minute „Nochmal versuchen“.",
              "offline": "Die Fotos sind gespeichert – sobald der Server wieder online ist, „Nochmal versuchen“.",
              "quota": "Das Kontingent des Schlüssels ist aufgebraucht – später „Nochmal versuchen“ oder unter Verwaltung › Info-Provider "
                       "den anderen Anbieter wählen.",
              "key": "Bitte unter Verwaltung › Info-Provider › Bilderkennung den Schlüssel prüfen; danach „Nochmal versuchen“."}


def _page(request: Request, db: Session, sug: dict | None = None, code: str = "", ort: str = "", error: str = "",
          retry: list[str] | None = None, kind: str = "", hint: str = ""):
    return render(request, "recognize.html", {
        "sug": sug, "code": code, "ort": ort, "error": error, "vision_active": vision.active(db), "online_active": bool(active_providers(db)),
        "categories": recognize.category_choices(db), "params": recognize.param_names(db), "names": recognize.names_for_rows(),
        "ITEM_KINDS": ITEM_KINDS, "retry": retry or [], "error_kind": kind, "retry_text": RETRY_TEXT.get(kind, ""), "hint": hint,
        "web_links": recognize.web_links(sug) if sug else [], "no_exact": recognize.no_exact_offer(sug) if sug else True,
    })


@router.get("/artikel/erkennen")
async def page(request: Request, code: str = "", ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    if not code:
        return _page(request, db, ort=ort)
    lab = parse_label(code)
    if lab is None:
        return _page(request, db, code=code, ort=ort, error="Das ist kein bekanntes Tüten-Etikett (DigiKey, Mouser, LCSC, TME). "
                                                               "Foto aufnehmen oder Daten von Hand eintragen.")
    sug = recognize.empty_suggestion()
    recognize.apply_label(sug, lab)
    await recognize.add_offers(db, sug)
    recognize.add_existing(db, sug)
    return _page(request, db, sug, code=code, ort=ort)


async def _photos(f) -> tuple[list[bytes], list[str], str]:
    """Hochgeladene Fotos (speichern) + bereits gespeicherte (erneute Analyse / „Nochmal versuchen“)."""
    images, stored = [], []
    for up in f.getlist("photos")[:MAX_PHOTOS]:
        if getattr(up, "filename", "") and (data := await up.read()):
            if len(data) > 25_000_000:
                return [], [], "Foto zu groß (max. 25 MB)."
            images.append(data)
            stored.append(store_upload(data, up.filename))
    for name in f.getlist("stored")[:MAX_PHOTOS]:
        data = recognize.stored_image_bytes(name)
        if data and name not in stored and len(stored) < MAX_PHOTOS:
            images.append(data)
            stored.append(name)
    return images, stored, ""


@router.post("/artikel/erkennen")
async def analyze(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """Ohne JavaScript: Erkennung in der Anfrage. Mit JavaScript läuft derselbe Weg über /start + Fortschritt."""
    f = await request.form()
    code, ort, hint = (f.get("code") or "").strip(), (f.get("ort") or "").strip(), (f.get("hint") or "").strip()[:500]
    images, stored, err = await _photos(f)
    if err:
        return _page(request, db, code=code, ort=ort, error=err)
    sug, err, kind = await recognize.run_recognition(db, images, stored, hint, code)
    if sug is None:
        return _page(request, db, code=code, ort=ort, error=err, retry=stored, kind=kind, hint=hint)
    return _page(request, db, sug, code=code, ort=ort)


@router.post("/artikel/erkennen/start")
async def start(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """v0.38.6: Erkennung im Hintergrund starten; die Seite zeigt den Fortschritt und lädt danach das Ergebnis."""
    f = await request.form()
    code, ort, hint = (f.get("code") or "").strip(), (f.get("ort") or "").strip(), (f.get("hint") or "").strip()[:500]
    images, stored, err = await _photos(f)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    job_id = recognize.start_job(images, stored, hint, code, ort, ctx.user_id)
    recognize.JOBS[job_id]["hint"] = hint
    return {"job": job_id, "result": f"/artikel/erkennen/ergebnis/{job_id}"}


def _own_job(job_id: str, ctx) -> dict | None:
    st = recognize.job(job_id)
    return st if st is not None and st.get("user_id") == ctx.user_id else None


@router.get("/artikel/erkennen/stand/{job_id}")
async def status(job_id: str, ctx=Depends(require("items", 3))):
    st = _own_job(job_id, ctx)
    if st is None:
        return JSONResponse({"error": "Erkennung nicht gefunden – bitte neu starten."}, status_code=404)
    return {"step": st["step"], "steps": st["steps"][-6:], "done": st["done"], "error": st["error"],
            "seconds": int(time.time() - st["started"])}


@router.get("/artikel/erkennen/ergebnis/{job_id}")
async def result(request: Request, job_id: str, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    st = _own_job(job_id, ctx)
    if st is None:
        return _page(request, db, error="Diese Erkennung ist abgelaufen – bitte das Foto noch einmal senden.")
    if not st["done"]:
        await asyncio.wait({st["task"]}, timeout=240)
    if st["sug"] is None:
        return _page(request, db, code=st["code"], ort=st["ort"], error=st["error"] or "Erkennung läuft noch – bitte kurz warten.",
                     retry=st["stored"], kind=st["kind"], hint=st.get("hint", ""))
    sug = st["sug"]
    recognize.add_existing(db, sug)
    return _page(request, db, sug, code=st["code"], ort=st["ort"])


@router.post("/artikel/erkennen/anlegen")
async def create(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    from .items import resolve_location
    from .providers import _clean_hit

    f = await request.form()
    name = (f.get("name") or "").strip()[:255]
    if not name:
        flash(request, "Bitte einen Namen eintragen.", "err")
        return redirect("/artikel/erkennen")
    kind = f.get("kind") if f.get("kind") in ITEM_KINDS else "bauteil"
    item = create_item(db, name, ctx.user_id, kind=kind, description=(f.get("description") or "")[:2000], mpn=(f.get("mpn") or "").strip()[:120],
                       origin=(f.get("origin") or "")[:20])
    man = (f.get("manufacturer") or "").strip()
    if man:
        item.manufacturer_id = ensure_manufacturer(db, man).id
    fp = (f.get("footprint") or "").strip()
    if fp:
        item.footprint_id = ensure_footprint(db, fp).id
    cat = (f.get("category") or "").strip()
    if cat:
        c = ensure_category_path(db, cat)
        item.category_id = c.id if c else None
    set_parameters_from_form(db, item, f.getlist("param_name"), f.getlist("param_value"), f.getlist("param_unit"))
    for raw in f.getlist("weblink")[:5]:  # v0.38.6: Suchlinks (eBay, Google, Radiomuseum) für Teile ohne Shop-Treffer
        label, _, url = str(raw).partition("|")
        if url.startswith("https://") and label:
            db.add(Attachment(owner_type="item", owner_id=item.id, kind="other", title=f"Suche: {label[:40]}", url=url[:1000]))
    img = f.get("image") or ""
    if recognize.stored_image_bytes(img) is not None:
        item.image = img
    _, opts = load_config(db)
    n_hits = 0
    for raw in f.getlist("hit"):
        h = _clean_hit(raw)
        if h is not None:
            infosync.apply_hit(db, item, h, origin="manuell", fill={"datasheet"}, rate=opts["usd_eur"])
            if not item.image:  # ausgewählter Treffer, kein eigenes Foto: Produktbild übernehmen
                await product_images.take(db, item, h, force=True)
            n_hits += 1
    lot = None
    try:
        qty = float(str(f.get("quantity") or "0").replace(",", ".") or 0)
        loc = resolve_location(db, f.get("location") or "") if (f.get("location") or "").strip() else None
        if loc or qty:
            lab = parse_label(f.get("code") or "") or {}
            lot = stocksvc.add_stock(db, item, loc, qty, ctx.user_id, note="Neu angelegt (Erkennung)", batch=(lab.get("lot") or "")[:80])
    except ValueError as e:
        flash(request, str(e), "err")
    reindex(db, item)
    audit.log(db, ctx.user_id, "create", "item", item.id, f"Artikel {item.name} per Erkennung angelegt")
    mode = labelqueue.form_mode(db, ctx, f)
    db.commit()
    if not n_hits and item.mpn:
        from .providers import schedule_after_save

        schedule_after_save(db, item, ctx)
    flash(request, f"„{item.name}“ angelegt" + (f" mit {n_hits} Bezugsquelle(n)." if n_hits else "."))
    flash_label(request, await asyncio.to_thread(labelqueue.after_save, db, ctx, [labelqueue.label_for(lot, item)], mode))
    return redirect(f"/artikel/{item.id}")

