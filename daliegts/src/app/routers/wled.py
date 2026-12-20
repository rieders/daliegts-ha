"""WLED-Controller verwalten, testen, LED-Mapping für ganze Lagermöbel."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Location, LocationLight, Setting, WledController
from ..security import get_setting, require, set_setting
from ..services import audit
from ..services import power as power_svc
from ..services import locations as locsvc
from ..services import wled_clock as clk
from ..services import wled_fade as fade
from ..services import wled_schedule as schedule
from ..services.wled import PURPOSES, CtrlInfo, LightTarget, clean_color, controller_infos, load_clocks, load_schedule, manager, purpose_colors, purpose_levels
from ..web import back, flash, redirect, render

router = APIRouter()

FIELDS_INT = ("port", "led_count", "segment_id", "brightness", "timeout_s", "idle_after_min", "idle_brightness")
LIMITS = {"port": (1, 65535), "led_count": (1, 5000), "segment_id": (0, 31), "brightness": (1, 255), "timeout_s": (1, 600),
          "idle_after_min": (0, 1440), "idle_brightness": (1, 255)}


def _ctrl(db: Session, cid: int) -> WledController:
    c = db.get(WledController, cid)
    if c is None:
        from fastapi import HTTPException

        raise HTTPException(404, "Controller nicht gefunden")
    return c


def _status_vars(db: Session) -> dict:
    return {"ov": manager.overview(controller_infos(db)), "presence": manager.presence}


@router.get("/wled/statusleiste")
async def status_bar(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.18: Statusleiste und „Jetzt: …“-Zeilen (alle 5 s von der WLED-Seite geholt, solange sie sichtbar ist)."""
    await manager.refresh(controller_infos(db))
    return render(request, "partials/wled_status.html", {**_status_vars(db), "oob": True})


@router.get("/wled/protokoll")
def event_log(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    from datetime import UTC, datetime

    from ..services.wled_events import events

    rows = [{**e, "time": f"{clk.local_now(manager.clock_tz, datetime.fromtimestamp(e['at'], UTC)):%d.%m. %H:%M:%S}"} for e in events.list()]
    return render(request, "partials/wled_events.html", {"rows": rows})


@router.get("/wled")
def page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    ctrls = list(db.scalars(select(WledController).order_by(WledController.name)))
    counts = {c.id: len(list(db.scalars(select(LocationLight.id).where(LocationLight.controller_id == c.id)))) for c in ctrls}
    pcfg = power_svc.load(db)
    load_clocks(db)
    plans = {c.id: load_schedule(db, c) for c in ctrls}
    clocks = {c.id: {**clk.load(get_setting(db, f"wled.clock.{c.id}")), "from": plans[c.id][0]["from"], "to": plans[c.id][0]["to"]} for c in ctrls}
    fades = {c.id: fade.load(get_setting(db, f"wled.fade.{c.id}")) for c in ctrls}
    return render(request, "wled.html", {"ctrls": ctrls, "status": manager.status(), "counts": counts, "fades": fades,
                                         "fade_dirs": fade.DIRECTIONS,
                                         "purposes": PURPOSES, "pcolors": purpose_colors(db), "plevels": purpose_levels(db), "clocks": clocks,
                                         "clock_hint": {c.id: clock_suggestion(db, c.id) for c in ctrls},
                                         "clock_tz": get_setting(db, "app.timezone", clk.DEFAULT_TZ),
                                         "paused": manager.paused_idle, **_status_vars(db),
                                         "plans": {k: v[0] for k, v in plans.items()}, "plan_notes": {k: v[1] for k, v in plans.items()},
                                         "idle_actions": schedule.IDLE_ACTIONS, "outside_actions": schedule.OUTSIDE,
                                         "pcfg": power_svc.public(pcfg), "pkinds": power_svc.KINDS, "pstatus": power_svc.power.status()})


def clock_suggestion(db: Session, cid: int) -> dict:
    """Vorschlag für den Uhrbereich: die obere Leiste ab der zweiten waagerechten Kantenleiste dieses Controllers
    (bei der Lagerwand „Arbeitsplatz“: LED 12, über den Magazinen rechts vom 17er) – sonst LED 12."""
    from ..services import edges as edgesvc

    tops = []
    for w in db.scalars(select(Location).where(Location.layout.is_not(None))):
        if not (w.layout or {}).get("edges"):
            continue
        for e in edgesvc.edge_data(w):
            if e.get("controller_id") == cid and e.get("axis") == "cols" and e.get("side", "top") == "top" and e.get("count"):
                tops.append((e["start"], e["end"], w.name))
    tops.sort()
    if len(tops) >= 2:
        return {"start": tops[1][0], "end": tops[-1][1], "text": f"obere Leiste ab LED {tops[1][0]} ({tops[-1][2]})"}
    if tops:
        return {"start": tops[0][0], "end": tops[0][1], "text": f"obere Leiste ab LED {tops[0][0]} ({tops[0][2]})"}
    return {"start": 12, "end": None, "text": "LED 12"}


def _pct_ok(v) -> bool:
    try:
        return 1 <= float(str(v).replace(",", ".").replace("%", "").strip()) <= 100
    except ValueError:
        return False


@router.post("/wled/farben")
async def colors_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """v0.38.0: Leuchtfarbe je Anlass – gilt für alle Controller."""
    f = await request.form()
    bad = [PURPOSES[k][0] for k in PURPOSES if f.get(k) and clean_color(f.get(k)) is None]
    if bad:
        flash(request, "Keine gültige Farbe für: " + ", ".join(bad) + " – nichts gespeichert.", "err")
        return redirect("/wled")
    bad = [PURPOSES[k][0] for k in PURPOSES if str(f.get(f"{k}_bri") or "").strip() and not _pct_ok(f.get(f"{k}_bri"))]
    if bad:
        flash(request, "Helligkeit muss 1–100 % sein für: " + ", ".join(bad) + " – nichts gespeichert.", "err")
        return redirect("/wled")
    cols = {k: clean_color(f.get(k), PURPOSES[k][1]) for k in PURPOSES}
    levels = {k: clk.clean_percent(f.get(f"{k}_bri"), 100) for k in PURPOSES}  # v0.38.12: Helligkeit je Anlass
    set_setting(db, "wled.colors", cols)
    set_setting(db, "wled.brightness", levels)
    audit.log(db, ctx.user_id, "update", "wled", None, "Farben je Anlass: " + ", ".join(f"{PURPOSES[k][0]} #{v} {levels[k]} %" for k, v in cols.items()))
    db.commit()
    load_clocks(db)  # v0.38.14: Countdown-Farbe folgt „Suchen“
    flash(request, "Farben je Anlass gespeichert.")
    return redirect("/wled")


@router.post("/wled/{cid}/uhr")
async def clock_save(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """v0.38.0: Binäruhr je Controller. Antwort JSON – bei einer Ablehnung bleibt das Formular stehen, nichts wird gespeichert."""
    c = _ctrl(db, cid)
    body = await request.json()
    try:
        cfg = clk.clean(body, c.led_count)
    except ValueError as exc:
        return {"ok": False, "error": f"{exc} Nichts gespeichert."}
    set_setting(db, f"wled.clock.{c.id}", cfg)
    tz = str(body.get("tz") or "").strip()
    if tz and not clk.known_tz(tz):
        return {"ok": False, "error": f"Unbekannte Zeitzone „{tz}“ (z. B. Europe/Berlin). Nichts gespeichert."}
    if tz:
        set_setting(db, "app.timezone", tz)
    audit.log(db, ctx.user_id, "update", "wled", c.id, f"Binäruhr {c.name}: {'an' if cfg['enabled'] else 'aus'}, {clk.FORMATS[cfg['format']]}, "
                                                        f"LED {cfg['start']}–{cfg['start'] + clk.needed(cfg['format'], cfg['seconds']) - 1}")
    db.commit()
    load_clocks(db)
    if c.id in manager.states:
        manager.states[c.id].clock_dirty = True
    return {"ok": True, "cfg": cfg, "legend": clk.legend(cfg), "needed": clk.needed(cfg["format"], cfg["seconds"])}


@router.post("/wled/strom/speichern")
async def power_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    f = dict(await request.form())
    cfg = power_svc.save(db, f)
    power_svc.power.configure(cfg)
    audit.log(db, ctx.user_id, "update", "wled", None, "Steckdosen-Steuerung gespeichert")
    db.commit()
    load_clocks(db)  # ein noch nicht gespeicherter Zeitplan hängt von der Steckdose ab
    flash(request, "Steckdosen-Steuerung gespeichert." + (" Sie ist eingeschaltet." if cfg["enabled"] else " Sie ist ausgeschaltet."))
    return redirect("/wled")


@router.post("/wled/strom/{action}")
async def power_test(action: str, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    if action not in ("an", "aus"):
        raise HTTPException(404, "Unbekannte Aktion")
    saved = power_svc.power.cfg
    f = await request.form()
    if f.get("kind"):  # Test mit den Werten aus dem Formular, auch ungespeichert
        old = power_svc.load(db)
        cfg = power_svc.clean({**f})
        for k in power_svc.SECRET_KEYS:
            cfg[k] = cfg[k] or old.get(k, "")
        power_svc.power.cfg = {**cfg, "enabled": True}
    ok, err = await power_svc.power.switch(action == "an", "Testen")
    power_svc.power.cfg = saved
    if ok and action == "aus":  # v0.38.18: sonst würde die Uhr sie in der Betriebszeit sofort wieder einschalten
        manager.power_went_off()
        for st in manager.states.values():
            manager.hold_clock(st)
    flash(request, f"Steckdose {'eingeschaltet' if action == 'an' else 'ausgeschaltet'}." if ok else f"Schalten fehlgeschlagen: {err}", "ok" if ok else "err")
    return redirect("/wled")


@router.post("/wled/steckdose/{action}")
async def plug_button(action: str, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.18: Knöpfe „Steckdose an/aus“ in der Statusleiste."""
    if action not in ("an", "aus"):
        raise HTTPException(404, "Unbekannte Aktion")
    if not power_svc.power.enabled:
        flash(request, "Es ist keine Steckdose eingerichtet.", "err")
        return back(request, "/wled")
    ok, err = await manager.plug(controller_infos(db), action == "an")
    flash(request, (power_svc.STARTING_TEXT if action == "an" else "Steckdose ausgeschaltet.") if ok else f"Schalten fehlgeschlagen: {err}", "ok" if ok else "err")
    return back(request, "/wled")


@router.post("/wled/{cid}/zeitplan")
async def schedule_save(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """v0.38.18: „Zeitplan & Ausschalten“ – Betriebszeit und Wartezeit für Binäruhr, Ruhemodus und Steckdose gemeinsam."""
    c = _ctrl(db, cid)
    f = await request.form()
    try:
        cfg = schedule.clean({k: f.get(k) for k in schedule.DEFAULTS})
        if "effect" in (cfg["idle_action"], cfg["outside"]) and c.idle_mode == "off":
            raise ValueError("Für „Ruhemodus-Effekt“ bitte zuerst beim Controller unter „Ruhemodus“ einen Effekt auswählen.")
        if cfg["idle_action"] == "clock" and not get_setting(db, f"wled.clock.{c.id}"):
            raise ValueError("Für „Binäruhr“ bitte zuerst die Uhr unter „⏰ Binäruhr“ einrichten und speichern.")
    except ValueError as exc:
        flash(request, f"{exc} Nichts gespeichert.", "err")
        return redirect("/wled")
    set_setting(db, f"wled.schedule.{c.id}", cfg)
    audit.log(db, ctx.user_id, "update", "wled", c.id, f"Zeitplan {c.name}: {cfg['from']}–{cfg['to']}, nach {cfg['idle_after_min']} min "
                                                        f"{schedule.IDLE_ACTIONS[cfg['idle_action']]}, außerhalb {schedule.OUTSIDE[cfg['outside']]}")
    db.commit()
    load_clocks(db)
    flash(request, f"Zeitplan für „{c.name}“ gespeichert.")
    return redirect("/wled")


@router.post("/wled/speichern")
async def save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    f = await request.form()
    cid = int(f.get("id") or 0)
    c = db.get(WledController, cid) if cid else WledController(name="", host="")
    if not cid:
        from ..services import license as lic

        if not lic.has(db, "wled_multi") and db.query(WledController).count() >= lic.FREE_WLED_CONTROLLERS:
            flash(request, f"Die Grundversion unterstützt {lic.FREE_WLED_CONTROLLERS} WLED-Controller. Weitere Controller gibt es mit DaLiegt’s Pro "
                           "(Verwaltung › Lizenz).", "err")
            return redirect("/wled")
        db.add(c)
    c.name = f.get("name", "WLED").strip()
    c.host = f.get("host", "").strip()
    for k in FIELDS_INT:
        if f.get(k) not in (None, ""):
            lo, hi = LIMITS[k]
            try:
                setattr(c, k, max(lo, min(int(f[k]), hi)))
            except ValueError:
                pass
    c.color = clean_color(f.get("color"), "00FF40")
    c.restore_mode = f.get("restore_mode", "off")
    c.restore_preset = int(f["restore_preset"]) if f.get("restore_preset") else None
    c.idle_mode = f.get("idle_mode", "off")
    c.idle_preset = int(f["idle_preset"]) if f.get("idle_preset") else None
    c.idle_from = f.get("idle_from") or c.idle_from or "07:00"  # v0.38.18: steht jetzt im Zeitplan; alte Werte bleiben für die Übernahme
    c.idle_to = f.get("idle_to") or c.idle_to or "22:00"
    c.enabled = bool(f.get("enabled"))
    db.flush()
    audit.log(db, ctx.user_id, "update" if cid else "create", "wled", c.id, f"WLED-Controller {c.name}")
    db.commit()
    load_clocks(db)
    flash(request, "Controller gespeichert.")
    return redirect("/wled")


@router.post("/wled/{cid}/loeschen")
def delete(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 4))):
    c = _ctrl(db, cid)
    db.delete(c)
    if row := db.get(Setting, f"wled.schedule.{cid}"):
        db.delete(row)
    db.commit()
    return redirect("/wled")


@router.post("/wled/{cid}/test")
async def test(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    c = _ctrl(db, cid)
    res = await manager.test(CtrlInfo.of(c))
    if res["ok"]:
        info = res["info"] or {}
        flash(request, f"Verbunden: {info.get('name', '')} – WLED {info.get('ver', '?')}, {info.get('leds', {}).get('count', '?')} LEDs.")
        for issue in res.get("issues") or []:
            flash(request, issue, "err")
    else:
        flash(request, f"Nicht erreichbar: {res['error']}", "err")
    return redirect("/wled")


@router.post("/wled/{cid}/durchzaehlen")
async def count_through(cid: int, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    await manager.count_through(CtrlInfo.of(_ctrl(db, cid)))
    return {"ok": True}


@router.post("/wled/{cid}/bereich")
async def show_range(cid: int, start: int = Form(...), count: int = Form(1), db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """Zeigt einen LED-Bereich an (für den Raster-Editor: Start-LED justieren)."""
    c = _ctrl(db, cid)
    start, count = max(0, start), max(1, min(count, 200))
    await manager.show({c.id: CtrlInfo.of(c)}, [LightTarget(c.id, start, count, c.color)], 20)
    return {"ok": True}


# ------------------------------------------------------------------ Einmessen von LED-Ketten (v0.21)
CHECK_COLORS = ["FF3030", "30C030", "3070FF", "FFB000", "C040FF", "00C8C8", "FF6AA0", "FFFFFF"]


async def _json_body(request: Request) -> dict:
    if request.headers.get("x-lagerwerk") != "1":
        raise HTTPException(403, "Header X-Lagerwerk: 1 fehlt.")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON erwartet")
    if not isinstance(body, dict):
        raise HTTPException(400, "JSON-Objekt erwartet")
    return body


def _int(v, lo: int, hi: int, default: int = 0) -> int:
    try:
        return max(lo, min(int(v), hi))
    except (TypeError, ValueError):
        return default


@router.post("/wled/{cid}/einmessen")
async def calibrate_show(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """Einmess-Assistent: die erste LED des nächsten Abschnitts pulsiert grün (davor liegende Abschnitte dunkel blau als Orientierung).
    {"pos": 42, "n": 2, "done": [[0, 12], [12, 16]]}  –  {"aus": true} schaltet den Controller aus."""
    c = _ctrl(db, cid)
    body = await _json_body(request)
    info = CtrlInfo.of(c)
    if body.get("aus"):
        await manager.clear({c.id: info})
        return {"ok": True}
    pos = _int(body.get("pos"), 0, max(0, c.led_count - 1))
    n = _int(body.get("n"), 1, 10, 2)
    targets = []
    for rng in (body.get("done") or [])[:64]:  # bereits zugeordnete Module schwach anzeigen
        if isinstance(rng, list) and len(rng) == 2:
            s, cnt = _int(rng[0], 0, c.led_count), _int(rng[1], 0, 2000)
            if cnt and s < pos:
                targets.append(LightTarget(c.id, s, min(cnt, pos - s), "000C30"))
    if pos >= c.led_count:
        return {"ok": False, "error": f"LED {pos} gibt es nicht – der Controller hat {c.led_count} LEDs."}
    targets.append(LightTarget(c.id, pos, min(n, c.led_count - pos), "00FF40", pulse=True))
    await manager.show({c.id: info}, targets, 180)
    return {"ok": True, "pos": pos, "led_count": c.led_count}


@router.post("/wled/{cid}/kette-pruefen")
async def chain_check(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """Nach dem Einmessen: jedes Modul der Kette leuchtet komplett in einer eigenen Farbe (Reihenfolge wie in der Liste)."""
    c = _ctrl(db, cid)
    body = await _json_body(request)
    targets = []
    for i, rng in enumerate((body.get("ranges") or [])[:64]):
        if isinstance(rng, list) and len(rng) == 2:
            s, cnt = _int(rng[0], 0, c.led_count - 1), _int(rng[1], 1, 2000, 1)
            targets.append(LightTarget(c.id, s, min(cnt, c.led_count - s), CHECK_COLORS[i % len(CHECK_COLORS)]))
    if targets:
        await manager.show({c.id: CtrlInfo.of(c)}, targets, 20)
    return {"ok": True, "colors": CHECK_COLORS}


@router.post("/wled/{cid}/ruhe-test")
async def idle_test(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """Effekt (Preset) sofort starten, ohne Zeitfenster und Wartezeit – zum Ausprobieren."""
    if request.headers.get("x-lagerwerk") != "1":
        raise HTTPException(403, "Header X-Lagerwerk: 1 fehlt.")
    c = _ctrl(db, cid)
    body = await request.json()
    try:
        preset = int(body.get("preset") or c.idle_preset or 0)
        bri = max(1, min(int(body.get("bri") or c.idle_brightness or 40), 255))
    except (TypeError, ValueError):
        raise HTTPException(400, "Preset-Nummer fehlt.")
    if preset <= 0:
        raise HTTPException(400, "Bitte eine Preset-Nummer eintragen.")
    await manager.wake(CtrlInfo.of(c))
    ok = await manager.post_state(CtrlInfo.of(c), {"ps": preset, "bri": bri})
    return {"ok": bool(ok)}


@router.get("/wled/{cid}/presets")
async def presets(cid: int, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    return await manager.presets(CtrlInfo.of(_ctrl(db, cid)))


def _fade_form(f) -> dict:
    raw = {k: f.get(k) for k in ("step_s", "total_s", "direction", "color", "bri")}
    if "power_off_s" in f:  # v0.38.15: leeres Feld = Steckdose bleibt an; fehlt es ganz, gilt der Standard
        raw["power_off_s"] = f.get("power_off_s")
    raw["enabled"] = bool(f.get("enabled"))
    raw["on_all_off"] = bool(f.get("on_all_off"))
    if f.get("use_search_color"):
        raw["color"] = ""
    if f.get("use_search_bri"):  # v0.38.17: Helligkeit wie „Suchen“
        raw["bri"] = 0
    return fade.clean(raw)


@router.post("/wled/{cid}/ausschalten")
async def fade_save(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """v0.38.14: Abschalt-Animation je Controller speichern – oder mit „Countdown testen“ (test=1) ungespeichert vorführen."""
    c = _ctrl(db, cid)
    f = await request.form()
    try:
        cfg = _fade_form(f)
    except ValueError as exc:
        flash(request, f"{exc} Nichts gespeichert.", "err")
        return redirect("/wled")
    if f.get("test"):
        info = controller_infos(db).get(c.id)
        if info is None:
            flash(request, "Controller ist deaktiviert.", "err")
            return redirect("/wled")
        lv = purpose_levels(db)["suche"]
        await manager.fade_off({c.id: info}, cfgs={c.id: {**cfg, "_color": fade.resolve_color(cfg, purpose_colors(db)["suche"], lv)}})
        flash(request, f"Countdown läuft: {c.led_count} LEDs, ca. {round(fade.interval(cfg, c.led_count) * c.led_count)} s (nicht gespeichert).")
        return redirect("/wled")
    set_setting(db, f"wled.fade.{c.id}", cfg)
    audit.log(db, ctx.user_id, "update", "wled", c.id, f"Ausschalten {c.name}: {'Countdown' if cfg['enabled'] else 'sofort'}, "
                                                        f"{fade.DIRECTIONS[cfg['direction']]}, "
                                                        + (f"Gesamtdauer {cfg['total_s']} s" if cfg["total_s"] else f"Takt {cfg['step_s']} s"))
    db.commit()
    load_clocks(db)
    flash(request, f"Ausschalten für „{c.name}“ gespeichert.")
    return redirect("/wled")


@router.post("/wled/langsam-aus")
async def slow_off(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.14: „Langsam ausschalten“ – Countdown auf allen Controllern; v0.38.15: danach Steckdose aus nach der Pause."""
    infos = controller_infos(db)
    await manager.fade_off(infos, power_by_setting=True)
    if request.headers.get("hx-request"):
        return {"ok": True}
    flash(request, "LEDs zählen herunter …")
    return back(request, "/wled")


@router.post("/wled/{cid}/uhr-starten")
async def clock_resume(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.16: angehaltene Binäruhr sofort wieder starten."""
    c = _ctrl(db, cid)
    if manager.release_clock(c.id, why="Knopf"):
        flash(request, f"Binäruhr „{c.name}“ läuft wieder.")
    if request.headers.get("hx-request"):
        return {"ok": True}
    return back(request, "/wled")


@router.post("/wled/{cid}/uhr-pausieren")
async def clock_pause(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    """v0.38.18: Binäruhr anhalten, bis zur nächsten Nutzung bzw. zum nächsten Beginn der Betriebszeit."""
    c = _ctrl(db, cid)
    await manager.pause_clock(CtrlInfo.of(c))
    flash(request, f"Binäruhr „{c.name}“ pausiert.")
    return back(request, "/wled")


@router.post("/wled/anlassen")
async def keep_power(request: Request, ctx=Depends(require("wled_show", 1))):
    """v0.38.15: Pause vor „Steckdose aus“ abbrechen – die Steckdose bleibt an."""
    if manager.keep_on():
        flash(request, "Steckdose bleibt an.")
    if request.headers.get("hx-request"):
        return {"ok": True}
    return back(request, "/wled")


@router.post("/wled/aus")
async def all_off(request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_show", 1))):
    await manager.all_off(controller_infos(db))
    if request.headers.get("hx-request"):
        return {"ok": True}
    return back(request, "/wled")


@router.post("/wled/ruhemodus")
async def idle_toggle(request: Request, paused: int = Form(0), db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    from ..security import set_setting

    set_setting(db, "wled.idle_paused", bool(paused))
    db.commit()
    await manager.set_paused(controller_infos(db), bool(paused))
    flash(request, "Ruhemodus pausiert – die Effektwand bleibt aus, bis du ihn fortsetzt." if paused else "Ruhemodus läuft wieder.")
    return back(request, "/wled")


@router.post("/orte/{loc_id}/led-mapping")
async def map_furniture(loc_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("wled_config", 2))):
    """LED-Zuordnung für ein bestehendes Möbel neu berechnen (Wand-Assistent)."""
    from .locations import _spec_from_form

    furniture = db.get(Location, loc_id)
    f = await request.form()
    spec = _spec_from_form(f)
    if furniture is None or not spec.controller_id or db.get(WledController, spec.controller_id) is None:
        flash(request, "Möbel oder Controller nicht gefunden.", "err")
        return redirect(f"/orte/{loc_id}")
    spec.rows, spec.cols = furniture.grid_rows or spec.rows, furniture.grid_cols or spec.cols
    cells = [c for c in furniture.children if c.grid_row]
    spec.merges = [(c.grid_row, c.grid_col, c.grid_rowspan, c.grid_colspan) for c in cells if c.grid_rowspan > 1 or c.grid_colspan > 1]
    mapping = locsvc.led_mapping(spec, [{"row": c.grid_row, "col": c.grid_col, "rowspan": c.grid_rowspan, "colspan": c.grid_colspan} for c in cells])
    n = kept = 0
    for c in cells:
        for lt in list(c.lights):
            if lt.controller_id == spec.controller_id and not lt.manual:
                db.delete(lt)
        if any(lt.manual and lt.controller_id == spec.controller_id for lt in c.lights):
            kept += 1
            continue  # von Hand gesetzt (Ortsseite) – bleibt und ersetzt die berechneten LEDs
        if (c.grid_row, c.grid_col) in mapping:
            s, cnt = mapping[(c.grid_row, c.grid_col)]
            db.add(LocationLight(location_id=c.id, controller_id=spec.controller_id, led_start=s, led_count=cnt))
            n += 1
    furniture.light_mode = f.get("light_mode", furniture.light_mode)
    furniture.led_spec = {k: getattr(spec, k) for k in ("leds_per_cell", "led_gap", "led_row_gap", "serpentine", "led_start_corner", "led_direction")}
    audit.log(db, ctx.user_id, "update", "location", furniture.id, f"LED-Mapping für {n} Fächer neu berechnet, {kept} mit Handzuordnung beibehalten")
    db.commit()
    flash(request, f"LED-Zuordnung für {n} Fächer gesetzt" + (f", {kept} mit Handzuordnung beibehalten" if kept else "") + ". Tipp: einzelne Fächer im Raster antippen und mit +/− justieren.")
    return redirect(f"/orte/{loc_id}")
