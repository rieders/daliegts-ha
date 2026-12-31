"""Vorräte (v0.38.32): Seiten, Scan-Karte, Ausbuchen, Einstellungen und die Schnittstelle fürs Rezeptbuch."""
from __future__ import annotations

import asyncio
import base64

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ApiToken, FoodItem, Item, Location, StockLot
from ..security import new_api_token, require, set_setting, token_hash
from ..services import audit, food, food_notify, ha, labelqueue, receipt_inbox
from ..services import labeldesign as ld
from ..services.codes import CodeConflict, resolve
from ..services.locations import TreeCache
from ..services.prices import lidl_state
from ..services.providers import ProviderError
from ..services.stock import StockError
from ..web import flash, redirect, render
from .items import resolve_location

router = APIRouter()
API = "/api/v1/food"
SCOPES = {"food_read": "Vorräte lesen", "food_write": "Vorräte ausbuchen", "food_cal": "MHD-Kalender"}


def _lot(db: Session, lot_id: int) -> StockLot:
    lot = db.get(StockLot, lot_id)
    if lot is None:
        raise HTTPException(404, "Bestand nicht gefunden")
    return lot


def _row(r: dict) -> dict:
    return {**{k: r[k] for k in ("id", "item_id", "name", "ingredient", "kind", "days", "state", "location", "amount", "count")},
            "expiry": r["expiry"].isoformat() if r["expiry"] else "", "when": food.days_text(r["days"]), "one": food.one(r["lot"]), "quantity": r["lot"].quantity,
            "unit": r["lot"].item.unit}


def item_json(db: Session, item: Item) -> dict:
    from ..services.items import image_url

    f = food.of_item(db, item.id)
    return {"id": item.id, "code": item.code, "name": item.name, "unit": item.unit, "image": image_url(item.image), "url": f"/artikel/{item.id}",
            "ingredient": f.ingredient if f else "", "brand": f.brand if f else "", "pack_qty": f.pack_qty if f else None, "pack_unit": f.pack_unit if f else "",
            "food": f is not None, "lots": [_row(r) for r in food.rows(db, item_id=item.id)]}


# ------------------------------------------------------------------ Seiten
def _page(request: Request, db: Session, view: str, q: str, ort: str):
    from ..services import vision

    rows = food.rows(db, only_due=view == "ablauf")
    due = rows if view == "ablauf" else [r for r in rows if r["state"] in ("expired", "soon")]
    if q:
        rows = [r for r in rows if all(w in f"{r['name']} {r['ingredient']} {r['location']}".lower() for w in q.lower().split())]
    if ort.isdigit():
        ids = {int(ort), *TreeCache(db).descendants(int(ort))}
        rows = [r for r in rows if r["lot"].location_id in ids]
    tc = TreeCache(db)
    places = sorted({(r["lot"].location_id, r["location"]) for r in food.rows(db) if r["location"]}, key=lambda x: x[1].lower())
    return render(request, "food.html", {"rows": rows, "view": view, "q": q, "ort": ort, "due": len(due), "stats": food.stats(db), "places": places, "tc": tc,
                                         "REASONS": food.REASONS, "KINDS": food.EXPIRY_KINDS, "days_text": food.days_text, "vision_active": vision.active(db), "rows_json": [_row(r) for r in rows]})


@router.get("/vorraete")
def page(request: Request, q: str = "", ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    return _page(request, db, "alle", q.strip(), ort)


@router.get("/vorraete/ablauf")
def page_due(request: Request, q: str = "", ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """„Läuft bald ab“ – Ziel der Mitteilung."""
    return _page(request, db, "ablauf", q.strip(), ort)


@router.get("/vorraete/erfassen")
def page_scan(request: Request, artikel: int | None = None, barcode: str = "", ort: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    from ..services import vision
    from .scan import cam_autostart

    names = sorted({x for x in db.scalars(select(FoodItem.ingredient)) if x}, key=str.lower)
    return render(request, "food_scan.html", {"item_id": artikel, "barcode": barcode, "preset_location": ort, "cam_autostart": cam_autostart(db) and not artikel and not barcode,
                                              "vision_active": vision.active(db), "ingredients": names, "REASONS": food.REASONS, "KINDS": food.EXPIRY_KINDS})


# ------------------------------------------------------------------ Erfassen und Ausbuchen (Oberfläche)
@router.get(API + "/lookup", tags=["Vorräte"])
async def lookup(code: str = "", item: int | None = None, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """Gescannter Code: bekanntes Lebensmittel, Lagerort oder Vorschlag von Open Food Facts. Speichert nichts."""
    from ..services import collection_market as market
    from ..services import record_scan as rscan
    from ..services.providers import food as off
    from ..services.providers import sammlung as cfg

    lot_id = None
    it = db.get(Item, item) if item else None
    code = rscan.strip_ctrl(code)
    codes = rscan.storage_codes(code)
    if it is None and code:
        r = next((x for c in dict.fromkeys([code, *codes]) if (x := resolve(db, c)).kind != "unknown"), None)
        if r is not None and r.kind == "location":
            loc = db.get(Location, r.id)
            return {"status": "location", "location": {"id": loc.id, "code": loc.code, "name": loc.name, "path": TreeCache(db).path(loc.id), "children": len(loc.children)}}
        if r is not None and r.kind == "lot":
            lot_id = r.id
            it = db.get(StockLot, r.id).item
        elif r is not None and r.kind == "item":
            it = db.get(Item, r.id)
    if it is not None:
        if it.kind in ("tontraeger", "buch", "video"):
            return {"status": "other", "name": it.name, "url": f"/artikel/{it.id}"}
        return {"status": "known", "item": item_json(db, it), "lot": lot_id}
    if not codes:
        raise HTTPException(400, f"„{code[:60]}“ ist kein gültiger Barcode – Namen unten eintragen oder noch einmal scannen.")
    note = ""
    try:
        async with market.new_client() as client:
            hit = await off.lookup(cfg.load(db), client, codes[0])
    except ProviderError as e:
        hit, note = None, str(e)
    return {"status": "found" if hit else "unknown", "code": codes[0], "hit": hit, "note": note or ("" if hit else "Bei Open Food Facts nicht bekannt – bitte von Hand eintragen.")}


class DateIn(BaseModel):
    raw: str = Field("", max_length=40)


@router.post(API + "/date", tags=["Vorräte"])
def date_in(body: DateIn, ctx=Depends(require("items", 1))):
    try:
        d = food.parse_expiry(body.raw)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"date": d.isoformat() if d else ""}


class FoodIn(BaseModel):
    item_id: int | None = None
    name: str = ""
    ingredient: str = ""
    brand: str = ""
    pack_qty: float | None = Field(None, ge=0)
    pack_unit: str = ""
    unit: str = ""
    barcode: str = ""
    category: str = ""
    image_url: str = ""
    quantity: float = 1
    location: str | int | None = None
    expiry: str = ""
    expiry_kind: str = "mhd"
    label: str = ""


@router.post(API, tags=["Vorräte"])
async def save(body: FoodIn, db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    """Lebensmittel anlegen (oder vorhandenes ergänzen) und mit Datum einbuchen."""
    from .items import _download_image

    item = db.get(Item, body.item_id) if body.item_id else None
    if body.item_id and item is None:
        raise HTTPException(404, "Artikel nicht gefunden")
    try:
        exp = food.parse_expiry(body.expiry)
        loc = resolve_location(db, body.location)
        img = await asyncio.to_thread(_download_image, body.image_url) if body.image_url.startswith("https://") and (item is None or not item.image) else None
        new = item is None
        data = body.model_dump(include={"name", "ingredient", "brand", "pack_unit", "unit", "barcode", "category"})
        if new or body.pack_qty is not None:
            data["pack_qty"] = body.pack_qty
        item = food.save_item(db, {**data, "image": img}, ctx.user_id, item)
        lot = food.add(db, item, loc, body.quantity, exp, body.expiry_kind, ctx.user_id) if body.quantity else None
    except (CodeConflict, ValueError) as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    audit.log(db, ctx.user_id, "create" if new else "update", "item", item.id, f"Vorrat {item.name}" + (f", {food.EXPIRY_KINDS[lot.expiry_kind]} {exp:%d.%m.%Y}" if lot and exp else ""))
    db.commit()
    label = None
    if lot is not None and body.label in labelqueue.MODES and ctx.can("labels", 1):
        tid = ld.food_template(db).id
        db.commit()
        label = (await asyncio.to_thread(labelqueue.print_or_queue, db, [("lot", lot.id)], ctx.user_id, body.label, tid)).as_dict()
    return {"ok": True, "item": item_json(db, item), "lot": lot.id if lot else None, "label": label}


class ActIn(BaseModel):
    what: str
    quantity: float | None = None
    reason: str = ""
    expiry: str = ""
    expiry_kind: str = ""
    location: str | int | None = None


@router.post(API + "/lots/{lot_id}/action", tags=["Vorräte"])
def action(lot_id: int, body: ActIn, tasks: BackgroundTasks, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """used | half | waste (reason) | frozen (expiry, location) | good (expiry) | date (expiry, expiry_kind) | nodate"""
    lot = _lot(db, lot_id)
    item = lot.item
    try:
        food.act(db, lot, body.what, ctx.user_id, body.quantity, body.reason, food.parse_expiry(body.expiry), resolve_location(db, body.location), body.expiry_kind)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    db.commit()
    if body.what in ("date", "nodate"):
        tasks.add_task(food_notify.expiry_changed, lot_id)
    return {"ok": True, "item": item_json(db, item)}


@router.post(API + "/mhd-foto", tags=["Vorräte"])
async def expiry_photo(photo: UploadFile = File(...), db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    from ..services import vision

    conf = vision.load_config(db)
    if not vision.active(db):
        raise HTTPException(400, "Dafür unter Verwaltung › Info-Provider die KI einrichten.")
    prompt = ("Lies das Mindesthaltbarkeits- oder Verbrauchsdatum auf diesem Foto einer Lebensmittelpackung ab. Nur ablesen, nichts raten. "
              'Antworte nur mit JSON: {"datum": "TT.MM.JJJJ oder MM.JJJJ, leer wenn nicht lesbar", "art": "mhd oder verbrauch"}')
    try:
        d = vision.extract_json(await vision.ask([await photo.read()], prompt, conf, max_tokens=200))
        exp = food.parse_expiry(str(d.get("datum") or ""))
    except vision.VisionError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError:
        exp = None
    if exp is None:
        raise HTTPException(422, "Kein Datum erkannt – bitte eintippen.")
    return {"date": exp.isoformat(), "kind": "verbrauch" if str(d.get("art")).lower().startswith("verbrauch") else "mhd"}


# ------------------------------------------------------------------ Schnittstelle (eigene Tokens)
def scoped(*scopes: str):
    """Nur mit einem Token genau dieses Zwecks. Anmeldung im Browser und allgemeine API-Tokens gelten hier nicht."""
    def dep(request: Request, db: Session = Depends(get_db)) -> ApiToken:
        auth = request.headers.get("authorization", "")
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-token", "")
        if scopes == ("food_cal",) and auth.lower().startswith("basic "):  # v0.38.33: Kennwort statt Adresse, sonst stünde das Token im Zugriffsprotokoll
            try:
                tok = base64.b64decode(auth[6:]).decode().partition(":")[2]
            except ValueError:
                tok = ""
        t = db.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash(tok))) if tok else None
        if t is None or not t.user.active or not t.scope.startswith("food_"):
            raise HTTPException(401, "Token fehlt oder ist ungültig (Verwaltung › Vorräte).", headers={"WWW-Authenticate": 'Basic realm="DaLiegts"'} if scopes == ("food_cal",) else None)
        if t.scope not in scopes:
            raise HTTPException(403, f"Dieses Token darf nur: {SCOPES.get(t.scope, t.scope)}.")
        from ..models import now

        t.last_used = now()
        db.commit()
        return t

    return dep


@router.get("/api/vorraete", tags=["Vorräte"])
def api_list(db: Session = Depends(get_db), t: ApiToken = Depends(scoped("food_read"))):
    return {"version": 1, "vorraete": food.api_rows(db)}


class ConsumeIn(BaseModel):
    zutat: str = Field(min_length=1, max_length=200)
    menge: float = Field(gt=0)
    einheit: str = ""


@router.post("/api/vorraete/verbrauchen", tags=["Vorräte"])
def api_consume(body: ConsumeIn, db: Session = Depends(get_db), t: ApiToken = Depends(scoped("food_write"))):
    try:
        r = food.consume(db, body.zutat, body.menge, body.einheit, t.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except StockError as e:
        raise HTTPException(422, str(e)) from e
    audit.log(db, t.user_id, "stock", "item", None, f"Rezeptbuch: {body.zutat} {food.amount_text(body.menge, body.einheit)} verbraucht")
    db.commit()
    return r


@router.get("/api/vorraete/kalender.ics", tags=["Vorräte"])
def api_calendar(db: Session = Depends(get_db), t: ApiToken = Depends(scoped("food_cal"))):
    return PlainTextResponse(food.ics(db), media_type="text/calendar; charset=utf-8")


# ------------------------------------------------------------------ Einstellungen
def internal_url(slug: str) -> str:
    """Adresse der App aus Sicht von Home Assistant: Rechnername = Slug mit „-“ statt „_“, Port der App."""
    return f"http://{slug.replace('_', '-')}:8000" if slug else ""


@router.get("/admin/vorraete")
async def settings_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    cfg, services, err = food.config(db), [], ""
    c = ha.conn(db)
    if c:
        try:
            doms = await ha.request(c, "GET", "/services")
            services = sorted(k for d in doms if d.get("domain") == "notify" for k in d.get("services") or {} if k != "send_message")
        except ha.HaError as e:
            err = str(e)
    tc = TreeCache(db)
    used = {r["lot"].location_id for r in food.rows(db)}
    own = {i: v for i, v in db.execute(select(Location.id, Location.expiry_lead).where(Location.expiry_lead != ""))}
    show = {i for u in used | set(own) if u for i in (u, *tc.ancestors(u))}
    return render(request, "admin_food.html", {
        "cfg": cfg, "services": services, "missing": [t for t in cfg["targets"] if t not in services], "ha_ok": c is not None, "ha_error": err,
        "state": food_notify.state(db), "next_run": food_notify.next_run(db), "leads": sorted(((i, tc.path(i), own.get(i, "")) for i in show), key=lambda x: x[1].lower()),
        "tokens": list(db.scalars(select(ApiToken).where(ApiToken.scope.like("food_%")).order_by(ApiToken.id))), "SCOPES": SCOPES,
        "new_token": request.session.pop("food_token", None), "internal": internal_url(await food_notify.slug()) if c else "",
        "lidl": lidl_state(db), "inbox": receipt_inbox.info(db),
        "freeze_name": tc.path(cfg["freeze_location"]) if cfg["freeze_location"] in tc.nodes else ""})


@router.post("/admin/vorraete")
async def settings_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    f = await request.form()
    cfg = food.config(db)
    hhmm = str(f.get("time") or "")
    try:
        h, m = (int(x) for x in hhmm.split(":")[:2])
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
        cfg.update(time=f"{h:02d}:{m:02d}", lead=food.parse_lead(f.get("lead")) or food.DEFAULTS["lead"], freeze_days=max(1, min(int(f.get("freeze_days") or 90), 1000)),
                   freeze_location=resolve_location(db, str(f.get("freeze_location") or "")))
    except ValueError as e:
        flash(request, str(e) if "Lagerort" in str(e) or "mehr" in str(e) else "Bitte Uhrzeit und Zahlen prüfen.", "err")
        return redirect("/admin/vorraete")
    cfg["targets"] = [str(t)[:120] for t in f.getlist("targets") if str(t).replace("_", "").isalnum()]
    for k in f:
        if k.startswith("lead."):
            loc = db.get(Location, int(k[5:])) if k[5:].isdigit() else None
            if loc is not None:
                loc.expiry_lead = ", ".join(map(str, food.parse_lead(f.get(k))))[:40]
    if str(f.get("new_lead") or "").strip() and str(f.get("new_lead_location") or "").strip():
        try:
            loc = db.get(Location, resolve_location(db, str(f["new_lead_location"])))
            loc.expiry_lead = ", ".join(map(str, food.parse_lead(f["new_lead"])))[:40]
        except ValueError as e:
            flash(request, str(e), "err")
    set_setting(db, food.SETTING, cfg)
    audit.log(db, ctx.user_id, "update", "settings", None, "Vorräte-Einstellungen geändert")
    db.commit()
    flash(request, "Gespeichert.")
    return redirect("/admin/vorraete")


@router.post("/admin/vorraete/test")
async def settings_test(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    """Probe-Mitteilung mit den aktuell fälligen Lebensmitteln (oder einem Hinweis); merkt sich nichts."""
    rows = food.rows(db, only_due=True)
    if not food.config(db)["targets"]:
        flash(request, "Erst Empfänger wählen und speichern.", "err")
        return redirect("/admin/vorraete")
    try:
        if rows:
            ok, err = await food_notify.notify(db, rows)
        else:
            ok, err = 0, ""
            for t in food.config(db)["targets"]:
                await ha.call(ha.need(db), "notify", t, {"title": "🥫 DaLiegt’s", "message": "Test: Gerade läuft nichts ab.", "data": {"tag": food_notify.TAG}})
                ok += 1
        flash(request, f"An {ok} Empfänger geschickt." + (f" Fehler: {err}" if err else ""), "err" if err else "ok")
    except ha.HaError as e:
        flash(request, str(e), "err")
    return redirect("/admin/vorraete")


@router.post("/admin/vorraete/token")
async def token_new(request: Request, db: Session = Depends(get_db), ctx=Depends(require("api_tokens", 3))):
    f = await request.form()
    scope = str(f.get("scope") or "")
    if scope not in SCOPES or ctx.user is None:
        raise HTTPException(400, "Unbekannter Zweck")
    tok = new_api_token()
    db.add(ApiToken(user_id=ctx.user_id, name=SCOPES[scope], token_hash=token_hash(tok), scope=scope))
    audit.log(db, ctx.user_id, "create", "token", None, f"Token erzeugt: {SCOPES[scope]}")
    db.commit()
    request.session["food_token"] = {"token": tok, "scope": scope}
    return redirect("/admin/vorraete#tokens")


@router.post("/admin/vorraete/token/{tid}/loeschen")
def token_delete(tid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    t = db.get(ApiToken, tid)
    if t is not None and t.scope.startswith("food_"):
        db.delete(t)
        db.commit()
        flash(request, "Token gelöscht.")
    return redirect("/admin/vorraete#tokens")


@router.post("/admin/vorraete/kalender")
async def calendar_setup(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    """Kalender in Home Assistant anlegen: Integration „Remote-Kalender“ mit der internen Adresse und einem eigenen Token."""
    base = internal_url(await food_notify.slug())
    if not base or ctx.user is None:
        flash(request, "Das geht nur in der Home-Assistant-App.", "err")
        return redirect("/admin/vorraete")
    tok = new_api_token()
    t = ApiToken(user_id=ctx.user_id, name="MHD-Kalender (Home Assistant)", token_hash=token_hash(tok), scope="food_cal")
    db.add(t)
    db.commit()  # Home Assistant ruft den Kalender beim Anlegen sofort ab
    try:
        c = ha.need(db)
        flow = await ha.request(c, "POST", "/config/config_entries/flow", json={"handler": "remote_calendar", "show_advanced_options": False})
        r = await ha.request(c, "POST", f"/config/config_entries/flow/{flow['flow_id']}", timeout=40, json={
            "calendar_name": "MHD Vorräte", "url": f"{base}/api/vorraete/kalender.ics", "verify_ssl": False})
        if r.get("type") == "form" and r.get("step_id") == "auth":
            r = await ha.request(c, "POST", f"/config/config_entries/flow/{flow['flow_id']}", timeout=40, json={"username": "kalender", "password": tok})
        if r.get("type") != "create_entry":
            why = r.get("reason") or ", ".join((r.get("errors") or {}).values()) or "unbekannt"
            raise ha.HaError("Den Kalender „MHD Vorräte“ gibt es in Home Assistant schon." if why == "already_configured" else f"Home Assistant hat den Kalender nicht angelegt ({why}).")
        flash(request, "Kalender „MHD Vorräte“ in Home Assistant angelegt.")
    except (ha.HaError, KeyError, AttributeError) as e:
        db.delete(t)
        db.commit()
        flash(request, str(e) if isinstance(e, ha.HaError) else "Unerwartete Antwort von Home Assistant.", "err")
    return redirect("/admin/vorraete#ha")
