"""„Hier einbuchen“ (v0.38.31): aktiver Lagerort eines Geräts.

Welcher Ort aktiv ist, weiß nur das Gerät (static/js/place.js, localStorage). Gezählt wird aus der Bestandshistorie: alle
Buchungen dieses Benutzers an den Ort (samt Unterorten) seit dem Aktivieren – so zählt jeder Weg mit (Scan, Formular, Auswahl).
„Rückgängig“ ist eine Gegenbuchung mit ref „undo:<Buchung>“, die Historie bleibt vollständig.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Location, StockLot, StockMovement
from . import stock as stocksvc
from .locations import TreeCache

IN_KINDS = ("created", "added", "moved")
UNDO = "undo:"


def mark(db: Session) -> int:
    return db.scalar(select(func.max(StockMovement.id))) or 0


def bookings(db: Session, tc: TreeCache, loc_id: int, since: int, user_id: int | None) -> list[StockMovement]:
    """Offene (nicht zurückgenommene) Einbuchungen, neueste zuerst."""
    ids = [loc_id, *tc.descendants(loc_id)]
    rows = list(db.scalars(select(StockMovement).where(
        StockMovement.id > since, StockMovement.user_id == user_id, StockMovement.kind.in_(IN_KINDS), StockMovement.to_location_id.in_(ids),
        StockMovement.ref.not_like(UNDO + "%")).order_by(StockMovement.id.desc())))
    undone = {r[len(UNDO):] for r in db.scalars(select(StockMovement.ref).where(StockMovement.id > since, StockMovement.ref.like(UNDO + "%")))}
    # Umräumen innerhalb des Orts (Fach -> Fach) ist kein Einbuchen
    return [m for m in rows if str(m.id) not in undone and not (m.kind == "moved" and m.from_location_id in ids)]


def info(db: Session, loc: Location, since: int | None, root_id: int | None, user_id: int | None) -> dict:
    tc = TreeCache(db)
    root = root_id if root_id and (root_id == loc.id or root_id in tc.ancestors(loc.id)) else loc.id
    d = {"id": loc.id, "code": loc.code, "name": loc.name, "path": tc.path(loc.id), "children": len(tc.children.get(loc.id, [])), "root": root,
         "root_name": tc.nodes[root].name, "root_children": len(tc.children.get(root, [])), "mark": mark(db), "count": 0, "last": None}
    if since is not None:
        rows = bookings(db, tc, root, since, user_id)
        d["count"] = len(rows)
        if rows:
            m = rows[0]
            d["last"] = {"id": m.id, "text": f"{m.delta:g} × {m.item.name}".replace(".", ",", 1) if m.delta % 1 else f"{m.delta:g} × {m.item.name}"}
    return d


def undo(db: Session, movement_id: int, user_id: int | None) -> str:
    """Eine eigene Einbuchung zurücknehmen. Ein dabei leer gewordener, eben erst angelegter Bestand verschwindet wieder."""
    m = db.get(StockMovement, movement_id)
    if m is None or m.user_id != user_id or m.kind not in IN_KINDS or m.ref.startswith(UNDO):
        raise stocksvc.StockError("Diese Buchung lässt sich nicht zurücknehmen.")
    if db.scalar(select(StockMovement.id).where(StockMovement.ref == f"{UNDO}{m.id}")):
        raise stocksvc.StockError("Schon zurückgenommen.")
    lot = db.get(StockLot, m.lot_id) if m.lot_id else None
    if lot is None or lot.location_id != m.to_location_id:
        raise stocksvc.StockError("Der Bestand wurde inzwischen geändert – bitte von Hand korrigieren.")
    name = m.item.name
    if m.kind == "moved":
        part = m.delta if 0 < m.delta < (lot.quantity or 0) else None
        stocksvc.move_stock(db, lot, m.from_location_id, part, user_id, note="Storno Umbuchung")
    else:
        if (lot.quantity or 0) < m.delta:
            raise stocksvc.StockError("Davon wurde schon etwas entnommen – bitte von Hand korrigieren.")
        stocksvc.remove_stock(db, lot, m.delta, user_id, note="Storno Einbuchung")
    db.flush()
    back = db.scalars(select(StockMovement).where(StockMovement.item_id == m.item_id).order_by(StockMovement.id.desc()).limit(1)).one()
    back.ref = f"{UNDO}{m.id}"
    if m.kind == "created" and not lot.quantity:
        db.flush()
        db.delete(lot)
    db.flush()
    return name


def choices(db: Session, recent: list[int]) -> dict:
    """Auswahl ohne Etikett: Favoriten, zuletzt benutzte und die obersten Orte zum Durchklicken."""
    tc = TreeCache(db)

    def row(i: int) -> dict:
        n = tc.nodes[i]
        return {"id": i, "code": n.code, "name": n.name, "path": tc.path(i), "children": len(tc.children.get(i, []))}

    favs = sorted((row(i) for i in db.scalars(select(Location.id).where(Location.favorite.is_(True))) if i in tc.nodes), key=lambda r: r["path"].lower())
    roots = sorted((row(i) for i, n in tc.nodes.items() if n.parent_id not in tc.nodes), key=lambda r: r["name"].lower())
    return {"favorites": favs, "recent": [row(i) for i in recent[:5] if i in tc.nodes], "roots": roots}
