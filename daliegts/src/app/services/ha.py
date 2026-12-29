"""Zugang zu Home Assistant (v0.38.30): Aktionen, Zustände und kurze Websocket-Befehle.

Als HA-App liefert der Supervisor Adresse und Token (homeassistant_api: true). Außerhalb davon gelten Adresse und Zugriffstoken
aus der Steckdosen-Einstellung (services/power.py). Das Token steht nur im Header, nie in Meldungen oder Protokollen.
"""
from __future__ import annotations

import json
import os

import httpx

TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)


class HaError(Exception):
    """kind: config | offline | timeout | auth | missing | failed"""

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind


def new_client() -> httpx.AsyncClient:  # in Tests ersetzbar
    return httpx.AsyncClient(timeout=TIMEOUT)


def conn(db) -> dict | None:
    """{"base", "ws", "token"} oder None, wenn Home Assistant nicht erreichbar eingerichtet ist."""
    if token := os.environ.get("SUPERVISOR_TOKEN"):
        return {"base": "http://supervisor/core/api", "ws": "ws://supervisor/core/websocket", "token": token}
    from . import power

    cfg = power.load(db)
    base, token = (cfg.get("ha_url") or "").rstrip("/"), cfg.get("ha_token") or ""
    if not base or not token:
        return None
    base = base[:-4] if base.endswith("/api") else base
    return {"base": f"{base}/api", "ws": base.replace("http", "ws", 1) + "/api/websocket", "token": token}


def need(db) -> dict:
    c = conn(db)
    if c is None:
        raise HaError("Keine Verbindung zu Home Assistant eingerichtet (nur als HA-App oder mit Adresse und Token).", "config")
    return c


async def request(c: dict, method: str, path: str, timeout: float | None = None, **kw):
    """Aufruf der REST-API -> JSON (oder Text). Fehler als HaError mit der Meldung von Home Assistant."""
    try:
        async with new_client() as client:
            r = await client.request(method, c["base"] + path, headers={"Authorization": f"Bearer {c['token']}"},
                                     **({"timeout": timeout} if timeout else {}), **kw)
    except httpx.TimeoutException as e:
        raise HaError("Home Assistant hat nicht rechtzeitig geantwortet.", "timeout") from e
    except httpx.HTTPError as e:
        raise HaError(f"Home Assistant ist nicht erreichbar ({type(e).__name__}).", "offline") from e
    if r.status_code in (401, 403):
        raise HaError("Home Assistant lehnt den Zugriff ab (Token oder Rechte).", "auth")
    if r.status_code >= 400:
        try:
            msg = str((r.json() or {}).get("message") or "")
        except (ValueError, AttributeError):
            msg = r.text[:200]
        raise HaError(f"Home Assistant meldet Fehler {r.status_code}{': ' + msg[:300] if msg else ''}", "missing" if r.status_code == 404 else "failed")
    try:
        return r.json()
    except ValueError:
        return r.text


async def call(c: dict, domain: str, service: str, data: dict, response: bool = False, timeout: float | None = None):
    out = await request(c, "POST", f"/services/{domain}/{service}{'?return_response' if response else ''}", timeout=timeout, json=data)
    return (out.get("service_response") if isinstance(out, dict) else None) or {} if response else out


async def states(c: dict, domain: str = "") -> list[dict]:
    rows = await request(c, "GET", "/states")
    return [s for s in rows if not domain or str(s.get("entity_id", "")).startswith(domain + ".")] if isinstance(rows, list) else []


async def ws_command(c: dict, msg: dict) -> dict:
    """Ein einzelner Websocket-Befehl (für Funktionen, die es per REST nicht gibt)."""
    import websockets

    try:
        async with websockets.connect(c["ws"], open_timeout=10, max_size=4 * 1024 * 1024) as ws:
            await ws_login(ws, c)
            await ws.send(json.dumps({"id": 1, **msg}))
            return json.loads(await ws.recv())
    except (OSError, websockets.WebSocketException, TimeoutError) as e:
        raise HaError(f"Websocket zu Home Assistant nicht erreichbar ({type(e).__name__}).", "offline") from e


async def ws_login(ws, c: dict) -> None:
    await ws.recv()  # auth_required
    await ws.send(json.dumps({"type": "auth", "access_token": c["token"]}))
    if json.loads(await ws.recv()).get("type") != "auth_ok":
        raise HaError("Home Assistant lehnt den Zugriff ab (Token oder Rechte).", "auth")
