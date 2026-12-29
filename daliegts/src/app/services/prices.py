"""Preisverlauf für Lebensmittel (v0.38.33): Bons speichern, Bonzeilen zuordnen, auswerten.

Baut auf den Vorräten auf (FoodItem.pack_qty für den Grundpreis). Bewusst getrennt von PriceInfo (Staffelpreise bei Lieferanten) und vom
Schätzwert (Item.collector_value): Hier zählt, was wann wo tatsächlich bezahlt wurde.
"""
from __future__ import annotations

import asyncio
import difflib
import logging
import re
import statistics
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import FoodItem, Item, PriceInfo, PricePoint, Receipt, ReceiptLine, ReceiptMap, SupplierPart
from ..security import get_setting, set_setting
from . import food, food_names, receipt_parse, suppliers, vault

log = logging.getLogger("lagerwerk.preise")
SOURCES = {"lidl": "Lidl Plus", "foto": "Foto", "pdf": "PDF", "manuell": "von Hand"}
LIDL, LIDL_SECRET = "prices.lidl", "secret.lidl"  # öffentlich {"enabled", "last", "error", "count"} | verschlüsselt {"token"}
BASE = {"g": ("kg", 1000), "ml": ("l", 1000)}


# ------------------------------------------------------------------ Grundpreis und Preispunkte
def base_of(price: float, unit: str, f: FoodItem | None) -> tuple[float, str]:
    """Preis je Stück bzw. kg -> Grundpreis. Gewicht vom Bon geht vor Packungsgröße, ohne beides zählt das Stück."""
    if unit == "kg":
        return round(price, 4), "kg"
    if f is not None and f.pack_qty and f.pack_unit in BASE:
        u, n = BASE[f.pack_unit]
        return round(price / f.pack_qty * n, 4), u
    if f is not None and f.pack_qty and f.pack_unit == "Stk":
        return round(price / f.pack_qty, 4), "Stk"
    return round(price, 4), "Stk"


def net_price(x: ReceiptLine) -> float:
    """Bezahlt je Einheit, nach Rabatt."""
    return round((x.qty * x.unit_price - x.discount) / (x.qty or 1), 4)


def add_point(db: Session, item: Item, day: date, shop: str, price: float, qty: float = 1, unit: str = "Stk", promo: bool = False, source: str = "manuell",
              line: ReceiptLine | None = None) -> PricePoint:
    if price <= 0:
        raise ValueError("Der Preis muss größer als 0 sein.")
    shop = suppliers.shop_label(suppliers.ensure_shop(db, shop), shop)  # Laden = Lieferant im Bereich Lebensmittel (v0.38.35)
    b, bu = base_of(price, unit, size_for(db, item, shop))
    p = db.scalar(select(PricePoint).where(PricePoint.line_id == line.id)) if line is not None else None
    if p is None:
        p = PricePoint(line_id=line.id if line is not None else None)
        db.add(p)
    p.item_id, p.date, p.shop, p.price, p.qty, p.unit, p.base_price, p.base_unit, p.promo, p.source = item.id, day, shop, round(price, 4), qty, unit, b, bu, promo, source
    db.flush()
    sync_sources(db, item)
    return p


# ------------------------------------------------------------------ Läden eines Artikels (v0.38.35)
def sources(db: Session, item_id: int) -> list[SupplierPart]:
    return list(db.scalars(select(SupplierPart).where(SupplierPart.item_id == item_id).order_by(SupplierPart.id)))


def size_for(db: Session, item: Item, shop: str):
    """Packungsgröße im Laden: eigene Angabe an der Bezugsquelle, sonst die am Artikel. -> Objekt mit pack_qty/pack_unit oder None"""
    k = suppliers.shop_key(shop)
    sp = next((x for x in sources(db, item.id) if x.size_qty and suppliers.shop_key(x.supplier.name) == k), None)
    return SimpleNamespace(pack_qty=sp.size_qty, pack_unit=sp.size_unit) if sp is not None else food.of_item(db, item.id)


def latest(db: Session, item_id: int) -> dict[str, PricePoint]:
    """Letzter Preis je Laden."""
    return {suppliers.shop_key(p.shop): p for p in points(db, item_id)}


def sync_sources(db: Session, item: Item) -> None:
    """Letzten Preis an den Läden des Artikels nachführen, damit Einkaufsliste und Preisvergleich ihn kennen."""
    sps = sources(db, item.id)
    if item.kind != food.KIND or not sps:
        return
    last = latest(db, item.id)
    u = (item.unit or "").lower()
    for sp in sps:
        p = last.get(suppliers.shop_key(sp.supplier.name))
        val = None
        if p is not None and (p.unit == "kg") == (u in ("g", "kg")):
            val = p.price / 1000 if u == "g" else p.price
        for old in db.scalars(select(PriceInfo).where(PriceInfo.supplier_part_id == sp.id)):
            db.delete(old)
        if val is not None:
            db.add(PriceInfo(item_id=item.id, supplier_part_id=sp.id, min_qty=1, unit_price=round(val, 6), date=datetime.combine(p.date, datetime.min.time()), source="preisverlauf"))
        db.flush()
        db.expire(sp, ["prices"])


def shop_rows(db: Session, item: Item) -> list[dict]:
    """Läden für die Artikelseite: eingetragene und solche, von denen es nur Preise gibt. Bevorzugte zuerst, dann nach Grundpreis."""
    last, f, out, seen = latest(db, item.id), food.of_item(db, item.id), [], set()
    comma = lambda v: "" if v is None else f"{v:g}".replace(".", ",")  # noqa: E731

    def row(sp, name, p):
        q, u = (sp.size_qty, sp.size_unit) if sp is not None and sp.size_qty else (f.pack_qty, f.pack_unit) if f is not None else (None, "")
        return {"id": sp.id if sp is not None else None, "name": name, "branch": sp.branch if sp is not None else "", "url": sp.url if sp is not None else "",
                "preferred": sp is not None and sp.preferred, "point": p, "price": f"{p.price:.2f}".replace(".", ",") if p else "", "unit": p.unit if p else "kg" if item.unit in ("g", "kg") else "Stk",
                "size_qty": comma(q), "size_unit": u or "g", "size_text": food.amount_text(q, u) if q else "", "best": False}

    for sp in sources(db, item.id):
        k = suppliers.shop_key(sp.supplier.name)
        seen.add(k)
        out.append(row(sp, sp.supplier.name, last.get(k)))
    out += [row(None, p.shop, p) for k, p in last.items() if k not in seen and k != "unbekannt"]
    out.sort(key=lambda x: (not x["preferred"], x["point"] is None, x["point"].base_price if x["point"] else 0, x["name"].lower()))
    priced = [x for x in out if x["point"]]
    if len({x["point"].shop for x in priced}) > 1 and len({x["point"].base_unit for x in priced}) == 1:
        low = min(x["point"].base_price for x in priced)
        for x in priced:
            x["best"] = x["point"].base_price == low
    return out


def save_source(db: Session, item: Item, supplier, data: dict, sp: SupplierPart | None = None, price: float | None = None) -> SupplierPart:
    """Laden am Lebensmittel eintragen oder ändern. data: branch, url, preferred, size_qty, size_unit, price_unit. price None = Preis nicht anfassen."""
    branch = re.sub(r"\s+", " ", data.get("branch") or "").strip()[:80]
    twin = next((x for x in sources(db, item.id) if x.supplier_id == supplier.id and x.branch.lower() == branch.lower() and x is not sp), None)
    if twin is not None and sp is not None:
        raise ValueError(f"{supplier.name}{' ' + branch if branch else ''} ist bei diesem Artikel schon eingetragen.")
    sp = sp or twin
    if sp is None:
        sp = SupplierPart(item_id=item.id, supplier_id=supplier.id)
        db.add(sp)
    sp.supplier_id, sp.branch, sp.url, sp.preferred = supplier.id, branch, data.get("url") or "", bool(data.get("preferred"))
    qty, unit = data.get("size_qty"), str(data.get("size_unit") or "g")
    if qty is not None and (qty <= 0 or unit.lower() not in food.UNITS):
        raise ValueError("Packungsgröße muss größer als 0 sein.")
    f = food.of_item(db, item.id)
    if f is None or (qty and not f.pack_qty):  # erste Angabe gilt für den Artikel
        food.save_item(db, {"pack_qty": qty, "pack_unit": unit} if qty else {}, None, item)
        f = food.of_item(db, item.id)
    sp.size_qty, sp.size_unit = None, ""
    if qty:
        u, factor = food.UNITS[unit.lower()]
        if (round(qty * factor, 3), u) != (f.pack_qty, f.pack_unit):
            sp.size_qty, sp.size_unit = round(qty * factor, 3), u
    db.flush()
    db.refresh(sp)
    if sp.preferred:
        for x in sources(db, item.id):
            if x is not sp:
                x.preferred = False
    rebase(db, item)
    if price is not None:
        k, pu = suppliers.shop_key(supplier.name), "kg" if data.get("price_unit") == "kg" else "Stk"
        old = latest(db, item.id).get(k)
        if old is None or (round(old.price, 2), old.unit) != (round(price, 2), pu):
            if old is not None and old.line_id is None and old.date == date.today():  # heute schon von Hand eingetragen: korrigieren
                db.delete(old)
                db.flush()
            add_point(db, item, date.today(), supplier.name, price, 1, pu)
    sync_sources(db, item)
    return sp


def rebase(db: Session, item: Item) -> int:
    """Packungsgröße geändert: Grundpreise neu rechnen."""
    size, n = {}, 0
    for p in db.scalars(select(PricePoint).where(PricePoint.item_id == item.id)):
        if p.shop not in size:
            size[p.shop] = size_for(db, item, p.shop)
        new = base_of(p.price, p.unit, size[p.shop])
        if new != (p.base_price, p.base_unit):
            p.base_price, p.base_unit = new
            n += 1
    return n


# ------------------------------------------------------------------ Bons
def shop_key(shop: str) -> str:
    return re.sub(r"\s+", " ", (shop or "").lower()).strip()[:80]


def text_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w%,]+", " ", (text or "").lower())).strip()[:200]


def _clean(rows: list) -> list[dict]:
    out = []
    for r in rows:
        x = receipt_parse.line(str(r.get("text") or ""), receipt_parse.num(r.get("qty") or 1) or 1, "kg" if r.get("unit") == "kg" else "Stk", receipt_parse.num(r.get("unit_price")),
                               abs(receipt_parse.num(r.get("discount"))))
        if x["text"]:
            out.append(x)
    return out


def store(db: Session, data: dict, source: str, user_id: int | None, ext_id: str | None = None) -> Receipt:
    """Bon speichern; schon bekannte Bontexte werden gleich zugeordnet, Pfand und Tüten ignoriert."""
    lines = _clean(data.get("lines") or [])
    if not lines:
        raise ValueError("Der Bon enthält keine Positionen.")
    try:
        day = date.fromisoformat(str(data.get("date") or ""))
    except ValueError as e:
        raise ValueError("Bitte das Datum des Bons angeben.") from e
    if day > date.today() + timedelta(days=1):
        raise ValueError("Das Datum des Bons liegt in der Zukunft.")
    typed = (data.get("shop") or "").strip()[:80] or "Unbekannt"
    shop = suppliers.shop_label(suppliers.ensure_shop(db, typed), typed)
    total = data.get("total") or receipt_parse.total_of(lines)
    if ext_id is None and db.scalar(select(Receipt.id).where(Receipt.shop == shop, Receipt.date == day, Receipt.total == total)):
        if not data.get("force"):
            raise ValueError(f"Ein Bon von {shop} vom {day:%d.%m.%Y} mit derselben Summe ist schon erfasst.")
    r = Receipt(shop=shop, source=source, ext_id=ext_id, date=day, total=total, created_by=user_id)
    db.add(r)
    db.flush()
    known = {m.text_key: m for m in db.scalars(select(ReceiptMap).where(ReceiptMap.shop_key.in_({shop_key(typed), shop_key(shop)})))}
    for i, x in enumerate(lines):
        ln = ReceiptLine(receipt_id=r.id, position=i, text=x["text"], qty=x["qty"], unit=x["unit"], unit_price=x["unit_price"], discount=x["discount"])
        db.add(ln)
        db.flush()
        m = known.get(text_key(x["text"]))
        if m is not None and m.item_id:
            _link(db, ln, r, db.get(Item, m.item_id))
        elif m is not None or x["ignore"] or x["unit_price"] <= 0:
            ln.status = "ignored"
    db.flush()
    return r


def _link(db: Session, ln: ReceiptLine, r: Receipt, item: Item) -> None:
    ln.status, ln.item_id = "mapped", item.id
    price = net_price(ln)
    if price > 0:
        add_point(db, item, r.date, r.shop, price, ln.qty, ln.unit, ln.discount > 0, r.source, ln)


def _same(db: Session, ln: ReceiptLine, shop: str) -> list[ReceiptLine]:
    k = text_key(ln.text)
    rows = db.scalars(select(ReceiptLine).join(Receipt, ReceiptLine.receipt_id == Receipt.id).where(func.lower(Receipt.shop) == shop.lower(), ReceiptLine.status != "mapped"))
    return [x for x in rows if text_key(x.text) == k]


def assign(db: Session, ln: ReceiptLine, item: Item | None) -> int:
    """Bonzeile einem Artikel zuordnen (None = ignorieren), für diesen Laden merken und auf alle offenen gleichen Zeilen anwenden."""
    r = db.get(Receipt, ln.receipt_id)
    m = db.scalar(select(ReceiptMap).where(ReceiptMap.shop_key == shop_key(r.shop), ReceiptMap.text_key == text_key(ln.text)))
    if m is None:
        m = ReceiptMap(shop_key=shop_key(r.shop), text_key=text_key(ln.text))
        db.add(m)
    m.item_id = item.id if item is not None else None
    rows = {x.id: x for x in [ln, *_same(db, ln, r.shop)]}.values()
    for x in rows:
        if item is None:
            for p in db.scalars(select(PricePoint).where(PricePoint.line_id == x.id)):
                db.delete(p)
            x.status, x.item_id = "ignored", None
        else:
            _link(db, x, db.get(Receipt, x.receipt_id), item)
    db.flush()
    return len(rows)


def reopen(db: Session, ln: ReceiptLine) -> None:
    """Zuordnung aufheben und vergessen."""
    r = db.get(Receipt, ln.receipt_id)
    for p in db.scalars(select(PricePoint).where(PricePoint.line_id == ln.id)):
        db.delete(p)
    for m in db.scalars(select(ReceiptMap).where(ReceiptMap.shop_key == shop_key(r.shop), ReceiptMap.text_key == text_key(ln.text))):
        db.delete(m)
    ln.status, ln.item_id = "open", None
    db.flush()


ABBR = {"voll": "vollmilch", "fri": "frisch", "kart": "kartoffeln", "tom": "tomaten", "jog": "joghurt", "joghu": "joghurt", "schoko": "schokolade", "hae": "hähnchen", "hähn": "hähnchen", "spag": "spaghetti", "but": "butter"}


def _words(s: str) -> list[str]:
    return [ABBR.get(w, w) for w in re.findall(r"[a-zäöüß]{2,}", (s or "").lower())]


def suggestions(db: Session, text: str, foods: list[FoodItem] | None = None, limit: int = 4) -> list[dict]:
    """Passende Lebensmittel zu einem Bontext: ähnlicher Name, gleiche Wörter (auch abgekürzt) oder gleicher Zutatenname."""
    foods = foods if foods is not None else list(db.scalars(select(FoodItem)))
    words, ingredient = _words(text), food_names.suggest(text)
    joined, out = " ".join(words), []
    for f in foods:
        target = _words(f"{f.item.name} {f.brand}")
        ratio = difflib.SequenceMatcher(None, joined, " ".join(_words(f.item.name))).ratio()
        hit = sum(1 for w in words if any(t.startswith(w) or w.startswith(t) for t in target if len(t) > 2)) / len(words) if words else 0
        score = 0.5 * ratio + 0.4 * hit + (0.25 if f.ingredient and food_names.key(f.ingredient) == food_names.key(ingredient) else 0)
        if score >= 0.4:
            out.append({"id": f.item_id, "name": f.item.name, "score": round(score, 2)})
    return sorted(out, key=lambda x: -x["score"])[:limit]


def nice_name(text: str) -> str:
    """„BIO VOLLMILCH 3,5%“ -> „Bio Vollmilch 3,5%“ als Vorschlag für die Neuanlage."""
    return " ".join(w.capitalize() if w.isupper() and len(w) > 2 else w for w in text.split())


def open_lines(db: Session) -> list[ReceiptLine]:
    """Nicht zugeordnet: je Laden und Bontext einmal, neueste zuerst."""
    seen, out = set(), []
    for x in db.scalars(select(ReceiptLine).where(ReceiptLine.status == "open").order_by(ReceiptLine.id.desc())):
        k = (shop_key(x.receipt.shop), text_key(x.text))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def stock_lines(db: Session, r: Receipt, picks: list[int], location_id: int | None, user_id: int | None) -> int:
    """Gekaufte Lebensmittel als Vorrat einbuchen (ohne MHD, das wird nachgetragen)."""
    n = 0
    for x in db.scalars(select(ReceiptLine).where(ReceiptLine.receipt_id == r.id, ReceiptLine.id.in_(picks), ReceiptLine.stocked.is_(False), ReceiptLine.item_id.is_not(None))):
        item = db.get(Item, x.item_id)
        f = food.of_item(db, item.id)
        qty = x.qty
        if x.unit == "kg":  # 0,692 kg Bananen: bei losen Artikeln in deren Einheit, sonst als ein Stück
            u = (item.unit or "").lower()
            qty = x.qty * 1000 if u == "g" else x.qty if u == "kg" else x.qty * 1000 / f.pack_qty if f and f.pack_qty and f.pack_unit == "g" else 1
        food.add(db, item, location_id, round(qty, 3), None, "mhd", user_id)
        x.stocked = True
        n += 1
    return n


# ------------------------------------------------------------------ Auswertung
def points(db: Session, item_id: int) -> list[PricePoint]:
    return list(db.scalars(select(PricePoint).where(PricePoint.item_id == item_id).order_by(PricePoint.date, PricePoint.id)))


def _median(ps: list[PricePoint]) -> float | None:
    """Üblicher Grundpreis: Aktionen zählen nur, wenn es nichts anderes gibt."""
    reg = [p.base_price for p in ps if not p.promo] or [p.base_price for p in ps]
    return round(statistics.median(reg), 4) if reg else None


def yoy(ps: list[PricePoint], today: date | None = None) -> dict | None:
    """Veränderung zum Vorjahr: üblicher Preis der letzten 90 Tage (sonst der letzte Preis) gegen ein Jahr davor (±60 Tage). None ohne Vergleich."""
    if not ps:
        return None
    today = today or date.today()
    unit = ps[-1].base_unit
    ps = [p for p in ps if p.base_unit == unit]
    now = [p for p in ps if p.date > today - timedelta(days=90)] or ps[-1:]
    ref = max(p.date for p in now) - timedelta(days=365)
    old = [p for p in ps if abs((p.date - ref).days) <= 60 and p not in now]
    a, b = _median(old), _median(now)
    return {"old": a, "new": b, "unit": unit, "pct": round(100 * (b - a) / a, 1)} if a and b else None


def increases(db: Session, today: date | None = None) -> list[dict]:
    out = []
    for iid in db.scalars(select(PricePoint.item_id).distinct()):
        if (y := yoy(points(db, iid), today)):
            out.append({"item": db.get(Item, iid), **y})
    return sorted(out, key=lambda x: -x["pct"])


def basket_index(db: Session, today: date | None = None) -> list[tuple[str, float]]:
    """Eigener Warenkorb-Index (erster Monat = 100): verketteter Index über alle Artikel, gewichtet mit der insgesamt gekauften Menge.

    Verglichen werden immer nur Artikel, die im Vormonat schon einen Preis hatten – neue Artikel lassen den Index nicht springen.
    Ohne neuen Einkauf gilt der letzte Preis weiter.
    """
    today = today or date.today()
    data: dict[int, dict[str, list[float]]] = {}
    weight: dict[int, float] = {}
    units: dict[int, str] = {}
    for p in db.scalars(select(PricePoint).order_by(PricePoint.date.desc())):
        if units.setdefault(p.item_id, p.base_unit) != p.base_unit:
            continue
        data.setdefault(p.item_id, {}).setdefault(p.date.strftime("%Y-%m"), []).append(p.base_price)
        weight[p.item_id] = weight.get(p.item_id, 0) + p.qty * p.price / (p.base_price or 1)
    if not data:
        return []
    first = min(min(m) for m in data.values())
    months, (y, m) = [], map(int, first.split("-"))
    while (y, m) <= (today.year, today.month):
        months.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    last: dict[int, float] = {}
    out, idx = [], 100.0
    for mo in months:
        cur = {i: (statistics.mean(d[mo]) if mo in d else last.get(i)) for i, d in data.items()}
        both = [i for i in data if last.get(i) and cur.get(i)]
        den = sum(weight[i] * last[i] for i in both)
        if den:
            idx *= sum(weight[i] * cur[i] for i in both) / den
        last = {i: v for i, v in cur.items() if v}
        out.append((mo, round(idx, 1)))
    return out


def shops(db: Session, item_id: int | None = None, days: int = 365, today: date | None = None) -> list[dict]:
    """Ladenvergleich. Mit Artikel: üblicher Grundpreis je Laden. Ohne: mittlerer Abstand zum günstigsten Laden bei Artikeln, die es in mehreren gab."""
    since = (today or date.today()) - timedelta(days=days)
    q = select(PricePoint).where(PricePoint.date >= since)
    by: dict[tuple[int, str], dict[str, list[PricePoint]]] = {}
    for p in db.scalars(q.where(PricePoint.item_id == item_id) if item_id else q):
        by.setdefault((p.item_id, p.base_unit), {}).setdefault(p.shop, []).append(p)
    if item_id:
        return sorted(({"shop": s, "price": _median(ps), "unit": u, "n": len(ps)} for (_i, u), d in by.items() for s, ps in d.items()), key=lambda x: x["price"])
    rel: dict[str, list[float]] = {}
    for d in by.values():
        if len(d) < 2:
            continue
        med = {s: _median(ps) for s, ps in d.items()}
        low = min(med.values())
        for s, v in med.items():
            rel.setdefault(s, []).append(100 * (v / low - 1))
    return sorted(({"shop": s, "pct": round(statistics.mean(v), 1), "n": len(v)} for s, v in rel.items()), key=lambda x: x["pct"])


# ------------------------------------------------------------------ Lidl Plus
def lidl_state(db: Session) -> dict:
    return {"enabled": False, "last": "", "error": "", "count": 0, "has_token": bool((get_setting(db, LIDL_SECRET, {}) or {}).get("token")), **(get_setting(db, LIDL, {}) or {})}


def lidl_token(db: Session) -> str:
    return vault.unseal((get_setting(db, LIDL_SECRET, {}) or {}).get("token") or "")


def save_lidl_token(db: Session, token: str) -> None:
    set_setting(db, LIDL_SECRET, {"token": vault.seal(token.strip())} if token.strip() else {})


def _save_state(db: Session, **kw) -> None:
    st = get_setting(db, LIDL, {}) or {}
    set_setting(db, LIDL, {**st, **kw})


async def lidl_fetch(db: Session, user_id: int | None = None, pause: float = 0.6, limit: int = 200) -> dict:
    """Neue Bons holen. Fehler landen sichtbar in der Einstellung, schon geholte Bons bleiben gespeichert."""
    from . import collection_market
    from .providers import ProviderError
    from .providers.lidl import Lidl

    new, error, skipped = 0, "", 0
    async with collection_market.new_client() as client:
        api = Lidl(lidl_token(db), client)
        try:
            known = set(db.scalars(select(Receipt.ext_id).where(Receipt.ext_id.is_not(None))))
            for n, tid in enumerate(await api.ids({k.removeprefix("lidl:") for k in known}, limit)):
                if n and pause:
                    await asyncio.sleep(pause)
                data = receipt_parse.parse_lidl(await api.ticket(tid))
                try:
                    store(db, data, "lidl", user_id, f"lidl:{tid}")
                    new += 1
                except ValueError as e:
                    skipped += 1
                    log.info("Lidl-Bon übersprungen: %s", e)
                db.commit()
        except ProviderError as e:
            error = str(e)
            log.warning("Lidl Plus: %s", error)
        except (KeyError, TypeError, AttributeError) as e:
            db.rollback()
            error = f"Lidl Plus: unerwartetes Format ({type(e).__name__}) – die Schnittstelle hat sich vermutlich geändert."
            log.warning("%s", error)
        if api.rotated:
            save_lidl_token(db, api.rotated)
    if not error and skipped and not new:
        error = f"{skipped} Bon(s) ohne lesbare Positionen – das Bon-Format hat sich vermutlich geändert."
    _save_state(db, last=datetime.now().replace(microsecond=0).isoformat(), error=error, count=new, tried=date.today().isoformat())
    db.commit()
    return {"new": new, "error": error}


async def loop() -> None:
    """Einmal am Tag ab 5 Uhr, nur wenn eingeschaltet."""
    from .. import db as dbmod

    while True:
        await asyncio.sleep(900)
        try:
            with dbmod.session_scope() as db:
                st = lidl_state(db)
                if st["enabled"] and st["has_token"] and datetime.now().hour >= 5 and (get_setting(db, LIDL, {}) or {}).get("tried") != date.today().isoformat():
                    log.info("Lidl Plus: %s", await lidl_fetch(db))
        except Exception:  # noqa: BLE001
            log.exception("Lidl-Plus-Abruf fehlgeschlagen")
