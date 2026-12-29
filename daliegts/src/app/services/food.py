"""Vorräte (v0.38.32): Lebensmittel sind Artikel der Art „lebensmittel“, das MHD steht am Bestand.

* Jeder Bestand hat genau ein Datum (StockLot.expiry) und eine Art (expiry_kind: mhd | verbrauch). Gleiche Ware mit anderem Datum am selben
  Ort ist ein eigener Bestand (services/stock.py führt Lebensmittel nur bei gleichem Datum zusammen).
* Zutatenname, Marke und Packungsgröße stehen in FoodItem. Menge des Bestands = Packungen, bei loser Ware Gramm/Milliliter/Stück.
* Ausbuchen läuft über die normale Bestandshistorie, mit ref „food:used“, „food:waste:<Grund>“, „food:frozen“ – daraus kommt die Statistik.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FoodItem, Item, Location, StockLot, StockMovement
from ..security import get_setting
from . import stock as stocksvc
from .food_names import key, suggest
from .locations import TreeCache

KIND = "lebensmittel"
EXPIRY_KINDS = {"mhd": "MHD", "verbrauch": "Verbrauchsdatum"}
REASONS = {"abgelaufen": "abgelaufen", "verdorben": "verdorben", "nicht_gemocht": "schmeckt nicht", "zu_viel": "zu viel gekauft", "sonstiges": "sonstiges"}
UNITS = {"g": ("g", 1), "kg": ("g", 1000), "ml": ("ml", 1), "cl": ("ml", 10), "l": ("ml", 1000), "stk": ("Stk", 1), "stück": ("Stk", 1), "pck": ("Stk", 1), "": ("", 1)}
DEFAULTS = {"lead": [7, 3, 1], "time": "17:00", "targets": [], "freeze_days": 90, "freeze_location": None}
SETTING = "food"
GONE = ("lost", "used")


def config(db: Session) -> dict:
    return {**DEFAULTS, **(get_setting(db, SETTING, {}) or {})}


# ------------------------------------------------------------------ Datum
def parse_expiry(raw: str, today: date | None = None) -> date | None:
    """„0327“/„03.27“/„03/2027“ -> 31.03.2027 (Monatsende), „150327“/„15.03.27“ -> 15.03.2027, „2027-03-15“. Leer -> None, Unsinn -> ValueError."""
    s = (raw or "").strip()
    if not s:
        return None
    try:
        if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.fullmatch(r"(\d{1,2})[./\- ](\d{1,2})[./\- ](\d{2}|\d{4})", s) or re.fullmatch(r"(\d{2})(\d{2})(\d{2}|\d{4})", s):
            if len(s) == 6 and s.isdigit() and int(m[2]) > 12 and 1 <= int(s[:2]) <= 12 and s[2:4] == "20":  # „032027“ = 03/2027
                return month_end(int(s[2:]), int(s[:2]))
            return date(_year(m[3]), int(m[2]), int(m[1]))
        if m := re.fullmatch(r"(\d{1,2})[./\- ](\d{2}|\d{4})", s) or re.fullmatch(r"(\d{2})(\d{2})", s):
            return month_end(_year(m[2]), int(m[1]))
    except ValueError:
        pass
    raise ValueError(f"„{s[:20]}“ ist kein Datum. Beispiele: 15.03.27, 0327 für 03/2027.")


def _year(v: str) -> int:
    return int(v) if len(v) == 4 else 2000 + int(v)


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


# ------------------------------------------------------------------ Artikel
def of_item(db: Session, item_id: int) -> FoodItem | None:
    return db.scalar(select(FoodItem).where(FoodItem.item_id == item_id))


def save_item(db: Session, data: dict, user_id: int | None, item: Item | None = None) -> Item:
    """Lebensmittel anlegen oder Angaben ändern. data: name, ingredient, brand, pack_qty, pack_unit, unit, category, barcode, image."""
    from .codes import add_item_code
    from .items import create_item, ensure_category_path, reindex

    name = (data.get("name") or "").strip()
    if item is None:
        if not name:
            raise ValueError("Name fehlt.")
        cat = ensure_category_path(db, "Lebensmittel")
        item = create_item(db, name[:255], user_id, kind=KIND, category_id=cat.id if cat else None, unit=(data.get("unit") or "Stk")[:10])
        db.add(FoodItem(item_id=item.id, ingredient=(data.get("ingredient") or "").strip()[:120] or suggest(name, None, data.get("brand") or "")))
        db.flush()
    f = of_item(db, item.id)
    if f is None:  # vorhandener Artikel wird zum Lebensmittel
        item.kind = KIND
        f = FoodItem(item_id=item.id, ingredient=suggest(item.name))
        db.add(f)
    if name:
        item.name = name[:255]
    if data.get("unit"):
        item.unit = data["unit"][:10]
    if (data.get("ingredient") or "").strip():
        f.ingredient = data["ingredient"].strip()[:120]
    for k, n in (("brand", 120), ("pack_unit", 10)):
        if data.get(k) is not None:
            setattr(f, k, str(data[k]).strip()[:n])
    if data.get("category"):
        f.off_category = data["category"][:120]
    if "pack_qty" in data:
        f.pack_qty = data["pack_qty"] or None
    size = (f.pack_qty, f.pack_unit)
    if f.pack_qty and f.pack_unit.lower() in UNITS:  # kg/l einheitlich als g/ml
        u, factor = UNITS[f.pack_unit.lower()]
        f.pack_qty, f.pack_unit = round(f.pack_qty * factor, 3), u or "Stk"
    db.flush()
    if size[0]:  # Packungsgröße nachgetragen oder geändert: Grundpreise neu rechnen (v0.38.33)
        from .prices import rebase

        rebase(db, item)
    if data.get("image") and not item.image:
        item.image = data["image"]
    if data.get("barcode"):
        add_item_code(db, item.id, data["barcode"], "barcode", "vorraete")
    item.description = " · ".join(x for x in (f.brand, amount_text(f.pack_qty, f.pack_unit) if f.pack_qty else "", f.ingredient) if x)
    item.tags = ", ".join(x for x in ("Lebensmittel", f.ingredient) if x)
    reindex(db, item)
    return item


def amount_text(v: float | None, unit: str) -> str:
    if v is None:
        return ""
    if unit in ("g", "ml") and v >= 1000:
        v, unit = v / 1000, {"g": "kg", "ml": "l"}[unit]
    return f"{round(v, 3):g} {unit}".replace(".", ",").strip()


def amount(lot: StockLot, f: FoodItem | None) -> tuple[float, str]:
    """Inhalt des Bestands in Grundeinheit: 2 Packungen à 500 g -> (1000, g)."""
    q = lot.quantity or 0
    if f is not None and f.pack_qty:
        return round(q * f.pack_qty, 3), f.pack_unit or "Stk"
    u, factor = UNITS.get((lot.item.unit or "").lower(), (lot.item.unit, 1))
    return round(q * factor, 3), u or "Stk"


def loose(lot: StockLot) -> bool:
    return (lot.item.unit or "").lower() in ("g", "kg", "ml", "cl", "l")


# ------------------------------------------------------------------ Vorlauf
def parse_lead(raw) -> list[int]:
    """„7, 3, 1“ -> [7, 3, 1]"""
    vals = raw if isinstance(raw, list) else re.findall(r"\d+", str(raw or ""))
    return sorted({min(int(v), 730) for v in vals}, reverse=True)


class Leads:
    """Vorlauf je Lagerort: eigener Wert, sonst der des nächsten übergeordneten Orts, sonst die allgemeine Einstellung."""

    def __init__(self, db: Session, tc: TreeCache | None = None):
        self.tc = tc or TreeCache(db)
        self.default = parse_lead(config(db)["lead"]) or [7, 3, 1]
        self.own = {i: parse_lead(v) for i, v in db.execute(select(Location.id, Location.expiry_lead).where(Location.expiry_lead != ""))}

    def of(self, loc_id: int | None) -> list[int]:
        for i in ([loc_id, *reversed(self.tc.ancestors(loc_id))] if loc_id else []):
            if self.own.get(i):
                return self.own[i]
        return self.default

    def stage(self, lot: StockLot, today: date) -> int | None:
        """Erreichte Stufe: -1 abgelaufen, sonst der kleinste Vorlauf, der schon greift; None = noch Zeit."""
        days = (lot.expiry - today).days
        if days < 0:
            return -1
        return min((s for s in {0, *self.of(lot.location_id)} if s >= days), default=None)


def lots(db: Session, item_id: int | None = None) -> list[StockLot]:
    q = select(StockLot).join(Item, StockLot.item_id == Item.id).where(Item.kind == KIND, StockLot.status.notin_(GONE), StockLot.quantity > 0)
    if item_id:
        q = q.where(StockLot.item_id == item_id)
    return sorted(db.scalars(q).unique(), key=lambda x: (x.expiry or date.max, x.id))


def rows(db: Session, today: date | None = None, only_due: bool = False, item_id: int | None = None) -> list[dict]:
    """Bestände für Liste, Sensoren und Mitteilung, nach Ablauf sortiert. state: expired | soon | ok | none"""
    today = today or date.today()
    tc = TreeCache(db)
    leads = Leads(db, tc)
    foods = {f.item_id: f for f in db.scalars(select(FoodItem))}
    out = []
    for x in lots(db, item_id):
        stage = leads.stage(x, today) if x.expiry else None
        state = "none" if not x.expiry else "expired" if stage == -1 else "soon" if stage is not None else "ok"
        if only_due and state not in ("expired", "soon"):
            continue
        f = foods.get(x.item_id)
        out.append({"lot": x, "food": f, "id": x.id, "item_id": x.item_id, "name": x.item.name, "ingredient": f.ingredient if f else "", "expiry": x.expiry,
                    "kind": x.expiry_kind, "days": (x.expiry - today).days if x.expiry else None, "stage": stage, "state": state,
                    "location": tc.path(x.location_id) if x.location_id else "", "amount": amount_text(*amount(x, f)),
                    "count": f"{x.quantity:g} {x.item.unit}".replace(".", ",")})
    return out


def days_text(days: int | None) -> str:
    if days is None:
        return "ohne Datum"
    if days < 0:
        return f"seit {-days} Tag{'en' if days != -1 else ''} abgelaufen"
    return {0: "heute", 1: "morgen"}.get(days, f"in {days} Tagen")


# ------------------------------------------------------------------ Ausbuchen
def one(lot: StockLot) -> float:
    """„Verbraucht“ meint eine Packung; lose Ware und Reste ganz."""
    q = lot.quantity or 0
    return q if loose(lot) or q <= 1 else 1.0


def _take(db: Session, lot: StockLot, qty: float, user_id: int | None, note: str, ref: str) -> None:
    stocksvc.remove_stock(db, lot, qty, user_id, note, ref=ref)
    if (lot.quantity or 0) <= 1e-6:
        lot.quantity, lot.status = 0, "used"
    db.flush()


def act(db: Session, lot: StockLot, what: str, user_id: int | None = None, qty: float | None = None, reason: str = "", expiry: date | None = None,
        location_id: int | None = None, kind: str = "") -> StockLot:
    if lot.item.kind != KIND or lot.status in GONE:
        raise stocksvc.StockError("Dieser Bestand ist schon ausgebucht.")
    if qty is not None and not 0 < qty <= (lot.quantity or 0) + 1e-6:
        raise stocksvc.StockError(f"Menge muss zwischen 0 und {lot.quantity:g} liegen.")
    if what == "used":
        _take(db, lot, qty if qty is not None else one(lot), user_id, "Verbraucht", "food:used")
    elif what == "half":
        _take(db, lot, round(one(lot) / 2, 3), user_id, "Halb verbraucht", "food:used")
    elif what == "waste":
        r = reason if reason in REASONS else "sonstiges"
        _take(db, lot, qty if qty is not None else lot.quantity, user_id, f"Weggeworfen: {REASONS[r]}", f"food:waste:{r}")
    elif what in ("date", "nodate"):  # MHD nachtragen (v0.38.33), ändern oder entfernen (v0.38.35)
        if what == "date" and expiry is None:
            raise stocksvc.StockError("Bitte ein Datum angeben.")
        set_expiry(db, lot, expiry if what == "date" else None, kind, user_id)
    elif what in ("frozen", "good"):
        cfg = config(db)
        frozen = what == "frozen"
        if expiry is None and not frozen:
            raise stocksvc.StockError("Bitte ein neues Datum angeben.")
        expiry = expiry or date.today() + timedelta(days=int(cfg["freeze_days"]))
        target = location_id or (cfg["freeze_location"] if frozen else None)
        if target and db.get(Location, target) is None:
            target = None
        old = lot.expiry
        lot.expiry, lot.expiry_kind = expiry, "mhd"
        stocksvc._move(db, lot.item, lot, "edited", 0, user_id, frm=lot.location_id, to=target or lot.location_id, ref=f"food:{what}",
                       note=("Eingefroren" if frozen else "Noch gut") + f": Datum {old:%d.%m.%Y} → {expiry:%d.%m.%Y}" if old else ("Eingefroren" if frozen else "Noch gut"))
        db.flush()
        if target and target != lot.location_id:
            lot = stocksvc.move_stock(db, lot, target, None, user_id, note="Eingefroren")
    else:
        raise stocksvc.StockError("Unbekannte Aktion.")
    return lot


def set_expiry(db: Session, lot: StockLot, expiry: date | None, kind: str = "", user_id: int | None = None) -> bool:
    """MHD eines Bestands ändern (None = entfernen), mit Eintrag in Bestandshistorie und Audit-Log. -> hat sich etwas geändert?"""
    from . import audit

    old, before = lot.expiry, audit.snapshot(lot)
    kind = (kind if kind in EXPIRY_KINDS else lot.expiry_kind) if expiry else "mhd"
    if (old, lot.expiry_kind) == (expiry, kind):
        return False
    lot.expiry, lot.expiry_kind = expiry, kind
    text = lambda d: f"{d:%d.%m.%Y}" if d else "ohne"  # noqa: E731
    note = f"{EXPIRY_KINDS[kind]}: {text(old)} → {text(expiry)}"
    stocksvc._move(db, lot.item, lot, "edited", 0, user_id, frm=lot.location_id, to=lot.location_id, ref="food:date", note=note)
    audit.log(db, user_id, "update", "lot", lot.id, f"{lot.item.name}, {note}", audit.diff(before, audit.snapshot(lot)))
    db.flush()
    return True


def add(db: Session, item: Item, location_id: int | None, qty: float, expiry: date | None, kind: str = "mhd", user_id: int | None = None) -> StockLot:
    if qty <= 0:
        raise stocksvc.StockError("Menge fehlt.")
    return stocksvc.add_stock(db, item, location_id, qty, user_id, "Vorrat", expiry=expiry, expiry_kind=kind if kind in EXPIRY_KINDS else "mhd")


def stats(db: Session, days: int = 365) -> dict:
    since = datetime.now() - timedelta(days=days)
    out = {"used": 0, "waste": 0, "reasons": {}}
    for ref in db.scalars(select(StockMovement.ref).where(StockMovement.ref.like("food:%"), StockMovement.ts >= since)):
        if ref == "food:used":
            out["used"] += 1
        elif ref.startswith("food:waste:"):
            out["waste"] += 1
            r = REASONS.get(ref.split(":")[2], "sonstiges")
            out["reasons"][r] = out["reasons"].get(r, 0) + 1
    total = out["used"] + out["waste"]
    out["share"] = round(100 * out["waste"] / total) if total else 0
    return out


# ------------------------------------------------------------------ Schnittstelle (Rezeptbuch)
def api_rows(db: Session, today: date | None = None) -> list[dict]:
    """Je Artikel eine Zeile, der Bestand mit dem frühesten Datum bestimmt Ort, MHD und Tage."""
    by: dict[int, list[dict]] = {}
    for r in rows(db, today):
        by.setdefault(r["item_id"], []).append(r)
    out = []
    for rs in by.values():
        first = rs[0]
        amounts = [amount(r["lot"], r["food"]) for r in rs]
        out.append({"zutat": first["ingredient"] or first["name"], "artikel": first["name"], "artikel_id": first["item_id"],
                    "menge": round(sum(a for a, _ in amounts), 3), "einheit": amounts[0][1], "packungen": round(sum(r["lot"].quantity for r in rs), 3),
                    "ort": first["location"], "mhd": first["expiry"].isoformat() if first["expiry"] else None, "mhd_art": first["kind"], "tage": first["days"],
                    "bestaende": [{"id": r["id"], "menge": a, "einheit": u, "ort": r["location"], "mhd": r["expiry"].isoformat() if r["expiry"] else None, "tage": r["days"]}
                                  for r, (a, u) in zip(rs, amounts, strict=True)]})
    return sorted(out, key=lambda x: (x["tage"] if x["tage"] is not None else 10**6, x["zutat"].lower()))


def consume(db: Session, ingredient: str, qty: float, unit: str, user_id: int | None) -> dict:
    """Zutat ausbuchen, frühestes Datum zuerst. Ohne Einheit bzw. „Stk“ zählen Packungen, wenn es keine passende Inhaltsangabe gibt."""
    if not qty or qty <= 0:
        raise stocksvc.StockError("Menge muss größer als 0 sein.")
    want = key(ingredient)
    if (unit or "").strip().lower() not in UNITS:
        raise stocksvc.StockError(f"Einheit „{unit}“ ist unbekannt (g, kg, ml, l, Stk).")
    base, factor = UNITS[(unit or "").strip().lower()]
    rs = [r for r in rows(db) if key(r["ingredient"]) == want] or [r for r in rows(db) if key(r["name"]) == want]
    if not rs:
        raise LookupError(f"„{ingredient}“ ist nicht im Vorrat.")
    left, done, usable = qty * factor, [], False
    for r in rs:
        lot = r["lot"]
        total, u = amount(lot, r["food"])
        packs = base in ("", "Stk") and u != "Stk"
        if not packs and base and u != base:
            continue
        usable = True
        per = 1.0 if packs else total / lot.quantity
        take = min(lot.quantity, left / per)
        if take <= 1e-9:
            break
        left = round(left - take * per, 6)
        name, before = r["name"], take
        _take(db, lot, round(take, 6), user_id, "Verbraucht (Rezeptbuch)", "food:used")
        done.append({"artikel": name, "menge": round(before * per, 3), "einheit": base or ("Pck" if packs else u), "mhd": r["expiry"].isoformat() if r["expiry"] else None})
        if left <= 1e-6:
            break
    if not usable:
        raise stocksvc.StockError(f"„{ingredient}“ ist im Vorrat in einer anderen Einheit erfasst ({amount(rs[0]['lot'], rs[0]['food'])[1]}).")
    return {"ok": True, "zutat": ingredient, "verbraucht": round(qty * factor - max(left, 0), 3), "einheit": base or "Pck", "fehlt": round(max(left, 0), 3), "bestaende": done}


# ------------------------------------------------------------------ Kalender
def ics(db: Session) -> str:
    esc = lambda s: s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")  # noqa: E731
    now = datetime.now().strftime("%Y%m%dT%H%M%SZ")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//DaLiegts//Vorraete//DE", "X-WR-CALNAME:MHD"]
    for r in rows(db):
        if not r["expiry"]:
            continue
        d = r["expiry"]
        out += ["BEGIN:VEVENT", f"UID:lot-{r['id']}@daliegts", f"DTSTAMP:{now}", f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
                f"SUMMARY:{esc(EXPIRY_KINDS.get(r['kind'], 'MHD') + ': ' + r['name'])}", f"DESCRIPTION:{esc(r['amount'])}", f"LOCATION:{esc(r['location'])}", "END:VEVENT"]
    out.append("END:VCALENDAR")
    folded = []
    for ln in out:  # höchstens 75 Bytes je Zeile (RFC 5545)
        while len(ln.encode()) > 73:
            n = 73
            while len(ln[:n].encode()) > 73:
                n -= 1
            folded.append(ln[:n])
            ln = " " + ln[n:]
        folded.append(ln)
    return "\r\n".join(folded) + "\r\n"
