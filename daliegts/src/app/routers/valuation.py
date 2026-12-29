"""v0.38.11: Altbestand, Zeit-/Sammlerwert – Direkt-Eingabe, „Wert schätzen“, Vorschläge bestätigen."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Item
from ..security import check, require
from ..services import audit
from ..services import valuation as val
from ..services.infosync import job_status
from ..web import flash, redirect, render

router = APIRouter()


def _item(db: Session, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Artikel nicht gefunden")
    return item


def _num(v: str) -> float | None:
    s = (v or "").replace("€", "").replace(",", ".").strip()
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        raise ValueError(f"„{v}“ ist keine Zahl.") from None
    if f < 0:
        raise ValueError("Bitte keinen negativen Wert.")
    return f


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


@router.post("/artikel/{item_id}/wert")
def direct_entry(item_id: int, request: Request, wert: str = Form(""), modus: str = Form("wert"), db: Session = Depends(get_db),
                 ctx=Depends(require("items", 2))):
    """Direkt-Eingabe an der Preisanzeige: Altbestand -> Zeitwert je Einheit (geschätzt), sonst Einkaufspreis je Einheit."""
    check(ctx, "prices", 2)
    item = _item(db, item_id)
    try:
        v = _num(wert)
    except ValueError as e:
        flash(request, str(e), "err")
        return redirect(f"/artikel/{item.id}#preis")
    if modus == "preis":
        old = item.purchase_price
        item.purchase_price = round(v, 4) if v is not None else None
        audit.log(db, ctx.user_id, "update", "item", item.id, f"Einkaufspreis {old} -> {item.purchase_price} (Direkt-Eingabe)")
        msg = f"Einkaufspreis {val.de_money(v)}/{item.unit} gespeichert." if v is not None else "Einkaufspreis entfernt."
    else:
        old = item.collector_value
        val.set_manual(item, v, estimated=True)
        audit.log(db, ctx.user_id, "update", "item", item.id, f"Zeitwert {old} -> {item.collector_value} (Direkt-Eingabe)")
        msg = f"Wert {val.de_money(v)}/{item.unit} gespeichert (geschätzt)." if v is not None else "Wert entfernt."
    db.commit()
    flash(request, msg)
    return redirect(f"/artikel/{item.id}#preis")


@router.post("/artikel/{item_id}/altbestand")
def mark_legacy(item_id: int, request: Request, an: str = Form("1"), db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    item = _item(db, item_id)
    val.mark_legacy(item, an == "1")
    audit.log(db, ctx.user_id, "update", "item", item.id, "Als Altbestand markiert" if item.legacy_stock else "Altbestand aufgehoben")
    db.commit()
    flash(request, "Als Altbestand markiert (nicht gekauft)." if item.legacy_stock else "Kein Altbestand mehr.")
    return redirect(f"/artikel/{item.id}#preis")


@router.post("/artikel/{item_id}/wert-schaetzen")
async def estimate_one(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Schätzt den Zeitwert und legt ihn als Vorschlag ab – ein vorhandener Wert bleibt, bis der Vorschlag übernommen wird."""
    check(ctx, "prices", 1)
    item = _item(db, item_id)
    est, note = await val.estimate(db, item)
    saved = False
    if est is not None:
        market = item.kind in val.MEDIA_KINDS and est.source != "ki" and val.refreshable(item)  # v0.38.30: Preisquelle direkt eintragen
        val.offer(item, est)
        saved = market and val.accept(item)
        audit.log(db, ctx.user_id, "update", "item", item.id, f"Wert geschätzt: {est.suggested} ({est.low}–{est.high}, {est.source})")
        db.commit()
    if _wants_json(request):
        return JSONResponse({"ok": est is not None, "message": note, "suggestion": est.to_dict() if est else None, "saved": bool(saved)})
    if est is None:
        flash(request, note, "warn")
    elif saved:
        flash(request, f"Wert ca. {val.de_money(item.collector_value)} gespeichert ({val.source_note(item)}).")
    else:
        flash(request, f"Schätzung: {val.de_money(est.suggested)} je {item.unit} (Spanne {val.de_money(est.low)}–{val.de_money(est.high)}) – "
                       "zum Übernehmen tippen.")
    return redirect(f"/artikel/{item.id}#preis")


@router.post("/artikel/{item_id}/wert-uebernehmen")
def accept_one(item_id: int, request: Request, wert: str = Form(""), db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    check(ctx, "prices", 2)
    item = _item(db, item_id)
    try:
        v = _num(wert)
    except ValueError as e:
        flash(request, str(e), "err")
        return redirect(f"/artikel/{item.id}#preis")
    if not val.accept(item, v):
        flash(request, "Kein offener Vorschlag.", "warn")
        return redirect(f"/artikel/{item.id}#preis")
    audit.log(db, ctx.user_id, "update", "item", item.id, f"Geschätzten Wert {item.collector_value} übernommen")
    db.commit()
    flash(request, f"Wert {val.de_money(item.collector_value)}/{item.unit} übernommen (geschätzt).")
    return redirect(f"/artikel/{item.id}#preis")


@router.post("/artikel/{item_id}/wert-verwerfen")
def reject_one(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    item = _item(db, item_id)
    item.value_suggestion = None
    db.commit()
    return redirect(f"/artikel/{item.id}#preis")


@router.post("/sammlung/werte")
async def estimate_collection(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """„Werte schätzen“ (v0.38.30): alle angezeigten Medien ohne Wert, im Hintergrund, mit Zeitlimit und Ratenbegrenzung."""
    check(ctx, "prices", 1)
    f = await request.form()
    ids = [int(x) for x in str(f.get("ids") or "").split(",") if x.isdigit()]
    rows = db.scalars(select(Item.id).where(Item.id.in_(ids), Item.kind.in_(val.MEDIA_KINDS)))
    todo = val.candidates(db, list(rows))
    back = str(f.get("zurueck") or "")
    back = back if back.startswith("/sammlung?") else "/sammlung?"
    if not todo:
        flash(request, "Alle angezeigten Medien haben schon einen Wert oder einen offenen Vorschlag.")
        return redirect(back)
    job, n = val.start_job(db, todo, label=f"Werte schätzen ({len(todo)})", limit=val.JOB_LIMIT)
    return redirect(f"{back}{'' if back.endswith(('?', '&')) else '&'}wjob={job}")


# ------------------------------------------------------------------ Sammelbestätigung
@router.get("/wertvorschlaege")
def suggestions(request: Request, job: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    rows = [i for i in db.scalars(select(Item).where(Item.value_suggestion.is_not(None)).order_by(Item.name)).unique() if i.value_suggestion]
    return render(request, "value_suggestions.html", {"rows": rows, "job": job if job_status(job) else "", "SOURCES": val.SOURCES,
                                                      "de_money": val.de_money})


@router.post("/wertvorschlaege")
async def suggestions_apply(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    check(ctx, "prices", 2)
    f = await request.form()
    ids = [int(x) for x in f.getlist("ids") if str(x).isdigit()]
    action = f.get("action")
    n = 0
    for iid in ids:
        item = db.get(Item, iid)
        if item is None or not item.value_suggestion:
            continue
        if action == "verwerfen":
            item.value_suggestion = None
            n += 1
        elif item.collector_value is None or f.get(f"ersetzen_{iid}"):
            n += val.accept(item)
    if n:
        audit.log(db, ctx.user_id, "update", "item", None, f"{n} Wert-Vorschläge {'verworfen' if action == 'verwerfen' else 'übernommen'}")
    db.commit()
    flash(request, f"{n} Vorschläge verworfen." if action == "verwerfen" else f"{n} Werte übernommen (geschätzt).")
    return redirect("/wertvorschlaege")
