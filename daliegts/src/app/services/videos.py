"""Sammlung, Abteilung Videos (v0.38.27): DVD, Blu-ray, VHS … als Artikel (kind „video“) mit Zusatzdaten in video_records.

Aufbau wie Tonträger und Bücher (services/collection.py): ein Artikel mit einem Bestand am Lagerort, Barcode als
Artikel-Code, Cover als Anhang. Der Wert steht nur am Artikel (Item.collector_value) – so gelten Direkt-Eingabe,
„Wert schätzen“ und Vorschläge aus services/valuation.py ohne Doppelung auch hier.

Dubletten: gleicher Barcode -> dieselbe Ausgabe; gleiche TMDb-ID (bei Serien samt Staffel) und gleiches Medium -> dieselbe;
Titel + Jahr + Medium nur, wenn mindestens eine Seite keine TMDb-ID hat. Gleicher Film auf anderem Medium ist keine Dublette,
beim Erfassen wird aber gefragt (video_sibling).
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import VIDEO_MEDIUMS, Category, Item, ItemCode, VideoRecord
from . import audit
from . import collection as col
from . import gtin
from .codes import normalize
from .items import create_item, ensure_category_path, reindex

CATEGORY = "Sammlung/Videos"
TEXT_FIELDS = {"title": 300, "original_title": 300, "director": 300, "actors": 500, "genre": 120, "studio": 200, "region": 40, "languages": 200,
               "subtitles": 200, "aspect_ratio": 60, "edition": 120, "series": 200, "season": 20, "episode": 60, "condition": 40, "digitized_path": 500}
FIELDS = (*TEXT_FIELDS, "year", "runtime", "discs", "fsk", "medium", "tmdb_id", "tmdb_type", "digitized", "market_value", "notes")

_MEDIUM_WORDS = (  # Reihenfolge zählt: „4K UHD Blu-ray“ vor „Blu-ray“, „Video8“ vor „VHS“
    (r"4k|uhd|ultra[ -]?hd", "4K UHD"), (r"blu[ -]?ray|\bbd\b", "Blu-ray"), (r"video[ -]?cd|\bvcd\b", "Video-CD"), (r"laser[ -]?dis[ck]", "LaserDisc"),
    (r"video[ -]?8|hi[ -]?8", "Video8/Hi8"), (r"super[ -]?8|16 ?mm|35 ?mm|schmalfilm", "Super-8/Film"), (r"\bdvds?\b", "DVD"), (r"vhs|videokassette|video ?cassette", "VHS"))


def map_medium(v, default: str = "") -> str:
    s = col._str(v, 60)
    if not s:
        return default
    exact = next((k for k in VIDEO_MEDIUMS if k.lower() == s.lower()), None)
    return exact or next((m for rx, m in _MEDIUM_WORDS if re.search(rx, s, re.I)), "Sonstiges")


def medium_in(text: str) -> str:
    """Medium aus einem Produkttitel; „“, wenn keins genannt ist."""
    return next((m for rx, m in _MEDIUM_WORDS if re.search(rx, text or "", re.I)), "")


def clean_fsk(v) -> str:
    """„FSK ab 16 freigegeben“ -> „16“; erlaubt sind 0, 6, 12, 16, 18."""
    m = re.search(r"\d+", col._str(v, 40))
    return str(int(m.group(0))) if m and int(m.group(0)) in (0, 6, 12, 16, 18) else ""


def video_name(v: VideoRecord) -> str:
    extra = ", ".join(p for p in (f"Staffel {v.season}" if v.season else "", f"Folge {v.episode}" if v.episode else "") if p)
    return (v.title or "Video") + (f" – {extra}" if extra else "")


def video_label(v: VideoRecord) -> str:
    return video_name(v) + f" ({', '.join(str(p) for p in (v.year, v.medium) if p)})"


def of_item(db: Session, item_id: int) -> VideoRecord | None:
    return db.scalar(select(VideoRecord).where(VideoRecord.item_id == item_id))


# ------------------------------------------------------------------ Dubletten
def _season_key(v) -> str:
    s = col._str(v, 20).lower()
    m = re.search(r"\d+", s)
    return str(int(m.group(0))) if m else s


def _same_work(v: VideoRecord, tmdb: tuple[str, str], title: str, year: int | None, season: str) -> bool:
    """Gleicher Film bzw. gleiche Staffel – unabhängig vom Medium."""
    if _season_key(v.season) != _season_key(season):
        return False
    if v.tmdb_id and tmdb[1]:
        return (v.tmdb_type or "movie", v.tmdb_id) == tmdb
    return bool(title) and col._fold(v.title) == col._fold(title) and v.year == year


def _works(db: Session, data: dict) -> list[VideoRecord]:
    tmdb = (col._str(data.get("tmdb_type"), 5) or "movie", col._str(data.get("tmdb_id"), 20))
    title, year, season = col._str(data.get("title"), 300), col._int(data.get("year")), col._str(data.get("season"), 20)
    return [v for v in db.scalars(select(VideoRecord).order_by(VideoRecord.id)).unique() if _same_work(v, tmdb, title, year, season)]


def match_barcode(db: Session, barcodes) -> tuple[VideoRecord | None, str]:
    codes = {normalize(x) for c in col.valid_barcodes(barcodes) for x in col.barcode_variants(c) if gtin.is_valid(x)}
    if not codes:
        return None, ""
    q = (select(VideoRecord, ItemCode.code).join(ItemCode, ItemCode.item_id == VideoRecord.item_id).where(ItemCode.code.in_(codes)))
    ignore = col.disputed_holders(db, "video", codes)  # „Das ist ein anderes Video“ – nicht erneut fragen
    if ignore:
        q = q.where(VideoRecord.id.not_in(ignore))
    row = db.execute(q.order_by(VideoRecord.id).limit(1)).first()
    return (row[0], f"gleicher Barcode {gtin.pretty(row[1])}") if row else (None, "")


def match_duplicate(db: Session, data: dict, barcode: bool = True) -> tuple[VideoRecord | None, str]:
    """Dieselbe Ausgabe (Barcode) bzw. derselbe Film auf demselben Medium – mit Grund für die Rückfrage."""
    if barcode:
        v, why = match_barcode(db, data.get("barcode"))
        if v is not None:
            return v, why
    medium = map_medium(data.get("medium"), "DVD")
    v = next((x for x in _works(db, data) if x.medium == medium), None)
    if v is None:
        return None, ""
    same_id = bool(v.tmdb_id and col._str(data.get("tmdb_id")))
    return v, f"gleiche TMDb-ID {v.tmdb_id}, {medium}" if same_id else "gleicher Titel, gleiches Jahr und Medium"


def video_sibling(db: Session, data: dict) -> tuple[VideoRecord | None, str]:
    """Gleicher Film auf einem anderen Medium („gibt es schon auf DVD“)."""
    medium = map_medium(data.get("medium"), "DVD")
    v = next((x for x in _works(db, data) if x.medium != medium), None)
    return (v, f"gleicher Film auf {VIDEO_MEDIUMS.get(v.medium, v.medium)}") if v is not None else (None, "")


def dup_kind(reason: str) -> str:
    return "barcode" if reason.startswith("gleicher Barcode") else "medium" if reason.startswith("gleicher Film auf") else "id" if reason else ""


def copies_of(db: Session, v: VideoRecord) -> list[VideoRecord]:
    """Derselbe Film: weitere Exemplare und andere Medien, älteste zuerst."""
    data = {"tmdb_id": v.tmdb_id, "tmdb_type": v.tmdb_type, "title": v.title, "year": v.year, "season": v.season}
    return [x for x in _works(db, data) if x.id != v.id]


def copy_counts(db: Session, rows: list[VideoRecord]) -> dict[int, int]:
    """Badge „×2“: nur gleiche Exemplare auf demselben Medium."""
    if not rows:
        return {}
    ids: dict[tuple, int] = {}
    titles: dict[tuple, list[bool]] = {}
    every = list(db.scalars(select(VideoRecord)).unique())
    id_key = lambda v: (v.tmdb_type or "movie", v.tmdb_id, _season_key(v.season), v.medium)  # noqa: E731
    title_key = lambda v: (col._fold(v.title), v.year, _season_key(v.season), v.medium)  # noqa: E731
    for v in every:
        if v.tmdb_id:
            ids[id_key(v)] = ids.get(id_key(v), 0) + 1
        titles.setdefault(title_key(v), []).append(bool(v.tmdb_id))
    out = {}
    for v in rows:
        same_title = titles.get(title_key(v), [])
        n = ids.get(id_key(v), 0) + same_title.count(False) if v.tmdb_id else len(same_title)
        if v.title and n > 1:
            out[v.id] = n
    return out


# ------------------------------------------------------------------ Anlegen und Ändern
def upsert(db: Session, data: dict, user_id: int | None, location_id: int | None = None, covers: dict | None = None, video_id: int | None = None,
           category_id: int | None = None, duplicate: str = "update") -> tuple[VideoRecord, bool]:
    """Video anlegen oder aktualisieren (video_id bzw. Dublette). Nur übergebene Felder ändern sich.
    duplicate="new": immer ein weiteres Exemplar; vergebene Barcodes bleiben beim Original."""
    col._check_mode(duplicate)
    bad = col.invalid_barcodes(data.get("barcode"))
    if bad:
        raise ValueError(f"„{bad[0]}“ ist kein gültiger Barcode (EAN-8, UPC-A oder EAN-13 mit richtiger Prüfziffer).")
    if video_id:
        v = db.get(VideoRecord, video_id)
        if v is None:
            raise LookupError("Video nicht gefunden")
    else:
        v = None if duplicate == "new" else match_duplicate(db, data)[0]
    created = v is None
    if created:
        if not col._str(data.get("title")):
            raise ValueError("Titel angeben.")
        cat = db.get(Category, category_id) if category_id else ensure_category_path(db, CATEGORY)
        item = create_item(db, "Video", user_id, kind="video", category_id=cat.id if cat else None, unit="Stk")
        v = VideoRecord(item_id=item.id)
        db.add(v)
        db.flush()
        before = {}
    else:
        item = v.item
        before = audit.snapshot(v)
        if category_id:
            item.category_id = category_id
    for f in FIELDS:
        if f not in data:
            continue
        x = data[f]
        if f in TEXT_FIELDS:
            setattr(v, f, col._str(x, TEXT_FIELDS[f]))
        elif f in ("year", "runtime", "discs"):
            n = col._int(x)
            setattr(v, f, n if n is None or n > 0 else None)
        elif f == "fsk":
            v.fsk = clean_fsk(x)
        elif f == "medium":
            v.medium = map_medium(x, "DVD")
        elif f == "digitized":
            v.digitized = col._bool(x)
        elif f == "tmdb_id":
            v.tmdb_id = re.sub(r"\D", "", col._str(x, 20)) or None
        elif f == "tmdb_type":
            v.tmdb_type = x if x in ("movie", "tv") else ""
        elif f == "notes":
            item.notes = col._str(x, 5000)
        elif f == "market_value":
            from .valuation import set_manual

            value = col._float(x)
            if value is not None and value < 0:
                raise ValueError("Der Wert darf nicht negativ sein.")
            if value != item.collector_value:  # unverändert: Herkunft (KI-Schätzung …) behalten
                set_manual(item, value)
    if v.tmdb_id and not v.tmdb_type:
        v.tmdb_type = "movie"
    if not v.title:
        raise ValueError("Titel angeben.")
    v.title_sort = col.artist_sort(v.title)
    item.name = video_name(v)[:255]
    item.description = " · ".join(str(p) for p in (VIDEO_MEDIUMS.get(v.medium, v.medium), v.year, v.edition, v.director) if p)
    item.tags = ", ".join(p for p in ("Sammlung", "Video", v.genre, v.series) if p)
    item.condition = v.condition[:40]
    col._add_codes(db, item, [f for b in col.valid_barcodes(data.get("barcode")) for f in gtin.storage_forms(b)], "barcode", "sammlung",
                   only_free=duplicate == "new", strict=bool(video_id))
    for role, path in (covers or {}).items():
        col.set_cover(db, item, role, path)
    db.flush()
    db.refresh(item)
    col.place(db, item, location_id, user_id)
    db.flush()
    reindex(db, item)
    if created:
        audit.log(db, user_id, "create", "video_record", v.id, f"Video {item.name}")
    else:
        audit.log(db, user_id, "update", "video_record", v.id, f"Video {item.name} geändert", audit.diff(before, audit.snapshot(v)))
    return v, created


def code_holder(db: Session, codes, item_id: int | None = None) -> tuple[VideoRecord | None, list[ItemCode]]:
    """Anderes Video, das einen dieser Barcodes trägt, mit den betroffenen Codes."""
    keys = {normalize(x) for c in col.valid_barcodes(codes) for x in col.barcode_variants(c) if gtin.is_valid(x)}
    q = select(ItemCode).join(Item, Item.id == ItemCode.item_id).where(ItemCode.code.in_(keys), Item.kind == "video").order_by(ItemCode.id)
    found = [c for c in db.scalars(q) if c.item_id != item_id] if keys else []
    if not found:
        return None, []
    return of_item(db, found[0].item_id), [c for c in found if c.item_id == found[0].item_id]


def settle_other(db: Session, v: VideoRecord, holder: VideoRecord | None, codes: list[ItemCode], move: bool, user_id: int | None) -> list[str]:
    """„Das ist ein anderes Video“: Barcode auf Wunsch umhängen (Verlauf an beiden), das Paar merken."""
    if holder is None or holder.id == v.id:
        return []
    raw = [c.code for c in codes]
    if move:
        for c in codes:
            c.item_id = v.item_id
        db.flush()
        for it in (holder.item, v.item):
            db.expire(it, ["codes"])
            reindex(db, it)
        text = f"Barcode {', '.join(map(gtin.pretty, raw))} umgehängt von „{video_name(holder)}“ nach „{video_name(v)}“"
        for x in (holder, v):
            audit.log(db, user_id, "update", "video_record", x.id, text, {"codes": raw})
    else:
        col.remember_not_duplicate(db, "video", holder.id, v.id, raw[0] if raw else "")
    return raw if move else []


# ------------------------------------------------------------------ Ausgabe
def video_json(db: Session, v: VideoRecord, tc=None) -> dict:
    loc = col.location_of(v.item)
    meta = v.item.value_meta or {}
    out = {f: getattr(v, f) for f in TEXT_FIELDS}
    return {
        "id": v.id, "item_id": v.item_id, "code": v.item.code, **out, "title_sort": v.title_sort, "year": v.year, "runtime": v.runtime, "discs": v.discs,
        "fsk": v.fsk, "medium": v.medium, "tmdb_id": v.tmdb_id, "tmdb_type": v.tmdb_type, "digitized": v.digitized, "notes": v.item.notes or "",
        "barcodes": [c.code for c in v.item.codes],
        "market": {"value": v.market_value, "currency": "EUR", "estimated": bool(meta.get("estimated")), "source": meta.get("source") or None,
                   "checked_at": meta.get("date") or None, "suggestion": v.item.value_suggestion},
        "covers": col.covers_of(db, v.item_id),
        "location_id": loc.id if loc else None, "location": (tc.path(loc.id) if tc else loc.name) if loc else None,
        "url": f"/sammlung/videos/{v.id}",
    }


def summary(db: Session, v: VideoRecord, tc=None) -> dict:
    """Kurzform für die Serien-Liste beim Scannen."""
    j = video_json(db, v, tc)
    return {**{k: j[k] for k in ("id", "title", "year", "medium", "edition", "season", "url", "location", "tmdb_id", "tmdb_type")},
            "name": video_name(v), "thumb": j["covers"].get("front", "")}


def search_text(v: VideoRecord) -> list[str]:
    return [v.title, v.original_title, v.director, v.actors, v.genre, v.studio, v.series, v.edition, str(v.year or ""), v.medium]


# ------------------------------------------------------------------ Liste
def query(db: Session, f: col.Filters) -> list[VideoRecord]:
    q = select(VideoRecord)
    for w in f.q.split():
        code = select(ItemCode.item_id).where(ItemCode.code == normalize(w))
        cond = VideoRecord.item_id.in_(code)
        for c in (VideoRecord.title, VideoRecord.original_title, VideoRecord.director, VideoRecord.actors, VideoRecord.studio, VideoRecord.series,
                  VideoRecord.edition):
            cond = cond | col._like(c, w)
        q = q.where(cond)
    if f.medium:
        q = q.where(VideoRecord.medium == f.medium)
    if f.genre:
        q = q.where(col._like(VideoRecord.genre, f.genre))
    if f.year:
        q = q.where(VideoRecord.year == f.year)
    if f.series:
        q = q.where(VideoRecord.series == f.series)
    if f.digitized in ("ja", "nein"):
        q = q.where(VideoRecord.digitized.is_(f.digitized == "ja"))
    where = col.location_filter(db, VideoRecord.item_id, f)
    if where is not None:
        q = q.where(where)
    return sorted(db.scalars(q).unique(), key=order)


def order(v: VideoRecord) -> tuple:
    """Nach Titel; Serien und Filmreihen zusammenhängend nach Staffel/Jahr."""
    head = col.sort_key(col.artist_sort(v.series) or v.title_sort)
    return (head, 0 if v.series else 1, col.series_no_key(v.season), v.year or 9999, col.sort_key(v.title_sort), v.medium)


def group(rows: list[VideoRecord]) -> list[tuple[str, list[tuple[str, list[VideoRecord]]]]]:
    """[(Buchstabe, [(Reihe oder „“, [Videos])])] – Reihenfolge wie query()."""
    letters: dict[str, list] = {}
    for v in rows:
        blocks = letters.setdefault(col.sort_letter(col.artist_sort(v.series) or v.title_sort), [])
        if not blocks or blocks[-1][0] != v.series:
            blocks.append((v.series, []))
        blocks[-1][1].append(v)
    return sorted(letters.items(), key=lambda kv: (kv[0] == "#", kv[0]))


def ebay_url(v: VideoRecord) -> str:
    """Nur ein Suchlink auf verkaufte Artikel – DaLiegt’s ruft die Seite nie selbst ab."""
    words = " ".join(p for p in (v.title, f"Staffel {v.season}" if v.season else "", v.edition, v.medium) if p)
    return f"https://www.ebay.de/sch/i.html?_nkw={quote_plus(words)}&LH_Sold=1&LH_Complete=1"


# ------------------------------------------------------------------ Nachtlauf (nur auf Wunsch)
def due_for_value(db: Session, limit: int) -> list[int]:
    """Videos ohne Wert und ohne offenen Vorschlag, die in den letzten 30 Tagen nicht versucht wurden."""
    from datetime import date, timedelta

    from ..security import get_setting
    from . import valuation

    tried = get_setting(db, valuation.TRIED_KEY, {}) or {}
    cutoff = (date.today() - timedelta(days=valuation.RETRY_DAYS)).isoformat()
    ids = [i for i in db.scalars(select(VideoRecord.item_id).order_by(VideoRecord.id)) if (tried.get(str(i)) or "") < cutoff]
    return valuation.candidates(db, ids)[:limit]


async def nightly(delay: float = 2.0) -> dict | None:
    from .. import db as dbmod
    from . import valuation, vision
    from .providers import sammlung as cfg

    with dbmod.session_scope() as db:
        conf = cfg.load(db)
        if not conf.get("nightly_videos") or not vision.active(db):
            return None
        ids = due_for_value(db, 10)
    return await valuation.run(ids, delay=delay) if ids else None


