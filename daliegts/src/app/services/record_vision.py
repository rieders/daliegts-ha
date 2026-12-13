"""Platte per Foto erkennen (v0.36): die Bilderkennung (Claude oder Gemini) liest Hülle/Rückseite/Label, DaLiegt’s sucht damit online.

Ablauf (siehe /api/v1/collection/records/vision und …/vision/match):
1. read_cover: 1–3 Fotos (Vorderseite Pflicht, Rückseite, Label) in EINEM KI-Aufruf -> gelesene Felder mit Sicherheit je
   Feld (0–1), Trackliste, Notizen und die vier Ecken des Covers auf dem Frontfoto (zum Geradeziehen mit cover_warp).
   Nur ablesen, nichts erfinden: Unlesbares bleibt leer.
2. match: Online-Abgleich mit den vorhandenen Providern, Reihenfolge bis etwas gefunden wird:
   a) Barcode (wie Platten scannen) · b) Label + Katalognummer (Discogs, dann MusicBrainz) · c) Interpret + Album
   (Discogs, dann MusicBrainz). Bis zu 5 Treffer, bewertet über den Vergleich der gelesenen mit der Trackliste
   des Treffers („Tracks passen: 9/10“).
Gespeichert wird hier nichts; die Fotos werden nur im Speicher an die KI gegeben.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

import httpx

from ..models import MEDIA_MEDIUMS
from . import collection as col
from . import gtin, vision
from . import record_scan as rscan
from .providers import ProviderError
from .providers.music import Discogs, MusicBrainz, parse_duration, release_details, split_position

UNSURE_BELOW = 0.6
MAX_HITS = 5
FIELDS = ("artist", "album", "label", "catalog_no", "year", "country", "barcode", "medium", "notes")
MEDIUM_WORDS = {"maxi": "Maxi", "single": "Single", "7\"": "Single", "12\"": "Maxi", "lp": "LP", "album": "LP", "mc": "Kassette",
                "kassette": "Kassette", "cassette": "Kassette", "tape": "Kassette", "cd": "CD"}  # Reihenfolge: „Maxi-Single“ = Maxi
TRACK_MATCH = 0.82  # Ähnlichkeit zweier Titel (0–1), ab der sie als gleich gelten

PROMPT = """Du liest Schallplatten-, CD- und Kassettenhüllen für eine Sammlungsverwaltung ab (auch DDR-Ausgaben wie Amiga,
Eterna, Melodia). Bild 1 ist die Vorderseite{back}{label}.

Lies NUR ab, was wirklich zu sehen ist – nichts erfinden, nichts aus dem Gedächtnis ergänzen. Was du nicht sicher lesen
kannst, lässt du leer ("" bzw. null) und gibst eine niedrige Sicherheit an. Barcode nur, wenn die Ziffern lesbar sind.

Antworte NUR mit einem JSON-Objekt:
{{
 "artist": "Interpret wie gedruckt",
 "album": "Albumtitel",
 "label": "Plattenlabel (z. B. Amiga, Sire)",
 "catalog_no": "Katalognummer wie gedruckt (z. B. 8 55 497, 7567-81642-1)",
 "year": 1984,
 "country": "Herstellungsland, nur wenn aufgedruckt (z. B. DDR, Germany)",
 "barcode": "nur Ziffern",
 "medium": "LP|Single|Maxi|MC|CD",
 "tracks": [{{"position": "A1", "title": "…", "duration": "3:45"}}],
 "notes": "kurze Besonderheiten, z. B. 'Amiga, DDR', 'Club-Edition', 'Promo'",
 "sicherheit": {{"artist": 0.0, "album": 0.0, "label": 0.0, "catalog_no": 0.0, "year": 0.0, "country": 0.0,
                 "barcode": 0.0, "medium": 0.0, "tracks": 0.0}},
 "cover_ecken": [[0.05, 0.04], [0.95, 0.05], [0.96, 0.95], [0.04, 0.96]]
}}
"sicherheit": je Feld 0 bis 1, wie sicher du es gelesen hast. "cover_ecken": die vier Ecken der Hülle auf Bild 1 als
Bruchteil von Bildbreite und -höhe (x, y; oben links, oben rechts, unten rechts, unten links); [] wenn nicht erkennbar.
Trackliste mit Seiten (A1, A2 … B1) so, wie sie auf Rückseite oder Label steht; Dauer nur, wenn aufgedruckt."""


def build_prompt(has_back: bool, has_label: bool) -> str:
    n = 2
    back = label = ""
    if has_back:
        back = f", Bild {n} die Rückseite"
        n += 1
    if has_label:
        label = f", Bild {n} das Label der Platte"
    return PROMPT.format(back=back, label=label)


# ------------------------------------------------------------------ KI-Antwort auswerten
def _s(v, n: int = 255) -> str:
    return str(v if v is not None else "").strip()[:n]


def _conf(v) -> float | None:
    return vision.confidence(v)


def map_medium(v) -> str:
    s = _s(v, 40).lower()
    if not s:
        return ""
    for k in MEDIA_MEDIUMS:
        if k.lower() == s:
            return k
    for word, m in MEDIUM_WORDS.items():
        if word in s:
            return m
    return "Sonstiges"


def _corners(v) -> list[list[float]] | None:
    """Vier Punkte (Bruchteile 0–1), die eine sinnvolle Fläche aufspannen – sonst None."""
    if not isinstance(v, list) or len(v) != 4:
        return None
    raw = []
    for p in v:
        if isinstance(p, dict):  # {"x": …, "y": …}
            p = [p.get("x"), p.get("y")]
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            return None
        try:
            raw.append((float(p[0]), float(p[1])))
        except (TypeError, ValueError):
            return None
    # Maßstab für alle vier Punkte gemeinsam: Bruchteil (0–1), Prozent (bis 100) oder – bei Gemini üblich – Promille (bis 1000)
    top = max(max(x, y) for x, y in raw)
    scale = 1.0 if top <= 1.0 else 100.0 if top <= 100.0 else 1000.0
    pts = []
    for x, y in raw:
        x, y = x / scale, y / scale
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        pts.append([round(x, 4), round(y, 4)])
    area = 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % 4][1] - pts[(i + 1) % 4][0] * pts[i][1] for i in range(4)))
    return pts if area >= 0.05 else None


def parse_tracks(raw) -> list[dict]:
    out = []
    for i, t in enumerate(raw if isinstance(raw, list) else [], 1):
        if not isinstance(t, dict) or not _s(t.get("title")):
            continue
        side, pos = split_position(_s(t.get("position"), 8))
        out.append({"side": side or "A", "position": pos or i, "title": _s(t.get("title")), "artist": "",
                    "length_seconds": parse_duration(_s(t.get("duration"), 12) or None)})
    return out


def normalize_read(d: dict) -> dict:
    """KI-JSON -> {fields, tracks, confidence, unsure, corners, notes}. Fehlende Felder bleiben leer; unsicher (< 0,6)
    sind nur Felder mit Inhalt. Ein Feld mit Inhalt, aber ohne Sicherheitsangabe gilt als unsicher."""
    fields = {k: _s(d.get(k)) for k in ("artist", "album", "label", "catalog_no", "country")}
    year = col._int(d.get("year"))
    fields["year"] = year if year and 1890 <= year <= 2100 else None
    bc = rscan.clean_code(_s(d.get("barcode"), 40))
    read_bc = bc  # v0.37.6: wie gelesen – für den Vergleich mit dem Barcode aus dem Foto (ZXing)
    notes = []
    if bc and not rscan.valid_barcode(bc):  # v0.37.1: Länge und Prüfziffer müssen stimmen
        notes.append(f"Barcode „{bc}“ unvollständig gelesen oder Prüfziffer falsch – nicht verwendet.")
        bc = ""
    fields["barcode"] = bc
    fields["medium"] = map_medium(d.get("medium"))
    fields["notes"] = _s(d.get("notes"), 300)
    tracks = parse_tracks(d.get("tracks"))
    raw_conf = d.get("sicherheit") or d.get("confidence") or {}
    conf = {}
    for k in (*FIELDS, "tracks"):
        c = _conf(raw_conf.get(k)) if isinstance(raw_conf, dict) else None
        if c is not None:
            conf[k] = c
    filled = [k for k in FIELDS if k != "notes" and fields.get(k) not in (None, "")] + (["tracks"] if tracks else [])
    unsure = [k for k in filled if conf.get(k, 0.0) < UNSURE_BELOW]
    return {"fields": fields, "tracks": tracks, "confidence": conf, "unsure": unsure,
            "corners": _corners(d.get("cover_ecken") or d.get("corners")), "notes": notes, "barcode_read": read_bc}


async def read_cover(images: dict[str, bytes], conf: dict, client: httpx.AsyncClient | None = None) -> dict:
    """images: {"front": …, "back": …, "label": …} (front Pflicht). Ein KI-Aufruf für alle Bilder."""
    if not images.get("front"):
        raise vision.VisionError("Bitte ein Foto der Vorderseite aufnehmen.")
    order = [images[k] for k in ("front", "back", "label") if images.get(k)]
    text = await vision.ask(order, build_prompt(bool(images.get("back")), bool(images.get("label"))), conf, client, max_tokens=2500)
    return normalize_read(vision.extract_json(text))


# ------------------------------------------------------------------ Trackvergleich
def _norm_title(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c)).replace("ß", "ss")
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)  # „(Remix)“, „[Live]“
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def titles_match(a: str, b: str) -> bool:
    x, y = _norm_title(a), _norm_title(b)
    if not x or not y:
        return False
    return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= TRACK_MATCH


def track_score(read: list[dict], other: list[dict]) -> tuple[int, int]:
    """(Anzahl gelesener Titel, die im Treffer vorkommen, Anzahl gelesener Titel) – jeder Treffer-Titel zählt nur einmal."""
    titles = [t.get("title") or "" for t in other]
    used: set[int] = set()
    hits = 0
    for t in read:
        for i, o in enumerate(titles):
            if i not in used and titles_match(t.get("title") or "", o):
                used.add(i)
                hits += 1
                break
    return hits, len(read)


def _meta_score(h: dict, f: dict) -> float:
    """Vorsortierung ohne Trackliste: Katalognummer, Label, Jahr, Land, Interpret/Album passen."""
    s = 0.0
    if f.get("catalog_no") and rscan._cat_key(h.get("catalog_no", "")) == rscan._cat_key(f["catalog_no"]):
        s += 3
    if f.get("label") and _norm_title(f["label"]) and _norm_title(f["label"]) in _norm_title(h.get("label", "")):
        s += 1
    if f.get("year") and h.get("year") == f["year"]:
        s += 1
    if f.get("country") and _norm_title(f["country"]) == _norm_title(h.get("country", "")):
        s += 0.5
    if f.get("artist") and titles_match(f["artist"], h.get("artist", "")):
        s += 1
    if f.get("album") and titles_match(f["album"], h.get("album", "")):
        s += 1
    return s


# ------------------------------------------------------------------ Online-Abgleich
async def _discogs(conf: dict, client, notes: list[str], **q) -> list[dict]:
    if not rscan._token(conf):
        return []
    try:
        return [h.to_dict() for h in await Discogs(conf, client).search(**q)]
    except ProviderError as e:
        notes.append(str(e))
        return []


async def _mb(conf: dict, client, notes: list[str], **q) -> list[dict]:
    if not conf.get("musicbrainz", True):
        return []
    try:
        return [h.to_dict() for h in await MusicBrainz(conf, client).search(**q)]
    except ProviderError as e:
        notes.append(str(e))
        return []


async def find_hits(conf: dict, client, f: dict, notes: list[str]) -> tuple[str, list[dict]]:
    """Reihenfolge a→b→c; Rückgabe (verwendeter Schritt, Treffer). Schritt „none“, wenn nichts gefunden wurde."""
    bc = f.get("barcode") or ""
    if bc and rscan.valid_barcode(bc):  # a) wie Platten scannen: alle Schreibweisen, Discogs zuerst
        hits, n = await rscan.search(conf, client, barcode=bc)
        notes += n
        if hits:
            return "barcode", hits
    cat, label = f.get("catalog_no") or "", f.get("label") or ""
    if cat:  # b) Label + Katalognummer – bester Schlüssel, auch für Amiga
        hits = []
        if conf.get("discogs", True):
            for c in rscan.catno_variants(cat):
                hits = await _discogs(conf, client, notes, catno=c, label=label)
                if not hits and label:
                    hits = await _discogs(conf, client, notes, catno=c)
                if hits:
                    break
        if not hits:
            hits = await _mb(conf, client, notes, catnos=rscan.catno_variants(cat))
        if hits:
            return "catno", rscan.merge_hits(hits)
    artist, album = f.get("artist") or "", f.get("album") or ""
    if artist or album:  # c) Interpret + Album (+ Jahr zur Bewertung), Discogs, dann MusicBrainz
        hits = await _discogs(conf, client, notes, artist=artist, album=album) if conf.get("discogs", True) else []
        hits += await _mb(conf, client, notes, artist=artist, album=album)
        if hits:
            return "title", rscan.merge_hits(hits)
    return "none", []


def photo_barcode_wins(f: dict, photo_barcode: str, notes: list[str]) -> tuple[dict, str]:
    """v0.37.6: Barcode, den der Browser mit ZXing direkt aus dem Foto gelesen hat, gilt vor dem der KI. Ungültig -> „“.
    Liest die KI einen anderen Barcode: Hinweis. Rückgabe (Felder mit diesem Barcode, Barcode)."""
    bc = rscan.clean_code(photo_barcode or "")
    if not bc or not rscan.valid_barcode(bc):
        return f, ""
    ai = rscan.clean_code(f.get("barcode") or "")
    if ai and set(rscan.storage_codes(ai)) != set(rscan.storage_codes(bc)):
        notes.append(f"Die KI hat den Barcode als „{ai}“ gelesen, im Foto steht aber {gtin.pretty(bc)} – der Barcode aus dem Foto gilt.")
    return {**f, "barcode": bc}, bc


async def match(conf: dict, client: httpx.AsyncClient | None, read: dict, photo_barcode: str = "",
                hits: list[dict] | None = None) -> dict:
    """Gelesene Daten -> bis zu 5 bewertete Treffer. read = Ergebnis von normalize_read (oder {fields, tracks}).
    photo_barcode (v0.37.6): mit ZXing aus dem Foto gelesen – hat Vorrang vor allen KI-Feldern. hits: schon gefundene
    Treffer (Barcode-Suche lief, während die KI las) – dann nur noch nach Trackliste bewerten, keine neue Suche."""
    f = read.get("fields") or {}
    tracks = read.get("tracks") or []
    notes: list[str] = []
    f, pbc = photo_barcode_wins(f, photo_barcode, notes)
    if hits is not None:
        step, hits = ("barcode" if pbc else "given"), [h for h in hits if isinstance(h, dict) and h.get("source") and h.get("id")]
    else:
        step, hits = await find_hits(conf, client, f, notes)
    hits = sorted(hits, key=lambda h: -_meta_score(h, f))[:MAX_HITS]
    for h in hits:
        h["track_match"] = None
        if not tracks:
            continue
        other = h.get("tracks") or []
        if not other:  # Suchtreffer haben keine Titelliste: Details holen (Anfragelimits regeln die Provider-Klassen)
            try:
                d = await release_details(conf, h["source"], h["id"], client)
            except ProviderError as e:
                notes.append(str(e))
                continue
            other = d.get("tracks") or []
            for k in ("cover_front", "cover_back", "thumb"):
                if d.get(k) and not h.get(k):
                    h[k] = d[k]
        if other:
            m, n = track_score(tracks, other)
            h["track_match"] = {"matched": m, "total": n, "of": len(other), "text": f"{m}/{n}"}
    hits.sort(key=lambda h: (-((h["track_match"] or {}).get("matched", 0) / max(1, (h["track_match"] or {}).get("total", 1))),
                             -_meta_score(h, f)))
    notes = list(dict.fromkeys(notes))
    return {"hits": hits, "step": step, "notes": notes, "busy": rscan.busy_sources(notes),
            "photo_barcode": gtin.pretty(pbc) if pbc else ""}
