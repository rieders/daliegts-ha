"""Eingangsordner für Kassenbons (v0.38.37): neue Bilder und PDFs lesen, unter „Bons prüfen“ ablegen, Datei nach „erledigt“ verschieben.

* Ordner: LAGERWERK_BONS_DIR, in der HA-App /share/daliegts/bons. Ohne Angabe ist die Funktion aus.
* Eine Datei wird erst gelesen, wenn sie sich zwischen zwei Durchläufen nicht mehr verändert hat (sonst wird sie noch kopiert).
* Jede Datei zählt einmal (Prüfsumme), auch wenn eine Sync-App sie nach dem Verschieben erneut hochlädt.
* Lässt sich eine Datei nicht lesen, bleibt sie liegen; der Grund steht unter „Bons prüfen“. Erneut gelesen wird nur auf Knopfdruck.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import db as dbmod
from ..config import settings
from ..models import ReceiptInbox
from . import food, food_notify, ha, receipt_read, vision

log = logging.getLogger("lagerwerk.bons")
INTERVAL = 20  # Sekunden zwischen zwei Durchläufen
SUFFIXES = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
DONE = "erledigt"
DAY_LIMIT = 40  # Fotos je Tag an die KI: Schutz, falls jemand die ganze Galerie abgleicht
TAG = "daliegts-bons"

_seen: dict[str, tuple] = {}  # Dateiname -> (Größe, Zeit) vom letzten Durchlauf
_kept: dict[str, tuple] = {}  # liegen gelassen (Fehler): bis zur Änderung oder „Nochmal lesen“ nicht wieder anfassen
_lock = asyncio.Lock()
STATUS = {"error": "", "limit": False}


def folder() -> Path | None:
    return Path(settings.bons_dir) if settings.bons_dir else None


def forget(name: str | None = None) -> None:
    for d in (_seen, _kept):
        d.clear() if name is None else d.pop(name, None)


def rows(db: Session, *status: str) -> list[ReceiptInbox]:
    return list(db.scalars(select(ReceiptInbox).where(ReceiptInbox.status.in_(status or ("open", "error"))).order_by(ReceiptInbox.id.desc())))


def info(db: Session) -> dict:
    """Für die Oberfläche: Ordner, Weg dorthin über die Samba-Freigabe, Zustand, Zahl der wartenden Bons."""
    d = folder()
    path = d.as_posix() if d else ""
    return {"path": path, "samba": "\\\\homeassistant" + path.replace("/", "\\") if path.startswith("/share/") else "", "error": STATUS["error"], "limit": STATUS["limit"],
            "waiting": db.scalar(select(func.count(ReceiptInbox.id)).where(ReceiptInbox.status == "open"))}


def finish(row: ReceiptInbox, status: str) -> None:
    """done = gespeichert, discarded = verworfen. Die Prüfsumme bleibt, damit dieselbe Datei nicht wiederkommt."""
    row.status, row.data, row.error = status, None, ""
    forget(row.name)


def _files(d: Path) -> list[tuple[Path, tuple]]:
    (d / DONE).mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(d.iterdir()):
        if p.name.startswith((".", "~")) or p.suffix.lower() not in SUFFIXES or p.is_symlink() or not p.is_file():
            continue
        st = p.stat()
        if st.st_size:
            out.append((p, (st.st_size, st.st_mtime_ns)))
    return sorted(out, key=lambda x: x[0].suffix.lower() != ".pdf")  # PDFs zuerst, sie brauchen keine KI


def _load(p: Path, size: int) -> tuple[bytes, str]:
    if size > receipt_read.MAX_FILE:
        return b"", hashlib.sha256(f"{p.name}|{size}".encode()).hexdigest()
    data = p.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def _same(a: Path, b: Path) -> bool:
    return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()


def _move(p: Path) -> None:
    """Nach „erledigt“, ohne dort etwas anderes zu überschreiben."""
    dst, n = p.parent / DONE / p.name, 2
    while dst.exists() and not _same(p, dst):
        dst, n = p.parent / DONE / f"{p.stem} ({n}){p.suffix}", n + 1
    p.replace(dst)


def _photos_today(db: Session) -> int:
    start = datetime.combine(datetime.now().date(), datetime.min.time())
    return db.scalar(select(func.count(ReceiptInbox.id)).where(ReceiptInbox.source == "foto", ReceiptInbox.created_at >= start))


async def _one(p: Path, sig: tuple) -> bool:
    """Eine Datei verarbeiten. -> True, wenn es etwas Neues zu prüfen gibt"""
    data, digest = await asyncio.to_thread(_load, p, sig[0])
    pdf = data[:5] == b"%PDF-" or p.suffix.lower() == ".pdf"
    with dbmod.session_scope() as db:
        old = db.scalar(select(ReceiptInbox).where(ReceiptInbox.digest == digest))
        status = old.status if old is not None else ""
        conf, ai = vision.load_config(db), vision.active(db)
        if not status and not pdf and _photos_today(db) >= DAY_LIMIT:
            STATUS["limit"] = True
            return False
    if status == "error":
        _kept[p.name] = sig
        return False
    if status:
        await asyncio.to_thread(_move, p)
        return False
    row = ReceiptInbox(name=p.name[:200], digest=digest, source="pdf" if pdf else "foto", status="open", error="")
    try:
        if not data:
            raise receipt_read.ReadError("Die Datei ist zu groß (höchstens 15 MB).")
        if p.suffix.lower() in (".heic", ".heif"):
            raise receipt_read.ReadError("HEIC-Fotos kann DaLiegt’s nicht lesen. Bitte in der Kamera-App JPEG einstellen.")
        row.data = await receipt_read.read([data], conf, ai)
    except receipt_read.ReadError as e:
        row.status, row.error = "error", str(e)[:500]
    with dbmod.session_scope() as db:  # erst merken, dann verschieben: bricht es dazwischen ab, wird nichts doppelt gelesen
        db.add(row)
        ok = row.status == "open"
    if ok:
        await asyncio.to_thread(_move, p)
    else:
        _kept[p.name] = sig
    return True


async def scan() -> int:
    """Ein Durchlauf. -> Zahl der neu eingetragenen Dateien"""
    d, n = folder(), 0
    if d is None:
        return 0
    async with _lock:
        STATUS["limit"] = False
        try:
            files = await asyncio.to_thread(_files, d)
        except OSError as e:
            if not STATUS["error"]:
                log.warning("Eingangsordner %s: %s", d, e)
            STATUS["error"] = f"Der Ordner ist nicht erreichbar ({type(e).__name__})."
            return 0
        STATUS["error"] = ""
        for name in set(_seen) - {p.name for p, _ in files}:
            forget(name)
        for p, sig in files:
            if _kept.get(p.name) == sig:
                continue
            if _seen.get(p.name) != sig:
                _seen[p.name] = sig  # neu oder noch in Arbeit: nächster Durchlauf
                continue
            try:
                n += await _one(p, sig)
                if STATUS["limit"]:
                    break
            except OSError as e:  # gerade gesperrt oder ohne Schreibrecht
                log.warning("Eingangsordner, %s: %s", p.name, e)
                STATUS["error"] = f"„{p.name}“ lässt sich nicht lesen oder verschieben ({type(e).__name__})."
            except Exception:  # noqa: BLE001 – eine kaputte Datei hält die anderen nicht auf
                log.exception("Eingangsordner, %s", p.name)
                STATUS["error"] = f"„{p.name}“ hat einen Fehler ausgelöst, Einzelheiten im Protokoll."
                _kept[p.name] = sig
    return n


async def scan_now() -> None:
    """Knopf „Jetzt nachsehen“: zwei Durchläufe, dann Mitteilung."""
    await scan()
    await asyncio.sleep(1.5)
    await scan()
    await notify_new()


# ------------------------------------------------------------------ Mitteilung
def message(new: list[ReceiptInbox], waiting: int, slug: str = "") -> dict:
    def line(r):
        if r.status == "error":
            return f"• {r.name}: nicht lesbar"
        d, t = r.data or {}, (r.data or {}).get("total")
        day = "{2}.{1}.{0}".format(*d["date"].split("-")) if d.get("date") else ""
        return "• " + ", ".join(x for x in (d.get("shop") or r.name, day, f"{t:.2f} €".replace(".", ",") if t else "") if x)

    title = ("🧾 1 Kassenbon" if waiting == 1 else f"🧾 {waiting} Kassenbons") + " zum Prüfen" if waiting else "🧾 Kassenbon nicht lesbar"
    data = {"tag": TAG, "group": TAG}
    if slug:
        data["clickAction"] = data["url"] = f"/{slug}/preise/pruefen"
    return {"title": title, "message": "\n".join(line(r) for r in new[:8]) + (f"\n… und {len(new) - 8} weitere" if len(new) > 8 else ""), "data": data}


async def notify_new() -> str:
    """Neue Einträge melden: an die Empfänger der Ablauf-Mitteilung, ohne Empfänger als Hinweis in Home Assistant. -> sent | nothing | off | error"""
    with dbmod.session_scope() as db:
        new = list(db.scalars(select(ReceiptInbox).where(ReceiptInbox.notified.is_(False), ReceiptInbox.status.in_(("open", "error"))).order_by(ReceiptInbox.id)))
        if not new:
            return "nothing"
        c = ha.conn(db)
        if c is None:
            return "off"
        msg = message(new, info(db)["waiting"], await food_notify.slug())
        ok = 0
        targets = food.config(db)["targets"]
        for t in targets:
            try:
                await ha.call(c, "notify", t, msg)
                ok += 1
            except ha.HaError as e:
                log.warning("Bon-Mitteilung %s: %s", t, e)
        if not targets:
            link = msg["data"].get("url")
            try:
                await ha.call(c, "persistent_notification", "create", {"title": msg["title"], "message": msg["message"] + (f"\n\n[Bons prüfen]({link})" if link else ""), "notification_id": TAG})
                ok = 1
            except ha.HaError as e:
                log.warning("Bon-Mitteilung: %s", e)
        if not ok:
            return "error"  # nächster Durchlauf versucht es wieder
        for r in new:
            r.notified = True
    return "sent"


async def loop() -> None:
    if folder() is None:
        return
    while True:
        try:
            await scan()
            await notify_new()
        except Exception:  # noqa: BLE001
            log.exception("Eingangsordner fehlgeschlagen")
        await asyncio.sleep(INTERVAL)
