"""Ablauf-Mitteilungen über Home Assistant (v0.38.32).

* Einmal täglich zur eingestellten Uhrzeit EINE Sammelmeldung, nur wenn etwas neu fällig ist. Fällig ist ein Bestand, sobald er eine
  Vorlauf-Stufe erreicht (z. B. 7, 3, 1 Tage, am Tag selbst, abgelaufen); jede Stufe meldet sich nur einmal, auch wenn HA einen Tag weg war.
* Die Knöpfe gelten dem dringendsten Artikel (steht im Knopf). Danach wird die Meldung mit dem nächsten ersetzt (gleicher „tag“).
* Knopfdrücke kommen als Ereignis „mobile_app_notification_action“ über den Websocket von Home Assistant.
* Sensoren werden per REST gesetzt (Zustand + Attribute) und nach einem HA-Neustart spätestens nach 5 Minuten erneuert.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from .. import db as dbmod
from ..models import StockLot
from ..security import get_setting, set_setting
from . import audit, food, ha

log = logging.getLogger("lagerwerk.vorraete")

STATE = "food.state"  # {"notified": {lot: [datum, stufe]}, "sent": "2026-12-29", "message": [lot, …], "error": ""}
TAG = "daliegts-mhd"
PREFIX = "DALIEGTS_"
EVENT = "mobile_app_notification_action"
IDEA = "sensor.rezeptbuch_rezeptvorschlag_heute"
SOON, EXPIRED = "sensor.daliegts_mhd_bald_faellig", "sensor.daliegts_mhd_abgelaufen"


def state(db: Session) -> dict:
    return {"notified": {}, "sent": "", "message": [], "error": "", **(get_setting(db, STATE, {}) or {})}


def due(db: Session, today: date | None = None) -> list[dict]:
    seen = state(db)["notified"]
    return [r for r in food.rows(db, today, only_due=True) if seen.get(str(r["id"])) != [r["expiry"].isoformat(), r["stage"]]]


def message(rows: list[dict], slug: str = "") -> dict:
    def line(r):
        return f"• {r['name']} ({r['amount']}): {food.days_text(r['days'])}" + (f" – {r['location'].split(' / ')[-1]}" if r["location"] else "")

    n, first = len(rows), rows[0]
    title = f"🥫 {first['name']}: {food.days_text(first['days'])}" if n == 1 else f"🥫 {n} Lebensmittel laufen bald ab"
    if n > 1 and all(r["days"] < 0 for r in rows):
        title = f"🥫 {n} Lebensmittel sind abgelaufen"
    short = first["name"] if len(first["name"]) <= 18 else first["name"][:17] + "…"
    of = "" if n == 1 else f": {short}"
    data = {"tag": TAG, "group": TAG, "actions": [
        {"action": f"{PREFIX}USED_{first['id']}", "title": f"Verbraucht{of}"}, {"action": f"{PREFIX}FROZEN_{first['id']}", "title": f"Eingefroren{of}"},
        {"action": f"{PREFIX}LATER", "title": "Später erinnern"}]}
    if slug:
        data["clickAction"] = data["url"] = f"/{slug}/vorraete/ablauf"  # Android bzw. iOS
    body = "\n".join(line(r) for r in rows[:10]) + (f"\n… und {n - 10} weitere" if n > 10 else "")
    return {"title": title, "message": body, "data": data}


_SLUG = {"v": "", "t": 0.0}


async def slug() -> str:
    """Eigener App-Name im Supervisor (z. B. 6c196de3_daliegts), für Links in Mitteilungen."""
    import os

    if not os.environ.get("SUPERVISOR_TOKEN"):
        return ""
    if not _SLUG["v"]:
        try:
            d = await ha.request({"base": "http://supervisor", "token": os.environ["SUPERVISOR_TOKEN"]}, "GET", "/addons/self/info")
            _SLUG["v"] = str(((d or {}).get("data") or {}).get("slug") or "")
        except (ha.HaError, AttributeError) as e:
            log.info("App-Name nicht abrufbar: %s", e)
    return _SLUG["v"]


async def cooking_idea(c: dict) -> str:
    """„Rezeptvorschlag heute“ aus dem Rezeptbuch (v0.38.33), wenn es dort einen gibt, der bald Ablaufendes verbraucht."""
    try:
        s = await ha.request(c, "GET", f"/states/{IDEA}")
    except ha.HaError:
        return ""
    title = str((s or {}).get("state") or "") if isinstance(s, dict) else ""
    return "" if title.lower() in ("", "unknown", "unavailable", "none") else title[:120]


async def clear(db: Session) -> None:
    for t in food.config(db)["targets"]:
        await ha.call(ha.need(db), "notify", t, {"message": "clear_notification", "data": {"tag": TAG}})


async def notify(db: Session, rows: list[dict], quiet: bool = False) -> tuple[int, str]:
    """An alle gewählten Empfänger. quiet: angezeigte Mitteilung ohne Ton ersetzen. -> (erreicht, Fehler)"""
    c = ha.need(db)
    ok, err = 0, ""
    msg = message(rows, await slug())
    if quiet:
        msg["data"]["alert_once"] = True
    if idea := await cooking_idea(c):
        msg["message"] += f"\n🍳 Kochidee: {idea}"
    for t in food.config(db)["targets"]:
        try:
            await ha.call(c, "notify", t, msg)
            ok += 1
        except ha.HaError as e:
            err = f"{t}: {e}"
            log.warning("Ablauf-Mitteilung %s", err)
    return ok, err


async def daily(db: Session, now: datetime | None = None, force: bool = False) -> str:
    """Minütlich aufgerufen. -> sent | nothing | wait | off | error"""
    now = now or datetime.now()
    cfg, st = food.config(db), state(db)
    if not cfg["targets"]:
        return "off"
    if not force and (st["sent"] == now.date().isoformat() or now.strftime("%H:%M") < cfg["time"]):
        return "wait"
    rows = due(db, now.date())
    if not rows:
        st["sent"] = now.date().isoformat()
        set_setting(db, STATE, st)
        db.commit()
        return "nothing"
    try:
        ok, err = await notify(db, rows)
    except ha.HaError as e:
        ok, err = 0, str(e)
    st["error"] = err
    if ok:  # kam die Meldung nirgends an, versucht es die nächste Minute wieder
        st["sent"] = now.date().isoformat()
        st["notified"].update({str(r["id"]): [r["expiry"].isoformat(), r["stage"]] for r in rows})
        alive = {str(r["id"]) for r in food.rows(db, now.date())}
        st["notified"] = {k: v for k, v in st["notified"].items() if k in alive}
        st["message"] = [r["id"] for r in rows]
    set_setting(db, STATE, st)
    db.commit()
    return "sent" if ok else "error"


async def on_action(db: Session, action: str) -> str:
    """Knopf in der Mitteilung. -> kurzer Text fürs Protokoll, leer = nicht für uns"""
    if not action.startswith(PREFIX):
        return ""
    what, _, num = action[len(PREFIX):].partition("_")
    st = state(db)
    if what == "LATER":  # morgen noch einmal
        for i in st["message"]:
            st["notified"].pop(str(i), None)
        st["message"] = []
        set_setting(db, STATE, st)
        db.commit()
        return "Später erinnern"
    lot = db.get(StockLot, int(num)) if num.isdigit() else None
    if what not in ("USED", "FROZEN") or lot is None:
        return ""
    text = f"{lot.item.name}: {'verbraucht' if what == 'USED' else 'eingefroren'} (Mitteilung)"
    if lot.status not in food.GONE:
        food.act(db, lot, "used" if what == "USED" else "frozen", None, qty=lot.quantity if what == "USED" else None)
        audit.log(db, None, "stock", "lot", lot.id, text)
    st["message"] = [i for i in st["message"] if i != int(num)]
    set_setting(db, STATE, st)
    db.commit()
    rest = [r for r in food.rows(db, only_due=True) if r["id"] in st["message"]]
    try:
        if rest:
            await notify(db, rest)
        else:
            await clear(db)
    except ha.HaError as e:
        log.info("Folge-Mitteilung: %s", e)
    return text


# ------------------------------------------------------------------ Sensoren
def _index_sensor(db: Session) -> dict:
    """„Warenkorb-Index“ (v0.38.33), nur wenn eingeschaltet und Preise da sind."""
    if not food.config(db).get("index_sensor"):
        return {}
    from .prices import basket_index

    idx = basket_index(db)
    return {"sensor.daliegts_warenkorb_index": {"state": str(idx[-1][1]), "attributes": {
        "friendly_name": "Warenkorb-Index", "icon": "mdi:cart-percent", "unit_of_measurement": "Punkte", "state_class": "measurement", "verlauf": dict(idx[-24:])}}} if idx else {}


def sensors(db: Session, today: date | None = None) -> dict[str, dict]:
    rows = food.rows(db, today, only_due=True)

    def one(name, icon, sel):
        lst = [{"artikel": r["name"], "zutat": r["ingredient"], "menge": r["amount"], "ort": r["location"], "mhd": r["expiry"].isoformat(), "tage": r["days"]} for r in sel]
        return {"state": str(len(lst)), "attributes": {"friendly_name": name, "icon": icon, "unit_of_measurement": "Artikel", "state_class": "measurement", "liste": lst[:50]}}
    return {SOON: one("MHD bald fällig", "mdi:food-apple-outline", [r for r in rows if r["state"] == "soon"]),
            **_index_sensor(db),
            EXPIRED: one("MHD abgelaufen", "mdi:food-off-outline", [r for r in rows if r["state"] == "expired"])}


_PUSHED = {"sig": "", "t": 0.0}


async def push(db: Session, force: bool = False) -> bool:
    c = ha.conn(db)
    if c is None:
        return False
    s = sensors(db)
    sig = json.dumps(s, sort_keys=True)
    if not force and sig == _PUSHED["sig"] and time.monotonic() - _PUSHED["t"] < 300:
        return False
    for eid, body in s.items():
        await ha.request(c, "POST", f"/states/{eid}", json=body)
    _PUSHED.update(sig=sig, t=time.monotonic())
    return True


CALENDAR = "calendar.mhd_vorrate"  # „MHD Vorräte“, angelegt unter Verwaltung › Vorräte


async def expiry_changed(lot_id: int) -> None:
    """MHD geändert oder entfernt (v0.38.35): Sensoren sofort, die Mitteilung von heute und den Kalender nachführen.

    Alles nur, soweit Home Assistant erreichbar ist; Sensoren holt sonst der Hintergrundlauf nach, der Kalender liest von selbst täglich neu.
    """
    from sqlalchemy import select

    from ..models import ApiToken

    with dbmod.session_scope() as db:
        c = ha.conn(db)
        if c is None:
            return
        try:
            await push(db, True)
            st = state(db)
            if lot_id in st["message"] and st["sent"] == date.today().isoformat():
                rest = [r for r in food.rows(db, only_due=True) if r["id"] in st["message"]]
                st["message"] = [r["id"] for r in rest]
                set_setting(db, STATE, st)
                db.commit()
                if rest:
                    await notify(db, rest, quiet=True)
                else:
                    await clear(db)
            if db.scalar(select(ApiToken.id).where(ApiToken.scope == "food_cal").limit(1)):
                await ha.call(c, "homeassistant", "update_entity", {"entity_id": CALENDAR})
        except ha.HaError as e:
            log.info("MHD geändert, Home Assistant nicht nachgeführt: %s", e)


def in_use(db: Session) -> bool:
    """Ohne Lebensmittel und ohne Empfänger bleibt Home Assistant unberührt."""
    from sqlalchemy import select

    from ..models import FoodItem

    return bool(food.config(db)["targets"]) or db.scalar(select(FoodItem.id).limit(1)) is not None


# ------------------------------------------------------------------ Hintergrund
async def loop() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            with dbmod.session_scope() as db:
                if in_use(db) and ha.conn(db):
                    await push(db)
                    await daily(db)
        except ha.HaError as e:
            log.info("Vorräte/Home Assistant: %s", e)
        except Exception:  # noqa: BLE001
            log.exception("Vorräte: Tageslauf fehlgeschlagen")


async def listen_once(c: dict, connect=None) -> None:
    """Auf Knopfdrücke hören, bis die Verbindung endet."""
    import websockets

    async with (connect or websockets.connect)(c["ws"], open_timeout=15, max_size=4 * 1024 * 1024) as ws:
        await ha.ws_login(ws, c)
        await ws.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": EVENT}))
        async for raw in ws:
            m = json.loads(raw)
            if m.get("type") != "event":
                continue
            action = str((((m.get("event") or {}).get("data")) or {}).get("action") or "")
            if action.startswith(PREFIX):
                try:
                    with dbmod.session_scope() as db:
                        log.info("Mitteilung: %s", await on_action(db, action))
                        await push(db, True)
                except Exception:  # noqa: BLE001 – ein Fehler darf das Zuhören nicht beenden
                    log.exception("Knopf in der Mitteilung")


async def listen() -> None:
    wait = 5
    while True:
        try:
            with dbmod.session_scope() as db:
                c = ha.conn(db) if food.config(db)["targets"] else None
            if c is None:
                await asyncio.sleep(60)
                continue
            t0 = time.monotonic()
            await listen_once(c)
            wait = 5 if time.monotonic() - t0 > 60 else min(wait * 2, 300)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 – HA startet neu, Netz weg …
            log.info("Mitteilungs-Knöpfe: Verbindung zu Home Assistant weg (%s), neuer Versuch in %s s", type(e).__name__, wait)
            wait = min(wait * 2, 300)
        await asyncio.sleep(wait)


def next_run(db: Session) -> str:
    cfg, st = food.config(db), state(db)
    d = date.today() if st["sent"] != date.today().isoformat() else date.today() + timedelta(days=1)
    return f"{d:%d.%m.%Y}, {cfg['time']} Uhr"
