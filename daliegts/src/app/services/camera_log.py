"""Kamera-Diagnose (v0.38.22): Start, Stopp, Fehler und vermutete Abstürze der Kamera mit Gerät und WebView-Version.

Liegt im Audit-Log (Bereich „camera“), damit es einen Neustart übersteht; nur die letzten MAX Einträge bleiben.
"""
from __future__ import annotations

import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import AuditLog
from . import audit

ENTITY = "camera"
MAX = 300
REASONS = {"user": "ausgeschaltet", "hidden": "App im Hintergrund", "pagehide": "Seite verlassen", "other": "anderer Scanner/Foto", "ended": "vom Gerät beendet",
           "open": "beim Öffnen der Kamera", "run": "bei laufender Kamera",
           "file": "während der Dateiauswahl", "photo": "Foto-Auswahl",
           "native": "im Scanner der HA-App", "result": "Code gelesen", "canceled": "abgebrochen"}
ROUTES = {"native": "Scanner der HA-App", "file": "Dateidialog", "page": "Kamera in der Seite"}


def device(ua: str) -> str:
    """„Mozilla/5.0 (Linux; Android 13; 2201117TY Build/…; wv) … Chrome/131.0 …“ -> „Android 13 · 2201117TY · WebView 131.0…“"""
    parts = []
    if m := re.search(r"Android ([\d.]+)(?:; ([^;)]+?))?(?: Build/[^;)]*)?[;)]", ua):
        parts.append(f"Android {m[1]}")
        if m[2] and m[2] not in ("K", "wv"):
            parts.append(m[2])
    elif m := re.search(r"\(([^;)]+)", ua):
        parts.append(m[1])
    if m := re.search(r"Home ?Assistant/([\w.\-]+)", ua):
        parts.append(f"HA-App {m[1]}")
    if m := re.search(r"Chrome/([\d.]+)", ua):
        parts.append(("WebView " if "; wv)" in ua else "Chrome ") + m[1])
    elif m := re.search(r"(Firefox|Version)/([\d.]+)", ua):
        parts.append(f"{'Safari' if m[1] == 'Version' else m[1]} {m[2]}")
    return " · ".join(parts)[:200] or ua[:200]


def describe(e: dict) -> str:
    head = {"start": "Kamera gestartet", "stop": "Kamera gestoppt", "error": "Kamera-Fehler", "crash": "App vermutlich abgestürzt"}[e["event"]]
    parts = [ROUTES[e["route"]]] if e.get("route") in ROUTES and e["event"] != "crash" else []
    if e.get("reason"):
        parts.append(REASONS.get(e["reason"], e["reason"][:40]))
    if e.get("message"):
        parts.append(e["message"][:300])
    if e.get("seconds") is not None:
        parts.append(f"nach {e['seconds']} s")
    if e.get("width") and e.get("height"):
        parts.append(f"{e['width']}×{e['height']}" + (f", {e['fps']} Bilder/s" if e.get("fps") else ""))
    if e.get("fallback"):
        parts.append("Ersatz-Auflösung")
    if e.get("kind") == "photo":
        parts.append("Foto")
    if e.get("engine"):
        parts.append(f"Erkennung {e['engine'][:20]}")
    if e.get("gentle"):
        parts.append("schonend")
    if e.get("page"):
        parts.append(e["page"][:120])
    return head + (": " + " · ".join(parts) if parts else "")


def add(db: Session, user_id: int | None, event: dict, user_agent: str) -> None:
    audit.log(db, user_id, event["event"], ENTITY, None, f"{describe(event)} | {device(user_agent)}")
    db.flush()
    old = db.scalar(select(AuditLog.id).where(AuditLog.entity == ENTITY).order_by(AuditLog.id.desc()).offset(MAX).limit(1))
    if old is not None:
        db.execute(delete(AuditLog).where(AuditLog.entity == ENTITY, AuditLog.id <= old))
