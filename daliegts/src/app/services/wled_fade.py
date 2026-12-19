"""v0.38.14: Abschalt-Animation („Countdown“) – alle LEDs an, dann im Takt eine nach der anderen aus.

Reine Funktionen (Einstellungen prüfen, Reihenfolge, Takt, Befehle); den Ablauf steuert der WledManager.
Gespeichert je Controller unter der Einstellung „wled.fade.<id>“ (damit auch in Sicherung/Export).
"""
from __future__ import annotations

DIRECTIONS = {
    "down": "Ende → Anfang (von oben)",
    "up": "Anfang → Ende (von unten)",
    "center": "von außen zur Mitte",
}
DEFAULTS: dict = {
    "enabled": False,      # Countdown beim automatischen Ausschalten und am Ende des Uhr-Zeitfensters
    "step_s": 1.0,         # Takt je LED (0,1–5 s)
    "total_s": 0,          # alternativ Gesamtdauer in s (0 = Takt verwenden)
    "direction": "down",
    "color": "",           # leer = Farbe „Suchen“
    "bri": 0,              # 1–100 %, 0 = Helligkeit von „Suchen“
    "on_all_off": False,   # auch „Alle LEDs aus“ mit Countdown
    "power_off_s": 10,     # v0.38.15: Steckdose so viele s nach der letzten LED aus (None = Steckdose bleibt an)
}
POWER_OFF_MAX = 600
STEP_MIN, STEP_MAX = 0.1, 5.0
TOTAL_MAX = 3600
MIN_INTERVAL = 0.05  # schneller sendet DaLiegt’s nicht (WLED nicht überfluten)


def clean(raw: dict | None) -> dict:
    """Prüft eine Einstellung. Ungültige Werte -> ValueError mit verständlicher Meldung."""
    raw = raw or {}
    cfg = dict(DEFAULTS)
    for k in ("enabled", "on_all_off"):
        if k in raw:
            cfg[k] = raw[k] in (True, 1, "1", "on", "true", "ja")
    if raw.get("step_s") not in (None, ""):
        try:
            step = float(str(raw["step_s"]).replace(",", "."))
        except ValueError:
            raise ValueError("Ausschalten: Takt muss eine Zahl sein (0,1–5 s).") from None
        if not STEP_MIN <= step <= STEP_MAX:
            raise ValueError("Ausschalten: Takt muss zwischen 0,1 und 5 s liegen.")
        cfg["step_s"] = round(step, 2)
    if raw.get("total_s") not in (None, ""):
        try:
            total = int(float(str(raw["total_s"]).replace(",", ".")))
        except ValueError:
            raise ValueError("Ausschalten: Gesamtdauer muss eine Zahl sein (Sekunden).") from None
        if not 0 <= total <= TOTAL_MAX:
            raise ValueError(f"Ausschalten: Gesamtdauer muss zwischen 0 und {TOTAL_MAX} s liegen (0 = Takt verwenden).")
        cfg["total_s"] = total
    d = str(raw.get("direction") or cfg["direction"])
    if d not in DIRECTIONS:
        raise ValueError("Ausschalten: unbekannte Richtung.")
    cfg["direction"] = d
    col = str(raw.get("color") or "").strip().lstrip("#").upper()
    if col and (len(col) != 6 or any(ch not in "0123456789ABCDEF" for ch in col)):
        raise ValueError("Ausschalten: Farbe muss als #RRGGBB angegeben werden.")
    cfg["color"] = col
    if raw.get("bri") not in (None, ""):
        try:
            bri = int(raw["bri"])
        except (TypeError, ValueError):
            raise ValueError("Ausschalten: Helligkeit muss eine Zahl sein (1–100 %).") from None
        if not 0 <= bri <= 100:
            raise ValueError("Ausschalten: Helligkeit muss zwischen 1 und 100 (%) liegen.")
        cfg["bri"] = bri
    if "power_off_s" in raw:  # leer = Steckdose bleibt an
        v = raw["power_off_s"]
        if v is None or str(v).strip() == "":
            cfg["power_off_s"] = None
        else:
            try:
                sec = int(float(str(v).replace(",", ".")))
            except ValueError:
                raise ValueError("Ausschalten: „Steckdose aus nach“ muss eine Zahl sein (0–600 s) oder leer bleiben.") from None
            if not 0 <= sec <= POWER_OFF_MAX:
                raise ValueError(f"Ausschalten: „Steckdose aus nach“ muss zwischen 0 und {POWER_OFF_MAX} s liegen (leer = Steckdose bleibt an).")
            cfg["power_off_s"] = sec
    return cfg


def load(raw: dict | None) -> dict:
    """Gespeicherte Einstellung lesen – Fehlerhaftes fällt auf den Standard zurück."""
    try:
        return clean(raw)
    except ValueError:
        return dict(DEFAULTS)


def order(n: int, direction: str) -> list[int]:
    """Reihenfolge, in der die LEDs 0..n-1 ausgehen."""
    if direction == "up":
        return list(range(n))
    if direction == "center":
        out, a, b = [], 0, n - 1
        while a <= b:
            out.append(b)  # oben/außen zuerst, dann unten/außen
            if a != b:
                out.append(a)
            a, b = a + 1, b - 1
        return out
    return list(range(n - 1, -1, -1))


def interval(cfg: dict, n: int) -> float:
    """Takt je Schritt in Sekunden."""
    if cfg.get("total_s") and n > 0:
        return max(MIN_INTERVAL, cfg["total_s"] / n)
    return max(MIN_INTERVAL, float(cfg.get("step_s") or DEFAULTS["step_s"]))


def resolve_color(cfg: dict, search_color: str, search_level: int) -> str:
    """Farbe für den Countdown (gedimmt). Ohne eigene Angabe: Farbe und Helligkeit von „Suchen“."""
    from .wled_clock import dim

    return dim(cfg.get("color") or search_color, cfg.get("bri") or search_level)


def all_on(segment_id: int, n: int, color: str, brightness: int) -> dict:
    """Alle eingerichteten LEDs an (ein Befehl, Effekt aus)."""
    return {"on": True, "bri": brightness, "transition": 0,
            "seg": {"id": segment_id, "fx": 0, "col": [[0, 0, 0]], "frz": False, "i": [0, n, color]}}


def step_off(segment_id: int, led: int) -> dict:
    """Eine LED aus – nur diesen Bereich senden, nicht das ganze Bild."""
    return {"seg": {"id": segment_id, "i": [led, led + 1, "000000"]}}
