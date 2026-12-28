"""v0.38.7: Bestände ohne Lagerort per Ziehen, Antippen oder Scannen einlagern (Seitenleiste in Wand, Baum und Fachansicht)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AuditLog, Location, StockLot
from ..security import require
from ..services import labelqueue, placement
from ..services.codes import TEST_PRINT_HINT, is_test_print, resolve

router = APIRouter()


def panel(db: Session, ctx) -> dict | None:
    """Daten der Seitenleiste – nur für Benutzer, die buchen dürfen (Gäste sehen sie nicht)."""
    if ctx is None or not ctx.can("stock", 2):
        return None
    lots = placement.unplaced_lots(db)
    return {"count": len(lots), "lots": [placement.lot_entry(lot) for lot in lots[:1000]], "canLed": ctx.can("wled_show")}


@router.get("/api/v1/ohne-lagerort")
def list_unplaced(db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    return panel(db, ctx)


@router.get("/api/v1/ohne-lagerort/ziel")
def target(location_id: int | None = None, code: str = "", db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """Ziel prüfen (angetippt/abgelegt per ID, gescannt per Etikett-Code) – mit Unterabteilen zur Auswahl."""
    loc = None
    if location_id is not None:
        loc = db.get(Location, location_id)
    elif code.strip():
        r = resolve(db, code.strip())
        if r.kind != "location" and is_test_print(code):
            raise HTTPException(404, TEST_PRINT_HINT)
        if r.kind != "location":
            raise HTTPException(404, f"„{code.strip()[:40]}“ ist kein Lagerort-Etikett.")
        loc = db.get(Location, r.id)
    if loc is None:
        raise HTTPException(404, "Lagerort nicht gefunden.")
    return placement.target_info(db, loc)


class Move(BaseModel):
    lot_id: int
    quantity: float | None = None  # None = ganzer Bestand


class PlaceBody(BaseModel):
    location_id: int
    moves: list[Move]
    label: str = ""  # v0.38.20: print | queue


@router.post("/api/v1/ohne-lagerort/einlagern")
def place(body: PlaceBody, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    if len(body.moves) > 500:
        raise HTTPException(400, "Höchstens 500 Einträge auf einmal.")
    try:
        entry, done = placement.place(db, [(m.lot_id, m.quantity) for m in body.moves], body.location_id, ctx.user_id)
    except placement.PlaceError as e:
        db.rollback()
        raise HTTPException(400, str(e)) from e
    loc = db.get(Location, body.location_id)
    db.commit()
    what = done[0].name if len(done) == 1 else f"{len(done)} Bestände"
    lots = [lot for p in done if (lot := db.get(StockLot, p.lot_id)) is not None]
    label = labelqueue.after_save(db, ctx, [labelqueue.label_for(lot, lot.item) for lot in lots], body.label)
    return {"ok": True, "undo": entry.id, "count": len(done), "location": placement.target_info(db, loc), "label": label,
            "message": f"{what} in {loc.name} eingelagert."}


@router.post("/api/v1/ohne-lagerort/rueckgaengig/{entry_id}")
def undo(entry_id: int, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    e = db.get(AuditLog, entry_id)
    if e is None or e.action != "place":
        raise HTTPException(404, "Buchung nicht gefunden.")
    if e.user_id != ctx.user_id and not ctx.can("audit", 2):
        raise HTTPException(403, "Nur eigene Buchungen (sonst über das Audit-Log).")
    if not placement.undo(db, e, ctx.user_id):
        db.rollback()
        raise HTTPException(409, "Nicht mehr automatisch rückgängig zu machen – der Bestand wurde inzwischen weiter gebucht.")
    db.commit()
    return {"ok": True, "message": "Rückgängig – wieder ohne Lagerort."}
