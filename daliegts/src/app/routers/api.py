"""REST-API /api/v1 – genutzt von der Handy-PWA, Home Assistant und eigenen Skripten.

Authentifizierung: Sitzung (Browser) oder Header "Authorization: Bearer <token>" (API-Token pro Benutzer).
"""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Literal

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Item, Loan, Location, StockLot
from ..security import check, require
from ..services import audit, bulkmove, labelqueue
from ..services import stock as stocksvc
from ..services.codes import TEST_PRINT_HINT, CodeConflict, add_item_code, add_location_alias, add_lot_code, check_free, is_test_print, resolve
from ..services.items import catalog_search, create_from_catalog, create_item, image_url, reindex
from ..services.locations import TreeCache
from ..services.search import SearchQuery, search
from ..services.walls import wall_of
from ..services.wled import (
    MULTI_PALETTE,
    PURPOSES,
    clamp_duration,
    clean_color,
    controller_infos,
    dim,
    manager,
    purpose_colors,
    purpose_levels,
    resolve_targets,
    targets_for_locations,
)
from .items import resolve_location

router = APIRouter(prefix="/api/v1", tags=["API"])


def _lot_json(lot: StockLot, tc: TreeCache) -> dict:
    return {"id": lot.id, "code": lot.code, "item_id": lot.item_id, "item": lot.item.name, "unit": lot.item.unit,
            "quantity": lot.quantity, "coarse": lot.coarse, "stock_mode": lot.item.stock_mode, "location_id": lot.location_id,
            "location": tc.path(lot.location_id) if lot.location_id else None, "serial": lot.serial, "batch": lot.batch,
            "status": lot.status, "needs_review": lot.needs_review,
            "wall": (w.id if (w := wall_of(lot.location)) is not None else None)}


def _item_json(item: Item, tc: TreeCache) -> dict:
    return {"id": item.id, "code": item.code, "name": item.name, "description": item.description, "kind": item.kind,
            "unit": item.unit, "stock_mode": item.stock_mode, "total": item.total_quantity, "below_min": item.below_min,
            "image": image_url(item.image), "footprint": item.footprint.name if item.footprint else None, "mpn": item.mpn,
            "url": f"/artikel/{item.id}", "lots": [_lot_json(l, tc) for l in item.lots]}


def _loc_json(db: Session, loc: Location, tc: TreeCache, with_content: bool = True) -> dict:
    d = {"id": loc.id, "code": loc.code, "name": loc.name, "type": loc.type, "path": tc.path(loc.id), "url": f"/orte/{loc.id}",
         "has_lights": bool(resolve_targets(db, loc)), "compartment": loc.compartment_index, "compartments": loc.compartment_count,
         "children": len(tc.children.get(loc.id, [])),
         "wall": (w.id if (w := wall_of(loc)) is not None else (loc.id if loc.children and any(c.wall_x is not None for c in loc.children) else None))}
    if with_content:
        ids = [loc.id, *tc.descendants(loc.id)]
        d["lots"] = [_lot_json(l, tc) for l in db.scalars(select(StockLot).where(StockLot.location_id.in_(ids)))]
    return d


@router.get("/resolve")
def api_resolve(code: str, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    r = resolve(db, code)
    tc = TreeCache(db)
    if r.kind == "location":
        return {"kind": "location", "location": _loc_json(db, db.get(Location, r.id), tc)}
    if r.kind == "item":
        from ..services.collection import detail_url

        it = db.get(Item, r.id)
        d = _item_json(it, tc)
        cu = detail_url(db, it)
        if cu:  # Sammlung (v0.33): Platte/Buch -> Detailseite der Sammlung
            d["url"] = d["collection_url"] = cu
        elif it.kind == "lebensmittel":  # v0.38.32: Karte mit „Verbraucht“, „Weggeworfen“ …
            d["food_url"] = f"/vorraete/erfassen?artikel={it.id}"
        return {"kind": "item", "item": d}
    if r.kind == "lot":
        lot = db.get(StockLot, r.id)
        return {"kind": "lot", "lot": _lot_json(lot, tc), "item": _item_json(lot.item, tc)}
    if r.kind == "project":
        return {"kind": "order", "order": {"id": r.id, "code": r.code, "url": f"/projekte/{r.id}"}}
    if r.kind == "order":
        return {"kind": "order", "order": {"id": r.id, "code": r.code, "url": f"/auftraege/{r.id}"}}
    if r.kind == "unknown" and is_test_print(code):
        return {"kind": "unknown", "code": code, "hint": TEST_PRINT_HINT}
    if r.kind == "label":
        from ..services.labelparse import parse_label

        lab = parse_label(code) or {}
        lab.pop("raw", None)
        return {"kind": "unknown", "code": r.code, "raw": code, "label": lab}
    return {"kind": "unknown", "code": r.code, "raw": code}


@router.get("/ort-code")
def api_location_code(code: str, db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    """v0.38.9: gescannten Code im Lagerort-Feld auflösen – DaLiegt’s-Ortscode (L-…), InvenTree-Etikett
    ({"stocklocation": n}) oder Alias-Code. Nur Lagerorte; alles andere -> 404 mit Meldung (das Feld bleibt)."""
    r = resolve(db, code)
    loc = db.get(Location, r.id) if r.kind == "location" and r.id else None
    if loc is None and is_test_print(code):
        raise HTTPException(404, TEST_PRINT_HINT)
    if loc is None:
        what = {"item": "ein Artikel-Code", "lot": "ein Bestands-Code", "project": "ein Projekt-Code", "order": "ein Auftrags-Code"}.get(r.kind)
        raise HTTPException(404, f"„{code[:60]}“ ist {what}, kein Lagerort." if what else f"Unbekannter Code „{code[:60]}“ – kein Lagerort gefunden.")
    return {"ok": True, "id": loc.id, "code": loc.code, "name": loc.name, "path": TreeCache(db).path(loc.id), "children": len(loc.children)}


@router.get("/search")
def api_search(q: str = "", limit: int = 30, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    items, total = search(db, SearchQuery(q=q, limit=limit))
    tc = TreeCache(db)
    return {"total": total, "items": [_item_json(i, tc) for i in items]}


@router.get("/catalog")
def api_catalog(q: str, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    return [{k: v for k, v in p.items() if not k.startswith("_")} for p in catalog_search(q, 30)]


@router.get("/items/{item_id}")
def api_item(item_id: int, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    item = db.get(Item, item_id)
    if not item:
        raise HTTPException(404, "Artikel nicht gefunden")
    return _item_json(item, TreeCache(db))


@router.get("/locations/{loc_id}")
def api_location(loc_id: int, db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    loc = db.get(Location, loc_id)
    if not loc:
        raise HTTPException(404, "Lagerort nicht gefunden")
    return _loc_json(db, loc, TreeCache(db))


@router.get("/locations/{loc_id}/unterorte")
def api_sublocations(loc_id: int, artikel: int | None = None, quelle: int | None = None, zweck: str = "in", db: Session = Depends(get_db),
                     ctx=Depends(require("locations", 1))):
    """v0.38.25: eine Ebene der Unterort-Auswahl. artikel: Vorschlag, wo er schon liegt; quelle: Platz, von dem umgelagert wird;
    zweck: in (einlagern, schlägt auch leere Plätze vor) | look (nachsehen)."""
    from ..services import locpick

    loc = db.get(Location, loc_id)
    if not loc:
        raise HTTPException(404, "Lagerort nicht gefunden")
    r = locpick.level(db, loc, artikel, quelle, locpick.LOOK if zweck == locpick.LOOK else locpick.STORE, ctx.can("items", 1))
    r["led"] = r["led"] and ctx.can("wled_show", 1)
    return r


@router.get("/locations/{loc_id}/cells")
def api_cells(loc_id: int, db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    """Fächer eines Möbels in Rasterreihenfolge (für „Etiketten zuordnen“)."""
    loc = db.get(Location, loc_id)
    if not loc:
        raise HTTPException(404, "Lagerort nicht gefunden")
    from ..services.locations import natural_key

    kids = sorted(loc.children, key=lambda c: (c.grid_row or 10**6, c.grid_col or 0, c.sort_order, natural_key(c.name)))
    return [{"id": c.id, "name": c.name, "code": c.code, "row": c.grid_row, "col": c.grid_col,
             "aliases": [a.code for a in c.aliases]} for c in kids]


@router.get("/locations/{loc_id}/label-order")
def api_label_order(loc_id: int, rule: str = "", db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    """v0.38.1: Reihenfolge der alten Etiketten (Fach 1, 2, …) -> Zelle, nach Zählregel; ohne Regel die gemerkte bzw. vorgeschlagene."""
    from ..services.locations import LABEL_RULES, label_order, label_rule_of

    loc = db.get(Location, loc_id)
    if not loc:
        raise HTTPException(404, "Lagerort nicht gefunden")
    suggested, saved = label_rule_of(loc)
    rule = rule if rule in LABEL_RULES else suggested
    cells = [{"seq": i + 1, "id": c.id, "name": c.name, "code": c.code, "row": c.grid_row, "col": c.grid_col,
              "rs": c.grid_rowspan or 1, "cs": c.grid_colspan or 1, "aliases": [a.code for a in c.aliases]}
             for i, c in enumerate(label_order(loc, rule))]
    return {"rule": rule, "suggested": suggested, "saved": saved, "rules": LABEL_RULES, "cells": cells}


@router.post("/locations/{loc_id}/label-order")
def api_label_order_save(loc_id: int, body: dict = Body(...), db: Session = Depends(get_db), ctx=Depends(require("locations", 2))):
    """Zählregel je Magazin merken (Vorschlag beim nächsten Mal)."""
    from ..services.locations import LABEL_RULES

    loc = db.get(Location, loc_id)
    if not loc:
        raise HTTPException(404, "Lagerort nicht gefunden")
    rule = body.get("rule")
    if rule not in LABEL_RULES:
        raise HTTPException(400, f"Unbekannte Zählregel „{rule}“.")
    if (loc.layout or {}).get("label_rule") != rule:
        loc.layout = {**(loc.layout or {}), "label_rule": rule}
        audit.log(db, ctx.user_id, "update", "location", loc.id, f"Etiketten-Zählregel {loc.name}: {LABEL_RULES[rule]}")
        db.commit()
    return {"ok": True, "rule": rule}


@router.get("/imported-locations")
def api_imported_locations(source: str = "inventree", db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    """v0.38.1: Zahl der importierten Orte und wie viele davon noch Bestand haben (nur zählen)."""
    from ..services import locmerge

    return locmerge.imported_stats(db, source)


@router.get("/locations")
def api_locations(q: str = "", furniture: bool = False, db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    tc = TreeCache(db)
    rows = []
    ql = q.lower()
    for lid in tc.nodes:
        if furniture and not tc.children.get(lid):
            continue
        p = tc.path(lid)
        if ql and ql not in p.lower():
            continue
        rows.append({"id": lid, "code": tc.nodes[lid].code, "path": p, "children": len(tc.children.get(lid, []))})
    rows.sort(key=lambda r: r["path"].lower())
    return rows[:100]


# ------------------------------------------------------------------ LEDs
class LocateBody(BaseModel):
    code: str | None = None
    location_id: int | None = None
    location_ids: list[int] | None = None
    item_id: int | None = None
    item_ids: list[int] | None = None
    duration: float | None = None
    color: str | None = None
    # v0.38.0: Anlass ein|aus|um|suche|inventur -> Farbe aus „WLED › Farben je Anlass“; ohne Anlass wie bisher
    purpose: str | None = None
    # Umbuchen: Ziel-Fach(er) – Quelle leuchtet in der Auslagern-, Ziel in der Einlagern-Farbe, gleichzeitig
    target_location_id: int | None = None
    target_location_ids: list[int] | None = None
    # v0.38.12: Helligkeit 1–100 % – überschreibt die Helligkeit des Anlasses (Farbe wird skaliert, nicht „bri“ des Controllers)
    brightness: float | None = None


@router.post("/locate")
async def api_locate(body: LocateBody, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    locs: list[Location] = []
    if body.code:
        r = resolve(db, body.code)
        if r.kind == "location":
            body.location_id = r.id
        elif r.kind == "item":
            body.item_id = r.id
        elif r.kind == "lot":
            locs.append(db.get(StockLot, r.id).location)
    if body.location_id:
        locs.append(db.get(Location, body.location_id))
    for lid in body.location_ids or []:
        locs.append(db.get(Location, lid))
    item_ids = ([body.item_id] if body.item_id else []) + (body.item_ids or [])
    multi = len(item_ids) > 1
    palette_locs: list[Location] = []
    for iid in item_ids:
        item = db.get(Item, iid)
        if item:
            palette_locs += [lot.location for lot in item.lots if lot.location]
    locs = [l for l in locs if l is not None]
    if body.purpose is not None and body.purpose not in PURPOSES:
        return {"ok": False, "message": f"Unbekannter Anlass „{body.purpose}“ (erlaubt: {', '.join(PURPOSES)}).", "targets": []}
    dest_ids = ([body.target_location_id] if body.target_location_id else []) + (body.target_location_ids or [])
    dest = [x for x in (db.get(Location, i) for i in dest_ids) if x is not None]
    if body.brightness is not None and not 1 <= body.brightness <= 100:
        return {"ok": False, "message": f"Helligkeit muss zwischen 1 und 100 (%) liegen, nicht {body.brightness:g}.", "targets": []}
    colors = purpose_colors(db)
    levels = purpose_levels(db)
    color = clean_color(body.color)
    src_purpose = body.purpose
    if not color and body.purpose == "um" and dest:
        color = colors["aus"]  # Quelle wie Auslagern, Ziel wie Einlagern
        src_purpose = "aus"
    elif not color and body.purpose:
        color = colors[body.purpose]

    def level(purpose: str | None) -> float:
        """v0.38.12: API-Angabe vor Anlass-Helligkeit; ohne beides 100 %."""
        if body.brightness is not None:
            return body.brightness
        return levels[purpose] if purpose in levels else 100

    def lit(tgs, pct: float):
        for t in tgs:
            t.color = dim(t.color, pct)
        return tgs

    targets = lit(targets_for_locations(db, locs, [color] if color else None), level(src_purpose))
    if dest:
        dest_purpose = "ein" if body.purpose == "um" else (body.purpose or "ein")
        targets += lit(targets_for_locations(db, dest, [colors["ein"] if body.purpose == "um" else (color or colors["ein"])]), level(dest_purpose))
    # „Alle Treffer anzeigen“: je Artikel eigene Farbe, Helligkeit des Anlasses „Suchen“
    targets += lit(targets_for_locations(db, palette_locs, MULTI_PALETTE if multi else ([color] if color else None)),
                   level(body.purpose or "suche") if multi else level(src_purpose))
    if not targets:
        return {"ok": False, "message": "Für diesen Ort sind keine LEDs zugeordnet.", "targets": []}
    infos = controller_infos(db)
    await manager.show(infos, targets, clamp_duration(body.duration))
    notes = sorted({t.note for t in targets if t.note})
    if manager.starting:  # v0.38.13: Steckdose eingeschaltet, WLED startet – Anzeige folgt, kein Fehler
        from ..services.power import STARTING_TEXT

        return {"ok": True, "starting": True, "targets": len(targets), "notes": [STARTING_TEXT, *notes], "errors": {}}
    errors = {infos[c].name: s["error"] for c, s in manager.status().items() if s["error"] and c in infos}
    return {"ok": not errors, "targets": len(targets), "notes": notes, "errors": errors}


@router.get("/wo")
async def api_where(q: str = "", licht: int = 1, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """„Wo ist …?“ für Sprachassistenten: Antwortsatz (speech) und – wenn möglich – Fach aufleuchten lassen."""
    from ..services import license as lic
    from ..services.voice import where_is

    if not lic.has(db, "homeassistant"):
        return {"speech": "Die Sprachsuche gehört zu DaLiegt’s Pro.", "item": None, "locations": [], "lit": False, "alternatives": [],
                "pro_required": "homeassistant"}
    a = where_is(db, q)
    lit = False
    if licht and a.location_ids and ctx.can("wled_show", 1):
        targets = targets_for_locations(db, [db.get(Location, i) for i in a.location_ids])
        if targets:
            await manager.show(controller_infos(db), targets)
            lit = True
    speech = a.speech + (" Ich lasse es aufleuchten." if lit else "")
    return {"speech": speech, "item": {"id": a.item.id, "name": a.item.name, "url": f"/artikel/{a.item.id}"} if a.item else None,
            "locations": [TreeCache(db).path(i) for i in a.location_ids], "lit": lit, "alternatives": a.alternatives}


@router.post("/leds/off")
async def api_leds_off(db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    await manager.all_off(controller_infos(db))  # v0.38.14: mit Countdown nur, wenn „auch bei Alle LEDs aus“ eingestellt
    return {"ok": True}


@router.get("/wled/status")
async def api_wled_status(probe: int = 0, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.18: Steckdose, Controller, Binäruhr und Ausschalten. probe=1 fragt WLED kurz ab (höchstens alle 4 s); zählt nicht als Nutzung."""
    infos = controller_infos(db)
    if probe:
        await manager.refresh(infos)
    return {**manager.overview(infos), "presence": manager.presence}


class CameraLogIn(BaseModel):
    event: Literal["start", "stop", "error", "crash"]
    page: str = ""
    kind: str = ""
    width: int | None = None
    height: int | None = None
    fps: int | None = None
    engine: str = ""
    route: str = "page"
    reason: str = ""
    seconds: int | None = None
    fallback: bool = False
    gentle: bool = False
    message: str = ""


@router.post("/camera/log")
def api_camera_log(body: CameraLogIn, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    """v0.38.22: Kamera-Diagnose (Start, Stopp, Fehler, vermuteter Absturz) ins Audit-Log, höchstens 300 Einträge."""
    from ..services import camera_log

    camera_log.add(db, ctx.user_id, body.model_dump(), request.headers.get("user-agent", ""))
    db.commit()
    return {"ok": True}


@router.get("/wled/events")
def api_wled_events(ctx=Depends(require("wled_show", 1))):
    """v0.38.18: Ereignisprotokoll, neueste zuerst (höchstens 50, seit dem Start des Programms)."""
    from ..services.wled_events import events

    return {"events": events.list()}


@router.post("/presence")
def api_presence(active: bool = Body(..., embed=True), ctx=Depends(require("wled_show", 1))):
    if ctx.user is None:
        raise HTTPException(403, "Nur für angemeldete Benutzer/Tokens")
    manager.set_presence(active)
    return {"ok": True, "presence": active}


@router.post("/idle-pause")
async def api_idle_pause(paused: bool = Body(..., embed=True), db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    if ctx.user is None:
        raise HTTPException(403, "Nur für angemeldete Benutzer/Tokens")
    from ..security import set_setting
    from ..services.wled import controller_infos

    set_setting(db, "wled.idle_paused", bool(paused))
    db.commit()
    await manager.set_paused(controller_infos(db), bool(paused))
    return {"ok": True, "paused": paused}


# ------------------------------------------------------------------ Buchungen
class AddBody(BaseModel):
    item_id: int
    location: str | int | None = None
    quantity: float = 1
    note: str = ""
    serial: str = ""
    batch: str = ""
    label: str = ""  # v0.38.20: print | queue = danach Etikett drucken bzw. in die Warteschlange


@router.post("/stock/add")
def api_add(body: AddBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    item = db.get(Item, body.item_id)
    if item is None:
        raise HTTPException(404, "Artikel nicht gefunden")
    try:
        lot = stocksvc.add_stock(db, item, resolve_location(db, body.location), body.quantity, ctx.user_id, body.note, body.batch, body.serial)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    label = labelqueue.after_save(db, ctx, [labelqueue.label_for(lot, item)], body.label)
    return {"ok": True, "lot": _lot_json(lot, TreeCache(db)), "label": label}


class LotQtyBody(BaseModel):
    lot_id: int
    quantity: float = 1
    note: str = ""


def _lot_or_404(db: Session, lot_id: int) -> StockLot:
    lot = db.get(StockLot, lot_id)
    if lot is None:
        raise HTTPException(404, "Bestand nicht gefunden")
    return lot


@router.post("/stock/remove")
def api_remove(body: LotQtyBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    lot = _lot_or_404(db, body.lot_id)
    try:
        stocksvc.remove_stock(db, lot, body.quantity, ctx.user_id, body.note)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    return {"ok": True, "lot": _lot_json(lot, TreeCache(db))}


@router.post("/stock/count")
def api_count(body: LotQtyBody, db: Session = Depends(get_db), ctx=Depends(require("inventory", 2))):
    lot = _lot_or_404(db, body.lot_id)
    stocksvc.count_stock(db, lot, body.quantity, ctx.user_id, body.note or "Inventur (Scan)")
    db.commit()
    return {"ok": True, "lot": _lot_json(lot, TreeCache(db))}


@router.post("/stock/confirm")
def api_confirm(lot_id: int = Body(..., embed=True), db: Session = Depends(get_db), ctx=Depends(require("inventory", 2))):
    lot = _lot_or_404(db, lot_id)
    stocksvc.confirm_lot(db, lot, ctx.user_id)
    db.commit()
    return {"ok": True}


class CoarseBody(BaseModel):
    lot_id: int
    level: str


@router.post("/stock/coarse")
def api_coarse(body: CoarseBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    if body.level not in ("empty", "low", "ok"):
        raise HTTPException(400, "Ungültiger Füllstand")
    lot = _lot_or_404(db, body.lot_id)
    stocksvc.set_coarse(db, lot, body.level, ctx.user_id)
    db.commit()
    return {"ok": True}


class MoveBody(BaseModel):
    lot_id: int | None = None
    from_location_id: int | None = None
    location: str | int
    quantity: float | None = None
    label: str = ""


@router.post("/stock/move")
def api_move(body: MoveBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    try:
        target = resolve_location(db, body.location)
        if body.lot_id:
            lot = stocksvc.move_stock(db, _lot_or_404(db, body.lot_id), target, body.quantity, ctx.user_id)
            db.commit()
            label = labelqueue.after_save(db, ctx, [labelqueue.label_for(lot, lot.item)], body.label)
            return {"ok": True, "lot": _lot_json(lot, TreeCache(db)), "label": label}
        if body.from_location_id:
            check(ctx, "locations", 2)
            src = db.get(Location, body.from_location_id)
            if src is None:
                raise HTTPException(404, "Lagerort nicht gefunden")
            src_loc_parent = src.parent_id
            from ..services.locations import move_location

            if target is None:
                raise ValueError("Ziel fehlt")
            move_location(db, src, target)
            audit.log(db, ctx.user_id, "update", "location", src.id, f"Lagerort {src.name} (mit Inhalt) verschoben von #{src_loc_parent}")
            db.commit()
            return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    raise HTTPException(400, "lot_id oder from_location_id angeben")


class BulkPreviewBody(BaseModel):
    items: list[int]
    location_id: int


@router.post("/stock/sammel-vorschau")
def api_bulk_preview(body: BulkPreviewBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """v0.38.36: Was würde die Sammel-Umlagerung tun? „2 Bestände → Zuhause › Stube › B2“."""
    loc = db.get(Location, body.location_id)
    if loc is None:
        raise HTTPException(404, "Lagerort nicht gefunden")
    return bulkmove.preview(db, list(db.scalars(select(Item).where(Item.id.in_(body.items[:1000])))), loc)


class UndoBody(BaseModel):
    kind: str  # out | move | add
    lot_id: int
    quantity: float
    location_id: int | None = None  # bei move: ursprünglicher Lagerort


@router.post("/stock/undo")
def api_undo(body: UndoBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """Letzte Buchung vom Buchen-Bildschirm zurücknehmen (als Gegenbuchung „Storno“ in der Historie)."""
    lot = _lot_or_404(db, body.lot_id)
    if body.quantity < 0:
        raise HTTPException(400, "Menge muss positiv sein")
    try:
        if body.kind == "out":
            lot.quantity = (lot.quantity or 0) + body.quantity
            stocksvc._move(db, lot.item, lot, "added", body.quantity, ctx.user_id, to=lot.location_id, note="Storno Ausbuchung")
            db.flush()
        elif body.kind == "move":
            if body.location_id is not None and db.get(Location, body.location_id) is None:
                raise HTTPException(404, "Ursprünglicher Lagerort existiert nicht mehr")
            lot = stocksvc.move_stock(db, lot, body.location_id, body.quantity if body.quantity < (lot.quantity or 0) else None,
                                      ctx.user_id, note="Storno Umbuchung")
        elif body.kind == "add":
            stocksvc.remove_stock(db, lot, min(body.quantity, lot.quantity or 0), ctx.user_id, note="Storno Zuordnung")
        else:
            raise HTTPException(400, "Unbekannte Buchungsart")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    return {"ok": True, "lot": _lot_json(lot, TreeCache(db))}


class AliasBody(BaseModel):
    location_id: int | None = None
    item_id: int | None = None
    lot_id: int | None = None
    code: str
    # v0.38.1 (Etiketten zuordnen): move = Etikett eines anderen Lagerorts hierher umhängen; expect_seq = erwartete Fachnummer
    move: bool = False
    expect_seq: int | None = None
    # takeover = den alten Ort samt Bestand, Unterorten, Etiketten und Historie in dieses Fach übernehmen (locmerge, nicht
    # rückgängig); backup = vorher eine Sicherung anlegen (die Oberfläche schickt das beim ersten Übernehmen einer Sitzung)
    takeover: bool = False
    backup: bool = False


def _label_check(owner: Location | None, expect_seq: int | None) -> str:
    """Namensprüfung aus den importierten InvenTree-Lagerorten: „Etikett ist Fach7, erwartet Fach 6“."""
    import re as _re

    if owner is None or not expect_seq:
        return ""
    nums = _re.findall(r"\d+", owner.name)
    if nums and int(nums[-1]) != expect_seq:
        return f"Etikett ist „{owner.name}“, erwartet Fach {expect_seq}."
    return ""


@router.post("/alias")
def api_alias(body: AliasBody, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    from fastapi.responses import JSONResponse

    from ..models import LocationAlias
    from ..services import locmerge

    kind, tid = ("lot", body.lot_id) if body.lot_id else ("location", body.location_id) if body.location_id else ("item", body.item_id)
    moved_from, note = None, ""
    if is_test_print(body.code):  # sonst wäre der Testdruck danach ein gültiges Etikett
        raise HTTPException(400, TEST_PRINT_HINT)
    if tid:
        try:
            check_free(db, body.code, kind, tid)
        except CodeConflict as e:
            r = resolve(db, body.code)
            owner = db.get(Location, r.id) if r.kind == "location" else None
            if not ((body.move or body.takeover) and kind == "location" and owner is not None):
                info = {"kind": r.kind, "id": r.id}
                if owner is not None:
                    info.update(name=owner.name, path=TreeCache(db).path(owner.id), movable=kind == "location",
                                content=locmerge.content_summary(db, owner))
                return JSONResponse({"detail": str(e), "owner": info, "check": _label_check(owner, body.expect_seq)}, status_code=409)
            if body.takeover:  # alten Ort komplett übernehmen – vorhandene Zusammenführung
                check(ctx, "locations", 4)
                dst = db.get(Location, tid)
                summary = locmerge.content_summary(db, owner)
                backup = ""
                if body.backup:
                    from ..services.backup import backup_database

                    backup = backup_database(label="vor-etiketten-uebernahme").name
                old_name, old_path = owner.name, TreeCache(db).path(owner.id)
                note = _label_check(owner, body.expect_seq)
                try:
                    stats = locmerge.merge_into(db, owner, dst)
                except ValueError as exc:
                    db.rollback()
                    return JSONResponse({"detail": str(exc)}, status_code=400)
                audit.log(db, ctx.user_id, "update", "location", dst.id,
                          f"{old_path} → {dst.name} übernommen (Etiketten zuordnen): {stats.locations} Orte, "
                          f"{stats.lots + stats.merged_lots} Bestände, {stats.labels} Etiketten")
                db.commit()
                return {"ok": True, "code": r.code, "check": note, "backup": backup, "undoable": False,
                        "taken_over": {"name": old_name, "path": old_path, **summary, "labels": stats.labels}}
            check(ctx, "locations", 2)
            for a in db.scalars(select(LocationAlias).where(LocationAlias.code == r.code, LocationAlias.location_id == owner.id)):
                db.delete(a)
            db.flush()
            moved_from = {"id": owner.id, "name": owner.name}
            note = _label_check(owner, body.expect_seq)
            audit.log(db, ctx.user_id, "update", "location", owner.id, f"Etikett {r.code} umgehängt nach #{tid}")
    if body.lot_id:
        check(ctx, "stock", 2)
        if db.get(StockLot, body.lot_id) is None:
            raise HTTPException(404, "Bestand nicht gefunden")
        c = add_lot_code(db, body.lot_id, body.code, "scan")
        db.commit()
        return {"ok": True, "code": c.code}
    if body.location_id:
        check(ctx, "locations", 2)
        if db.get(Location, body.location_id) is None:
            raise HTTPException(404, "Lagerort nicht gefunden")
        a = add_location_alias(db, body.location_id, body.code, "scan")
        db.commit()
        return {"ok": True, "code": a.code, "moved_from": moved_from, "check": note}
    if body.item_id:
        check(ctx, "items", 2)
        if db.get(Item, body.item_id) is None:
            raise HTTPException(404, "Artikel nicht gefunden")
        c = add_item_code(db, body.item_id, body.code, "barcode", "scan")
        reindex(db, db.get(Item, body.item_id))
        db.commit()
        return {"ok": True, "code": c.code}
    raise HTTPException(400, "location_id, item_id oder lot_id angeben")


class AliasRemoveBody(BaseModel):
    location_id: int
    code: str
    restore_location_id: int | None = None  # Rückgängig nach dem Umhängen: Etikett wieder dem alten Lagerort geben


@router.post("/alias/remove")
def api_alias_remove(body: AliasRemoveBody, db: Session = Depends(get_db), ctx=Depends(require("locations", 2))):
    """v0.38.1: Letzte Zuordnung rückgängig – nimmt das Etikett diesem Lagerort wieder ab."""
    from ..models import LocationAlias

    a = db.scalar(select(LocationAlias).where(LocationAlias.code == body.code, LocationAlias.location_id == body.location_id))
    if a is None:
        raise HTTPException(404, "Dieses Etikett gehört nicht (mehr) zu diesem Fach.")
    db.delete(a)
    db.flush()
    if body.restore_location_id and db.get(Location, body.restore_location_id) is not None:
        db.add(LocationAlias(location_id=body.restore_location_id, code=a.code, source="scan"))  # Schlüssel unverändert
    audit.log(db, ctx.user_id, "delete", "location", body.location_id, f"Etikett {body.code} entfernt (rückgängig)")
    db.commit()
    return {"ok": True}


@router.post("/items/quick")
async def api_quick_item(name: str = Form(""), catalog_key: str = Form(""), category_id: int | None = Form(None), location: str = Form(""),
                         quantity: float = Form(0), barcode: str = Form(""), photo: UploadFile | None = File(None), label: str = Form(""),
                         db: Session = Depends(get_db), ctx=Depends(require("items", 3))):
    if catalog_key:
        try:
            item = create_from_catalog(db, catalog_key, ctx.user_id)
        except KeyError:
            raise HTTPException(404, "Katalogeintrag nicht gefunden")
    else:
        if not name.strip():
            raise HTTPException(400, "Name fehlt")
        item = create_item(db, name, ctx.user_id, category_id=category_id or None)
    if photo is not None and photo.filename:
        data = await photo.read()
        if data:
            from ..services.items import ImageError, store_item_image

            try:
                item.image = store_item_image(data, photo.filename)
            except ImageError as e:  # v0.38.4: kein unlesbares Bild (z. B. HEIC) still speichern
                raise HTTPException(e.status, f"Foto: {e}") from e
    if barcode:
        add_item_code(db, item.id, barcode, "barcode", "scan")
    try:
        loc = resolve_location(db, location)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    lot = None
    if loc or quantity:
        lot = stocksvc.add_stock(db, item, loc, quantity, ctx.user_id, "Schnell-Anlage")
    reindex(db, item)
    audit.log(db, ctx.user_id, "create", "item", item.id, f"Schnell-Anlage {item.name}")
    db.commit()
    res = await asyncio.to_thread(labelqueue.after_save, db, ctx, [labelqueue.label_for(lot, item)], label)
    return {"ok": True, "item": _item_json(item, TreeCache(db)), "label": res}


def _shopping_open(db: Session) -> int:
    from ..models import ShoppingItem

    return db.scalar(select(func.count(ShoppingItem.id)).where(ShoppingItem.status == "open")) or 0


def _expiry_counts(db: Session) -> dict:
    from ..services.expiry import counts

    return counts(db)


def _printers3d(db: Session) -> list[dict]:
    from ..models import Printer3D
    from ..services.printer3d import loaded

    out = []
    for p in db.scalars(select(Printer3D).where(Printer3D.enabled.is_(True))):
        spools = loaded(db, p)
        si = spools[0][1] if spools else None
        out.append({"name": p.name, "model": p.model, "cfs": p.has_cfs, "state": p.last_state,
                    "file": (p.job or {}).get("file", "").rsplit("/", 1)[-1],
                    "spool": si["item"].name if si else None, "spool_grams": si["grams"] if si else None,
                    "spools": [{"slot": lbl, "name": x["item"].name, "grams": x["grams"]} for lbl, x in spools],
                    "warning": p.warning, "pending": len(p.pending or [])})
    return out


@router.get("/summary")
def api_summary(db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    items = list(db.scalars(select(Item).where((Item.min_stock > 0) | (Item.stock_mode == "coarse"))).unique())
    loans = list(db.scalars(select(Loan).where(Loan.returned_at.is_(None))))
    from ..services.collection import totals

    coll = totals(db)
    return {
        "items": db.scalar(select(func.count(Item.id))),
        "locations": db.scalar(select(func.count(Location.id))),
        "below_min": sum(1 for i in items if i.below_min),
        "loans_open": len(loans),
        "loans_overdue": sum(1 for l in loans if l.due and l.due < date.today()),
        "needs_review": db.scalar(select(func.count(StockLot.id)).where(StockLot.needs_review.is_(True))),
        "shopping_open": _shopping_open(db),
        "expiry": _expiry_counts(db),
        "printers3d": _printers3d(db),
        "wled": manager.status(),
        # Sammlung (v0.33): Anzahl und Summe Marktwert – für Home-Assistant-Sensoren
        "collection": {"count": coll["records"]["count"], "value": coll["records"]["value"], "currency": coll["records"]["currency"]},
        "books": {"count": coll["books"]["count"], "value": coll["books"]["value"]},
        "videos": {"count": coll["videos"]["count"], "value": coll["videos"]["value"]},
    }


class ShoppingBody(BaseModel):
    item_id: int | None = None
    code: str | None = None
    text: str = ""
    quantity: float | None = None


@router.get("/shopping")
def api_shopping(db: Session = Depends(get_db), ctx=Depends(require("purchasing", 1))):
    """Offene und bestellte Positionen der Einkaufsliste (z. B. für eine Home-Assistant-Karte)."""
    from ..models import ShoppingItem

    rows = db.scalars(select(ShoppingItem).where(ShoppingItem.status.in_(("open", "ordered"))).order_by(ShoppingItem.id))
    return [{"id": e.id, "item_id": e.item_id, "name": e.item.name if e.item else e.text, "quantity": e.quantity, "status": e.status,
             "supplier": e.supplier_part.supplier.name if e.supplier_part else None, "sku": e.supplier_part.sku if e.supplier_part else None}
            for e in rows]


@router.post("/shopping")
def api_shopping_add(body: ShoppingBody, db: Session = Depends(get_db), ctx=Depends(require("purchasing", 3))):
    """Auf die Einkaufsliste setzen – per Artikel-ID, gescanntem Code oder als freier Text."""
    from ..services import purchasing as pur

    item = db.get(Item, body.item_id) if body.item_id else None
    if body.code and item is None:
        r = resolve(db, body.code)
        if r.kind == "item":
            item = db.get(Item, r.id)
        elif r.kind == "lot":
            item = db.get(StockLot, r.id).item
        else:
            raise HTTPException(404, "Code gehört zu keinem Artikel.")
    try:
        e = pur.add_to_list(db, item, body.quantity, ctx.user_id, text=body.text)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    db.commit()
    return {"ok": True, "id": e.id, "name": e.item.name if e.item else e.text, "quantity": e.quantity}


@router.get("/me")
def api_me(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    return {"user": ctx.name, "levels": ctx.levels, "admin_mode": ctx.admin_mode}
