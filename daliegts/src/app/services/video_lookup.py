"""Videos erkennen (v0.38.27): Barcode oder Titel -> Treffer; Fotos der Hülle -> gelesene Angaben. Speichert nichts."""
from __future__ import annotations

import httpx

from . import collection as col
from . import gtin, vision
from . import record_scan as rscan
from . import record_vision as rv
from . import videos
from .providers import ProviderError
from .providers.video import Tmdb, parse_title, product

FIELDS = ("title", "original_title", "year", "medium", "fsk", "barcode", "edition", "studio", "director", "actors", "genre", "runtime", "discs",
          "languages", "subtitles", "region", "aspect_ratio", "series", "season", "episode")
KEY_NOTE = "TMDb-Schlüssel fehlt – unter Verwaltung › Sammlung eintragen. Ohne ihn gibt es nur den Titel, keine Filmdaten und kein Poster."
CARRY = ("medium", "edition", "discs", "season")  # aus dem Händlertitel bzw. von der Hülle: TMDb kennt sie nicht

PROMPT = """Du liest Hüllen von DVD, Blu-ray, VHS und anderen Videos für eine Sammlungsverwaltung ab. Bild 1 ist die Vorderseite{back}.

Lies NUR ab, was wirklich zu sehen ist – nichts erfinden, nichts aus dem Gedächtnis ergänzen. Was du nicht sicher lesen kannst,
lässt du leer ("" bzw. null) und gibst eine niedrige Sicherheit an. Barcode nur, wenn die Ziffern lesbar sind.

Antworte NUR mit einem JSON-Objekt:
{{
 "title": "Filmtitel ohne Zusätze wie Special Edition", "original_title": "", "year": 1999,
 "medium": "DVD|Blu-ray|4K UHD|VHS|Video-CD|LaserDisc|Video8/Hi8|Super-8/Film", "fsk": "0|6|12|16|18", "barcode": "nur Ziffern",
 "edition": "z. B. Steelbook, Collector's Edition", "studio": "Label/Studio", "director": "", "actors": "Namen mit Komma", "genre": "",
 "runtime": 131, "discs": 2, "languages": "Deutsch, Englisch", "subtitles": "", "region": "Ländercode, z. B. 2 oder B", "aspect_ratio": "z. B. 16:9 (2,35:1)",
 "series": "Serie oder Filmreihe", "season": "Staffelnummer", "episode": "",
 "sicherheit": {{"title": 0.0, "year": 0.0, "medium": 0.0, "fsk": 0.0, "barcode": 0.0}},
 "cover_ecken": [[0.05, 0.04], [0.95, 0.05], [0.96, 0.95], [0.04, 0.96]]
}}
"sicherheit": je ausgefülltem Feld 0 bis 1. "cover_ecken": die vier Ecken der Hülle auf Bild 1 als Bruchteil von Bildbreite und -höhe
(oben links, oben rechts, unten rechts, unten links); [] wenn nicht erkennbar. "year" ist das Jahr des Films, nicht das der Ausgabe."""


def normalize_read(d: dict) -> dict:
    fields = {k: col._str(d.get(k), videos.TEXT_FIELDS.get(k, 60)) for k in FIELDS}
    for k in ("year", "runtime", "discs"):
        n = col._int(d.get(k))
        fields[k] = n if n and n > 0 and (k != "year" or 1880 <= n <= 2100) else None
    fields["medium"] = videos.map_medium(d.get("medium"))
    fields["fsk"] = videos.clean_fsk(d.get("fsk"))
    notes, bc = [], rscan.clean_code(fields["barcode"])
    if bc and not rscan.valid_barcode(bc):
        notes.append(f"Barcode „{bc}“ unvollständig gelesen oder Prüfziffer falsch – nicht verwendet.")
        bc = ""
    fields["barcode"] = bc
    raw = d.get("sicherheit") if isinstance(d.get("sicherheit"), dict) else {}
    conf = {k: c for k in FIELDS if (c := vision.confidence(raw.get(k))) is not None}
    unsure = [k for k in FIELDS if fields[k] not in (None, "") and conf.get(k, 0.0) < rv.UNSURE_BELOW]
    return {"fields": fields, "confidence": conf, "unsure": unsure, "corners": rv._corners(d.get("cover_ecken")), "notes": notes}


async def read_cover(images: dict[str, bytes], conf: dict, client: httpx.AsyncClient | None = None) -> dict:
    if not images.get("front"):
        raise vision.VisionError("Bitte ein Foto der Vorderseite aufnehmen.")
    order = [images[k] for k in ("front", "back") if images.get(k)]
    text = await vision.ask(order, PROMPT.format(back=", Bild 2 die Rückseite" if images.get("back") else ""), conf, client, max_tokens=1500)
    return normalize_read(vision.extract_json(text))


def _exact(hits: list[dict], title: str, year: int | None) -> list[dict]:
    t = rv._norm_title(title)
    same = [h for h in hits if t and t in (rv._norm_title(h["title"]), rv._norm_title(h.get("original_title", "")))]
    return [h for h in same if h.get("year") == year] or same if year else same


async def _find(tmdb: Tmdb, queries: list[str], year: int | None, notes: list[str]) -> tuple[list[dict], list[dict]]:
    """(Treffer, davon eindeutig passende) – Suchbegriffe der Reihe nach, bis einer etwas findet. Erst Deutsch, dann Englisch/Original;
    passt kein Titel genau, zählen auch die alternativen Titel der ersten Treffer."""
    for q in list(dict.fromkeys(q for q in queries if q))[:4]:
        hits: list[dict] = []
        try:
            for lang in ("de-DE", "en-US"):
                have = {(h["tmdb_type"], h["id"]) for h in hits}
                hits += [h for h in await tmdb.search(q, year, language=lang) if (h["tmdb_type"], h["id"]) not in have]
                if exact := _exact(hits, q, year):
                    return hits, exact
            for h in hits[:3]:
                if rv._norm_title(q) in map(rv._norm_title, await tmdb.alt_titles(h)):
                    return hits, [h]
        except ProviderError as e:
            notes.append(str(e))
            return hits, []
        if hits:
            return hits, []
    return [], []


async def lookup(conf: dict, client: httpx.AsyncClient, barcode: str = "", title: str = "", year: int | None = None, known: dict | None = None,
                 strict: bool = False) -> dict:
    """{hits, notes, message, product, product_kind, sure, need_key}. sure: genau ein eindeutiger Treffer – darf im Serien-Scan gleich
    gespeichert werden. strict (automatische Erkennung): Musik, Bücher und andere Waren ergeben keine Film-Treffer.
    known: Angaben von der Hülle (Foto), die an die Treffer gehen (Medium, Ausgabe …)."""
    notes, prod = [], None
    out = {"hits": [], "notes": notes, "message": "", "product": "", "product_kind": "", "sure": False, "need_key": False}
    if barcode and not title and conf.get("upcitemdb", True):
        try:
            prod = await product(conf, barcode, client)
        except ProviderError as e:
            notes.append(str(e))
    if prod:
        out.update(product=prod["product"], product_kind=prod["product_kind"])
        if strict and prod["product_kind"] not in ("video", ""):
            return out
    if not (title or prod):
        why = f"Zum Barcode {gtin.pretty(barcode)} ist kein Titel bekannt. " if barcode else ""
        return {**out, "message": why + "Titel eintippen oder „Per Foto erkennen“ nutzen."}
    p = prod or parse_title(title)  # auch getippte Titel bereinigen: oft ist es der kopierte Händlertitel
    queries = [p["title"], *p["alts"]] if prod else [title, p["title"], *p["alts"]]
    year = year or p["year"]
    extra = {**{k: p[k] for k in CARRY if p.get(k)}, **{k: v for k, v in (known or {}).items() if k in CARRY and v}}
    tmdb = Tmdb(conf, client)
    hits, exact = await _find(tmdb, queries, year, notes) if tmdb.active else ([], [])
    if not tmdb.active:
        notes.append(KEY_NOTE)
    sure = len(exact) == 1
    if exact:
        hits = [*exact, *(h for h in hits if h not in exact)]
    if prod and not hits:  # wenigstens der Händlertitel
        hits = [{"source": "ean", "id": "", "tmdb_type": "", "title": p["title"], "original_title": "", "year": year, "thumb": prod.get("thumb", "")}]
    message = "" if hits or not tmdb.active else f"Nichts gefunden zu „{p['title']}“. Andere Schreibweise versuchen oder von Hand eintragen."
    return {**out, "hits": [{**h, **extra} for h in hits], "message": message, "sure": sure, "need_key": not tmdb.active}
