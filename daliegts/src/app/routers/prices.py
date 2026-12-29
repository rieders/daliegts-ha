"""Preise (v0.38.33): Kassenbons erfassen und zuordnen, Preisverlauf und Auswertung, Lidl-Plus-Einstellungen."""
from __future__ import annotations

import asyncio
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import FoodItem, Item, PricePoint, Receipt, ReceiptLine, Supplier
from ..security import require, set_setting
from ..services import audit, food, prices, receipt_parse, suppliers
from ..web import flash, redirect, render
from .items import resolve_location

router = APIRouter()
API = "/api/v1/receipts"
MAX_FILE = 15 * 1024 * 1024


def _get(db: Session, model, oid: int):
    x = db.get(model, oid)
    if x is None:
        raise HTTPException(404, "Eintrag nicht gefunden")
    return x


def _chart(values: list[tuple[str, float, bool, str]], w: int = 640, h: int = 220, zero: bool = False) -> dict | None:
    """Punkte (ISO-Datum, Wert, Aktion, Text) -> Koordinaten für ein Liniendiagramm mit einer Achse."""
    if not values:
        return None
    left, right, top, bottom = 56, 14, 12, 26
    days = [date.fromisoformat(v[0]).toordinal() for v in values]
    lo, hi = min(v[1] for v in values), max(v[1] for v in values)
    pad = (hi - lo) * 0.15 or hi * 0.1 or 1
    lo, hi = max(0.0, lo - pad), hi + pad
    d0, d1 = min(days), max(days)
    x = lambda d: round(left + (w - left - right) * ((d - d0) / (d1 - d0) if d1 > d0 else 0.5), 1)  # noqa: E731
    y = lambda v: round(top + (h - top - bottom) * (1 - (v - lo) / (hi - lo)), 1)  # noqa: E731
    pts = [{"x": x(d), "y": y(v[1]), "promo": v[2], "text": v[3]} for d, v in zip(days, values, strict=True)]
    ticks = [d0] if d1 == d0 else [d0 + (d1 - d0) * i // 3 for i in range(4)]
    return {"w": w, "h": h, "left": left, "right": w - right, "base": h - bottom, "pts": pts, "line": " ".join(f"{p['x']},{p['y']}" for p in pts),
            "yt": [(y(lo + (hi - lo) * i / 3), lo + (hi - lo) * i / 3) for i in range(4)], "xt": [(x(d), date.fromordinal(d).strftime("%m/%y")) for d in ticks]}


def _money(v: float, unit: str) -> str:
    return f"{v:.2f} €/{unit}".replace(".", ",")


# ------------------------------------------------------------------ Übersicht und Verlauf
@router.get("/preise")
def overview(request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 1))):
    idx = prices.basket_index(db)
    inc = prices.increases(db)
    rows = list(db.scalars(select(Receipt).order_by(Receipt.date.desc(), Receipt.id.desc()).limit(40)))
    items = [db.get(Item, i) for i in db.scalars(select(PricePoint.item_id).distinct())]
    return render(request, "prices.html", {
        "receipts": rows, "open": prices.open_lines(db), "up": [x for x in inc if x["pct"] > 0][:10], "down": [x for x in reversed(inc) if x["pct"] < 0][:5],
        "index": idx, "chart": _chart([(f"{m}-01", v, False, f"{m[5:]}/{m[:4]}: {v:g}".replace(".", ",")) for m, v in idx]) if len(idx) > 1 else None,
        "shops": prices.shops(db), "items": sorted((i for i in items if i), key=lambda i: i.name.lower()), "lidl": prices.lidl_state(db), "SOURCES": prices.SOURCES,
        "open_count": {r.id: sum(1 for x in r.lines if x.status == "open") for r in rows}})


def shop_names(db: Session, more: tuple = ()) -> list[str]:
    """Läden zur Auswahl: Lieferanten im Bereich Lebensmittel, je Laden einmal."""
    names = {suppliers.shop_key(s.name): suppliers.shop_name(s.name) for s in db.scalars(select(Supplier).where(Supplier.active.is_(True))) if suppliers.FOOD in suppliers.areas_of(s)}
    return sorted({**{suppliers.shop_key(n): n for n in more}, **names}.values(), key=str.lower)


@router.get("/preise/artikel/{item_id}")
def history(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 1))):
    item = _get(db, Item, item_id)
    ps = prices.points(db, item.id)
    unit = ps[-1].base_unit if ps else ""
    main = [p for p in ps if p.base_unit == unit]
    txt = lambda p: f"{p.date:%d.%m.%Y}, {p.shop}: {_money(p.base_price, p.base_unit)}" + (" (Aktion)" if p.promo else "")  # noqa: E731
    known = shop_names(db)
    return render(request, "price_history.html", {"item": item, "points": list(reversed(ps)), "chart": _chart([(p.date.isoformat(), p.base_price, p.promo, txt(p)) for p in main]),
                                                  "unit": unit, "other": len(ps) - len(main), "yoy": prices.yoy(ps), "shops": prices.shops(db, item.id), "SOURCES": prices.SOURCES,
                                                  "known": known, "today": date.today().isoformat(), "food": food.of_item(db, item.id), "money": _money})


@router.post("/preise/artikel/{item_id}")
async def add_manual(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    item = _get(db, Item, item_id)
    f = await request.form()
    try:
        day = date.fromisoformat(str(f.get("date") or ""))
        prices.add_point(db, item, day, str(f.get("shop") or "").strip() or "Unbekannt", receipt_parse.num(f.get("price")), 1, "kg" if f.get("unit") == "kg" else "Stk", bool(f.get("promo")))
    except ValueError as e:
        flash(request, str(e) if "Preis" in str(e) else "Bitte Datum und Preis prüfen.", "err")
        return redirect(f"/preise/artikel/{item.id}")
    db.commit()
    flash(request, "Preis gespeichert.")
    return redirect(f"/preise/artikel/{item.id}")


@router.post("/preise/punkt/{pid}/loeschen")
def delete_point(pid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    p = _get(db, PricePoint, pid)
    iid = p.item_id
    db.delete(p)
    db.flush()
    prices.sync_sources(db, _get(db, Item, iid))
    db.commit()
    return redirect(f"/preise/artikel/{iid}")


# ------------------------------------------------------------------ Bon erfassen: lesen -> bestätigen -> speichern
@router.get("/preise/neu")
def new_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    from ..services import vision

    return render(request, "receipt_new.html", {"vision_active": vision.active(db), "today": date.today().isoformat(), "shops": shop_names(db, tuple(n for _, n in receipt_parse.SHOPS))})


@router.post(API + "/read", tags=["Preise"])
async def read(files: list[UploadFile] = File(...), db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    """Foto(s) oder PDF -> Vorschlag. Speichert nichts, die Dateien werden nicht behalten."""
    from ..services import vision

    blobs = [await f.read(MAX_FILE + 1) for f in files[:3]]
    if any(len(b) > MAX_FILE for b in blobs):
        raise HTTPException(413, "Die Datei ist zu groß (höchstens 15 MB).")
    conf = vision.load_config(db)
    ai, source, res, text = vision.active(db), "foto", None, ""
    try:
        if blobs[0][:5] == b"%PDF-":
            source = "pdf"
            text = await asyncio.to_thread(receipt_parse.pdf_text, blobs[0])
            if not text.strip():
                raise HTTPException(422, "Das PDF enthält keinen Text (eingescannt). Bitte den Bon als Foto hochladen.")
            res = receipt_parse.parse_text(text)
            ok = res["lines"] and (res["total"] is None or abs(receipt_parse.total_of(res["lines"]) - res["total"]) < 0.02)
            if not ok and ai:
                res = receipt_parse.from_ai(vision.extract_json(await vision.ask_text(receipt_parse.PROMPT.format(more="") + "\n\nText des Bons:\n" + text[:12000], conf, max_tokens=4000)))
        else:
            if not ai:
                raise HTTPException(400, "Für Fotos unter Verwaltung › Info-Provider die KI einrichten. PDF-Bons gehen auch ohne.")
            more = f" ({len(blobs)} Fotos desselben Bons von oben nach unten, Überlappungen nur einmal)" if len(blobs) > 1 else ""
            res = receipt_parse.from_ai(vision.extract_json(await vision.ask(blobs, receipt_parse.PROMPT.format(more=more), conf, max_tokens=4000)))
    except vision.VisionError as e:
        if not (res and res["lines"]):
            raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not res or not res["lines"]:
        raise HTTPException(422, "Auf dem Bon wurden keine Positionen erkannt.")
    got = receipt_parse.total_of(res["lines"])
    diff = res["total"] is not None and abs(got - res["total"]) >= 0.02
    return {**res, "source": source, "warning": f"Die Positionen ergeben {got:.2f} €, auf dem Bon stehen {res['total']:.2f} € – bitte prüfen.".replace(".", ",") if diff else ""}


class LineIn(BaseModel):
    text: str = Field("", max_length=200)
    qty: str | float = 1
    unit: str = "Stk"
    unit_price: str | float = 0
    discount: str | float = 0


class ReceiptIn(BaseModel):
    shop: str = Field("", max_length=80)
    date: str = ""
    total: str | float | None = None
    source: str = "manuell"
    lines: list[LineIn] = Field(max_length=400)
    force: bool = False


@router.post(API, tags=["Preise"])
def save(body: ReceiptIn, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    d = body.model_dump()
    d["total"] = receipt_parse.num(d["total"]) or None
    try:
        r = prices.store(db, d, body.source if body.source in ("foto", "pdf") else "manuell", ctx.user_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(409 if "schon erfasst" in str(e) else 400, str(e)) from e
    audit.log(db, ctx.user_id, "create", "receipt", r.id, f"Kassenbon {r.shop} {r.date:%d.%m.%Y}")
    db.commit()
    return {"ok": True, "url": f"/preise/bon/{r.id}"}


# ------------------------------------------------------------------ Zuordnen
def _line_json(db: Session, x: ReceiptLine, foods: list[FoodItem]) -> dict:
    return {"id": x.id, "text": x.text, "qty": x.qty, "unit": x.unit, "unit_price": x.unit_price, "discount": x.discount, "amount": round(x.qty * x.unit_price - x.discount, 2), "status": x.status,
            "item": {"id": x.item_id, "name": x.item.name} if x.item else None, "stocked": x.stocked, "shop": x.receipt.shop, "date": x.receipt.date.strftime("%d.%m.%Y"), "receipt": x.receipt_id,
            "nice": prices.nice_name(x.text), "suggest": prices.suggestions(db, x.text, foods) if x.status == "open" else []}


@router.get("/preise/bon/{rid}")
def receipt_page(rid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 1))):
    r = _get(db, Receipt, rid)
    foods = list(db.scalars(select(FoodItem)))
    return render(request, "receipt.html", {"r": r, "lines": [_line_json(db, x, foods) for x in r.lines], "SOURCES": prices.SOURCES, "title": f"{r.shop}, {r.date:%d.%m.%Y}"})


@router.get("/preise/offen")
def open_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 1))):
    foods = list(db.scalars(select(FoodItem)))
    return render(request, "receipt.html", {"r": None, "lines": [_line_json(db, x, foods) for x in prices.open_lines(db)[:200]], "SOURCES": prices.SOURCES, "title": "Nicht zugeordnet"})


@router.get(API + "/foods", tags=["Preise"])
def find_food(q: str = "", db: Session = Depends(get_db), ctx=Depends(require("prices", 1))):
    words = q.lower().split()
    hits = [f for f in db.scalars(select(FoodItem)) if all(w in f"{f.item.name} {f.ingredient} {f.brand}".lower() for w in words)]
    return [{"id": f.item_id, "name": f.item.name} for f in sorted(hits, key=lambda f: f.item.name.lower())[:12]]


class AssignIn(BaseModel):
    what: str  # item | new | ignore | reopen
    item_id: int | None = None
    name: str = ""
    pack: str = ""


@router.post(API + "/lines/{line_id}", tags=["Preise"])
def assign(line_id: int, body: AssignIn, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    ln = _get(db, ReceiptLine, line_id)
    n = 1
    try:
        if body.what == "reopen":
            prices.reopen(db, ln)
        elif body.what == "ignore":
            n = prices.assign(db, ln, None)
        elif body.what == "new":
            if not ctx.can("items", 3):
                raise HTTPException(403, "Zum Anlegen fehlt das Recht.")
            from ..services.providers.food import parse_pack

            qty, unit = parse_pack(body.pack or body.name)
            if body.pack.strip() and qty is None:
                raise ValueError("Packungsgröße bitte wie „500 g“ oder „1,5 l“.")
            item = food.save_item(db, {"name": body.name or prices.nice_name(ln.text), "pack_qty": qty, "pack_unit": unit, "unit": "Stk" if ln.unit != "kg" else "g"}, ctx.user_id)
            n = prices.assign(db, ln, item)
        elif body.what == "item":
            n = prices.assign(db, ln, _get(db, Item, body.item_id or 0))
        else:
            raise ValueError("Unbekannte Aktion.")
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    db.commit()
    db.refresh(ln)
    return {"ok": True, "count": n, "line": _line_json(db, ln, list(db.scalars(select(FoodItem))))}


class StockIn(BaseModel):
    lines: list[int]
    location: str = ""


@router.post(API + "/{rid}/stock", tags=["Preise"])
def to_stock(rid: int, body: StockIn, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    r = _get(db, Receipt, rid)
    try:
        n = prices.stock_lines(db, r, body.lines, resolve_location(db, body.location), ctx.user_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    db.commit()
    return {"ok": True, "count": n}


@router.post("/preise/bon/{rid}/loeschen")
def delete_receipt(rid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    r = _get(db, Receipt, rid)
    if r.source == "lidl":  # sonst holt der nächste Abruf ihn wieder
        for x in list(r.lines):
            db.delete(x)
        r.total = 0
    else:
        db.delete(r)
    audit.log(db, ctx.user_id, "delete", "receipt", rid, f"Kassenbon {r.shop} {r.date:%d.%m.%Y} gelöscht")
    db.commit()
    flash(request, "Bon mit seinen Preisen gelöscht. Eingebuchte Vorräte bleiben.")
    return redirect("/preise")


# ------------------------------------------------------------------ Lidl Plus
@router.post("/admin/vorraete/lidl")
async def lidl_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    f = await request.form()
    if str(f.get("token") or "").strip():
        prices.save_lidl_token(db, str(f["token"]))
    if f.get("clear"):
        prices.save_lidl_token(db, "")
    st = {k: v for k, v in prices.lidl_state(db).items() if k != "has_token"}
    set_setting(db, prices.LIDL, {**st, "enabled": bool(f.get("enabled"))})
    cfg = food.config(db)
    set_setting(db, food.SETTING, {**cfg, "index_sensor": bool(f.get("index_sensor"))})
    audit.log(db, ctx.user_id, "update", "settings", None, "Lidl-Plus-Einstellungen geändert")
    db.commit()
    flash(request, "Gespeichert.")
    return redirect("/admin/vorraete#lidl")


@router.post("/preise/lidl/abrufen")
async def lidl_now(request: Request, db: Session = Depends(get_db), ctx=Depends(require("prices", 2))):
    st = prices.lidl_state(db)
    if not st["enabled"] or not st["has_token"]:
        flash(request, "Lidl Plus ist ausgeschaltet oder ohne Token (Verwaltung › Vorräte).", "warn")
        return redirect("/preise")
    r = await prices.lidl_fetch(db, ctx.user_id, limit=40)
    flash(request, r["error"] or (f"{r['new']} neue Bons geholt." if r["new"] else "Keine neuen Bons."), "err" if r["error"] else "ok")
    return redirect("/preise")
