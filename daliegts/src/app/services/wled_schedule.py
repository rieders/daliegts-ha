"""v0.38.18: „Zeitplan & Ausschalten“ je Controller – eine Betriebszeit und eine Wartezeit für Binäruhr, Ruhemodus und Steckdose.

Gespeichert unter „wled.schedule.<id>“ (damit in Sicherung/Export). Solange dort nichts gespeichert ist, wird der Zeitplan aus den
bisherigen Einstellungen abgeleitet (migrate): Zeitfenster der Uhr, Zeitfenster/Wartezeit des Ruhemodus, Minuten der Steckdose.
"""
from __future__ import annotations

import re

from . import wled_clock as clk

IDLE_ACTIONS = {
    "none": "nichts",
    "effect": "Ruhemodus-Effekt",
    "clock": "Binäruhr",
    "off": "ausschalten (Countdown → Pause → Steckdose aus)",
}
OUTSIDE = {"off": "aus", "effect": "Ruhemodus-Effekt"}
DEFAULTS: dict = {"from": "07:00", "to": "22:00", "idle_after_min": 5, "idle_action": "none", "outside": "off", "presence": False}
IDLE_MAX = 1440
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def clean(raw: dict | None) -> dict:
    """Prüft einen Zeitplan. Ungültige Werte -> ValueError mit verständlicher Meldung."""
    raw = raw or {}
    cfg = dict(DEFAULTS)
    for k, label in (("from", "von"), ("to", "bis")):
        v = str(raw.get(k) or DEFAULTS[k]).strip()
        if not _HM.match(v):
            raise ValueError(f"Betriebszeit {label}: „{v}“ ist keine Uhrzeit (HH:MM).")
        cfg[k] = v
    v = raw.get("idle_after_min")
    if v not in (None, ""):
        try:
            n = int(str(v).strip())
        except ValueError:
            raise ValueError(f"Minuten ohne Nutzung: „{v}“ ist keine ganze Zahl.") from None
        if not 0 <= n <= IDLE_MAX:
            raise ValueError(f"Minuten ohne Nutzung müssen zwischen 0 und {IDLE_MAX} liegen.")
        cfg["idle_after_min"] = n
    cfg["idle_action"] = str(raw.get("idle_action") or DEFAULTS["idle_action"])
    if cfg["idle_action"] not in IDLE_ACTIONS:
        raise ValueError("Unbekannte Auswahl bei „Nach … min ohne Nutzung“.")
    if cfg["idle_action"] == "off" and cfg["idle_after_min"] < 1:
        raise ValueError("Zum Ausschalten muss mindestens 1 Minute ohne Nutzung eingestellt sein.")
    cfg["outside"] = str(raw.get("outside") or DEFAULTS["outside"])
    if cfg["outside"] not in OUTSIDE:
        raise ValueError("Unbekannte Auswahl bei „Außerhalb der Betriebszeit“.")
    cfg["presence"] = raw.get("presence") in (True, 1, "1", "on", "true", "ja")
    return cfg


def migrate(clock: dict | None, idle: dict, power: dict) -> tuple[dict, list[str]]:
    """Zeitplan aus den bisherigen Einstellungen. clock: Uhr-Einstellung oder None; idle: mode/after_min/from/to des Ruhemodus;
    power: Steckdosen-Einstellung. Rückgabe: (Zeitplan, Hinweise bei Abweichungen)."""
    cfg, notes = dict(DEFAULTS), []
    ck = clk.load(clock) if clock else None
    has_clock = bool(ck and ck.get("enabled"))
    has_effect = idle.get("mode", "off") != "off"
    win_clock = (ck["from"], ck["to"]) if ck else None
    win_idle = (idle.get("from") or DEFAULTS["from"], idle.get("to") or DEFAULTS["to"])
    cfg["from"], cfg["to"] = win_clock if win_clock and (has_clock or not has_effect) else win_idle
    if has_clock and has_effect and win_clock != win_idle:
        notes.append(f"Bisher gab es zwei Zeitfenster: Binäruhr {win_clock[0]}–{win_clock[1]}, Ruhemodus {win_idle[0]}–{win_idle[1]}. "
                     "Übernommen wurde das der Binäruhr.")
    if power.get("enabled"):
        cfg["idle_action"], cfg["idle_after_min"] = "off", max(1, int(power.get("idle_min") or 15))
        if has_effect:
            notes.append(f"Bisher startete der Ruhemodus-Effekt nach {idle.get('after_min')} min, und die Steckdose ging nach {cfg['idle_after_min']} min aus. "
                         "Jetzt gilt nur noch eine Wartezeit; übernommen wurde das Ausschalten.")
    elif has_effect:
        cfg["idle_action"], cfg["idle_after_min"] = "effect", int(idle.get("after_min") or 0)
    elif has_clock:
        cfg["idle_action"] = "clock"
    return cfg, notes


def load(raw: dict | None) -> dict | None:
    """Gespeicherter Zeitplan; None, wenn keiner (oder ein unbrauchbarer) gespeichert ist."""
    if not raw:
        return None
    try:
        return clean(raw)
    except ValueError:
        return None
