"""v0.38.2: InvenTree-Lagerorte vorhandenen DaLiegt's-Orten zuordnen, statt sie doppelt anzulegen.

Reihenfolge je InvenTree-Ort:
  a) Etikett-Code – ein Ort trägt schon den Alias inventree:stocklocation:<pk> → das ist der Zielort.
  b) Pfad – InvenTree-Pfad gegen DaLiegt's-Pfad (Groß/Klein, Leerzeichen, „/“ und „>“ egal). Der DaLiegt's-Pfad darf
     zusätzliche Zwischenorte enthalten (z. B. „Arbeitsplatz“), solange alle InvenTree-Segmente in derselben Reihenfolge
     vorkommen und das letzte übereinstimmt. Ein exakt gleicher Pfad gewinnt; sonst zählt nur ein eindeutiger Treffer.
     Mehrdeutig → Warnung, nichts anlegen.
  (früherer Import: external_ids, falls der Ort inzwischen umbenannt wurde und kein Etikett mehr trägt)
  c) Neu anlegen – unter dem zugeordneten Elternort bzw. unter „Neue Lagerorte unter“.

Bei a) und b) wird der Code als Alias ergänzt, wenn er frei ist. Trägt der Zielort schon einen ANDEREN InvenTree-Code,
gibt es die Warnung „Doppel-Etikett“ und es wird nichts überschrieben. Neu angelegte Orte werden markiert
(external_ids: created_location), damit „Nach dem Import aufräumen“ nur diese anfasst.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Location, LocationAlias
from ..services.locations import TreeCache, create_location, guess_type
from .common import Report, clean_html, ext_get, ext_set

SRC = "inventree"
CODE_PREFIX = "inventree:stocklocation:"
CREATED = "created_location"  # external_ids-Typ: Ort wurde vom InvenTree-Import neu angelegt
HOW = {"code": "per Etikett-Code", "pfad": "per Pfad", "extern": "früherer Import", "neu": "neu angelegt",
       "mehrdeutig": "mehrdeutig – nichts angelegt", "fehlt": "nicht angelegt (Neuanlage aus)", "eltern": "Elternort fehlt – nichts angelegt"}
COUNT = {"code": "Lagerorte per Etikett-Code", "pfad": "Lagerorte per Pfad", "extern": "Lagerorte per früherem Import",
         "neu": "Lagerorte neu", "mehrdeutig": "Lagerorte mehrdeutig (nicht angelegt)", "fehlt": "Lagerorte nicht angelegt (Neuanlage aus)",
         "eltern": "Lagerorte ohne Elternort (nicht angelegt)"}


@dataclass
class LocMatch:
    pk: int
    inv_path: str
    how: str = ""
    loc_id: int | None = None
    target: str = ""
    note: str = ""

    @property
    def how_label(self) -> str:
        return HOW.get(self.how, self.how)


def segments(path: str) -> tuple[str, ...]:
    """'Zuhause / Hobby raum > Fach1' → ('zuhause', 'hobbyraum', 'fach1')"""
    return tuple(s for s in (re.sub(r"\s+", "", p).casefold() for p in re.split(r"[/>\\]", path or "")) if s)


def _subseq_end(want: tuple[str, ...], have: tuple[str, ...]) -> bool:
    if not want or not have or want[-1] != have[-1] or len(want) > len(have):
        return False
    it = iter(have[:-1])
    return all(any(w == h for h in it) for w in want[:-1])


def _chain(locs: dict[int, dict], pk: int) -> list[int]:
    out, seen = [], set()
    while pk is not None and pk in locs and pk not in seen:
        seen.add(pk)
        out.append(pk)
        pk = locs[pk].get("parent_id")
    return list(reversed(out))


class Matcher:
    def __init__(self, db: Session):
        self.db = db
        self.tc = TreeCache(db)
        self.paths: dict[int, tuple[str, ...]] = {}
        self.by_last: dict[str, list[int]] = {}
        for lid in self.tc.nodes:
            self._index(lid, segments(self.tc.path(lid)))
        self.code_loc: dict[int, int] = {}  # InvenTree-pk -> Ort (über Alias)
        self.loc_codes: dict[int, set[int]] = {}  # Ort -> InvenTree-pks (Aliase)
        for a in db.scalars(select(LocationAlias).where(LocationAlias.code.like(CODE_PREFIX + "%"))):
            tail = a.code[len(CODE_PREFIX):]
            if tail.isdigit():
                self.code_loc[int(tail)] = a.location_id
                self.loc_codes.setdefault(a.location_id, set()).add(int(tail))

    def _index(self, lid: int, segs: tuple[str, ...]) -> None:
        if segs:
            self.paths[lid] = segs
            self.by_last.setdefault(segs[-1], []).append(lid)

    def add(self, loc: Location, path: str) -> None:
        self._index(loc.id, segments(path))

    def path_of(self, lid: int | None) -> str:
        if not lid:
            return ""
        loc = self.db.get(Location, lid)
        names, seen = [], set()
        while loc is not None and loc.id not in seen:
            seen.add(loc.id)
            names.append(loc.name)
            loc = self.db.get(Location, loc.parent_id) if loc.parent_id else None
        return " / ".join(reversed(names))

    def by_path(self, path: str) -> tuple[int | None, list[int]]:
        want = segments(path)
        if not want:
            return None, []
        cands = [lid for lid in self.by_last.get(want[-1], []) if _subseq_end(want, self.paths[lid])]
        exact = [lid for lid in cands if self.paths[lid] == want]
        if len(exact) == 1:
            return exact[0], cands
        if len(cands) == 1:
            return cands[0], cands
        return None, cands


def match_locations(db: Session, inv_locs: list[dict], report: Report, create: bool = True, root_id_fn=None,
                    rename=None) -> dict[int, LocMatch]:
    """Ordnet alle InvenTree-Orte zu, legt fehlende an und verknüpft Codes. Gibt {pk: LocMatch} zurück.

    inv_locs: [{"id", "parent_id", "name", "barcode_data"?, "description"?, "structural"?}]
    root_id_fn: liefert den Ort für neue Wurzel-Orte („Neue Lagerorte unter“), None = ganz oben.
    rename: optionale Pfad-Ersetzung (Import-Assistent: Wert-Ersetzungen für „Lagerort“)."""
    from .inventree import link_location

    locs = {int(r["id"]): {**r, "parent_id": int(r["parent_id"]) if r.get("parent_id") not in (None, "") else None} for r in inv_locs}
    m = Matcher(db)
    out: dict[int, LocMatch] = {}
    for pk in sorted(locs):
        path = " / ".join(str(locs[p]["name"]) for p in _chain(locs, pk))
        out[pk] = LocMatch(pk, rename(path) if rename else path)

    # a) Etikett-Code
    for pk, lm in out.items():
        lid = m.code_loc.get(pk)
        if lid and db.get(Location, lid) is not None:
            lm.how, lm.loc_id = "code", lid
    # b) Pfad
    for pk, lm in out.items():
        if lm.how:
            continue
        lid, cands = m.by_path(lm.inv_path)
        if lid:
            lm.how, lm.loc_id = "pfad", lid
        elif cands:
            lm.how = "mehrdeutig"
            lm.note = "passt auf " + " | ".join(m.path_of(c) for c in cands[:5]) + (" …" if len(cands) > 5 else "")
            report.warnings.append(f"InvenTree-Ort #{pk} „{lm.inv_path}“ ist mehrdeutig, nichts angelegt – {lm.note}")
    # früherer Import (external_ids), z. B. umbenannter Ort ohne Etikett
    for pk, lm in out.items():
        if lm.how:
            continue
        lid = ext_get(db, SRC, "stocklocation", pk)
        loc = db.get(Location, lid) if lid else None
        if loc is not None:
            lm.how, lm.loc_id = "extern", loc.id
            if loc.name.startswith("InvenTree-Lagerort ") and loc.name != locs[pk]["name"]:
                loc.name = str(locs[pk]["name"])  # Platzhalter bekommt jetzt den echten Namen
                report.inc("Platzhalter-Lagerorte benannt")

    # c) neu anlegen (Eltern zuerst)
    def ensure(pk: int) -> int | None:
        lm = out[pk]
        if lm.how:
            return lm.loc_id
        r = locs[pk]
        parent_pk = r["parent_id"] if r["parent_id"] in locs else None
        parent = ensure(parent_pk) if parent_pk is not None else None
        if not create:
            lm.how = "fehlt"
            return None
        if parent_pk is None and root_id_fn:
            parent = root_id_fn()
        if parent_pk is not None and parent is None:
            lm.how = "eltern"
            lm.note = f"Elternort #{parent_pk} {out[parent_pk].how_label}"
            report.warnings.append(f"InvenTree-Ort #{pk} „{lm.inv_path}“ nicht angelegt: {lm.note}.")
            return None
        desc = clean_html(r.get("description") or "")
        loc = create_location(db, str(r["name"]), parent, guess_type(str(r["name"])), description=desc)
        if str(r.get("structural") or "") in ("1", "True", "true"):
            loc.structural = True
        ext_set(db, SRC, CREATED, loc.id, "location", loc.id)
        m.add(loc, m.path_of(loc.id))
        lm.how, lm.loc_id = "neu", loc.id
        return loc.id

    for pk in sorted(out):
        ensure(pk)

    from ..services.magnames import remember_inventree_names

    remember_inventree_names(db, {pk: str(r["name"]) for pk, r in locs.items()})  # für „Namen aus InvenTree übernehmen“

    # Codes verknüpfen, Doppel-Etiketten melden
    warned: set[tuple[int, frozenset]] = set()
    for pk, lm in out.items():
        report.inc(COUNT[lm.how])
        if not lm.loc_id:
            continue
        lm.target = m.path_of(lm.loc_id)
        others = m.loc_codes.get(lm.loc_id, set()) - {pk}
        if others:
            nums = frozenset(others | {pk})
            if (lm.loc_id, nums) not in warned:
                warned.add((lm.loc_id, nums))
                report.inc("Doppel-Etiketten")
                report.warnings.append(f"Doppel-Etikett: InvenTree {' und '.join(str(n) for n in sorted(nums))} an „{lm.target}“ – "
                                       "bitte im Etiketten-Modus korrigieren, nichts überschrieben.")
            lm.note = (lm.note + "; " if lm.note else "") + f"Doppel-Etikett mit {', '.join(str(n) for n in sorted(others))}"
            if pk not in m.loc_codes.get(lm.loc_id, set()):
                ext_set(db, SRC, "stocklocation", pk, "location", lm.loc_id)
                continue  # Code nicht ergänzen, vorhandene nicht anfassen
        link_location(db, lm.loc_id, pk, str(locs[pk].get("barcode_data") or ""), strict=True, report=report)
        m.loc_codes.setdefault(lm.loc_id, set()).add(pk)
    db.flush()
    return out
