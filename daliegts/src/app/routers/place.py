"""v0.38.31: „Hier einbuchen“ – Auswahl des aktiven Orts, Zähler, Rückgängig, Favoriten."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Location
from ..security import require
from ..services import place
from ..services.stock import StockError

router = APIRouter()
API = "/api/v1/place"


def _loc(db: Session, loc_id: int) -> Location:
    loc = db.get(Location, loc_id)
    if loc is None:
        raise HTTPException(404, "Lagerort nicht gefunden")
    return loc


@router.get(API + "/choices", tags=["API"])
def choices(recent: str = "", db: Session = Depends(get_db), ctx=Depends(require("locations", 1))):
    return place.choices(db, [int(x) for x in recent.split(",") if x.isdigit()])


@router.get(API + "/{loc_id}", tags=["API"])
def info(loc_id: int, since: int | None = None, root: int | None = None, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """Stand des aktiven Orts: Pfad, Zahl der eigenen Einbuchungen seit „since“ und die letzte davon."""
    return place.info(db, _loc(db, loc_id), since, root, ctx.user_id)


@router.post(API + "/undo", tags=["API"])
def undo(movement_id: int = Body(..., embed=True), db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    try:
        name = place.undo(db, movement_id, ctx.user_id)
    except StockError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    return {"ok": True, "name": name}


@router.post("/orte/{loc_id}/favorit")
def favorite(loc_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    loc = _loc(db, loc_id)
    loc.favorite = not loc.favorite
    db.commit()
    return {"ok": True, "favorite": loc.favorite}
