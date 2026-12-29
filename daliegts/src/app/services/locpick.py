"""v0.38.25: Unterort-Auswahl nach dem Scan – eine Ebene eines Lagerorts mit Inhalt, freien Plätzen und Vorschlag.

Ein Etikett pro Setzkasten genügt: Der Scan liefert den Kasten, die Oberfläche (static/js/locpick.js) zeigt daraus das Raster
bzw. eine Liste und fragt für jede weitere Stufe (Regal -> Setzkasten -> Kästchen) diese Funktion erneut.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Item, Location, StockLot, WledController
from .locations import TreeCache, natural_key

LOOK, STORE = "look", "in"  # Zweck: nachsehen (kein „leer“-Vorschlag) | einlagern


def short_name(name: str, parent: str) -> str:
    """„Setzkasten 1.A1“ im Setzkasten 1 -> „A1“ (im Rasterbild ist wenig Platz)."""
    if parent and name.lower().startswith(parent.lower()):
        rest = name[len(parent):].lstrip(" .-_/:")
        if rest and not name[len(parent)].isalnum():  # „Fach1“ ist kein Teil von „Fach12“
            return rest
    return name


def level(db: Session, loc: Location, item_id: int | None = None, source_id: int | None = None, purpose: str = STORE,
          show_items: bool = True) -> dict:
    tc = TreeCache(db)
    kids = sorted(loc.children, key=lambda c: (c.grid_row or 10**6, c.grid_col or 0, c.sort_order, natural_key(c.name)))
    below = {c.id: [c.id, *tc.descendants(c.id)] for c in kids}
    owner = {lid: cid for cid, ids in below.items() for lid in ids}
    all_ids = [loc.id, *owner]
    rows = db.execute(select(StockLot.location_id, StockLot.quantity, Item.id, Item.name, Item.unit, Item.stock_mode)
                      .join(Item, StockLot.item_id == Item.id)
                      .where(StockLot.location_id.in_(all_ids), StockLot.status.notin_(("lost", "used"))).order_by(StockLot.id)).all()
    full = set(db.scalars(select(Location.id).where(Location.id.in_(all_ids), Location.is_full.is_(True))))
    used = {r.location_id for r in rows}
    content: dict[int, dict[int, list]] = {}  # Unterort (oder der Ort selbst) -> Artikel -> [Name, Menge, Einheit, exakt]
    holds: set[int] = set()  # Unterorte, in denen der Artikel schon liegt (ohne den Platz, von dem er gerade wegkommt)
    for r in rows:
        cid = owner.get(r.location_id, loc.id)
        e = content.setdefault(cid, {}).setdefault(r.id, [r.name, 0.0, r.unit or "", r.stock_mode == "exact"])
        e[1] += r.quantity or 0
        if item_id and r.id == item_id and r.location_id != source_id:
            holds.add(cid)

    def summary(cid: int) -> dict:
        items = list(content.get(cid, {}).values())
        one = items[0] if len(items) == 1 else None
        return {"n": len(items), "items": [i[0] for i in items[:3]] if show_items else [],
                "qty": f"{one[1]:g} {one[2]}".strip().replace(".", ",") if one and one[3] and show_items else ""}

    cells = []
    for c in kids:
        leaves = [i for i in below[c.id] if not tc.children.get(i)]
        free = sum(1 for i in leaves if i not in used and i not in full and c.id not in full)
        cells.append({"id": c.id, "name": c.name, "short": short_name(c.name, loc.name), "code": c.code, "type": c.type,
                      "kids": len(tc.children.get(c.id, [])), "row": c.grid_row, "col": c.grid_col, "rs": c.grid_rowspan or 1,
                      "cs": c.grid_colspan or 1, "free": free, "leaves": len(leaves), "full": c.id in full, "has": c.id in holds, **summary(c.id)})
    suggest, why = None, ""
    if holds:  # liegt schon hier: Unterort vor „ganzer Ort“
        suggest = next((c["id"] for c in cells if c["has"]), loc.id)
        why = "liegt schon hier"
    elif purpose == STORE:
        hit = next((c for c in cells if c["free"]), None)
        if hit:
            suggest, why = hit["id"], "hat noch Platz" if hit["kids"] else "leer"
    grid = {"rows": loc.grid_rows, "cols": loc.grid_cols or 1} if loc.grid_rows and any(c["row"] for c in cells) else None
    return {"id": loc.id, "name": loc.name, "code": loc.code, "path": tc.path(loc.id), "children": len(cells), "grid": grid, "cells": cells,
            "here": summary(loc.id), "suggest": suggest, "why": why,
            "led": bool(db.scalar(select(WledController.id).where(WledController.enabled.is_(True)).limit(1)))}
