"""Lieferanten nach Bereich (v0.38.35): Elektronik, Lebensmittel (Läden), Sammlung, Sonstiges – mehrfach möglich.

* Supplier.areas: Schlüssel aus AREAS, durch Komma getrennt. Leer = noch nicht eingeordnet, dann gilt der Vorschlag nach Name.
* Läden aus Kassenbons sind Lieferanten im Bereich Lebensmittel. Abgeglichen wird über den Ladennamen: „REWE Markt GmbH“ = „REWE“.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from ..models import Item, PricePoint, Receipt, Supplier, SupplierPart
from ..security import get_setting, set_setting
from . import audit
from .receipt_parse import SHOPS

log = logging.getLogger("lagerwerk.lieferanten")

AREAS = {"elektronik": "Elektronik/Bauteile", "lebensmittel": "Lebensmittel (Laden)", "sammlung": "Sammlung", "sonstiges": "Sonstiges"}
FOOD = "lebensmittel"
MEDIA = ("tontraeger", "buch", "video")
_E, _S, _O = "elektronik", "sammlung", "sonstiges"
# Name (Wortanfang) -> Bereiche. Marktplätze führen alles, was in die Sammlung oder Werkstatt gehört.
KNOWN = {
    **dict.fromkeys(("reichelt", "pollin", "mouser", "digikey", "digi-key", "tme", "lcsc", "farnell", "conrad", "rs components", "rs-online", "bürklin", "buerklin", "völkner", "voelkner", "elv",
                     "segor", "berrybase", "eckstein", "az-delivery", "funduino", "watterott", "exp-tech", "adafruit", "sparkfun", "jlcpcb", "arrow", "distrelec", "banggood", "kessler"), (_E,)),
    **dict.fromkeys(("ebay", "amazon", "kleinanzeigen"), (_E, _S, _O)), "aliexpress": (_E, _O),
    **dict.fromkeys(("discogs", "jpc", "hhv", "thalia", "hugendubel", "medimops", "momox", "rebuy", "booklooker", "zvab", "eurobuch"), (_S,)),
    **dict.fromkeys(("media markt", "mediamarkt", "saturn"), (_E, _S)),
    **dict.fromkeys(("bauhaus", "obi", "hornbach", "toom", "hagebau", "würth", "ikea"), (_O,)),
    **dict.fromkeys((*(k for k, _ in SHOPS), "dm", "norma", "real", "combi", "famila", "hit", "denns", "alnatura", "basic", "metro", "nahkauf", "budni", "wasgau", "bofrost", "eismann", "flink", "picnic"), (FOOD,)),
}


def item_areas(kind: str) -> tuple[str, ...]:
    """Bereiche, die zur Artikelart passen. Der erste gilt für neue Lieferanten."""
    if kind == FOOD:
        return (FOOD,)
    if kind in MEDIA:
        return (_S,)
    return (_E,) if kind == "bauteil" else (_O, _E)  # Werkzeug, Geräte, Filament … gibt es auch bei Elektronik-Shops


def clean(areas) -> str:
    vals = areas.split(",") if isinstance(areas, str) else areas or ()
    return ",".join(k for k in AREAS if k in {str(v).strip() for v in vals})


def by_name(name: str) -> tuple[str, ...]:
    low = (name or "").strip().lower()
    return next((v for k, v in KNOWN.items() if re.match(rf"{re.escape(k)}(?!\w)", low)), ())


def areas_of(s: Supplier) -> set[str]:
    return set((s.areas or "").split(",")) - {""} or set(by_name(s.name) or (_E,))


def add_area(s: Supplier, area: str) -> None:
    s.areas = clean(areas_of(s) | {area})


@event.listens_for(Supplier, "before_insert")
def _default_area(_mapper, _conn, s: Supplier) -> None:
    """Automatisch angelegte Shops (Vorlagen, Preisabruf, Import) ohne Angabe: nach Name, sonst Elektronik."""
    s.areas = clean(s.areas) or clean(by_name(s.name) or (_E,))


def for_kind(rows: list[Supplier], kind: str) -> list[Supplier]:
    want = set(item_areas(kind))
    return [s for s in rows if want & areas_of(s)]


def classify(db: Session) -> list[tuple[str, str]]:
    """Noch nicht eingeordnete Lieferanten einordnen: bekannter Name plus Artikel, die dort schon gekauft werden; sonst Elektronik."""
    out = []
    for s in list(db.scalars(select(Supplier).where(Supplier.areas == "").order_by(Supplier.name))):
        kinds = set(db.scalars(select(Item.kind).join(SupplierPart, SupplierPart.item_id == Item.id).where(SupplierPart.supplier_id == s.id).distinct()))
        got = set(by_name(s.name))
        got |= {item_areas(k)[0] for k in kinds if not got & set(item_areas(k))}
        s.areas = clean(got or {_E})
        out.append((s.name, ", ".join(AREAS[a] for a in s.areas.split(","))))
    db.flush()
    return out


def setup(db: Session) -> None:
    """Beim Start: neue Spalte füllen, Läden aus schon erfassten Bons einmalig als Lieferanten übernehmen."""
    rows = classify(db)
    if rows:
        text = "; ".join(f"{n}: {a}" for n, a in rows)
        log.info("Lieferanten eingeordnet: %s", text)
        audit.log(db, None, "update", "supplier", None, f"{len(rows)} Lieferanten automatisch eingeordnet – {text}")
    if not get_setting(db, "suppliers.shops_v03835"):
        for shop in sorted({x for m in (Receipt, PricePoint) for x in db.scalars(select(m.shop).distinct())}):
            ensure_shop(db, shop)
        set_setting(db, "suppliers.shops_v03835", True)
    db.flush()


# ------------------------------------------------------------------ Läden
def shop_name(name: str) -> str:
    """„REWE Markt GmbH“ -> „REWE“, Unbekanntes unverändert."""
    n = re.sub(r"\s+", " ", name or "").strip()
    low = n.lower()
    return next((label for k, label in SHOPS if re.match(rf"{re.escape(k)}(?!\w)", low) or low == label.lower()), n)


def shop_key(name: str) -> str:
    return shop_name(name).lower()[:80]


def find_shop(db: Session, name: str) -> Supplier | None:
    rows = list(db.scalars(select(Supplier).order_by(Supplier.active.desc(), Supplier.id)))
    low = re.sub(r"\s+", " ", name or "").strip().lower()
    return next((s for s in rows if s.name.lower() == low), None) or next((s for s in rows if low and shop_key(s.name) == shop_key(name)), None)


def ensure_shop(db: Session, name: str) -> Supplier | None:
    """Laden als Lieferant im Bereich Lebensmittel; vorhandene werden wiederverwendet, nie doppelt angelegt."""
    if shop_key(name) in ("", "unbekannt"):
        return None
    s = find_shop(db, name)
    if s is None:
        s = Supplier(name=shop_name(name)[:200], areas=FOOD)
        db.add(s)
    elif FOOD not in areas_of(s):
        add_area(s, FOOD)
    db.flush()
    return s


def shop_label(s: Supplier | None, fallback: str) -> str:
    """Name im Preisverlauf, für alle Schreibweisen desselben Ladens gleich."""
    return shop_name(s.name if s is not None else fallback)[:80]
