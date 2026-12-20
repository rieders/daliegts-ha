"""Stromversorgung der WLED-Controller über eine WiFi-Steckdose.

Die Steckdose geht an, sobald das Lagersystem benutzt wird (LED-Anzeige, optional schon beim Öffnen von Suche/Orten), und nach
einer einstellbaren Zeit ohne Nutzung wieder aus. Unterstützt werden Shelly (Gen1 und Gen2+), Tasmota, Home Assistant
(beliebige Steckdose als switch/light/input_boolean) sowie freie Webhook-URLs für alles andere.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from ..security import get_setting, set_setting
from .wled_events import events

log = logging.getLogger("lagerwerk.power")

SETTING_KEY = "power.config"
KINDS = {
    "shelly1": "Shelly Gen1 (HTTP)",
    "shelly2": "Shelly Gen2/Gen3/Plus (RPC)",
    "tasmota": "Tasmota",
    "homeassistant": "Home Assistant (Schalter)",
    "webhook": "Webhook / freie URLs",
}
DEFAULTS: dict = {
    "enabled": False, "kind": "shelly2", "host": "", "channel": 0, "user": "", "password": "",
    "on_url": "", "off_url": "", "method": "GET",
    "ha_url": "", "ha_token": "", "entity_id": "",
    "boot_wait_s": 10, "idle_min": 15, "wake_on_pages": False,  # boot_wait_s: feste Wartezeit ohne Abfrage; Abfrage mind. 45 s
}
INT_LIMITS = {"channel": (0, 15), "boot_wait_s": (0, 120), "idle_min": (1, 1440)}
# v0.38.13: Nach dem Einschalten wird WLED bis zu dieser Zeit abgefragt (/json/info), bevor gesendet wird.
# Eine höhere „Wartezeit nach dem Einschalten“ in den Einstellungen verlängert sie.
STARTUP_MAX_S = 45
STARTING_TEXT = "Steckdose an – WLED startet …"
SECRET_KEYS = ("password", "ha_token")
WAKE_PREFIXES = ("/suche", "/orte", "/wand", "/scan")


def clean(raw: dict | None) -> dict:
    """Prüft und ergänzt eine Konfiguration (unbekannte Schlüssel fliegen raus, Zahlen werden begrenzt)."""
    cfg = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        if raw is None or k not in raw:
            continue
        v = raw[k]
        if isinstance(default, bool):
            cfg[k] = v in (True, "1", 1, "on", "true", "ja")
        elif isinstance(default, int):
            lo, hi = INT_LIMITS[k]
            try:
                cfg[k] = max(lo, min(int(v), hi))
            except (TypeError, ValueError):
                cfg[k] = default
        else:
            cfg[k] = str(v or "").strip()
    if cfg["kind"] not in KINDS:
        cfg["kind"] = DEFAULTS["kind"]
    cfg["method"] = "POST" if cfg["method"].upper() == "POST" else "GET"
    cfg["host"] = cfg["host"].replace("http://", "").replace("https://", "").strip("/ ")
    return cfg


def load(db: Session) -> dict:
    return clean(get_setting(db, SETTING_KEY, None))


def save(db: Session, raw: dict, keep_secrets_from: dict | None = None) -> dict:
    """Speichert die Konfiguration. Leere Geheimnisfelder behalten den bisherigen Wert."""
    cfg = clean(raw)
    old = keep_secrets_from if keep_secrets_from is not None else load(db)
    for k in SECRET_KEYS:
        if not cfg[k] and not raw.get(f"clear_{k}"):
            cfg[k] = old.get(k, "")
    if "idle_min" not in raw:  # v0.38.18: steht jetzt unter „Zeitplan & Ausschalten“; der alte Wert bleibt für die Übernahme
        cfg["idle_min"] = old.get("idle_min", DEFAULTS["idle_min"])
    set_setting(db, SETTING_KEY, cfg)
    return cfg


def public(cfg: dict) -> dict:
    """Konfiguration für die Oberfläche ohne Geheimnisse."""
    out = dict(cfg)
    for k in SECRET_KEYS:
        out[f"has_{k}"] = bool(out.pop(k, ""))
    return out


# ------------------------------------------------------------------ Schalten
def build_request(cfg: dict, on: bool) -> tuple[str, str, dict, dict | None]:
    """(Methode, URL, Header, JSON-Körper) für das Ein-/Ausschalten. Wirft ValueError bei unvollständiger Konfiguration."""
    kind, host, ch = cfg["kind"], cfg["host"], cfg["channel"]
    if kind == "shelly1":
        _need(host, "Adresse der Steckdose")
        return "GET", f"http://{host}/relay/{ch}?turn={'on' if on else 'off'}", {}, None
    if kind == "shelly2":
        _need(host, "Adresse der Steckdose")
        return "GET", f"http://{host}/rpc/Switch.Set?id={ch}&on={'true' if on else 'false'}", {}, None
    if kind == "tasmota":
        _need(host, "Adresse der Steckdose")
        power = "Power" if ch == 0 else f"Power{ch}"
        url = f"http://{host}/cm?cmnd={quote(power + (' On' if on else ' Off'))}"
        if cfg["user"]:
            url += f"&user={quote(cfg['user'])}&password={quote(cfg['password'])}"
        return "GET", url, {}, None
    if kind == "homeassistant":
        entity = _need(cfg["entity_id"], "Entität (z. B. switch.lagersteckdose)")
        if "." not in entity:
            raise ValueError("Die Entität muss so aussehen: switch.name")
        token = cfg["ha_token"] or os.environ.get("SUPERVISOR_TOKEN", "")
        base = (cfg["ha_url"] or ("http://supervisor/core" if os.environ.get("SUPERVISOR_TOKEN") else "")).rstrip("/")
        _need(base, "Home-Assistant-Adresse (z. B. http://homeassistant.local:8123)")
        _need(token, "Zugriffstoken (langlebig) von Home Assistant")
        domain = entity.split(".")[0]
        base = base[:-4] if base.endswith("/api") else base
        return "POST", f"{base}/api/services/{domain}/{'turn_on' if on else 'turn_off'}", {"Authorization": f"Bearer {token}"}, {"entity_id": entity}
    url = _need(cfg["on_url"] if on else cfg["off_url"], "Adresse zum Einschalten" if on else "Adresse zum Ausschalten")
    return cfg["method"], url, {}, None


def _need(v: str, what: str) -> str:
    if not v:
        raise ValueError(f"{what} fehlt")
    return v


class PowerManager:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport
        self.cfg: dict = clean(None)
        self.is_on: bool | None = None  # None = unbekannt
        self.last_activity = time.monotonic()
        self.last_error = ""
        self.last_change: float | None = None
        self._lock = asyncio.Lock()
        self.sleep = asyncio.sleep  # in Tests ersetzbar
        # v0.38.13: Startphase nach dem Einschalten – alle warten auf denselben Ablauf
        self.booting = False
        self.boot_error = ""
        self.boot_ended: float | None = None  # time.monotonic() am Ende der letzten Startphase
        self._boot_task: asyncio.Task | None = None
        self.boot_started: float | None = None  # time.monotonic()
        self.last_cmd: dict | None = None  # v0.38.18: letzter Schaltbefehl {on, at, ok, error, reason}

    def configure(self, cfg: dict) -> None:
        self.cfg = cfg
        self.last_activity = time.monotonic()

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled"))

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    async def _send(self, on: bool) -> tuple[bool, str]:
        try:
            method, url, headers, body = build_request(self.cfg, on)
        except ValueError as exc:
            return False, str(exc)
        auth = None
        if self.cfg["kind"] in ("shelly1", "shelly2") and self.cfg["user"]:
            auth = httpx.BasicAuth(self.cfg["user"], self.cfg["password"]) if self.cfg["kind"] == "shelly1" else httpx.DigestAuth(self.cfg["user"], self.cfg["password"])
        try:
            async with httpx.AsyncClient(timeout=6.0, transport=self._transport, auth=auth) as client:
                r = await client.request(method, url, headers=headers, json=body)
                r.raise_for_status()
            return True, ""
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"[:300]

    async def switch(self, on: bool, reason: str = "") -> tuple[bool, str]:
        """Schaltet die Steckdose. Rückgabe: (ok, Fehlertext). reason: Anlass für Status und Ereignisprotokoll."""
        async with self._lock:
            ok, err = await self._send(on)
            self.last_error = err
            self.last_cmd = {"on": on, "at": time.time(), "ok": ok, "error": err, "reason": reason}
            word = "an" if on else "aus"
            events.add(f"Steckdose {word} bestätigt" if ok else f"Steckdose {word} fehlgeschlagen: {err}", reason, error=not ok)
            if ok:
                self.is_on = on
                self.last_change = time.time()
                self.touch()
            else:
                log.warning("Steckdose schalten fehlgeschlagen: %s", err)
            return ok, err

    @property
    def startup_limit(self) -> float:
        return float(max(STARTUP_MAX_S, self.cfg.get("boot_wait_s") or 0))

    @property
    def ready(self) -> bool:
        """WLED darf angesprochen werden: keine Steckdose, oder Steckdose sicher an und Startphase vorbei."""
        return not self.enabled or (self.is_on is True and not self.booting)

    def may_retry(self, after_s: float = 60.0) -> bool:
        """Automatischer neuer Start (Binäruhr) erst eine Weile nach einem fehlgeschlagenen."""
        return not self.boot_error or self.boot_ended is None or time.monotonic() - self.boot_ended >= after_s

    def start(self, wait_for=None, reason: str = "") -> asyncio.Task:
        """Steckdose einschalten und WLED abfragen – im Hintergrund; läuft schon ein Start, wird er weiterverwendet."""
        if self._boot_task is None or self._boot_task.done():
            self.boot_started = time.monotonic()
            self.booting = True  # sofort, damit niemand vor dem Ende der Startphase sendet
            self._boot_task = asyncio.get_running_loop().create_task(self._boot(wait_for, reason))
        return self._boot_task

    async def _boot(self, wait_for, reason: str = "") -> bool:
        self.booting, self.boot_error = True, ""
        try:
            ok, err = await self.switch(True, reason)
            if not ok:
                self.boot_error = f"Steckdose ließ sich nicht einschalten ({err})."
                return False
            if wait_for is None:  # ohne Abfrage: feste Wartezeit wie bisher
                await self.sleep(float(self.cfg["boot_wait_s"]))
                return True
            waited, limit = 0.0, self.startup_limit
            while True:
                try:
                    if await wait_for():
                        return True
                except Exception:  # noqa: BLE001
                    pass
                if waited >= limit:
                    break
                await self.sleep(1.0)
                waited += 1.0
            self.boot_error = (f"WLED antwortet {int(limit)} s nach dem Einschalten der Steckdose nicht – "
                               "ist die Steckdose wirklich an, und stimmt die IP-Adresse von WLED?")
            log.warning("Steckdose: %s", self.boot_error)
            events.add(self.boot_error, error=True)
            return False
        finally:
            self.booting = False
            self.boot_ended = time.monotonic()
            self.touch()

    async def ensure_on(self, wait_for=None, reason: str = "") -> bool:
        """Sorgt dafür, dass die Steckdose an ist, und wartet, bis WLED antwortet (höchstens startup_limit Sekunden).

        wait_for: optionale async-Funktion, die True liefert, sobald der Controller antwortet. Mehrere gleichzeitige
        Aufrufe warten auf denselben Start. Rückgabe: True, wenn WLED bereit ist.
        """
        if not self.enabled:
            return True
        self.touch()
        if self.is_on and not self.booting:
            return True
        return await asyncio.shield(self.start(wait_for, reason))

    def idle_s(self) -> float:
        """Sekunden seit der letzten Nutzung."""
        return time.monotonic() - self.last_activity

    def status(self) -> dict:
        left = None
        if self.booting and self.boot_started is not None:
            left = max(0, int(self.startup_limit - (time.monotonic() - self.boot_started)))
        return {"enabled": self.enabled, "on": self.is_on, "error": self.last_error or self.boot_error, "last_change": self.last_change,
                "starting": self.booting, "starting_left_s": left, "last_cmd": self.last_cmd}


power = PowerManager()
