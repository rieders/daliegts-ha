"""Produktbilder über die Info-Provider übernehmen (v0.38.3).

Regeln
- Nur bei sicherem Treffer (gleiche Regel wie für Preise: eindeutige MPN) oder nach bestätigter Entscheidung/Auswahl.
- Nur wenn der Artikel noch KEIN Bild hat – eigene Fotos werden nie überschrieben.
- Download: nur http/https, Content-Type image/*, höchstens 5 MB, Zeitlimit; verkleinert auf 800 px, als WebP über den
  normalen Upload-Speicher (media/images) abgelegt – dadurch in Sicherung und Export wie eigene Fotos enthalten.
- Herkunft (Shop + Produktlink) steht in item.image_origin; angezeigt wird sie nur, solange genau dieses Bild am Artikel ist.
- Fehler werden protokolliert, nie bis zum Aufrufer durchgereicht.
"""
from __future__ import annotations

import asyncio
import io
import logging
import uuid
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Item, SupplierPart
from ..security import get_setting, set_setting
from .items import safe_url, store_upload
from .providers import USER_AGENT, Hit, active_providers, load_config, registry

log = logging.getLogger("lagerwerk.produktbilder")
MAX_BYTES = 5 * 1024 * 1024
MAX_EDGE = 800
TIMEOUT = 15
NIGHTLY_BUDGET = 40
RETRY_DAYS = 30
FAILED_KEY = "images.failed"
TRANSPORT: httpx.AsyncBaseTransport | None = None  # für Tests (kein echter Shopzugriff)


class ImageRejected(ValueError):
    """Bild nicht übernommen (falscher Typ, zu groß, kein Bild)."""


def enabled(db: Session) -> bool:
    _, opts = load_config(db)
    return bool(opts.get("images", True))


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, transport=TRANSPORT,
                             headers={"User-Agent": USER_AGENT, "Accept": "image/webp,image/jpeg,image/png,image/*;q=0.8"})


async def fetch(client: httpx.AsyncClient, url: str) -> bytes:
    if not (url or "").lower().startswith(("http://", "https://")):
        raise ImageRejected("nur http/https")
    async with client.stream("GET", url) as r:
        r.raise_for_status()
        if not str(r.url).lower().startswith(("http://", "https://")):
            raise ImageRejected("Weiterleitung auf unzulässiges Ziel")
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if not ctype.startswith("image/") or ctype in ("image/svg+xml",):
            raise ImageRejected(f"kein Rasterbild ({ctype or 'ohne Typ'})")
        length = r.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BYTES:
            raise ImageRejected("Bild größer als 5 MB")
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) > MAX_BYTES:
                raise ImageRejected("Bild größer als 5 MB")
    return bytes(buf)


def shrink(data: bytes) -> bytes:
    """Prüft, ob es wirklich ein Bild ist, und verkleinert auf höchstens 800 px Kantenlänge (WebP)."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:  # noqa: BLE001
        raise ImageRejected("Datei ist kein lesbares Bild") from exc
    img = ImageOps.exif_transpose(img)
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    out = io.BytesIO()
    img.save(out, "WEBP", quality=82)
    return out.getvalue()


def shop_name(provider: str) -> str:
    cls = registry().get(provider)
    return cls.name if cls else provider


async def take(db: Session, item: Item, hit: Hit, client: httpx.AsyncClient | None = None, force: bool = False) -> str:
    """Bild des Treffers übernehmen, wenn der Artikel noch keins hat. force=True: Nutzer hat ausdrücklich „Bild“ angehakt
    (Einstellung egal). Gibt den gespeicherten Pfad zurück oder "" (übersprungen/Fehler, nie Ausnahme)."""
    if item.image or not hit.image_url or not (force or enabled(db)):
        return ""
    own = client is None
    client = client or new_client()
    try:
        data = await fetch(client, hit.image_url)
        path = await asyncio.to_thread(lambda: store_upload(shrink(data), "produktbild.webp"))
    except Exception as exc:  # noqa: BLE001
        log.warning("Produktbild für Artikel %s (%s) nicht übernommen: %s", item.id, hit.provider, exc)
        return ""
    finally:
        if own:
            await client.aclose()
    if item.image:  # inzwischen eigenes Foto gesetzt
        return ""
    item.image = path
    item.image_origin = {"provider": hit.provider, "shop": shop_name(hit.provider), "url": safe_url(hit.url)[:500], "image": path,
                         "at": datetime.now().replace(microsecond=0).isoformat()}
    db.flush()
    return path


def origin_of(item: Item) -> dict | None:
    """Herkunft für die Anzeige – nur, solange das Bild noch genau das übernommene ist."""
    o = item.image_origin
    return o if isinstance(o, dict) and item.image and o.get("image") == item.image else None


# ------------------------------------------------------------------ Nachholen für vorhandene Artikel
def missing(db: Session, force: bool = False) -> list[int]:
    """Artikel ohne Bild, die schon eine Shop-Zuordnung (Bezugsquelle eines Info-Providers) haben."""
    from .infosync import provider_key_of

    keys = set(registry())
    ids: list[int] = []
    for sp in db.scalars(select(SupplierPart).join(Item, Item.id == SupplierPart.item_id)
                         .where((Item.image.is_(None)) | (Item.image == "")).order_by(SupplierPart.item_id, SupplierPart.id)):
        if sp.item_id not in ids and (sp.sku or sp.url) and provider_key_of(sp) in keys:
            ids.append(sp.item_id)
    if force:
        return ids
    failed = get_setting(db, FAILED_KEY, {}) or {}
    cutoff = datetime.now() - timedelta(days=RETRY_DAYS)
    return [i for i in ids if not (str(i) in failed and datetime.fromisoformat(failed[str(i)]) > cutoff)]


async def fetch_missing(item_ids: list[int], progress: dict | None = None, delay: float = 0.5) -> dict:
    """Bild aus der vorhandenen Zuordnung holen: Provider.get(Bestellnr., Produktlink) – keine neue Suche/Zuordnung."""
    from .. import db as dbmod
    from .infosync import new_client as provider_client
    from .infosync import provider_key_of

    res = {"ok": 0, "failed": 0, "messages": []}
    async with provider_client() as pclient, new_client() as iclient:
        with dbmod.session_scope() as db:
            provs = {p.key: p for p in active_providers(db, pclient)}
        for iid in item_ids:
            ok = False
            name = ""
            with dbmod.session_scope() as db:
                item = db.get(Item, iid)
                if item is not None and not item.image:
                    name = item.name
                    for sp in db.scalars(select(SupplierPart).where(SupplierPart.item_id == iid).order_by(SupplierPart.id)):
                        p = provs.get(provider_key_of(sp) or "")
                        if p is None or not (sp.sku or sp.url):
                            continue
                        try:
                            hit = await p.get(sp.sku, sp.url or "")
                        except Exception as exc:  # noqa: BLE001
                            log.warning("Produktbild: %s %s nicht abrufbar: %s", p.key, sp.sku, exc)
                            continue
                        if hit is not None and await take(db, item, hit, iclient, force=True):
                            ok = True
                            break
                    failed = dict(get_setting(db, FAILED_KEY, {}) or {})
                    if ok:
                        failed.pop(str(iid), None)
                    else:
                        failed[str(iid)] = datetime.now().replace(microsecond=0).isoformat()
                    set_setting(db, FAILED_KEY, failed)
            if name:
                res["ok" if ok else "failed"] += 1
                if not ok:
                    res["messages"].append(f"{name}: kein Bild gefunden")
            if progress is not None:
                progress["done"] += 1
                progress["linked"] = res["ok"]
                progress["messages"] = res["messages"][-20:]
            if delay:
                await asyncio.sleep(delay)
    return res


def start_job(item_ids: list[int], label: str = "Produktbilder") -> str:
    from .infosync import JOBS

    job_id = uuid.uuid4().hex[:12]
    st = JOBS[job_id] = {"total": len(item_ids), "done": 0, "messages": [], "finished": False, "label": label, "linked": 0, "asked": 0}

    async def _run():
        try:
            await fetch_missing(item_ids, st)
        except Exception as e:  # noqa: BLE001
            log.exception("Produktbilder-Auftrag")
            st["messages"].append(f"Abgebrochen: {e}")
        finally:
            st["finished"] = True

    asyncio.get_running_loop().create_task(_run())
    return job_id


async def nightly(budget: int = NIGHTLY_BUDGET, delay: float = 2.0) -> dict:
    from .. import db as dbmod

    with dbmod.session_scope() as db:
        if not enabled(db):
            return {"skipped": True}
        ids = missing(db)[:budget]
    return await fetch_missing(ids, delay=delay) if ids else {"ok": 0, "failed": 0}
