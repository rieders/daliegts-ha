"""v0.38.10: Ortssuche über den vollen Pfad (Vorschläge in allen Lagerort-Feldern, /orte/suche).

Eingabe:
- Mehrere Wörter: alle müssen irgendwo im Pfad vorkommen (UND), Groß/Klein egal; „Fach 7“ = „Fach7“.
- „/“, „>“, „›“ trennen Pfadstufen: das letzte Stück muss der Ort selbst sein, die Stücke davor (in dieser
  Reihenfolge) übergeordnete Orte. „Fach7/3“ → Abteil „3“ oder „Fach7.3“ unter „Fach7“; „2/7/3“ → Magazin 2 → Fach7 → 3.
- Zahlen zählen nur als ganze Zahl („3“ passt zu „Fach7.3“, nicht zu „Fach7.13“); „7/3“, „7-3“, „7 3“, „7.3“ finden „Fach7.3“.
- Kurzbegriffe aus SYNONYMS („Regal“, „Magazin“, „KM“ → „Kleinteilemagazin“).

- v0.38.25: Kästchen, die nach ihrem Möbel heißen („Setzkasten 2.B3“), zählen wie „B3“: „Setzkasten 2/B3“ und „2/B3“ sind exakt.
  Steht das Stück davor direkt über dem Ort (Setzkasten 2 → B3), geht das vor weiter entfernten Orten (Regal 2 → … → B3).

Sortierung: exakter Name/Code zuerst, dann Orte, die selbst passen (statt nur über einen übergeordneten Ort),
dann kürzerer Pfad, dann natürlich nach Pfad.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .locations import TreeCache, natural_key

# Kurzbegriff → Wörter, die er zusätzlich findet (klein geschrieben). Erweiterbar.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "regal": ("kleinteilemagazin",),
    "magazin": ("kleinteilemagazin",),
    "km": ("kleinteilemagazin",),
    "ktm": ("kleinteilemagazin",),
}

_TOKEN = re.compile(r"[^\W\d_]+|\d+")
_SEP = re.compile(r"\s*[/>›]\s*")


def tokens(s: str) -> list[str]:
    """Buchstaben- und Zahlenfolgen, klein: „Fach7.3“ → [fach, 7, 3]."""
    return [t.lower() for t in _TOKEN.findall(s or "")]


def _tok_match(q: str, n: str) -> bool:
    if q.isdigit():
        return n.isdigit() and int(q) == int(n)
    if n.isdigit():
        return False
    return q in n or any(alt in n for alt in SYNONYMS.get(q, ()))


def term_matches(term: list[str], name_tokens: list[str]) -> bool:
    """Suchwort (Tokenliste) passt als zusammenhängende Folge in die Tokens eines Namens."""
    k = len(term)
    for i in range(len(name_tokens) - k + 1):
        if all(_tok_match(term[p], name_tokens[i + p]) for p in range(k)):
            return True
    return False


def parse(q: str) -> list[list[list[str]]]:
    """Eingabe → Pfadstücke → Wörter → Tokens."""
    q = (q or "").strip().lower()
    q = re.sub(r"([^\W\d_])\s+(?=\d)", r"\1", q)  # „Fach 7“ → „fach7“
    q = re.sub(r"(?:^|(?<=[\s/>›]))(\d+)\s+(?=\d+(?:$|[\s/>›]))", r"\1.", q)  # „7 3“ → „7.3“ (nur alleinstehende Zahlen)
    segs = []
    for part in _SEP.split(q):
        words = [t for t in (tokens(w) for w in part.split()) if t]
        if words:
            segs.append(words)
    return segs


@dataclass
class Hit:
    id: int
    path: str
    code: str
    exact: bool
    self_match: bool
    direct: bool = False  # Pfadstücke passen lückenlos auf die Orte direkt darüber


class LocationSearch:
    def __init__(self, tc: TreeCache):
        self.tc = tc
        self._tok: dict[int, tuple[list[str], list[str]]] = {
            lid: (tokens(n.name), tokens(n.code or "")) for lid, n in tc.nodes.items()}
        self._chain: dict[int, list[int]] = {}
        self._own: dict[int, list[str]] = {}  # Name ohne vorangestellten Möbelnamen: „Setzkasten 2.B3“ -> [b, 3]
        for lid, n in tc.nodes.items():
            p = tc.nodes.get(n.parent_id)
            if p is not None and n.name.lower().startswith(p.name.lower() + "."):
                self._own[lid] = tokens(n.name[len(p.name):])

    def chain(self, lid: int) -> list[int]:
        if lid not in self._chain:
            self._chain[lid] = [*self.tc.ancestors(lid), lid]
        return self._chain[lid]

    def _at(self, term: list[str], lid: int) -> bool:
        name, code = self._tok[lid]
        return term_matches(term, name) or (bool(code) and term == code)  # Code nur vollständig („L-00747“)

    def _match(self, segs, lid: int) -> tuple[bool, bool]:
        """(passt, Ort selbst passt)."""
        chain = self.chain(lid)
        if len(segs) == 1:  # nur Wörter: jedes irgendwo im Pfad
            self_hit = False
            for term in segs[0]:
                idx = [i for i, c in enumerate(chain) if self._at(term, c)]
                if not idx:
                    return False, False
                self_hit = self_hit or idx[-1] == len(chain) - 1
            return True, self_hit
        if not all(self._at(t, lid) for t in segs[-1]):
            return False, False
        lo, last = 0, len(chain) - 1  # Stücke davor der Reihe nach in übergeordneten Orten
        for seg in segs[:-1]:
            hi = lo
            for term in seg:
                i = next((i for i in range(lo, last) if self._at(term, chain[i])), None)
                if i is None:
                    return False, False
                hi = max(hi, i)
            lo = hi + 1
        return True, True

    def _exact(self, segs, lid: int) -> bool:
        name, code = self._tok[lid]
        last = segs[-1]
        whole = [t for w in last for t in w]
        return any(cand in (name, code, self._own.get(lid)) for cand in (whole, last[-1]))

    def _direct(self, segs, lid: int) -> bool:
        above = self.chain(lid)[:-1]
        if len(segs) < 2 or len(above) < len(segs) - 1:
            return False
        return all(self._at(t, loc) for seg, loc in zip(segs[:-1], above[-(len(segs) - 1):], strict=True) for t in seg)

    def search(self, q: str, limit: int | None = 30) -> list[Hit]:
        segs = parse(q)
        hits = []
        for lid, node in self.tc.nodes.items():
            if segs:
                ok, self_hit = self._match(segs, lid)
                if not ok:
                    continue
                exact = self._exact(segs, lid)
            else:
                self_hit, exact = True, False
            hits.append(Hit(lid, self.tc.path(lid), node.code, exact, self_hit, bool(segs) and self._direct(segs, lid)))
        hits.sort(key=lambda h: (not h.exact, not h.self_match, not h.direct, len(self.chain(h.id)), len(h.path), natural_key(h.path)))
        return hits[:limit] if limit else hits


def search(tc: TreeCache, q: str, limit: int | None = 30) -> list[Hit]:
    return LocationSearch(tc).search(q, limit)


def best(tc: TreeCache, q: str) -> tuple[int | None, list[Hit]]:
    """Eindeutiger Treffer für eine getippte Eingabe: genau ein Treffer, oder genau ein exakter, der selbst passt."""
    hits = search(tc, q, None)
    if len(hits) == 1:
        return hits[0].id, hits
    top = [h for h in hits if h.exact and h.self_match]
    if len(top) == 1:
        return top[0].id, hits
    near = [h for h in top if h.direct]  # „2/B3“: Setzkasten 2 → B3 vor Regal 2 → Setzkasten 1 → B3
    if len(near) == 1:
        return near[0].id, hits
    return None, hits
