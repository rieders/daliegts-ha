"""Videos erkennen (v0.38.27): Barcode oder Titel -> Treffer; Fotos der Hülle -> gelesene Angaben. Speichert nichts."""
from __future__ import annotations

import httpx

from . import collection as col
from . import gtin, vision
from . import record_scan as rscan
from . import record_vision as rv
from . import videos
from .providers import ProviderError
from .providers.video import Tmdb, product

FIELDS = ("title", "original_title", "year", "medium", "fsk", "barcode", "edition", "studio", "director", "actors", "genre", "runtime", "discs",
          "languages", "subtitles", "region", "aspect_ratio", "series", "season", "episode")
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


async def lookup(conf: dict, client: httpx.AsyncClient, barcode: str = "", title: str = "", year: int | None = None, known: dict | None = None,
                 strict: bool = False) -> dict:
    """{hits, notes, message, product, sure}. sure: genau ein eindeutiger Treffer – darf im Serien-Scan gleich gespeichert werden.
    strict (automatische Erkennung): Musik, Bücher und andere Waren ergeben keine Film-Treffer.
    known: Angaben von der Hülle (Foto), die an die Treffer gehen (Medium, Ausgabe …)."""
    notes, prod = [], None
    extra = {k: v for k, v in (known or {}).items() if k in CARRY and v}
    if barcode and not title:
        if conf.get("upcitemdb", True):
            try:
                prod = await product(conf, barcode, client)
            except ProviderError as e:
                notes.append(str(e))
        if prod and strict and (prod["product_kind"] not in ("video", "")):
            return {"hits": [], "notes": notes, "message": "", "product": prod["product"], "product_kind": prod["product_kind"], "sure": False}
        if prod:
            title, year = prod["title"], year or prod["year"]
            extra = {**{k: prod[k] for k in CARRY if prod.get(k)}, **extra}
    if not title:
        why = f"Zum Barcode {gtin.pretty(barcode)} ist kein Titel bekannt. " if barcode else ""
        return {"hits": [], "notes": notes, "message": why + "Titel eintippen oder „Per Foto erkennen“ nutzen.", "product": "", "sure": False}
    hits: list[dict] = []
    tmdb = Tmdb(conf, client)
    if tmdb.active:
        try:
            hits = await tmdb.search(title, year)
        except ProviderError as e:
            notes.append(str(e))
    else:
        notes.append("Ohne TMDb-Schlüssel gibt es nur den Titel, keine Filmdaten und kein Poster (Verwaltung › Sammlung).")
    exact = _exact(hits, title, year)
    sure = len(exact) == 1
    if sure:
        hits = [exact[0], *(h for h in hits if h is not exact[0])]
    if strict and prod and not prod["product_kind"]:
        hits = exact  # Art unklar: nur ein Film, der genau so heißt, ist ein Vorschlag
    if prod and not hits and not (strict and not prod["product_kind"]):  # wenigstens der Händlertitel
        hits = [{"source": "ean", "id": "", "tmdb_type": "", "title": title, "original_title": "", "year": year, "thumb": prod.get("thumb", "")}]
    hits = [{**h, **extra} for h in hits]
    message = "" if hits else f"Nichts gefunden zu „{title}“. Andere Schreibweise versuchen oder von Hand eintragen."
    return {"hits": hits, "notes": notes, "message": message, "product": prod["product"] if prod else "",
            "product_kind": prod["product_kind"] if prod else "", "sure": sure}
