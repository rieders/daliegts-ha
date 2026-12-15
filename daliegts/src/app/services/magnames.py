"""v0.38.2: Fachnamen eines Magazins aus InvenTree übernehmen bzw. nach Zählregel durchnummerieren.

Ändert ausschließlich Namen – Raster, LEDs, Codes und Bestand bleiben, wie sie sind."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Location, LocationAlias
from ..security import get_setting, set_setting
from .locations import LABEL_RULES, label_order, label_rule_of

NAMES_KEY = "inventree_location_names"  # {pk: Name} – beim echten InvenTree-Import gemerkt
CODE_PREFIX = "inventree:stocklocation:"


def remember_inventree_names(db: Session, names: dict[int, str]) -> None:
    if not names:
        return
    cur = get_setting(db, NAMES_KEY, {})
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update({str(k): str(v) for k, v in names.items()})
    set_setting(db, NAMES_KEY, cur)
    db.flush()


def inventree_plan(db: Session, furniture: Location) -> tuple[list[tuple[Location, str]], list[str]]:
    """[(Fach, neuer Name)] für Fächer mit genau einem InvenTree-Code, dessen Name bekannt ist und abweicht; dazu Hinweise."""
    names = get_setting(db, NAMES_KEY, {}) or {}
    kids = sorted(furniture.children, key=lambda c: (c.grid_row or 10**6, c.grid_col or 0, c.sort_order))
    codes: dict[int, list[int]] = {}
    for a in db.scalars(select(LocationAlias).where(LocationAlias.location_id.in_([c.id for c in kids]),
                                                    LocationAlias.code.like(CODE_PREFIX + "%"))):
        if a.code[len(CODE_PREFIX):].isdigit():
            codes.setdefault(a.location_id, []).append(int(a.code[len(CODE_PREFIX):]))
    plan, notes = [], []
    for c in kids:
        pks = sorted(codes.get(c.id, []))
        if not pks:
            continue
        if len(pks) > 1:
            notes.append(f"{c.name}: Doppel-Etikett InvenTree {' und '.join(map(str, pks))} – übersprungen")
            continue
        new = names.get(str(pks[0]))
        if not new:
            notes.append(f"{c.name}: Name zu InvenTree {pks[0]} unbekannt (erst InvenTree-Import ausführen)")
        elif new != c.name:
            plan.append((c, new))
    return plan, notes


def renumber_plan(furniture: Location, rule: str = "", prefix: str = "Fach") -> tuple[list[tuple[Location, str]], str]:
    """[(Fach, „Fach<n>“)] in der Reihenfolge der Zählregel (gemerkt bzw. vorgeschlagen)."""
    rule = rule if rule in LABEL_RULES else label_rule_of(furniture)[0]
    plan = [(c, f"{prefix}{i}") for i, c in enumerate(label_order(furniture, rule), start=1)]
    return [(c, n) for c, n in plan if c.name != n], rule


def apply(plan: list[tuple[Location, str]]) -> int:
    for c, new in plan:
        c.name = new
    return len(plan)
