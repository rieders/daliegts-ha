"""WLED-Ansteuerung: Fächer beleuchten, Blinkcodes für Abteile, Auto-Timeout, Ruhemodus.

Protokoll: WLED JSON-API, POST http://<host>/json/state mit Einzel-LED-Steuerung über seg.i:
    {"on": true, "bri": 180, "transition": 0,
     "seg": {"id": 0, "fx": 0, "col": [[0, 0, 0]], "frz": false, "i": [0, 60, "000000", 12, 15, "00FF00"]}}
Ranges sind [start, stop) – stop exklusiv. v0.37.10: Effekt aus (fx 0), Grundfarbe schwarz, Freeze lösen (WLED füllt beim
nächsten „i“ schwarz und friert ein) und der ganze Bereich schwarz – es leuchten nur die LEDs, die DaLiegt's setzt,
egal in welchem Zustand der Streifen war (Preset, Einschalt-Preset, Effekt). Effekt und Farbe des Segments werden vor
der ersten Anzeige gemerkt und beim Ausschalten/Wiederherstellen zurückgesetzt.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Location, LocationLight, WledController
from . import wled_clock as clk
from . import wled_fade as fade
from .power import power

log = logging.getLogger("lagerwerk.wled")

# v0.38.0: Leuchtfarbe je Anlass (gilt für alle Controller; Einstellung „wled.colors“)
PURPOSES = {"ein": ("Einlagern", "00FF40"), "aus": ("Auslagern", "FF5000"), "um": ("Umbuchen", "0060FF"),
            "suche": ("Suchen / Anzeigen / 💡", "FFFFFF"), "inventur": ("Inventur", "FFD000")}


def purpose_colors(db: Session) -> dict[str, str]:
    from ..security import get_setting

    saved = get_setting(db, "wled.colors", {}) or {}
    return {k: clean_color(saved.get(k), d) for k, (_label, d) in PURPOSES.items()}


def purpose_levels(db: Session) -> dict[str, int]:
    """v0.38.12: Helligkeit je Anlass in % (Einstellung „wled.brightness“; fehlt sie = 100 %)."""
    from ..security import get_setting

    saved = get_setting(db, "wled.brightness", {}) or {}
    return {k: clk.clean_percent(saved.get(k), 100) for k in PURPOSES}


dim = clk.dim  # Farbe auf x % (Gamma-Ausgleich, Mindestwert 1 je leuchtendem Kanal)


def purpose_color(db: Session, purpose: str | None) -> str | None:
    """Farbe für einen Anlass; None (unbekannt/kein Anlass) = wie bisher die Farbe des Fachs bzw. Controllers."""
    return purpose_colors(db).get(purpose) if purpose in PURPOSES else None

BLINK_ON = 0.25
BLINK_SLOT = 0.5
BLINK_PAUSE = 1.0
TICK_HZ = 4


@dataclass
class LightTarget:
    controller_id: int
    start: int
    count: int
    color: str
    blink: int = 0  # 0 = dauerhaft, n = Blinkcode (n Blinks, dann Pause)
    pulse: bool = False
    location_id: int | None = None
    inherited: bool = False
    note: str = ""
    t0: float = 0.0  # Startzeit der Anzeige – Blinkphase wird relativ dazu berechnet

    @property
    def animated(self) -> bool:
        return self.blink > 0 or self.pulse


# ------------------------------------------------------------------ Auflösung Lagerort -> LEDs
def _furniture_of(loc: Location) -> Location | None:
    cur = loc.parent
    while cur is not None:
        if cur.grid_rows:
            return cur
        cur = cur.parent
    return None


def _xy_module_targets(db: Session, loc: Location, color: str | None) -> list[LightTarget]:
    """Modul (Magazin) in einer xy-Kette seiner Wand: alle seine Spalten-LEDs – aus der Kette berechnet, nicht gespeichert."""
    wall = loc.parent
    chains = [ch for ch in (wall.layout or {}).get("chains", []) if ch.get("mode") == "xy"] if wall is not None else []
    if not chains:
        return []
    from .walls import xy_layout

    out = []
    for ch in chains:
        if not any(e.get("id") == loc.id for e in ch.get("modules", [])):
            continue
        ctrl = db.get(WledController, ch["controller_id"])
        if ctrl is None or not ctrl.enabled:
            continue
        try:
            info = xy_layout(db, ch)
        except ValueError:  # Kette passt gerade nicht (z. B. Raster geändert) – dann wie bisher ohne LEDs
            continue
        out.append(LightTarget(ctrl.id, info["module_col"][loc.id], loc.grid_cols or 1, (color or ctrl.color).upper(),
                               location_id=loc.id, note=f"Spalten von {loc.name}"))
    return out


def resolve_targets(db: Session, loc: Location, color: str | None = None) -> list[LightTarget]:
    """Ermittelt die LEDs für einen Lagerort inkl. Vererbung und Abteil-Darstellung."""
    own = [lt for lt in loc.lights if lt.controller and lt.controller.enabled]
    if own:
        return [LightTarget(lt.controller_id, lt.led_start, lt.led_count, (color or lt.color or lt.controller.color).upper(), location_id=loc.id) for lt in own]
    xy = _xy_module_targets(db, loc, color)
    if xy:
        return xy
    # Vorfahren mit LEDs suchen
    anc, depth = loc.parent, 0
    while anc is not None and not [lt for lt in anc.lights if lt.controller and lt.controller.enabled]:
        anc, depth = anc.parent, depth + 1
    if anc is None:
        return []
    lights = [lt for lt in anc.lights if lt.controller and lt.controller.enabled]
    targets: list[LightTarget] = []
    is_compartment = loc.type == "abteil" and loc.compartment_index and loc.compartment_count and depth == 0
    if not is_compartment:
        for lt in lights:
            targets.append(LightTarget(lt.controller_id, lt.led_start, lt.led_count, (color or lt.color or lt.controller.color).upper(),
                                       location_id=loc.id, inherited=True, note=f"LEDs von {anc.name}"))
        return targets
    furniture = _furniture_of(loc)
    mode = furniture.light_mode if furniture else "both"
    idx, cnt = loc.compartment_index, loc.compartment_count
    for lt in lights:
        col = (color or lt.color or lt.controller.color).upper()
        # Fach mit mehreren Bereichen auf einem Controller (xy-Kette: Reihe + Spalte): nicht aufteilen, nur blinken
        multi = sum(1 for x in lights if x.controller_id == lt.controller_id) > 1
        can_segment = (not multi and loc.compartment_layout in ("row", "grid", None) and lt.led_count >= cnt
                       and mode in ("segment", "both"))
        if can_segment:
            s, c = split_range(lt.led_start, lt.led_count, cnt, idx)
            targets.append(LightTarget(lt.controller_id, s, c, col, blink=idx if mode == "both" else 0, pulse=mode == "segment",
                                       location_id=loc.id, note=f"Abteil {idx} von {cnt}"))
        else:
            targets.append(LightTarget(lt.controller_id, lt.led_start, lt.led_count, col, blink=idx,
                                       location_id=loc.id, note=f"Abteil {idx} von {cnt} – blinkt {idx}×"))
    return targets


def split_range(start: int, count: int, parts: int, index: int) -> tuple[int, int]:
    """Teilt count LEDs anteilig auf parts Abteile auf; index 1-basiert. Jedes Abteil bekommt mind. 1 LED."""
    edges = [start + round(count * i / parts) for i in range(parts + 1)]
    s, e = edges[index - 1], edges[index]
    if e <= s:
        e = s + 1
    return s, e - s


# ------------------------------------------------------------------ Frame-Berechnung (rein, testbar)
def blink_on(n: int, t: float) -> bool:
    period = n * BLINK_SLOT + BLINK_PAUSE
    x = t % period
    if x >= n * BLINK_SLOT:
        return False
    return (x % BLINK_SLOT) < BLINK_ON


HEX_RE = __import__("re").compile(r"^[0-9A-Fa-f]{6}$")


def clean_color(value: str | None, default: str | None = None) -> str | None:
    v = (value or "").strip().lstrip("#")
    return v.upper() if HEX_RE.match(v) else default


def clamp_duration(value: float | None) -> float | None:
    if value is None:
        return None
    return max(1.0, min(float(value), 600.0))


def scale_color(hex_color: str, f: float) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    return "".join(f"{max(0, min(255, round(c * f))):02X}" for c in (r, g, b))


def frame(targets: list[LightTarget], t: float) -> list[tuple[int, int, str]]:
    out = []
    for tg in targets:
        if tg.blink and not blink_on(tg.blink, t - tg.t0 + 0.01):
            continue
        col = tg.color
        if tg.pulse:
            col = scale_color(col, 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2 * math.pi / 1.6)))
        out.append((tg.start, tg.start + tg.count, col))
    return out


def payload(ctrl: WledController | "CtrlInfo", ranges: list[tuple[int, int, str]], brightness: int | None = None) -> dict:
    arr: list = [0, ctrl.led_count, "000000"]
    for s, e, c in sorted(ranges):
        s = max(0, min(s, ctrl.led_count))
        e = max(s, min(e, ctrl.led_count))
        if e > s:
            arr += [s, e, c]
    return {"on": True, "bri": brightness or ctrl.brightness, "transition": 0,
            "seg": {"id": ctrl.segment_id, "fx": 0, "col": [[0, 0, 0]], "frz": False, "i": arr}}


def segment_issues(info: CtrlInfo, state: dict | None, wled_info: dict | None = None) -> list[str]:
    """Prüft, ob das eingestellte Segment auf dem Controller existiert und alle LEDs abdeckt. Sonst ignoriert WLED den
    seg-Teil des Befehls, und „on“ schaltet den ganzen Streifen im letzten Effekt ein."""
    out = []
    segs = (state or {}).get("seg")
    if isinstance(segs, list) and segs:
        seg = next((x for x in segs if isinstance(x, dict) and x.get("id") == info.segment_id), None)
        if seg is None:
            ids = ", ".join(str(x.get("id")) for x in segs if isinstance(x, dict))
            out.append(f"Segment {info.segment_id} gibt es auf „{info.name}“ nicht (vorhanden: {ids}) – WLED ignoriert dann die "
                       "Einzel-LEDs und schaltet den ganzen Streifen ein. Segment-Nr. beim Controller korrigieren.")
        else:
            start, stop = int(seg.get("start", 0) or 0), int(seg.get("stop", 0) or 0)
            if start > 0 or stop < info.led_count:
                out.append(f"Segment {info.segment_id} auf „{info.name}“ umfasst nur LED {start}–{stop - 1}, eingestellt sind "
                           f"{info.led_count} LEDs – LEDs außerhalb des Segments kann DaLiegt's nicht ausschalten.")
    count = ((wled_info or {}).get("leds") or {}).get("count")
    if isinstance(count, int) and count != info.led_count:
        out.append(f"„{info.name}“ meldet {count} LEDs, in DaLiegt's sind {info.led_count} eingetragen – bitte angleichen.")
    return out


# ------------------------------------------------------------------ Manager (asynchron)
@dataclass
class CtrlInfo:
    id: int
    name: str
    host: str
    port: int
    led_count: int
    segment_id: int
    brightness: int
    restore_mode: str
    restore_preset: int | None
    timeout_s: int
    idle_mode: str
    idle_preset: int | None
    idle_after_min: int
    idle_brightness: int
    idle_from: str
    idle_to: str

    @classmethod
    def of(cls, c: WledController) -> "CtrlInfo":
        return cls(c.id, c.name, c.host, c.port, c.led_count, c.segment_id, c.brightness, c.restore_mode, c.restore_preset,
                   c.timeout_s, c.idle_mode, c.idle_preset, c.idle_after_min, c.idle_brightness, c.idle_from, c.idle_to)

    @property
    def url(self) -> str:
        host = self.host if "://" in self.host else f"http://{self.host}"
        return f"{host}:{self.port}" if self.port and self.port != 80 and host.count(":") < 2 else host


@dataclass
class Highlight:
    targets: list[LightTarget]
    expires: float
    token: int


@dataclass
class CtrlState:
    info: CtrlInfo
    highlights: dict[int, Highlight] = field(default_factory=dict)
    saved_state: dict | None = None
    task: asyncio.Task | None = None
    last_error: str = ""
    last_ok: float | None = None
    idle_active: bool = False
    capturing: bool = False
    manual_off: bool = False  # „Alle LEDs aus“: kein Ruhemodus bis zur nächsten echten Anzeige
    last_activity: float = field(default_factory=time.monotonic)
    saved_seg: dict | None = None  # Effekt/Farbe des Segments vor der ersten Anzeige (v0.37.10)
    warning: str = ""  # z. B. Segment fehlt oder deckt nicht alle LEDs ab
    last_cmd: str = ""  # zuletzt gesendeter Befehl (Diagnose auf der WLED-Seite)
    # Binäruhr (v0.38.0)
    clock_last: tuple | None = None  # zuletzt gesendete Uhr-Farben
    clock_dirty: bool = True  # jemand anderes hat den Streifen geändert -> nächste Uhr-Anzeige vollständig
    clock_shown: bool = False
    clock_pause_until: float = 0.0  # kurze Pause der Uhr (time.time()), z. B. nach dem Countdown bis zur nächsten Minute
    # v0.38.16: „Alle LEDs aus“ / „Langsam ausschalten“: Uhr pausiert bis zur nächsten Nutzung oder zum nächsten
    # Beginn des Zeitfensters (Ortszeit; wird beim ersten Uhr-Takt nach dem Anhalten berechnet)
    clock_hold: bool = False
    clock_hold_until: datetime | None = None
    clock_fail: int = 0
    clock_retry: float = 0.0  # Backoff nach Fehlern (time.time())
    clock_warning: str = ""
    # Abschalt-Animation (v0.38.14)
    fade_task: asyncio.Task | None = None

    @property
    def fading(self) -> bool:
        return self.fade_task is not None and not self.fade_task.done()


class WledManager:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self.states: dict[int, CtrlState] = {}
        self._token = 0
        self.lowstock_provider = None  # Callable[[int], list[LightTarget]] für Ruhemodus "Bestandsampel"
        self.paused_idle = False
        self.presence: bool | None = None
        self.clocks: dict[int, dict] = {}  # Controller-ID -> Uhr-Einstellung (wled_clock.load)
        self.clock_tz = clk.DEFAULT_TZ
        # v0.38.13: Anzeigen, die während des WLED-Starts (Steckdose gerade eingeschaltet) ankommen – je Controller
        # die Liste der Aufrufe (info, targets, duration, token, exclusive); eine neue exklusive Anzeige ersetzt alles davor
        self.pending: dict[int, list[tuple]] = {}
        self._flush_task: asyncio.Task | None = None
        # v0.38.14: Abschalt-Animation je Controller (wled_fade.load + "_color" = fertig gedimmte Farbe)
        self.fades: dict[int, dict] = {}
        self.fade_sleep = asyncio.sleep  # in Tests ersetzbar
        self._fade_group: asyncio.Task | None = None
        self.power_off_at: float | None = None  # v0.38.15: Pause bis Steckdose aus (time.monotonic())

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=settings.wled_timeout, transport=self._transport)
        return self._client

    async def close(self) -> None:
        for st in self.states.values():
            if st.task:
                st.task.cancel()
        if self._client:
            await self._client.aclose()
            self._client = None

    # ---------------------------------------------------------- HTTP
    async def post_state(self, info: CtrlInfo, data: dict, clock: bool = False) -> bool:
        st = self.states.setdefault(info.id, CtrlState(info))
        if not clock:
            st.clock_dirty = True  # Fach-Anzeige, Ruhemodus, Aus …: die Uhr zeichnet danach vollständig neu
        st.last_cmd = json.dumps(data, separators=(",", ":"))[:600]
        log.debug("WLED %s <- %s", info.name, st.last_cmd)
        try:
            r = await self.client.post(f"{info.url}/json/state", json=data)
            r.raise_for_status()
            st.last_error, st.last_ok = "", time.time()
            return True
        except Exception as exc:  # noqa: BLE001
            st.last_error = f"{type(exc).__name__}: {exc}"[:300]
            if power.enabled:  # v0.38.13: mit Hinweis (die Startzeit nach dem Einschalten ist zu diesem Zeitpunkt vorbei)
                st.last_error = (power.boot_error or st.last_error) + f" – Steckdose an? IP-Adresse von WLED ({info.host}) richtig?"
            log.warning("WLED %s nicht erreichbar: %s", info.name, st.last_error)
            return False

    async def get_json(self, info: CtrlInfo, path: str) -> dict | None:
        st = self.states.setdefault(info.id, CtrlState(info))
        try:
            r = await self.client.get(f"{info.url}{path}")
            r.raise_for_status()
            st.last_error, st.last_ok = "", time.time()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            st.last_error = f"{type(exc).__name__}: {exc}"[:300]
            return None

    async def test(self, info: CtrlInfo) -> dict:
        data = await self.get_json(info, "/json/info")
        res = {"ok": data is not None, "info": data, "error": self.states[info.id].last_error, "issues": []}
        if data is not None:
            res["issues"] = segment_issues(info, await self.get_json(info, "/json/state"), data)
            self.states[info.id].warning = " ".join(res["issues"])
        return res

    async def presets(self, info: CtrlInfo) -> dict:
        data = await self.get_json(info, "/presets.json") or {}
        return {k: v.get("n", f"Preset {k}") for k, v in data.items() if k != "0" and isinstance(v, dict)}

    # ---------------------------------------------------------- Anzeige
    def probe(self, infos: list[CtrlInfo]):
        """Abfrage für die Startphase: True, sobald einer der Controller auf /json/info antwortet."""
        async def _up() -> bool:
            for info in infos:
                try:
                    r = await self.client.get(f"{info.url}/json/info", timeout=1.5)
                    if r.status_code == 200:
                        return True
                except Exception:  # noqa: BLE001
                    continue
            return False

        return _up

    async def wake(self, info: CtrlInfo | None) -> None:
        """Schaltet bei Bedarf die WiFi-Steckdose ein und wartet, bis der Controller antwortet (echte Nutzung, kein Ruhemodus)."""
        if not power.enabled:
            return
        if info is None:
            power.touch()
            return
        await power.ensure_on(self.probe([info]))

    def wake_background(self, infos: list[CtrlInfo]) -> None:
        """Steckdose einschalten, ohne zu warten (Seitenaufruf, Binäruhr); WLED wird im Hintergrund abgefragt."""
        if power.enabled and infos and not power.ready:
            power.start(self.probe(infos))
        elif power.enabled:
            power.touch()

    @property
    def starting(self) -> bool:
        return power.enabled and power.booting

    async def show(self, infos: dict[int, CtrlInfo], targets: list[LightTarget], duration: float | None = None, exclusive: bool = True) -> int:
        """Zeigt Ziele an. exclusive=True ersetzt bisherige Anzeigen auf den betroffenen Controllern.
        v0.38.13: Ist die Steckdose aus oder WLED startet noch, wird die Anzeige gesammelt und nach dem Start gesendet
        (letzter Zustand gewinnt) – der Aufruf wartet nicht."""
        if targets:  # v0.38.15: jede Anzeige bricht die Pause vor „Steckdose aus“ ab
            self.cancel_power_off()
            self.release_clock()  # v0.38.16: nächste Nutzung startet die angehaltene Uhr wieder
        self._token += 1
        token = self._token
        by_ctrl: dict[int, list[LightTarget]] = {}
        for t in targets:
            by_ctrl.setdefault(t.controller_id, []).append(t)
        by_ctrl = {cid: tgs for cid, tgs in by_ctrl.items() if cid in infos}
        if power.enabled and by_ctrl and not power.ready:
            for cid, tgs in by_ctrl.items():
                calls = [] if exclusive else self.pending.get(cid, [])
                self.pending[cid] = [*calls, (infos[cid], tgs, duration, token, exclusive)]
            power.start(self.probe([infos[c] for c in by_ctrl]))
            if self._flush_task is None or self._flush_task.done():
                self._flush_task = asyncio.get_running_loop().create_task(self._flush_after_boot())
            return token
        if power.enabled and by_ctrl:
            power.touch()
        await asyncio.gather(*(self._show_on(infos[cid], tgs, duration, token, exclusive) for cid, tgs in by_ctrl.items()))
        return token

    async def _flush_after_boot(self) -> None:
        """Nach der Startphase die gesammelten Anzeigen senden (auch wenn WLED nicht antwortet – dann mit Fehlermeldung)."""
        while power.booting and power._boot_task is not None:
            try:
                await asyncio.shield(power._boot_task)
            except Exception:  # noqa: BLE001
                break
        pending, self.pending = self.pending, {}
        for calls in pending.values():
            for info, tgs, duration, token, exclusive in calls:
                await self._show_on(info, tgs, duration, token, exclusive)

    async def _show_on(self, info: CtrlInfo, targets: list[LightTarget], duration: float | None, token: int, exclusive: bool) -> None:
        st = self.states.get(info.id)
        if st is None:
            st = self.states[info.id] = CtrlState(info)
        st.info = info
        if st.fading:  # v0.38.14: eine echte Anzeige bricht den Countdown sofort ab
            self._cancel_fade(st)
        if not st.highlights and not st.idle_active and st.saved_seg is None and st.saved_state is None and not st.capturing:
            # Zustand vor der ersten Anzeige: für „vorherigen Zustand“ ganz, sonst nur Effekt/Farbe des Segments; dabei Segment prüfen
            st.capturing = True
            try:
                state = await self.get_json(info, "/json/state")
                if state is not None:
                    if info.restore_mode == "previous" and st.saved_state is None:
                        st.saved_state = state
                    seg = next((x for x in state.get("seg") or [] if isinstance(x, dict) and x.get("id") == info.segment_id), None)
                    if seg is not None:
                        st.saved_seg = {k: seg[k] for k in ("fx", "col") if k in seg}
                    st.warning = " ".join(segment_issues(info, state))
                    if st.warning:
                        log.warning("WLED %s: %s", info.name, st.warning)
            finally:
                st.capturing = False
        if exclusive:
            st.highlights.clear()
        st.idle_active = False
        st.manual_off = False
        st.last_activity = time.monotonic()
        dur = duration if duration is not None else info.timeout_s
        start = time.monotonic()
        for tg in targets:
            tg.t0 = start
        st.highlights[token] = Highlight(targets, start + dur, token)
        await self._render(st)
        if st.task is None or st.task.done():
            st.task = asyncio.create_task(self._loop(st))

    async def _render(self, st: CtrlState) -> None:
        t = time.monotonic()
        tg = [x for h in st.highlights.values() for x in h.targets]
        await self.post_state(st.info, payload(st.info, frame(tg, t)))

    async def _loop(self, st: CtrlState) -> None:
        try:
            tick0, k = time.monotonic(), 0
            while st.highlights:
                k += 1  # feste Taktung relativ zum Start -> Blinkphasen werden nicht verschluckt
                await asyncio.sleep(max(0.0, tick0 + k / TICK_HZ - time.monotonic()))
                now = time.monotonic()
                expired = [k for k, h in st.highlights.items() if h.expires <= now]
                for k in expired:
                    del st.highlights[k]
                if not st.highlights:
                    await self._restore(st)
                    break
                animated = any(t.animated for h in st.highlights.values() for t in h.targets)
                if animated or expired:
                    await self._render(st)
        except asyncio.CancelledError:
            pass

    async def _restore(self, st: CtrlState) -> None:
        info = st.info
        st.last_activity = time.monotonic()
        # Effektwand erst nach der eingestellten Wartezeit (idle_tick), nur bei 0 Minuten sofort
        if info.idle_after_min <= 0 and not st.manual_off and await self._maybe_idle(st):
            return
        if info.restore_mode == "preset" and info.restore_preset:
            await self.post_state(info, {"ps": info.restore_preset})
        elif info.restore_mode == "previous" and st.saved_state:
            state = dict(st.saved_state)
            state.pop("seg", None)
            await self.post_state(info, {"seg": self._seg_back(st)})
            await self.post_state(info, state)
        else:
            await self.post_state(info, {"on": False, "seg": self._seg_back(st)})
        st.saved_state = None
        st.saved_seg = None

    @staticmethod
    def _seg_back(st: CtrlState) -> dict:
        """Segment wieder freigeben und Effekt/Farbe von vor der Anzeige zurücksetzen (sonst bliebe Effekt aus + schwarz)."""
        return {"id": st.info.segment_id, "frz": False, **(st.saved_seg or {})}

    def idle_allowed(self, info: CtrlInfo, now: datetime | None = None) -> bool:
        if info.idle_mode == "off" or self.paused_idle or self.presence is False:
            return False
        now = now or datetime.now()
        hm = now.strftime("%H:%M")
        a, b = info.idle_from, info.idle_to
        return (a <= hm < b) if a <= b else (hm >= a or hm < b)

    async def _maybe_idle(self, st: CtrlState) -> bool:
        info = st.info
        if not self.idle_allowed(info):
            return False
        if info.idle_mode == "preset" and info.idle_preset:
            st.idle_active = await self.post_state(info, {"ps": info.idle_preset, "bri": info.idle_brightness})
            return st.idle_active
        if info.idle_mode == "lowstock" and self.lowstock_provider:
            targets = await asyncio.to_thread(self.lowstock_provider, info.id)
            st.idle_active = await self.post_state(info, payload(info, frame(targets, 0), brightness=info.idle_brightness))
            return st.idle_active
        return False

    async def idle_tick(self, infos: dict[int, CtrlInfo]) -> None:
        """Periodisch aufgerufen: Ruhemodus nach Inaktivität starten bzw. außerhalb des Zeitfensters beenden."""
        now = time.monotonic()
        for info in infos.values():
            st = self.states.setdefault(info.id, CtrlState(info))
            st.info = info
            if st.highlights or st.manual_off:
                continue
            allowed = self.idle_allowed(info)
            if st.idle_active and not allowed:
                st.idle_active = False
                await self.post_state(info, {"on": False})
            elif not st.idle_active and allowed and now - st.last_activity >= info.idle_after_min * 60:
                await self._maybe_idle(st)

    async def set_paused(self, infos: dict[int, CtrlInfo], paused: bool) -> None:
        """Ruhemodus pausieren: laufenden Effekt sofort ausschalten."""
        self.paused_idle = paused
        if paused:
            for info in infos.values():
                st = self.states.get(info.id)
                if st is not None and st.idle_active and not st.highlights:
                    st.idle_active = False
                    await self.post_state(info, {"on": False})

    async def clear(self, infos: dict[int, CtrlInfo]) -> None:
        async def _one(info: CtrlInfo):
            st = self.states.setdefault(info.id, CtrlState(info))
            st.info = info
            st.highlights.clear()
            if st.task and not st.task.done():
                st.task.cancel()
            self._cancel_fade(st)  # v0.38.14: „Alle LEDs aus“ während des Countdowns = sofort aus
            # „Aus“ heißt aus: kein Effekt, kein Wiederherstellen – bis wieder etwas angezeigt wird
            st.manual_off = True
            st.idle_active = False
            st.saved_state = None
            st.last_activity = time.monotonic()
            self.hold_clock(st)  # v0.38.16: Binäruhr bis zur nächsten Nutzung bzw. zum nächsten Zeitfenster
            st.clock_shown = False
            if power.enabled and not power.ready:  # Steckdose aus bzw. WLED startet: nichts zu löschen, nichts senden
                st.saved_seg = None
                return
            await self.post_state(info, {"on": False, "seg": self._seg_back(st)})
            st.saved_seg = None

        self.pending.clear()  # v0.38.13: gesammelte Anzeigen verwerfen
        await asyncio.gather(*(_one(i) for i in infos.values()))

    async def count_through(self, info: CtrlInfo, step: int = 10) -> None:
        """Lauflicht: jede step-te LED weiß, Rest aus – hilft beim Zählen/Zuordnen."""
        await self.wake(info)
        ranges = [(i, i + 1, "FFFFFF" if i % step == 0 else "202020") for i in range(0, info.led_count)]
        await self.post_state(info, payload(info, ranges))

    # ---------------------------------------------------------- Binäruhr (v0.38.0)
    async def clock_tick(self, infos: dict[int, CtrlInfo], utc: datetime | None = None, now: float | None = None) -> int:
        """Ein Takt der Binäruhr für alle Controller mit Uhr. Sendet nur, wenn sich die Anzeige ändert
        (oder jemand anderes den Streifen verändert hat). Rückgabe: Zahl der gesendeten Befehle."""
        now = time.time() if now is None else now
        sent = 0
        for cid, cfg in self.clocks.items():
            info = infos.get(cid)
            if info is None:
                continue
            st = self.states.setdefault(cid, CtrlState(info))
            st.info = info
            if st.highlights or st.capturing:  # Fach-Anzeige hat Vorrang – danach vollständig neu
                st.clock_dirty = True
                continue
            if st.fading:  # v0.38.14: Countdown läuft – Uhr schweigt
                continue
            local = clk.local_now(self.clock_tz, utc)
            if st.clock_hold:  # v0.38.16: angehalten bis zur nächsten Nutzung oder zum nächsten Beginn des Zeitfensters
                if st.clock_hold_until is None:
                    st.clock_hold_until = clk.next_window_start(cfg, local)
                if local < st.clock_hold_until:
                    continue
                self.release_clock(cid)
            if st.idle_active or now < st.clock_pause_until or now < st.clock_retry:
                continue
            if power.enabled and not power.ready:
                # v0.38.13: Steckdose aus/unbekannt oder WLED startet: im aktiven Zeitfenster selbst einschalten
                # (nicht nach „Alle LEDs aus“), außerhalb nicht – und nichts senden, nichts als Fehler zählen
                if (not power.booting and cfg.get("enabled") and not st.manual_off and power.may_retry()
                        and clk.in_window(cfg, local.strftime("%H:%M"))):
                    self.wake_background([info])
                    st.clock_dirty = True
                elif power.boot_error and not power.booting:
                    st.clock_warning = f"Binäruhr: {power.boot_error}"
                continue
            if not cfg.get("enabled") or not clk.in_window(cfg, local.strftime("%H:%M")):
                # Uhr war an: einmal ausschalten – v0.38.14 mit Countdown, wenn eingeschaltet
                fcfg = self.fades.get(cid)
                if st.clock_shown and cfg.get("enabled") and fcfg and fcfg.get("enabled"):
                    st.clock_shown, st.clock_last = False, None
                    await self.fade_off({cid: info}, power_off=power.idle_due())
                    continue
                if st.clock_shown and await self.post_state(info, {"on": False, "seg": {"id": info.segment_id, "frz": False}}, clock=True):
                    st.clock_shown, st.clock_last = False, None
                    sent += 1
                continue
            if self.power_off_at is not None:  # v0.38.15: Uhr startet im Zeitfenster -> Steckdose bleibt an
                self.cancel_power_off()
            colors = clk.frame(cfg, local.hour, local.minute, local.second if cfg["seconds"] else 0)
            if not st.clock_dirty and st.clock_shown and tuple(colors) == st.clock_last:
                continue
            cmd = clk.command(cfg, info.segment_id, colors, full=st.clock_dirty or not st.clock_shown)
            if await self.post_state(info, cmd, clock=True):
                st.clock_last, st.clock_dirty, st.clock_shown = tuple(colors), False, True
                st.clock_fail, st.clock_retry, st.clock_warning = 0, 0.0, ""
                sent += 1
            else:  # WLED nicht überfluten: Pause mit wachsendem Abstand (5 s … 5 min)
                st.clock_fail += 1
                delay = min(300, 5 * 2 ** (st.clock_fail - 1))
                st.clock_retry = now + delay
                st.clock_dirty = True
                st.clock_warning = (f"Binäruhr: {st.clock_fail}× nicht erreichbar ({st.last_error}) – "
                                    f"nächster Versuch in {delay} s.")
        return sent

    # ---------------------------------------------------------- Abschalt-Animation (v0.38.14)
    def fading(self, cid: int | None = None) -> bool:
        if cid is not None:
            st = self.states.get(cid)
            return bool(st and st.fading)
        return any(st.fading for st in self.states.values()) or bool(self._fade_group and not self._fade_group.done())

    def fade_cfg(self, cid: int) -> dict:
        return self.fades.get(cid) or {**fade.DEFAULTS, "_color": "FFFFFF"}

    def fade_wanted(self, infos: dict[int, CtrlInfo]) -> list[int]:
        """Controller, deren Countdown beim automatischen Ausschalten laufen soll."""
        return [cid for cid in infos if self.fade_cfg(cid).get("enabled")]

    @staticmethod
    def _cancel_fade(st: CtrlState) -> None:
        if st.fade_task is not None and not st.fade_task.done():
            st.fade_task.cancel()
        st.fade_task = None

    def _stop_activity(self, st: CtrlState) -> None:
        """Alles andere beenden: Fach-Anzeigen, Ruhemodus-Effekt, gesammelte Anzeigen; Uhr zeichnet danach neu."""
        st.highlights.clear()
        if st.task and not st.task.done():
            st.task.cancel()
        self.pending.pop(st.info.id, None)
        st.idle_active = False
        st.saved_state = None
        st.clock_shown, st.clock_last, st.clock_dirty = False, None, True

    def _power_delay(self, cids: list[int], cfgs: dict[int, dict] | None, forced: bool, by_setting: bool) -> float | None:
        """Pause bis „Steckdose aus“: die längste eingestellte; None = Steckdose bleibt an.
        forced (Inaktivität, Uhr-Ende): ohne Einstellung sofort; by_setting (Knopf, „Alle LEDs aus“): nur mit Einstellung."""
        if not (forced or by_setting):
            return None
        vals = [((cfgs or {}).get(c) or self.fade_cfg(c)).get("power_off_s") for c in cids]
        vals = [v for v in vals if v is not None]
        if vals:
            return float(max(vals))
        return 0.0 if forced else None

    def cancel_power_off(self) -> bool:
        """v0.38.15: Pause vor „Steckdose aus“ abbrechen (Anzeige, Uhr-Start, Knopf „Anlassen“). True, wenn eine lief."""
        if self.power_off_at is None:
            return False
        self.power_off_at = None
        if self._fade_group is not None and not self._fade_group.done() and self._fade_group is not asyncio.current_task():
            self._fade_group.cancel()
        power.touch()  # Inaktivitäts-Timer beginnt neu
        return True

    def power_off_in(self) -> int | None:
        if self.power_off_at is None:
            return None
        return max(0, math.ceil(self.power_off_at - time.monotonic()))

    async def fade_off(self, infos: dict[int, CtrlInfo], power_off: bool = False, cfgs: dict[int, dict] | None = None,
                       power_by_setting: bool = False, hold_clock: bool | None = None) -> list[int]:
        """Countdown starten (im Hintergrund, nicht blockierend). power_off: danach Steckdose aus (Inaktivität, Uhr-Ende);
        power_by_setting: Steckdose aus nur, wenn „Steckdose aus nach … s“ eingestellt ist (Knopf, „Alle LEDs aus“).
        Vor dem Ausschalten wartet die eingestellte Pause. cfgs: abweichende Einstellung (Vorschau). Rückgabe: Controller-IDs."""
        self.cancel_power_off()
        tasks = []
        for cid, info in infos.items():
            st = self.states.setdefault(cid, CtrlState(info))
            st.info = info
            self._cancel_fade(st)
            self._stop_activity(st)
            if power_by_setting if hold_clock is None else hold_clock:  # v0.38.16: Knopf / „Alle LEDs aus“
                self.hold_clock(st)
            cfg = (cfgs or {}).get(cid) or self.fade_cfg(cid)
            st.fade_task = asyncio.get_running_loop().create_task(self._fade_run(st, cfg))
            tasks.append(st.fade_task)
        if tasks:
            delay = self._power_delay(list(infos), cfgs, power_off, power_by_setting)
            self._fade_group = asyncio.get_running_loop().create_task(self._fade_finish(tasks, delay))
        return list(infos)

    async def _fade_run(self, st: CtrlState, cfg: dict) -> bool:
        info = st.info
        n = max(0, info.led_count)
        color = cfg.get("_color") or "FFFFFF"
        ok = await self.post_state(info, fade.all_on(info.segment_id, n, color, info.brightness))
        if ok:
            step = fade.interval(cfg, n)
            for led in fade.order(n, cfg.get("direction", "down")):
                await self.fade_sleep(step)
                if not await self.post_state(info, fade.step_off(info.segment_id, led)):
                    ok = False  # WLED nicht mehr erreichbar: Rest überspringen
                    log.warning("WLED %s: Countdown abgebrochen (%s)", info.name, st.last_error)
                    break
        if ok:
            await self.post_state(info, {"on": False, "seg": self._seg_back(st)})
        st.saved_seg = None
        st.manual_off = True  # kein Ruhemodus-Effekt bis zur nächsten echten Anzeige
        st.last_activity = time.monotonic()
        st.clock_pause_until = (int(time.time() // 60) + 1) * 60
        return ok

    def _lit(self) -> bool:
        return any(st.highlights for st in self.states.values()) or bool(self.pending)

    async def _fade_finish(self, tasks: list[asyncio.Task], delay: float | None) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        if delay is None or not power.enabled:
            return
        if any(r is not True and not isinstance(r, bool) for r in results):  # abgebrochen (Anzeige, „Alle LEDs aus“)
            return
        if self._lit():
            return
        if delay > 0:  # v0.38.15: Pause nach der letzten LED – abbrechbar
            deadline = time.monotonic() + delay
            self.power_off_at = deadline
            try:
                await self.fade_sleep(delay)
            except asyncio.CancelledError:
                return
            if self.power_off_at != deadline or self._lit():  # inzwischen abgebrochen bzw. wieder benutzt
                return
        self.power_off_at = None
        ok, _ = await power.switch(False)
        if ok:
            for st in self.states.values():
                st.idle_active, st.saved_state = False, None

    async def all_off(self, infos: dict[int, CtrlInfo]) -> list[int]:
        """„Alle LEDs aus“: sofort – mit Countdown nur, wo „auch bei Alle LEDs aus“ eingestellt ist und noch keiner läuft."""
        slow = {cid: i for cid, i in infos.items() if self.fade_cfg(cid).get("on_all_off") and not self.fading(cid)}
        fast = {cid: i for cid, i in infos.items() if cid not in slow}
        if fast:
            await self.clear(fast)
        if slow:
            await self.fade_off(slow, power_by_setting=True)
        return list(slow)

    def clock_wants_power(self, utc: datetime | None = None) -> bool:
        """v0.38.13: Eine eingeschaltete Uhr ist gerade in ihrem Zeitfenster – die Steckdose soll dann nicht ausgehen."""
        local = clk.local_now(self.clock_tz, utc).strftime("%H:%M")
        return any(cfg.get("enabled") and clk.in_window(cfg, local) and not self.clock_held(cid)  # v0.38.16
                   for cid, cfg in self.clocks.items())

    # ---------------------------------------------------------- Uhr anhalten (v0.38.16)
    @staticmethod
    def hold_clock(st: CtrlState) -> None:
        st.clock_hold, st.clock_hold_until = True, None
        st.clock_shown, st.clock_last, st.clock_dirty = False, None, True

    def release_clock(self, cid: int | None = None) -> bool:
        """Uhr wieder starten (nächste Nutzung, nächstes Zeitfenster, Knopf). cid None = alle. True, wenn eine angehalten war."""
        hit = False
        for k, st in self.states.items():
            if (cid is None or k == cid) and st.clock_hold:
                st.clock_hold, st.clock_hold_until = False, None
                st.clock_pause_until, st.clock_dirty = 0.0, True
                hit = True
        return hit

    def clock_held(self, cid: int) -> bool:
        st = self.states.get(cid)
        return bool(st and st.clock_hold)

    def status(self) -> dict[int, dict]:
        starting = self.starting
        return {cid: {"error": "" if starting else st.last_error, "last_ok": st.last_ok, "active": len(st.highlights), "idle": st.idle_active,
                      "warning": st.warning, "last_cmd": st.last_cmd, "clock_warning": "" if starting else st.clock_warning,
                      "clock_shown": st.clock_shown, "starting": starting, "pending": len(self.pending.get(cid, [])),
                      "fading": st.fading, "power_off_in": self.power_off_in(), "clock_held": st.clock_hold}
                for cid, st in self.states.items()}


manager = WledManager()


def load_clocks(db: Session) -> None:
    """Uhr-Einstellungen und Zeitzone in den Manager übernehmen (Start und nach dem Speichern)."""
    from ..security import get_setting

    manager.clock_tz = get_setting(db, "app.timezone", clk.DEFAULT_TZ) or clk.DEFAULT_TZ
    out, fades = {}, {}
    search_color, search_level = purpose_colors(db)["suche"], purpose_levels(db)["suche"]
    for c in db.scalars(select(WledController).where(WledController.enabled.is_(True))):
        raw = get_setting(db, f"wled.clock.{c.id}")
        if raw:
            out[c.id] = clk.load(raw)
        fcfg = fade.load(get_setting(db, f"wled.fade.{c.id}"))  # v0.38.14
        fades[c.id] = {**fcfg, "_color": fade.resolve_color(fcfg, search_color, search_level)}
    manager.clocks = out
    manager.fades = fades


def controller_infos(db: Session) -> dict[int, CtrlInfo]:
    return {c.id: CtrlInfo.of(c) for c in db.scalars(select(WledController).where(WledController.enabled.is_(True)))}


def targets_for_locations(db: Session, locations: list[Location], palette: list[str] | None = None) -> list[LightTarget]:
    out: list[LightTarget] = []
    for i, loc in enumerate(locations):
        color = palette[i % len(palette)] if palette else None
        out += resolve_targets(db, loc, color)
    return out


MULTI_PALETTE = ["00FF40", "0080FF", "FF8000", "FF00C0", "FFFF00", "00FFFF", "FF2020", "A040FF"]


def lowstock_targets(db: Session, controller_id: int) -> list[LightTarget]:
    from ..models import Item, StockLot

    out = []
    lots = db.scalars(select(StockLot).join(Item).where(StockLot.location_id.is_not(None))).all()
    seen = set()
    for lot in lots:
        if lot.item.below_min and lot.location_id not in seen:
            seen.add(lot.location_id)
            for t in resolve_targets(db, lot.location, "FF0000"):
                if t.controller_id == controller_id:
                    t.blink, t.pulse = 0, False
                    out.append(t)
    return out


def lights_for_furniture(db: Session, furniture: Location) -> list[LocationLight]:
    ids = [c.id for c in furniture.children]
    return list(db.scalars(select(LocationLight).where(LocationLight.location_id.in_(ids))))
