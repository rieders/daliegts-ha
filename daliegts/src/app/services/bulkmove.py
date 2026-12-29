"""Sammel-Umlagerung aus der Artikelliste (v0.38.36): Vorschau, Ausführen, letzte zurücknehmen.

Jede Umlagerung ist eine normale Buchung je Bestand. Die Buchungsnummern stehen zusammen in einem Audit-Eintrag (action „bulk_move“);
„Rückgängig“ macht daraus Gegenbuchungen in umgekehrter Reihenfolge – ganz oder gar nicht.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, Item, Location, StockLot, StockMovement
from . import audit, place
from . import stock as stocksvc
from .locations import TreeCache

ACTION = "bulk_move"
NOTE = "Sammel-Umlagerung"
UNDO_FOR = timedelta(hours=24)


def _text(n: int, path: str) -> str:
    return f"{n} {'Bestand' if n == 1 else 'Bestände'} → {path.replace(' / ', ' › ')}"


def preview(db: Session, items: list[Item], loc: Location) -> dict:
    lots = [lot for i in items for lot in i.lots]
    here = sum(1 for lot in lots if lot.location_id == loc.id)
    n, path = len(lots) - here, TreeCache(db).path(loc.id)
    text = _text(n, path) + (f" ({here} schon dort)" if here else "")
    if not n:
        text = "Liegt schon alles dort." if here else "Die gewählten Artikel haben keinen Bestand."
    return {"count": n, "here": here, "path": path, "text": text}


def run(db: Session, items: list[Item], loc: Location, user_id: int | None) -> AuditLog | None:
    moves = []
    for item in items:
        for lot in list(item.lots):
            if lot.location_id == loc.id:
                continue
            lot_id, mark = lot.id, place.mark(db)
            target = stocksvc.move_stock(db, lot, loc.id, None, user_id, NOTE)
            db.flush()
            mv = db.scalars(select(StockMovement).where(StockMovement.id > mark, StockMovement.item_id == item.id).order_by(StockMovement.id.desc())).first()
            moves.append([mv.id, target.id != lot_id])  # True: mit vorhandenem Bestand zusammengelegt
    if not moves:
        return None
    return audit.log(db, user_id, ACTION, "location", loc.id, _text(len(moves), TreeCache(db).path(loc.id)), {"moves": moves})


def last(db: Session, user_id: int | None) -> AuditLog | None:
    """Letzte eigene Sammel-Umlagerung der vergangenen 24 Stunden, solange sie nicht zurückgenommen ist."""
    e = db.scalars(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.user_id == user_id).order_by(AuditLog.id.desc()).limit(1)).first()
    return e if e is not None and not e.undone and e.ts > datetime.now() - UNDO_FOR else None


def undo(db: Session, entry_id: int, user_id: int | None) -> str:
    e = last(db, user_id)
    if e is None or e.id != entry_id:
        raise stocksvc.StockError("Zurücknehmen lässt sich nur die letzte eigene Sammel-Umlagerung.")
    todo, need = [], {}
    for mid, merged in e.diff["moves"]:
        m = db.get(StockMovement, mid)
        lot = db.get(StockLot, m.lot_id) if m is not None and m.lot_id else None
        if lot is None or lot.location_id != e.entity_id or (m.from_location_id and db.get(Location, m.from_location_id) is None):
            raise stocksvc.StockError("Ein Bestand wurde seitdem weiter gebucht oder gelöscht – bitte von Hand zurücklagern. Es wurde nichts geändert.")
        need[lot.id] = need.get(lot.id, 0) + m.delta
        if merged and not m.delta:  # leerer Bestand, der im vorhandenen aufging: nichts zurückzulegen
            continue
        todo.append(m.id)
    for lot_id, qty in need.items():
        if (db.get(StockLot, lot_id).quantity or 0) + 1e-9 < qty:
            raise stocksvc.StockError("Von einem Bestand wurde seitdem etwas entnommen – bitte von Hand zurücklagern. Es wurde nichts geändert.")
    for mid in reversed(todo):
        place.undo(db, mid, user_id)
    e.undone = True
    audit.log(db, user_id, "undo", "location", e.entity_id, f"Rückgängig: #{e.id} ({e.summary[:200]})")
    db.flush()
    return e.summary
