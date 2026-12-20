"""Binäruhr als Leerlauf-Anzeige auf einem WLED-Controller (v0.38.0) – reine, testbare Funktionen.

Kodierung von links nach rechts (höchstes Bit links), danach bei Bedarf gespiegelt:
  binär: Stunde 5 Bit (16 8 4 2 1) · Lücke · Minute 6 Bit (32 … 1) · Lücke · Sekunde 6 Bit
  BCD:   je Ziffer 2–4 Bit, zwischen allen Ziffern eine Lücke:
         Std-Zehner 2 (2 1) · Std-Einer 4 (8 4 2 1) · Min-Zehner 3 (4 2 1) · Min-Einer 4 · Sek-Zehner 3 · Sek-Einer 4
Gesetzte Bits leuchten in der Farbe ihrer Gruppe, 0-Bits und Lücken sind schwarz.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

FORMATS = {"bin": "binär", "bcd": "BCD"}
DEFAULT_TZ = "Europe/Berlin"
DEFAULTS = {"enabled": False, "start": 12, "count": 19, "format": "bin", "seconds": True, "msb": "left",
            "color_h": "FF3000", "color_m": "00A0FF", "color_s": "40FF40", "brightness": 24, "from": "07:00", "to": "22:00",
            "bri_h": 100, "bri_m": 100, "bri_s": 100,
            "idle_off": True}  # v0.38.18: Uhr auch nach Inaktivität ausschalten
# v0.38.12: Helligkeit je Gruppe in % (brightness 1–255 bleibt die Obergrenze)
# v0.38.12: WLED wendet auf Farben standardmäßig eine Gamma-Korrektur von 2,8 an. Damit „30 %“ auch etwa 30 % Licht ergibt
# (und kleine Prozentwerte nicht ganz ausgehen), wird mit p^(1/2,8) skaliert; jeder leuchtende Kanal bleibt mindestens 1.
GAMMA = 2.8
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")

# (Schlüssel, Bitbreite): Schlüssel h/m/s = ganze Zahl, h10/h1 … = Zehner/Einer (BCD)
_LAYOUT = {
    ("bin", True): [("h", 5), None, ("m", 6), None, ("s", 6)],
    ("bin", False): [("h", 5), None, ("m", 6)],
    ("bcd", True): [("h10", 2), None, ("h1", 4), None, ("m10", 3), None, ("m1", 4), None, ("s10", 3), None, ("s1", 4)],
    ("bcd", False): [("h10", 2), None, ("h1", 4), None, ("m10", 3), None, ("m1", 4)],
}


@dataclass(frozen=True)
class Slot:
    key: str | None  # None = Lücke
    weight: int = 0

    @property
    def group(self) -> str:
        return (self.key or " ")[0]


def slots(fmt: str, seconds: bool, msb: str = "left") -> list[Slot]:
    """Reihenfolge der Uhr-LEDs ab der Start-LED."""
    out: list[Slot] = []
    for part in _LAYOUT[(fmt if fmt in FORMATS else "bin", bool(seconds))]:
        if part is None:
            out.append(Slot(None))
        else:
            key, width = part
            out += [Slot(key, 1 << b) for b in range(width - 1, -1, -1)]
    return out[::-1] if msb == "right" else out


def needed(fmt: str, seconds: bool) -> int:
    return len(slots(fmt, seconds))


def values(h: int, m: int, s: int) -> dict[str, int]:
    return {"h": h, "m": m, "s": s, "h10": h // 10, "h1": h % 10, "m10": m // 10, "m1": m % 10, "s10": s // 10, "s1": s % 10}


def clean_percent(v, default: int = 100) -> int:
    """Helligkeit in % (1–100); leer/ungültig -> default."""
    try:
        n = round(float(str(v).replace(",", ".").replace("%", "").strip()))
    except (TypeError, ValueError):
        return default
    return max(1, min(100, n))


def dim(hex_color: str, percent: float | None) -> str:
    """Farbe auf percent % Helligkeit (1–100) – mit Gamma-Ausgleich, jeder leuchtende Kanal mindestens 1."""
    if percent is None or percent >= 100:
        return hex_color.upper()
    f = (max(1.0, float(percent)) / 100) ** (1 / GAMMA)
    out = []
    for i in (0, 2, 4):
        c = int(hex_color[i:i + 2], 16)
        out.append(0 if c == 0 else max(1, min(255, round(c * f))))
    return "".join(f"{c:02X}" for c in out)


def frame(cfg: dict, h: int, m: int, s: int) -> list[str]:
    """Farben der Uhr-LEDs ab cfg['start'] (Länge = needed); je Gruppe mit ihrer Helligkeit (v0.38.12)."""
    v = values(h, m, s)
    cols = {g: dim(cfg[f"color_{g}"], cfg.get(f"bri_{g}", 100)) for g in ("h", "m", "s")}
    return [cols[x.group] if x.key and v[x.key] & x.weight else "000000" for x in slots(cfg["format"], cfg["seconds"], cfg["msb"])]


def command(cfg: dict, segment_id: int, colors: list[str], full: bool, led_count: int = 0) -> dict:
    """EIN Befehl für die Uhr. full: fertiges Bild für den ganzen Streifen – alle led_count LEDs schwarz, darauf die Uhr, Helligkeit
    der Uhr, ohne Überblendung, Segmentfarbe schwarz (v0.38.18: kein Aufblitzen); sonst nur die Uhr-LEDs, übrige unverändert."""
    if full:
        return {"on": True, "bri": cfg["brightness"], "transition": 0,
                "seg": {"id": segment_id, "fx": 0, "col": [[0, 0, 0]], "frz": False,
                        "i": [0, max(led_count, cfg["start"] + len(colors)), "000000", cfg["start"], *colors]}}
    return {"seg": {"id": segment_id, "i": [cfg["start"], *colors]}}


def next_window_start(cfg: dict, local: datetime) -> datetime:
    """v0.38.16: nächster Beginn des Zeitfensters nach `local` (gleiche Zeitzone). Ganztägig (von = bis): nächster Tag zur Startzeit."""
    h, m = (int(x) for x in cfg["from"].split(":"))
    start = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if start <= local:
        start += timedelta(days=1)
    return start


def in_window(cfg: dict, hm: str) -> bool:
    a, b = cfg["from"], cfg["to"]
    if a == b:
        return True
    return (a <= hm < b) if a < b else (hm >= a or hm < b)


# ------------------------------------------------------------------ Zeitzone (Sommerzeit)
def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month + 1, 1, tzinfo=UTC) - timedelta(days=1) if month < 12 else datetime(year, 12, 31, tzinfo=UTC)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _eu_offset(utc: datetime, std_hours: int) -> timedelta:
    """EU-Regel: Sommerzeit vom letzten Sonntag im März 01:00 UTC bis letzten Sonntag im Oktober 01:00 UTC."""
    y = utc.year
    a = _last_sunday(y, 3).replace(hour=1)
    b = _last_sunday(y, 10).replace(hour=1)
    return timedelta(hours=std_hours + (1 if a <= utc < b else 0))


_EU = {"Europe/Berlin": 1, "Europe/Vienna": 1, "Europe/Zurich": 1, "Europe/Paris": 1, "Europe/Amsterdam": 1, "Europe/Brussels": 1,
       "Europe/Luxembourg": 1, "Europe/Rome": 1, "Europe/Madrid": 1, "Europe/Prague": 1, "Europe/Warsaw": 1, "Europe/Copenhagen": 1,
       "Europe/London": 0, "Europe/Lisbon": 0, "Europe/Dublin": 0, "Europe/Helsinki": 2, "Europe/Athens": 2}


def local_now(tz: str = DEFAULT_TZ, utc: datetime | None = None) -> datetime:
    """Ortszeit für die Zeitzone. Nutzt die Zeitzonen-Datenbank des Systems; fehlt sie, gilt für die
    gängigen europäischen Zonen die EU-Sommerzeitregel."""
    utc = (utc or datetime.now(UTC)).astimezone(UTC)
    try:
        from zoneinfo import ZoneInfo

        return utc.astimezone(ZoneInfo(tz))
    except Exception:  # noqa: BLE001 – keine tzdata (z. B. Windows ohne Paket) oder unbekannte Zone
        std = _EU.get(tz, 1)
        return utc.astimezone(timezone(_eu_offset(utc, std)))


def known_tz(tz: str) -> bool:
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(tz)
        return True
    except Exception:  # noqa: BLE001
        return tz in _EU


# ------------------------------------------------------------------ Einstellungen
def clean(raw: dict, led_count: int | None = None) -> dict:
    """Formularwerte prüfen. Wirft ValueError mit verständlicher Meldung; nichts wird still geändert."""
    def num(key: str, lo: int, hi: int, label: str) -> int:
        v = raw.get(key, DEFAULTS[key])
        try:
            n = int(str(v).strip())
        except ValueError:
            raise ValueError(f"{label}: „{v}“ ist keine ganze Zahl.") from None
        if not lo <= n <= hi:
            raise ValueError(f"{label} muss zwischen {lo} und {hi} liegen (eingegeben: {n}).")
        return n

    def flag(key: str) -> bool:
        v = raw.get(key, DEFAULTS[key])
        return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "on", "ja")

    cfg = {"enabled": flag("enabled"), "seconds": flag("seconds"), "idle_off": flag("idle_off")}
    cfg["format"] = raw.get("format") or "bin"
    if cfg["format"] not in FORMATS:
        raise ValueError(f"Unbekanntes Uhr-Format „{cfg['format']}“ (binär oder BCD).")
    cfg["msb"] = raw.get("msb") or "left"
    if cfg["msb"] not in ("left", "right"):
        raise ValueError("Reihenfolge: höchstes Bit links oder rechts.")
    cfg["start"] = num("start", 0, 4999, "Uhr: Start-LED")
    cfg["count"] = num("count", 1, 5000, "Uhr: Anzahl LEDs")
    cfg["brightness"] = num("brightness", 1, 255, "Uhr: Helligkeit")
    for g, label in (("h", "Stunden"), ("m", "Minuten"), ("s", "Sekunden")):
        cfg[f"bri_{g}"] = num(f"bri_{g}", 1, 100, f"Uhr: Helligkeit {label} (%)")
    for k, label in (("color_h", "Stunden"), ("color_m", "Minuten"), ("color_s", "Sekunden")):
        v = str(raw.get(k) or DEFAULTS[k]).strip().lstrip("#")
        if not _HEX.match(v):
            raise ValueError(f"Uhr: Farbe {label} „{raw.get(k)}“ ist keine Farbe (RRGGBB).")
        cfg[k] = v.upper()
    for k, label in (("from", "von"), ("to", "bis")):
        v = str(raw.get(k) or DEFAULTS[k]).strip()
        if not _HM.match(v):
            raise ValueError(f"Uhr: Zeitfenster {label} „{v}“ ist keine Uhrzeit (HH:MM).")
        cfg[k] = v
    need = needed(cfg["format"], cfg["seconds"])
    if cfg["count"] < need:
        raise ValueError(f"Die Uhr braucht im Format {FORMATS[cfg['format']]} {'mit' if cfg['seconds'] else 'ohne'} Sekunden {need} LEDs "
                         f"(inkl. Lücken), eingetragen sind {cfg['count']} – Anzahl erhöhen, Sekunden abschalten oder BCD/binär wechseln.")
    if led_count is not None and cfg["start"] + need > led_count:
        raise ValueError(f"Die Uhr braucht LED {cfg['start']}–{cfg['start'] + need - 1}, der Controller hat nur {led_count} LEDs "
                         f"(LED 0–{led_count - 1}) – Start-LED kleiner wählen oder die LED-Zahl erhöhen.")
    return cfg


def load(raw: dict | None) -> dict:
    """Gespeicherte Einstellung mit Standardwerten auffüllen (ohne Prüfung gegen die LED-Zahl)."""
    return {**DEFAULTS, **(raw or {})}


def legend(cfg: dict) -> list[dict]:
    """Für die Anzeige: je Uhr-LED Nummer, Gruppe und Bitwert (Lücken mit leerem Wert)."""
    names = {"h": "Std", "m": "Min", "s": "Sek"}
    out = []
    for i, x in enumerate(slots(cfg["format"], cfg["seconds"], cfg["msb"])):
        tens = x.key in ("h10", "m10", "s10")
        out.append({"n": cfg["start"] + i, "g": x.group.strip(), "key": x.key or "", "w": x.weight,
                    "label": f"{names[x.group]}{' ×10' if tens else ''}" if x.key else "",
                    "col": cfg.get(f"color_{x.group}", "000000") if x.key else ""})
    return out
