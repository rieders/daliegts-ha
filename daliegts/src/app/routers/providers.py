"""Info-Provider: Einstellungen, Online-Suche am Artikel, Preise aktualisieren, Entscheidungen (nachfragen)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import CANDIDATE_REASONS, Item, ProviderCandidate, SupplierPart
from ..security import check, get_setting, require, set_setting
from ..services import audit, infosync, product_images
from ..services import purchasing as pur
from ..services.items import reindex, safe_url
from ..services.providers import DEFAULT_OPTIONS, Hit, active_providers, load_config, normalize_mpn, registry
from ..web import back, flash, redirect, render

router = APIRouter()


def _item(db: Session, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "Artikel nicht gefunden")
    return item


# ------------------------------------------------------------------ Einstellungen
@router.get("/admin/info-provider")
def settings_page(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    conf, opts = load_config(db)
    rows = []
    for key, cls in registry().items():
        c = conf.get(key, {})
        rows.append({"key": key, "cls": cls, "enabled": bool(c.get("enabled")), "tier": cls.TIERS.get(cls.kind, cls.kind),
                     "have": {f: bool(c.get(f)) for f, _ in cls.fields}, "configured": cls(c).configured()})
    from ..services import vision

    vconf = vision.load_config(db)
    from ..services import datasheets as dsh

    ds = {"todo": len(dsh.candidates(db, force=True)), "offline": bool(get_setting(db, "datasheets.offline", True)),
          "job": request.query_params.get("job", "")}
    imgs = {"todo": len(product_images.missing(db, force=True)), "job": request.query_params.get("bildjob", "")}
    prices = {"todo": len(infosync.items_without_source(db)), "job": request.query_params.get("suchjob", "")}
    shops = [(k, c.name) for k, c in registry().items() if c.kind != "link"]
    return render(request, "admin_providers.html", {"imgs": imgs, "ds": ds, "rows": rows, "opts": opts, "prices": prices, "shops": shops,
                                                    "last_run": get_setting(db, "providers.last_run"),
                                                    "vision": {"enabled": vconf.get("enabled"), "provider": vconf["provider"],
                                                               "providers": vision.PROVIDERS,
                                                               "model": vconf["anthropic"]["model"],
                                                               "api_key": bool(vconf["anthropic"]["api_key"]),
                                                               "gemini_model": vconf["gemini"]["model"],
                                                               "gemini_api_key": bool(vconf["gemini"]["api_key"]),
                                                               "ha_ready": bool(vconf["homeassistant"]["api_key"]),
                                                               "ha_entity": vconf["homeassistant"]["model"]}})


@router.post("/admin/info-provider")
async def settings_save(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    f = await request.form()
    public = get_setting(db, "providers", {}) or {}
    secret = dict(get_setting(db, "secret.providers", {}) or {})
    for key, cls in registry().items():
        public[key] = {"enabled": bool(f.get(f"{key}.enabled"))}
        sec = dict(secret.get(key, {}))
        for field, _ in cls.fields:
            val = (f.get(f"{key}.{field}") or "").strip()
            if val:
                sec[field] = val[:300]
            if f.get(f"{key}.clear"):
                sec.pop(field, None)
        secret[key] = sec
    opts = dict(DEFAULT_OPTIONS)
    opts["nightly"] = bool(f.get("nightly"))
    opts["cross_check"] = bool(f.get("cross_check"))
    opts["auto_on_create"] = bool(f.get("auto_on_create"))
    opts["images"] = bool(f.get("images"))
    pref = (f.get("preferred_shop") or "").strip()
    opts["preferred_shop"] = pref if pref in registry() else ""
    opts["price_basis"] = "netto" if f.get("price_basis") == "netto" else "brutto"  # v0.38.7: Standard brutto (privat)
    try:
        opts["budget"] = max(10, min(int(f.get("budget") or 150), 2000))
        opts["cross_check_days"] = max(1, min(int(f.get("cross_check_days") or 30), 365))
        opts["usd_eur"] = max(0.1, min(float(str(f.get("usd_eur") or 0.9).replace(",", ".")), 10))
    except ValueError:
        flash(request, "Bitte Zahlen eingeben.", "err")
        return redirect("/admin/info-provider")
    set_setting(db, "providers", public)
    set_setting(db, "secret.providers", secret)
    from ..services import vision

    # v0.37: Anbieter wählbar; jeder behält eigenen Schlüssel und eigenes Modell (Wechsel verliert nichts)
    vpub = dict(get_setting(db, "vision", {}) or {})
    provider = f.get("vision.provider") or vpub.get("provider") or vision.DEFAULT_PROVIDER
    vpub.update({"enabled": bool(f.get("vision.enabled")),
                 "provider": provider if provider in vision.PROVIDERS else vision.DEFAULT_PROVIDER,
                 "model": (f.get("vision.model") or vision.DEFAULT_MODEL).strip()[:80]})
    if "vision.gemini_model" in f:
        vpub["gemini_model"] = vision.clean_gemini_model(f.get("vision.gemini_model"))
    if "vision.ha_entity" in f:
        vpub["ha_entity"] = vision.clean_entity(f.get("vision.ha_entity"))
    set_setting(db, "vision", vpub)
    vsec = dict(get_setting(db, "secret.vision", {}) or {})
    for field, key, clear in (("vision.api_key", "api_key", "vision.clear"), ("vision.gemini_api_key", "gemini_api_key", "vision.gemini_clear")):
        if (f.get(field) or "").strip():
            vsec[key] = f[field].strip()[:300]
        if f.get(clear):
            vsec.pop(key, None)
    set_setting(db, "secret.vision", vsec)
    from ..services import purchasing as pur

    pur.remember_price_basis(db)  # alte Basis festhalten, dann umrechnen (v0.38.7)
    set_setting(db, "providers.options", opts)
    db.flush()
    if n_conv := pur.sync_price_basis(db):
        flash(request, f"{n_conv} gespeicherte Shop-Preise auf {opts['price_basis']} umgerechnet.")
    audit.log(db, ctx.user_id, "update", "settings", None, "Info-Provider-Einstellungen geändert")
    db.commit()
    flash(request, "Gespeichert.")
    return redirect("/admin/info-provider")


@router.post("/admin/info-provider/vision/test")
async def vision_test(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    """Schickt ein kleines Testbild (Widerstand-Farbringe) an die KI (gespeicherter Anbieter)."""
    from PIL import Image, ImageDraw

    from ..services import vision

    img = Image.new("RGB", (600, 200), "#f0e6d2")
    d = ImageDraw.Draw(img)
    d.rectangle([150, 70, 450, 130], fill="#d9c7a0")
    for x, col in ((190, "#e6c200"), (240, "#7b1fa2"), (290, "#d32f2f"), (400, "#c9a227")):
        d.rectangle([x, 70, x + 22, 130], fill=col)
    import io

    buf = io.BytesIO()
    img.save(buf, "PNG")
    conf = vision.load_config(db)
    prov = vision.PROVIDERS.get(conf["provider"], "")
    try:
        res = await vision.analyze([buf.getvalue()], conf, "Testbild: gezeichneter Widerstand")
        wert = next((p["wert"] for p in res["parameter"] if p["name"].lower() == "widerstand"), "?")
        flash(request, f"Bilderkennung ({prov}) funktioniert: „{res['name']}“ (Widerstand {wert} Ω).")
    except vision.VisionError as e:
        flash(request, f"{prov}: {e}", "err")
    return redirect("/admin/info-provider#vision")


class VisionCheckIn(BaseModel):
    provider: str = ""
    api_key: str = ""
    model: str = ""


@router.post("/api/v1/vision/check")
async def vision_check(body: VisionCheckIn, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    """„Verbindung testen“ (v0.36.3): kleiner Text-Aufruf mit gespeichertem bzw. gerade eingetipptem Schlüssel/Modell.
    Antwort immer 200: {"ok": true, "message"} oder {"ok": false, "message": <Meldung der API im Klartext>}.
    v0.37: "provider" wählt den Anbieter (ohne Angabe der gespeicherte); bei Gemini kommen "models" und "default" mit."""
    from ..services import vision

    conf = vision.load_config(db)
    if body.provider.strip():
        conf = vision.use_provider(conf, body.provider.strip())
    if body.api_key.strip():
        conf["api_key"] = body.api_key.strip()[:300]
    if body.model.strip():
        conf["model"] = body.model.strip()[:80]
    try:
        return await vision.check(conf)
    except vision.VisionError as e:
        return {"ok": False, "model": conf.get("model"), "message": str(e)}


@router.post("/admin/info-provider/{key}/test")
async def settings_test(key: str, request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 1))):
    cls = registry().get(key)
    if cls is None:
        raise HTTPException(404, "Unbekannter Provider")
    if cls.kind == "link":  # v0.38.5: Shop „nur Suchlink“ – kein Abruf, nur der erzeugte Link
        flash(request, f"{cls.name}: nur Suchlink (kein Abruf) – {cls.reason} Beispiel: {cls.link(cls.test_query)}")
        return redirect("/admin/info-provider")
    conf, _ = load_config(db)
    p = cls(conf.get(key, {}), infosync.new_client())
    if not p.configured():
        flash(request, f"{cls.name}: Zugangsdaten fehlen.", "err")
        return redirect("/admin/info-provider")
    q = cls.test_query
    res = (await infosync.search_all([p], q, 3))[key]
    await p.client.aclose()
    flash(request, test_message(cls, q, res), "err" if isinstance(res, str) else "ok" if res and res[0].prices else "warn")
    return redirect("/admin/info-provider")


def test_message(cls, query: str, res) -> str:
    """v0.38.5: „Testen“ zeigt den gefundenen Preis – oder klar, warum keiner gefunden wurde."""
    if isinstance(res, str):
        return res
    if not res:
        return f"{cls.name}: verbunden, aber keine Treffer für „{query}“ – Parser prüfen."
    h = res[0]
    head = f"{cls.name}: {len(res)} Treffer für „{query}“, z. B. {h.sku} ({h.mpn or h.name})"
    if not h.prices:
        return (f"{head} – ohne Preis: Auf der Shopseite wurde keine Preisangabe erkannt (weder maschinenlesbar noch in der Anzeige). "
                f"Vermutlich hat {cls.name} die Seite umgebaut.")
    def de(v: float) -> str:
        return f"{v:.4g}".replace(".", ",")

    vat = "inkl. MwSt." if h.vat_included else "netto"
    tiers = "; ".join(f"ab {q:g}: {de(pr)}" for q, pr in h.prices[:4])
    extra = f" · {h.availability}" if h.availability else ""
    return f"{head}: {de(h.prices[0][1])} {h.currency} {vat} (Staffel {tiers}){extra}"


# ------------------------------------------------------------------ v0.38.5: Preise für alle Artikel ohne Bezugsquelle
@router.post("/admin/info-provider/ohne-bezugsquelle")
async def search_missing(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    ids = infosync.items_without_source(db)
    if not ids:
        flash(request, "Alle Artikel haben schon eine Bezugsquelle.")
        return redirect("/admin/info-provider")
    if not active_providers(db):
        flash(request, "Kein Info-Provider aktiv – oben einschalten.", "warn")
        return redirect("/admin/info-provider")
    job = infosync.start_job(ids, cross=True, label="Artikel ohne Bezugsquelle", ask_if_vague=False)
    return redirect(f"/admin/info-provider?suchjob={job}#preissuche")


@router.post("/jobs/{job_id}/abbrechen")
def job_cancel(job_id: str, ctx=Depends(require("items", 2))):
    return {"ok": infosync.cancel_job(job_id)}


# ------------------------------------------------------------------ Online-Suche am Artikel
@router.get("/artikel/{item_id}/online")
def online_page(item_id: int, request: Request, q: str = "", nur: str = "", db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    item = _item(db, item_id)
    provs = active_providers(db)
    return render(request, "online.html", {"item": item, "q": q or infosync.default_query(item), "providers": provs, "nur": nur,
                                           "problems": infosync.query_problems(q or infosync.default_query(item))})


@router.get("/artikel/{item_id}/online/ergebnisse")
async def online_results(item_id: int, request: Request, q: str = "", nur: str = "", db: Session = Depends(get_db),
                         ctx=Depends(require("items", 1))):
    item = _item(db, item_id)
    problems = infosync.query_problems(q)
    if problems:
        return render(request, "partials/online_results.html", {"item": item, "problems": problems, "found": {}, "q": q})
    async with infosync.new_client() as client:
        provs = active_providers(db, client, only=[nur] if nur else None)
        found = await infosync.search_all(provs, q, 8)
    need = pur.need_qty(item)
    have = {(infosync.provider_key_of(sp), normalize_mpn(sp.sku)) for sp in db.scalars(select(SupplierPart).where(SupplierPart.item_id == item.id))}
    rows = {}
    for key, hits in found.items():
        if isinstance(hits, str):
            rows[key] = hits
            continue
        exact, unsure = infosync.exact_matches(item, hits)
        exact_ids = {id(h) for h in exact}
        rows[key] = [{"hit": h, "json": json.dumps(h.to_dict(), ensure_ascii=False), "exact": id(h) in exact_ids and not unsure,
                      "price": h.price_for(need), "total": h.total_for(need),
                      "linked": (key, normalize_mpn(h.sku)) in have} for h in hits]
    return render(request, "partials/online_results.html", {"item": item, "found": rows, "need": need, "q": q, "problems": [],
                                                            "names": {k: c.name for k, c in registry().items()}})


def _clean_hit(raw: str) -> Hit | None:
    try:
        h = Hit.from_dict(json.loads(raw))
    except (ValueError, TypeError):
        return None
    if h.provider not in registry() or not h.sku:
        return None
    h.url, h.image, h.datasheet = safe_url(h.url), safe_url(h.image), safe_url(h.datasheet)
    h.prices = [(q, p) for q, p in h.prices if q > 0 and p >= 0][:20]
    return h


@router.post("/artikel/{item_id}/online/uebernehmen")
async def online_apply(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    item = _item(db, item_id)
    f = await request.form()
    fill = {k for k in ("mpn", "manufacturer", "description", "datasheet", "image") if f.get(f"fill_{k}")}
    _, opts = load_config(db)
    had_mpn = bool(item.mpn)
    n = 0
    for raw in f.getlist("hit"):
        h = _clean_hit(raw)
        if h is not None:
            infosync.apply_hit(db, item, h, origin="manuell", fill=fill | {"mpn"}, rate=opts["usd_eur"], basis=opts.get("price_basis") or "brutto")
            if "image" in fill:  # ausdrücklich angehakt
                await product_images.take(db, item, h, force=True)
            n += 1
    if not n:
        flash(request, "Nichts ausgewählt.", "warn")
        return back(request, f"/artikel/{item.id}")
    for c in db.scalars(select(ProviderCandidate).where(ProviderCandidate.item_id == item.id, ProviderCandidate.status == "open")):
        c.status = "done"
    reindex(db, item)
    audit.log(db, ctx.user_id, "update", "item", item.id, f"{n} Bezugsquelle(n) online übernommen")
    db.commit()
    flash(request, f"{n} Bezugsquelle(n) übernommen – Preise und Bestellnummern sind eingetragen.")
    _compare_new_mpn(db, item, had_mpn, request)
    return redirect(f"/artikel/{item.id}#bezug")


@router.post("/artikel/{item_id}/preise-aktualisieren")
async def refresh(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    item = _item(db, item_id)
    _, opts = load_config(db)
    async with infosync.new_client() as client:
        provs = {p.key: p for p in active_providers(db, client)}
        if not provs:
            flash(request, "Kein Info-Provider aktiv – unter Verwaltung › Info-Provider einschalten.", "warn")
            return redirect(f"/artikel/{item.id}#bezug")
        basis = opts.get("price_basis") or "brutto"
        had_mpn = bool(item.mpn)
        msgs = await infosync.refresh_item(db, item, provs, opts["usd_eur"], basis)
        res = await infosync.cross_check(db, item, provs, opts["usd_eur"], basis=basis)
        if item.mpn and not had_mpn and not res["mpn_found"]:  # Hersteller-Nr. kam aus dem Preisabruf -> gleich vergleichen
            res2 = await infosync.cross_check(db, item, provs, opts["usd_eur"], basis=basis)
            res["linked"] += res2["linked"]
            res["asked"] += res2["asked"]
    db.commit()
    parts = [f"{sum(1 for m in msgs if 'aktualisiert' in m)} Preis(e) aktualisiert"]
    if item.mpn and not had_mpn:
        parts.append(f"Hersteller-Nr. {item.mpn} übernommen")
    if res["linked"]:
        parts.append("neu gefunden bei " + ", ".join(registry()[k].name for k in res["linked"]))
    if res["asked"]:
        parts.append("bitte entscheiden (siehe unten)")
    problems = [m for m in msgs if "aktualisiert" not in m] + res["errors"]
    flash(request, " · ".join(parts) + ".")
    if problems:
        flash(request, " · ".join(problems[:4]), "warn")
    return redirect(f"/artikel/{item.id}#bezug")


# ------------------------------------------------------------------ Einkaufsliste: alles aktualisieren (Hintergrund)
@router.post("/einkauf/aktualisieren")
async def shopping_refresh(request: Request, db: Session = Depends(get_db), ctx=Depends(require("purchasing", 2))):
    ids = infosync.shopping_item_ids(db)
    if not ids:
        flash(request, "Keine Artikel auf der Einkaufsliste.", "warn")
        return redirect("/einkauf")
    job = infosync.start_job(ids, cross=True, label="Einkaufsliste")
    return redirect(f"/einkauf?job={job}")


@router.get("/jobs/{job_id}")
def job(job_id: str, ctx=Depends(require("items", 1))):
    st = infosync.job_status(job_id)
    if st is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return st


# ------------------------------------------------------------------ Entscheidungen
@router.get("/entscheidungen")
def candidates(request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 1))):
    rows = list(db.scalars(select(ProviderCandidate).where(ProviderCandidate.status == "open").order_by(ProviderCandidate.item_id,
                                                                                                         ProviderCandidate.id)))
    return render(request, "candidates.html", {"rows": rows, "names": {k: c.name for k, c in registry().items()},
                                               "REASONS": CANDIDATE_REASONS, "hits": {c.id: [Hit.from_dict(d) for d in (c.data or [])] for c in rows},
                                               "need": {c.id: pur.need_qty(c.item) for c in rows}})


def _cand(db: Session, cid: int) -> ProviderCandidate:
    c = db.get(ProviderCandidate, cid)
    if c is None:
        raise HTTPException(404, "Nicht gefunden")
    return c


@router.post("/entscheidungen/{cid}/uebernehmen/{idx}")
async def candidate_take(cid: int, idx: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    c = _cand(db, cid)
    data = c.data or []
    if not 0 <= idx < len(data):
        raise HTTPException(404, "Treffer nicht gefunden")
    h = _clean_hit(json.dumps(data[idx]))
    if h is None:
        raise HTTPException(400, "Ungültiger Treffer")
    _, opts = load_config(db)
    equiv = c.reason == "gleichwertig"
    had_mpn = bool(c.item.mpn)
    # v0.38.5: bestätigte Zuordnung merken (origin „bestaetigt“) – sie wird nachts per Bestellnummer aktualisiert.
    # Gleichwertige Teile übernehmen NICHT deren Hersteller-Nr. in den Artikel.
    infosync.apply_hit(db, c.item, h, origin="bestaetigt", fill={"manufacturer", "datasheet"} if equiv else {"mpn", "manufacturer", "datasheet"},
                       rate=opts["usd_eur"], basis=opts.get("price_basis") or "brutto", equivalent=equiv)
    await product_images.take(db, c.item, h)  # v0.38.3: Entscheidung bestätigt -> Bild, wenn eingeschaltet und noch keins da
    c.status = "done"
    audit.log(db, ctx.user_id, "update", "item", c.item_id, f"Bezugsquelle {h.sku} bei {registry()[h.provider].name} bestätigt"
              + (" (gleichwertig)" if equiv else ""))
    db.commit()
    flash(request, f"„{c.item.name}“: {h.sku} übernommen" + (" (gleichwertig)." if equiv else "."))
    _compare_new_mpn(db, c.item, had_mpn, request)
    return back(request, "/entscheidungen")


def _compare_new_mpn(db: Session, item: Item, had_mpn: bool, request: Request) -> None:
    """v0.38.5: Hersteller-Nr. kam gerade aus einem Shop-Treffer -> sofort bei allen aktiven Shops vergleichen (Hintergrund)."""
    _, opts = load_config(db)
    if had_mpn or not item.mpn or not opts.get("cross_check", True) or not active_providers(db):
        return
    try:
        infosync.start_job([item.id], cross=True, label=item.name)
        flash(request, f"Hersteller-Nr. {item.mpn} übernommen – Vergleich bei allen aktiven Shops läuft im Hintergrund.")
    except RuntimeError:  # keine laufende Ereignisschleife (z. B. in Tests)
        pass


@router.post("/entscheidungen/{cid}/verwerfen")
def candidate_dismiss(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    c = _cand(db, cid)
    c.status = "dismissed"
    db.commit()
    return redirect("/entscheidungen")


@router.post("/entscheidungen/{cid}/angaben")
async def candidate_details(cid: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("items", 2))):
    """Fehlende Angaben nachtragen (Hersteller-Nr.) und sofort erneut suchen."""
    c = _cand(db, cid)
    f = await request.form()
    mpn = (f.get("mpn") or "").strip()[:120]
    if not mpn:
        flash(request, "Bitte eine Hersteller-Nr. eintragen.", "err")
        return redirect("/entscheidungen")
    item = c.item
    item.mpn = mpn
    c.status = "done"
    reindex(db, item)
    _, opts = load_config(db)
    async with infosync.new_client() as client:
        provs = {p.key: p for p in active_providers(db, client)}
        res = await infosync.cross_check(db, item, provs, opts["usd_eur"], basis=opts.get("price_basis") or "brutto")
    db.commit()
    flash(request, f"„{item.name}“: Hersteller-Nr. gespeichert. " + (f"Eingetragen bei {', '.join(registry()[k].name for k in res['linked'])}. " if res["linked"] else "")
          + ("Weitere Rückfragen stehen in der Liste." if res["asked"] else ""))
    return redirect("/entscheidungen")


def schedule_after_save(db: Session, item: Item, ctx) -> None:
    """Nach Anlegen/Ändern mit Hersteller-Nr.: im Hintergrund Bestellnummern und Preise suchen."""
    _, opts = load_config(db)
    if item.mpn and opts.get("auto_on_create", True) and active_providers(db):
        try:
            check(ctx, "items", 2)
            infosync.start_job([item.id], cross=True, label=item.name)
        except Exception:  # noqa: BLE001 – ohne Recht oder ohne laufende Schleife einfach nichts tun
            pass


# ------------------------------------------------------------------ Produktbilder nachholen (v0.38.3)
@router.post("/admin/produktbilder")
async def product_images_all(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    ids = product_images.missing(db, force=True)
    if not ids:
        flash(request, "Alle Artikel mit Shop-Zuordnung haben schon ein Bild.")
        return redirect("/admin/info-provider")
    if not active_providers(db):
        flash(request, "Kein Info-Provider aktiv – oben einschalten.", "warn")
        return redirect("/admin/info-provider")
    return redirect(f"/admin/info-provider?bildjob={product_images.start_job(ids)}#produktbilder")


# ------------------------------------------------------------------ Datenblätter offline (v0.16)
@router.post("/admin/datenblaetter")
async def datasheets_all(request: Request, db: Session = Depends(get_db), ctx=Depends(require("system", 2))):
    from ..services import datasheets as dsh

    f = await request.form()
    if "offline" in f:
        set_setting(db, "datasheets.offline", f.get("offline") == "1")
        db.commit()
        flash(request, "Gespeichert.")
        return redirect("/admin/info-provider")
    ids = dsh.candidates(db, force=True)
    if not ids:
        flash(request, "Alle verlinkten Datenblätter sind schon offline gespeichert.")
        return redirect("/admin/info-provider")
    return redirect(f"/admin/info-provider?job={dsh.start_job(ids)}#datenblaetter")


@router.post("/artikel/{item_id}/datenblaetter")
async def datasheets_item(item_id: int, request: Request, db: Session = Depends(get_db), ctx=Depends(require("attachments", 3))):
    from ..services import datasheets as dsh

    ids = dsh.candidates(db, [item_id], force=True)
    if not ids:
        flash(request, "Keine verlinkten Datenblätter zum Herunterladen.")
        return redirect(f"/artikel/{item_id}#anhaenge")
    res = await dsh.download_many(ids)
    msg = f"{res['ok']} Datenblatt/-blätter offline gespeichert." + (f" {res['failed']} nicht möglich: " + "; ".join(res["messages"][:3]) if res["failed"] else "")
    flash(request, msg, "ok" if res["ok"] or not res["failed"] else "err")
    return redirect(f"/artikel/{item_id}#anhaenge")
