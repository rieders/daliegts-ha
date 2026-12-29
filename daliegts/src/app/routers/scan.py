"""Handy-Scanner (PWA)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import StorageTemplate
from ..security import get_setting, require
from ..web import render

router = APIRouter()

CAM_AUTOSTART_KEY = "scan_camera_autostart"  # v0.37.2: Verwaltung › Einstellungen, Standard an


def cam_autostart(db: Session) -> bool:
    """Kamera auf den reinen Scan-Seiten (Scanner, Buchen, Platten-Scan, ISBN-Serienscan) beim Öffnen starten?"""
    return bool(get_setting(db, CAM_AUTOSTART_KEY, True))


@router.get("/scan")
def scan(request: Request, modus: str = "info", unbekannt: str = "", moebel: int | None = None, db: Session = Depends(get_db),
         ctx=Depends(require("items", 1))):
    from ..services import vision
    from .pages import _category_options

    return render(request, "scan.html", {"modus": modus, "unbekannt": unbekannt, "moebel": moebel, "cats": _category_options(db),
                                         "templates": list(db.scalars(select(StorageTemplate))), "cam_autostart": cam_autostart(db),
                                         "vision_active": vision.active(db)})


@router.get("/buchen")
def book(request: Request, modus: str = "aus", db: Session = Depends(get_db), ctx=Depends(require("stock", 2))):
    """Umbuchen, Einräumen und Ausbuchen per Handscanner (PC) oder Kamera (Handy)."""
    return render(request, "book.html", {"modus": modus if modus in ("aus", "um", "ein") else "aus", "cam_autostart": cam_autostart(db)})
