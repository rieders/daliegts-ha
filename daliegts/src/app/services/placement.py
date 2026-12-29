"""Bestände ohne Lagerort einlagern (v0.38.7): Liste „Ohne Lagerort“, Zuweisen per Ziehen/Antippen/Scannen, Rückgängig.

Eine Zuweisung ist eine normale Umbuchung (StockMovement „moved“, Notiz „eingelagert“) und steht zusätzlich als ein
Eintrag im Audit-Log (action „place“). Darüber lässt sie sich zurücknehmen – aus der Meldung heraus oder im Audit-Log.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, Item, Location, StockLot
from . import audit
from . import stock as stocksvc

NOTE = "eingelagert"
NOTE_UNDO = "Rückgängig: eingelagert"


def unplaced_lots(db: Session) -> list[StockLot]:
    """Alle Bestände ohne Ort (aktive Artikel, nicht verloren/verbraucht, mit Menge bzw. Ampel/„vorhanden“)."""
    q = (select(StockLot).join(Item, StockLot.item_id == Item.id)
         .where(StockLot.location_id.is_(None), StockLot.status.notin_(["lost", "used"]), Item.active.is_(True), Item.is_template.is_(False)))
    lots = [lot for lot in db.scalars(q) if lot.item.stock_mode != "exact" or (lot.quantity or 0) > 0]
    return sorted(lots, key=lambda x: (x.item.name.lower(), x.id))


def lot_entry(lot: StockLot) -> dict:
    from ..web import fmt_qty
    from .items import image_url

    it = lot.item
    amount = fmt_qty(lot.quantity, it.unit) if it.stock_mode == "exact" else (lot.coarse or "vorhanden")
    return {"lot": lot.id, "item": it.id, "name": it.name, "amount": amount, "qty": lot.quantity or 0, "unit": it.unit or "",
            "exact": it.stock_mode == "exact" and not lot.serial, "image": image_url(it.image) or "", "code": lot.code,
            "sub": " · ".join(x for x in (it.mpn, lot.batch and f"Charge {lot.batch}", lot.serial and f"SN {lot.serial}") if x),
            "search": " ".join(x for x in (it.name, it.mpn, it.description[:120] if it.description else "", lot.code) if x).lower()}


def target_info(db: Session, loc: Location) -> dict:
    """Ziel für die Oberfläche: Name, Pfad und Unterabteile (z. B. Fach7.1–Fach7.3) zur Auswahl."""
    from .locations import TreeCache

    tc = TreeCache(db)
    comps = sorted((c for c in loc.children if c.type == "abteil"), key=lambda c: (c.compartment_index or 0, c.name))
    return {"id": loc.id, "name": loc.name, "code": loc.code, "path": tc.path(loc.id), "lit": bool(loc.lights), "children": len(loc.children),
            "compartments": [{"id": c.id, "name": c.name} for c in comps]}


class PlaceError(ValueError):
    pass


@dataclass
class Placed:
    lot_id: int  # Bestand im Ziel (bei Zusammenführung der vorhandene)
    item_id: int
    name: str
    qty: float | None  # None = ganzer Bestand (Ampel/„vorhanden“)


def place(db: Session, moves: list[tuple[int, float | None]], location_id: int, user_id: int | None) -> tuple[AuditLog, list[Placed]]:
    """Bestände ohne Ort ins Ziel buchen. moves: [(lot_id, Menge oder None = ganzer Bestand)]."""
    loc = db.get(Location, location_id)
    if loc is None:
        raise PlaceError("Lagerort nicht gefunden.")
    if not moves:
        raise PlaceError("Nichts ausgewählt.")
    done: list[Placed] = []
    for lot_id, qty in moves:
        lot = db.get(StockLot, lot_id)
        if lot is None or lot.location_id is not None:
            raise PlaceError("Ein Eintrag hat inzwischen einen Lagerort – Liste neu laden.")
        exact = lot.item.stock_mode == "exact" and not lot.serial
        have = lot.quantity or 0
        if qty is not None and exact:
            if qty <= 0:
                raise PlaceError("Menge muss größer als 0 sein.")
            if qty > have + 1e-9:
                raise PlaceError(f"„{lot.item.name}“: nur {have:g} {lot.item.unit or 'Stk'} ohne Lagerort.")
        part = qty if (qty is not None and exact and qty < have - 1e-9) else None
        moved = part if part is not None else (have if exact else None)
        target = stocksvc.move_stock(db, lot, loc.id, part, user_id, note=NOTE)
        done.append(Placed(target.id, target.item_id, lot.item.name, moved))
    names = ", ".join(p.name for p in done[:3]) + (f" und {len(done) - 3} weitere" if len(done) > 3 else "")
    entry = audit.log(db, user_id, "place", "location", loc.id, f"In {loc.name} eingelagert: {names}",
                      {"moves": [[p.lot_id, p.qty, p.item_id] for p in done]})
    db.flush()
    return entry, done


def undo(db: Session, entry: AuditLog, user_id: int | None) -> bool:
    """Zuweisung zurücknehmen: dieselben Mengen wieder „ohne Lagerort“ buchen (Gegenbuchung mit Historie)."""
    if entry.action != "place" or entry.undone or not entry.diff:
        return False
    moves = entry.diff.get("moves") or []
    lots = []
    for lot_id, qty, _item in moves:
        lot = db.get(StockLot, lot_id)
        if lot is None or lot.location_id != entry.entity_id:
            return False  # inzwischen weiter umgebucht oder gelöscht -> nicht automatisch
        if qty is not None and (lot.quantity or 0) + 1e-9 < qty:
            return False  # inzwischen entnommen
        lots.append((lot, qty))
    for lot, qty in lots:
        part = qty if qty is not None and qty < (lot.quantity or 0) - 1e-9 else None
        stocksvc.move_stock(db, lot, None, part, user_id, note=NOTE_UNDO)
    entry.undone = True
    audit.log(db, user_id, "undo", "location", entry.entity_id, f"Rückgängig: #{entry.id} ({entry.summary[:200]})")
    db.flush()
    return True
