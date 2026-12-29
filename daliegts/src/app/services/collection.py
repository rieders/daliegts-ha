"""Sammlung (v0.33): Tonträger und Bücher als Artikel mit Zusatzdaten.

Jeder Tonträger/jedes Buch ist ein normaler Artikel (Item, kind „tontraeger“ bzw. „buch“) mit genau einem
Bestand am Lagerort; die Fachdaten liegen 1:1 in media_records/book_records. Hüllen- und Coverbilder sind
Anhänge (owner_type „item“, kind „cover“, title = Rolle front/back/inlay/label); das Front-Bild ist zugleich
Item.image. Barcode bzw. ISBN liegen zusätzlich als Artikel-Code, damit der normale Scanner sie findet.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..models import (BOOK_BINDINGS, COVER_ROLES, GRADES, MEDIA_MEDIUMS, Attachment, BookRecord, Category, Item, ItemCode, MediaRecord,
                      MediaTrack, StockLot, VideoRecord)
from . import audit
from . import stock as stocksvc
from . import gtin
from .codes import MEDIA_KINDS, CodeConflict, add_item_code, normalize
from .items import create_item, ensure_category_path, image_url, reindex, store_upload

ARTICLES = ("the ", "die ", "der ", "das ")
CATEGORY_RECORDS = "Sammlung/Tonträger"
CATEGORY_BOOKS = "Sammlung/Bücher"


# ------------------------------------------------------------------ Sortierung
def artist_sort(name: str) -> str:
    """„The Beatles“ -> „Beatles“, „Die Ärzte“ -> „Ärzte“ (Sortierschlüssel ohne führenden Artikel)."""
    s = (name or "").strip()
    low = s.lower()
    for a in ARTICLES:
        if low.startswith(a) and len(s) > len(a):
            return s[len(a):].strip()
    return s


def split_authors(authors: str | list | None) -> list[str]:
    if isinstance(authors, list):
        parts = authors
    else:
        parts = re.split(r"\s*;\s*|\s+&\s+|\s+und\s+", authors or "")
    return [p.strip() for p in parts if p and p.strip()]


def person_sort(name: str) -> str:
    """„Johann Wolfgang von Goethe“ -> „Goethe, Johann Wolfgang von“; „Goethe, J. W.“ bleibt."""
    n = (name or "").strip()
    if not n or "," in n:
        return n
    words = n.split()
    if len(words) == 1:
        return n
    last = words.pop()  # Namenszusätze („von“) bleiben beim Vornamen – wie in Bibliothekskatalogen
    return f"{last}, {' '.join(words)}"


def author_sort(authors: str | list | None) -> str:
    names = split_authors(authors)
    return person_sort(names[0]) if names else ""


def sort_letter(key: str) -> str:
    """A–Z-Leiste: Umlaute zum Grundbuchstaben, Ziffern/Sonderzeichen unter „#“."""
    c = (key or "#").strip()[:1].upper()
    c = {"Ä": "A", "Ö": "O", "Ü": "U"}.get(c, c)
    return c if "A" <= c <= "Z" else "#"


def sort_key(s: str) -> str:
    s = (s or "").lower()
    return s.translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"}))


def series_no_key(v: str) -> tuple:
    m = re.match(r"\s*(\d+)(?:[.,](\d+))?", v or "")
    return (int(m.group(1)), int(m.group(2) or 0), v) if m else (10**6, 0, v or "")


# ------------------------------------------------------------------ ISBN
def isbn_digits(raw: str | None) -> str:
    return re.sub(r"[^0-9X]", "", (raw or "").upper())


def isbn13_valid(s: str) -> bool:
    if not re.fullmatch(r"\d{13}", s or ""):
        return False
    return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s)) % 10 == 0


def isbn10_valid(s: str) -> bool:
    if not re.fullmatch(r"\d{9}[\dX]", s or ""):
        return False
    return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s)) % 11 == 0


def isbn10_to_13(s: str) -> str:
    core = "978" + s[:9]
    check = (10 - sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(core)) % 10) % 10
    return core + str(check)


def isbn13_to_10(s: str) -> str | None:
    if not s.startswith("978"):
        return None
    core = s[3:12]
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(core)) % 11) % 11
    return core + ("X" if check == 10 else str(check))


def normalize_isbn(raw: str | None) -> tuple[str | None, str | None]:
    """Beliebige Schreibweise -> (ISBN-13, ISBN-10). Ungültig -> (None, None)."""
    d = isbn_digits(raw)
    if len(d) == 10 and isbn10_valid(d):
        return isbn10_to_13(d), d
    if len(d) == 13 and isbn13_valid(d):
        return d, isbn13_to_10(d)
    return None, None


def looks_like_isbn(raw: str | None) -> bool:
    """Buchland-EAN (978/979) oder gültige ISBN-10."""
    d = isbn_digits(raw)
    return normalize_isbn(d)[0] is not None and (len(d) == 10 or d[:3] in ("978", "979"))


# ------------------------------------------------------------------ Eingaben säubern
def _str(v, n: int = 255) -> str:
    return str(v if v is not None else "").strip()[:n]


def _int(v) -> int | None:
    if v in (None, ""):
        return None
    m = re.search(r"-?\d+", str(v))
    return int(m.group(0)) if m else None


def _float(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _bool(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "on", "ja", "yes", "y", "x")


def _grade(v) -> str:
    v = _str(v, 4).upper()
    return v if v in GRADES else ""


def parse_tracks(raw) -> list[dict]:
    """JSON-Liste oder Liste von dicts -> bereinigte Titel."""
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise ValueError("tracks ist kein gültiges JSON.") from e
    if not isinstance(raw, list):
        raise ValueError("tracks muss eine Liste sein.")
    out = []
    for i, t in enumerate(raw, 1):
        if not isinstance(t, dict) or not _str(t.get("title")):
            continue
        out.append({"side": _str(t.get("side") or "A", 4).upper() or "A", "position": _int(t.get("position")) or i,
                    "title": _str(t.get("title")), "artist": _str(t.get("artist")), "length_seconds": _int(t.get("length_seconds"))})
    return out


# ------------------------------------------------------------------ Bilder
def covers_of(db: Session, item_id: int) -> dict[str, str]:
    out = {}
    for a in db.scalars(select(Attachment).where(Attachment.owner_type == "item", Attachment.owner_id == item_id,
                                                 Attachment.kind == "cover").order_by(Attachment.id)):
        if a.title in COVER_ROLES and a.filename:
            out[a.title] = image_url(a.filename)
    return out


def set_cover(db: Session, item: Item, role: str, path: str) -> None:
    """Bild (Pfad unter media/) als Hüllen-/Coverbild mit Rolle speichern; Vorderseite = Artikelbild."""
    if role not in COVER_ROLES or not path:
        return
    old = db.scalar(select(Attachment).where(Attachment.owner_type == "item", Attachment.owner_id == item.id,
                                             Attachment.kind == "cover", Attachment.title == role))
    if old is None:
        db.add(Attachment(owner_type="item", owner_id=item.id, kind="cover", title=role, filename=path))
    else:
        if old.filename and old.filename != path:  # altes Bild nach dem Commit wegräumen (cleanup_replaced)
            db.info.setdefault("cover_replaced", set()).add(old.filename)
        old.filename = path
    if role == "front":
        item.image = path


def store_cover_bytes(data: bytes, filename: str) -> str | None:
    if not data:
        return None
    path = store_upload(data, filename or "cover.jpg")
    return path if path.endswith(".webp") or path.rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "gif") else None


# ------------------------------------------------------------------ Lagerort
def place(db: Session, item: Item, location_id: int | None, user_id: int | None) -> None:
    """Ein Exemplar am Lagerort: anlegen oder umlagern (nie doppelt)."""
    lots = [lot for lot in item.lots if lot.status not in ("lost", "used")]
    if not lots:
        stocksvc.add_stock(db, item, location_id, 1, user_id, note="Sammlung")
    elif location_id is not None and lots[0].location_id != location_id:
        stocksvc.move_stock(db, lots[0], location_id, None, user_id, note="Sammlung")


def location_of(item: Item):
    lot = next((lot for lot in item.lots if lot.status not in ("lost", "used")), None)
    return lot.location if lot else None


# ------------------------------------------------------------------ Tonträger
RECORD_FIELDS = ("artist", "album", "year", "genre", "label", "catalog_no", "medium", "country", "musicbrainz_id", "discogs_id",
                 "media_condition", "sleeve_condition", "digitized", "digitized_path")


def barcode_variants(raw: str | None) -> list[str]:
    """UPC-A (12 Stellen) und EAN-13 mit führender 0 sind derselbe Code – beide Schreibweisen.

    „075678164224“ -> [„075678164224“, „0075678164224“]; „0075678164224“ -> [„0075678164224“, „075678164224“].
    """
    d = re.sub(r"[^0-9]", "", raw or "")
    if not d:
        return []
    out = [d]
    if len(d) == 12:
        out.append("0" + d)
    elif len(d) == 13 and d.startswith("0"):
        out.append(d[1:])
    return out


def _barcode_list(v) -> list[str]:
    return [str(b) for b in (v if isinstance(v, (list, tuple)) else [v]) if b]


def valid_barcodes(v) -> list[str]:
    """Gültige Barcodes (EAN-8/UPC-A/EAN-13 mit Prüfziffer, v0.37.1) aus einem Wert oder einer Liste – als Ziffern,
    wie angegeben. Ungültiges – Label-Code, Matrix, kurze Ziffernfolgen, falsche Prüfziffer – fällt weg."""
    return list(dict.fromkeys(c for c in (gtin.clean(str(b)) for b in _barcode_list(v)) if c))


def invalid_barcodes(v) -> list[str]:
    """Angaben, die kein gültiger Barcode sind (für die Fehlermeldung im Formular/in der API)."""
    return [str(b).strip() for b in _barcode_list(v) if str(b).strip() and not valid_barcodes(b)]


def match_record_ids(db: Session, barcodes: list[str] | tuple = (), mbid: str = "", discogs_id: str = "") -> tuple[MediaRecord | None, str]:
    """Gleiche Platte über MusicBrainz-ID, Discogs-ID oder Barcode – mit dem Grund für die Rückfrage.

    Barcodes zählen nur, wenn sie gültig sind (v0.37.1): zwei Platten mit demselben Pseudo-Code (Label-Code, Matrix)
    sind keine Dublette – weder auf der Eingabe- noch auf der gespeicherten Seite."""
    if mbid:
        r = db.scalar(select(MediaRecord).where(MediaRecord.musicbrainz_id == mbid).order_by(MediaRecord.id).limit(1))
        if r:
            return r, f"gleiche MusicBrainz-ID {mbid}"
    if discogs_id:
        r = db.scalar(select(MediaRecord).where(MediaRecord.discogs_id == str(discogs_id)).order_by(MediaRecord.id).limit(1))
        if r:
            return r, f"gleiche Discogs-ID {discogs_id}"
    codes = {normalize(v) for c in valid_barcodes(list(barcodes)) for v in barcode_variants(c) if gtin.is_valid(v)}
    if codes:
        q = (select(MediaRecord, ItemCode.code).join(ItemCode, ItemCode.item_id == MediaRecord.item_id)
             .join(Item, Item.id == MediaRecord.item_id).where(ItemCode.code.in_(codes), Item.kind == "tontraeger"))
        ignore = disputed_holders(db, "record", codes)  # v0.37.2: „Das ist eine andere LP“ – nicht erneut fragen
        if ignore:
            q = q.where(MediaRecord.id.not_in(ignore))
        row = db.execute(q.order_by(MediaRecord.id).limit(1)).first()
        if row:
            return row[0], f"gleicher Barcode {gtin.pretty(row[1])}"
    return None, ""


def dup_kind(reason: str) -> str:
    """Art der Dublette aus dem Grund: „barcode“ (auch ISBN), „id“ (MusicBrainz/Discogs: wirklich dieselbe Pressung), „twin“."""
    if reason.startswith(("gleicher Barcode", "gleiche ISBN")):
        return "barcode"
    if reason.startswith(("gleiche MusicBrainz-ID", "gleiche Discogs-ID")):
        return "id"
    return "twin" if reason else ""


def find_record_by_ids(db: Session, barcodes: list[str] | tuple = (), mbid: str = "", discogs_id: str = "") -> MediaRecord | None:
    """Gleiche Platte über MusicBrainz-ID, Discogs-ID oder gültigen Barcode (alle Schreibweisen)."""
    return match_record_ids(db, barcodes, mbid, discogs_id)[0]


def find_handmade_twin(db: Session, data: dict) -> MediaRecord | None:
    """Platte ohne MusicBrainz- und Discogs-ID (von Hand erfasst) mit gleichem Interpret, Album und Jahr.

    Hat die vorhandene Platte eine ID, ist eine Platte mit gleichem Titel eine andere Pressung (= neue Platte).
    """
    twins = _title_twins(db, _str(data.get("artist")), _str(data.get("album")), _int(data.get("year")), without_ids=True)
    return twins[0] if twins else None


def _fold(s: str | None) -> str:
    return (s or "").strip().casefold()


def _title_twins(db: Session, artist: str, album: str, year: int | None, without_ids: bool) -> list[MediaRecord]:
    """Platten mit gleichem Interpret, Album und Jahr (Groß-/Kleinschreibung egal – auch bei Umlauten: SQLite-lower()
    kennt nur ASCII, deshalb wird in Python verglichen). without_ids: nur Platten ohne MusicBrainz- und Discogs-ID."""
    a, b = _fold(artist), _fold(album)
    if not a or not b:
        return []
    q = select(MediaRecord).where(MediaRecord.year == year if year is not None else MediaRecord.year.is_(None))
    if without_ids:
        q = q.where(func.coalesce(MediaRecord.musicbrainz_id, "") == "", func.coalesce(MediaRecord.discogs_id, "") == "")
    return [r for r in db.scalars(q.order_by(MediaRecord.id)).unique() if _fold(r.artist) == a and _fold(r.album) == b]


def find_record_duplicate(db: Session, data: dict) -> MediaRecord | None:
    """Dubletten-Regel für alle Wege (Formular, REST-API, Platten-Scan, Vinyl2MP3):
    gleiche MusicBrainz-ID, Discogs-ID oder Barcode = dieselbe Platte; Interpret + Album + Jahr nur, wenn die
    vorhandene Platte weder MusicBrainz- noch Discogs-ID hat. Andere Pressung = neue Platte."""
    return match_record_duplicate(db, data)[0]


TWIN_REASON = "gleicher Interpret/Album/Jahr"


def match_record_duplicate(db: Session, data: dict) -> tuple[MediaRecord | None, str]:
    """Wie find_record_duplicate, dazu der Grund für die Rückfrage („gleicher Barcode …“, „gleiche Discogs-ID …“,
    „gleicher Interpret/Album/Jahr“)."""
    rec, why = match_record_ids(db, _barcode_list(data.get("barcode")), _str(data.get("musicbrainz_id"), 36),
                                _str(data.get("discogs_id"), 20))
    if rec is not None:
        return rec, why
    twin = find_handmade_twin(db, data)
    return (twin, TWIN_REASON) if twin is not None else (None, "")


def detail_url(db: Session, item: Item | None) -> str | None:
    """Detailseite der Sammlung für einen Tonträger/ein Buch, sonst None (Scanner, Code-Sprung)."""
    if item is None or item.kind not in MEDIA_KINDS:
        return None
    if item.kind == "video":
        from . import videos

        v = videos.of_item(db, item.id)
        return f"/sammlung/videos/{v.id}" if v else None
    if item.kind == "tontraeger":
        rec = record_of_item(db, item.id)
        return f"/sammlung/tontraeger/{rec.id}" if rec else None
    book = book_of_item(db, item.id)
    return f"/sammlung/buecher/{book.id}" if book else None


DUPLICATE_MODES = ("update", "new")


def _check_mode(duplicate: str) -> str:
    if duplicate not in DUPLICATE_MODES:
        raise ValueError(f"duplicate muss „update“ oder „new“ sein, nicht „{duplicate}“.")
    return duplicate


def _add_codes(db: Session, item: Item, codes: list[str], kind: str, source: str, only_free: bool, strict: bool = False) -> None:
    """Codes am Artikel anlegen. only_free (zweites Exemplar, v0.35): Codes, die schon einem anderen Artikel
    gehören, bleiben dort – sonst würde add_item_code sie still umhängen und das Original verlöre seinen Barcode.
    Code eines anderen Tonträgers/Buchs (v0.37.1): bleibt dort; strict (Bearbeiten einer bestimmten Platte) meldet
    das als CodeConflict, sonst wird der Code übergangen (gleicher EAN auf mehreren Pressungen)."""
    for raw in codes:
        if not raw:
            continue
        if only_free:
            owner = db.scalar(select(ItemCode.item_id).where(ItemCode.code == normalize(str(raw))))
            if owner is not None and owner != item.id:
                continue
        try:
            add_item_code(db, item.id, str(raw), kind, source)
        except CodeConflict:
            if strict:
                raise


def record_name(rec: MediaRecord) -> str:
    return " – ".join(p for p in (rec.artist, rec.album) if p) or "Tonträger"


def upsert_record(db: Session, data: dict, user_id: int | None, location_id: int | None = None, covers: dict | None = None,
                  record_id: int | None = None, category_id: int | None = None, duplicate: str = "update") -> tuple[MediaRecord, bool]:
    """Tonträger anlegen oder – Dublette nach find_record_duplicate bzw. record_id – aktualisieren.

    data: Feldwerte als Strings/Zahlen (nur übergebene Felder werden geändert), optional „tracks“ (Liste/JSON)
    und „barcode“ (Text oder Liste von Schreibweisen). covers: {Rolle: Pfad unter media/}.
    duplicate (v0.35): „update“ = Dublette (die älteste) aktualisieren wie bisher; „new“ = ohne record_id immer ein
    weiteres, eigenständiges Exemplar anlegen (eigener Artikel, eigener Lagerort; Barcodes bleiben beim Original).
    """
    _check_mode(duplicate)
    bad = invalid_barcodes(data.get("barcode"))
    if bad:
        raise ValueError(f"„{bad[0]}“ ist kein gültiger Barcode (EAN-8, UPC-A oder EAN-13 mit richtiger Prüfziffer).")
    if record_id:
        rec = db.get(MediaRecord, record_id)
    else:
        rec = None if duplicate == "new" else find_record_duplicate(db, data)
    if record_id and rec is None:
        raise LookupError("Tonträger nicht gefunden")
    created = rec is None
    if created:
        if not _str(data.get("artist")) and not _str(data.get("album")):
            raise ValueError("Interpret oder Album angeben.")
        cat = db.get(Category, category_id) if category_id else ensure_category_path(db, CATEGORY_RECORDS)
        item = create_item(db, "Tonträger", user_id, kind="tontraeger", category_id=cat.id if cat else None, unit="Stk")
        rec = MediaRecord(item_id=item.id)
        db.add(rec)
        before = {}
    else:
        item = rec.item
        before = audit.snapshot(rec)
        if category_id:
            item.category_id = category_id
    for f in RECORD_FIELDS:
        if f not in data:
            continue
        v = data[f]
        if f == "year":
            rec.year = _int(v)
        elif f in ("media_condition", "sleeve_condition"):
            setattr(rec, f, _grade(v))
        elif f == "medium":
            m = _str(v, 20)
            rec.medium = next((k for k in MEDIA_MEDIUMS if k.lower() == m.lower()), "Sonstiges" if m else "LP")
        elif f == "digitized":
            rec.digitized = _bool(v)
        elif f in ("musicbrainz_id", "discogs_id"):
            setattr(rec, f, _str(v, 36 if f == "musicbrainz_id" else 20) or None)
        else:
            setattr(rec, f, _str(v, 500 if f == "digitized_path" else 255))
    rec.artist_sort = artist_sort(rec.artist)
    if "tracks" in data:
        rec.tracks.clear()
        db.flush()
        for t in parse_tracks(data["tracks"]):
            rec.tracks.append(MediaTrack(**t))
    item.name = record_name(rec)[:255]
    item.description = " · ".join(str(p) for p in (rec.medium, rec.year, rec.label, rec.catalog_no) if p)
    item.tags = ", ".join(p for p in ("Sammlung", "Tonträger", rec.genre) if p)
    _add_codes(db, item, valid_barcodes(data.get("barcode")), "barcode", "sammlung", only_free=duplicate == "new",
               strict=bool(record_id))
    for role, path in (covers or {}).items():
        set_cover(db, item, role, path)
    db.flush()
    db.refresh(item)
    place(db, item, location_id, user_id)
    if rec.market_value is not None:
        item.collector_value = rec.market_value
    db.flush()
    reindex(db, item)
    if created:
        audit.log(db, user_id, "create", "media_record", rec.id, f"Tonträger {item.name}")
    else:
        ch = audit.diff(before, audit.snapshot(rec))
        audit.log(db, user_id, "update", "media_record", rec.id, f"Tonträger {item.name} geändert", ch)
    return rec, created


def apply_market(rec: MediaRecord, lowest: float | None, suggested: float | None, currency: str, for_sale: int | None,
                 error: str = "") -> None:
    rec.market_lowest, rec.market_suggested = lowest, suggested
    rec.market_currency = (currency or "EUR")[:3]
    rec.market_for_sale = for_sale
    rec.market_checked_at = datetime.now().replace(microsecond=0)
    rec.market_error = (error or "")[:300]
    item = rec.item
    if (item.value_meta or {}).get("source") != "manuell" and rec.auto_value is not None:  # v0.38.30: Herkunft und Spanne
        lo = min(x for x in (lowest, suggested) if x is not None)
        item.value_meta = {"estimated": True, "source": "discogs", "date": rec.market_checked_at.date().isoformat(), "low": lo,
                           "high": rec.auto_value, "reason": "", "basis": f"Release {rec.discogs_id}" if rec.discogs_id else "",
                           **({"offers": for_sale} if for_sale is not None else {})}
        item.value_suggestion = None
    item.collector_value = rec.market_value


SOURCE_TEXT = {  # v0.37.5: Herkunft des Marktwerts für die Anzeige
    "manual": "von Hand eingetragen",
    "estimate": "Schätzung der KI",
    "suggested": "Preisvorschlag für Zustand {cond} (Discogs)",
    "lowest": "niedrigstes Angebot bei Discogs",
    "sales_median": "aus Discogs-Verkäufen (Durchschnitt), da derzeit kein Angebot",
    "sales_low": "aus Discogs-Verkäufen (Niedrig), da derzeit kein Angebot",
    "sales_high": "aus Discogs-Verkäufen (Hoch), da derzeit kein Angebot",
}


def market_source_text(rec: MediaRecord) -> str:
    t = SOURCE_TEXT.get(rec.market_source, "")
    return t.format(cond=rec.media_condition or "?")


def set_sales(db: Session, rec: MediaRecord, values: dict | None, user_id: int | None) -> None:
    """Verkaufsstatistik (sales_stats.parse/clean_input) speichern oder mit None löschen; im Verlauf vermerkt. Der
    Marktwert (collector_value) folgt der Regel in MediaRecord.market_source."""
    from .sales_stats import stamp

    before = audit.snapshot(rec)
    v = values or {}
    rec.sales_low, rec.sales_median, rec.sales_high = v.get("low"), v.get("median"), v.get("high")
    rec.sales_currency = (v.get("currency") or "EUR")[:3]
    rec.sales_last_sold = v.get("last_sold")
    rec.sales_updated_at = stamp() if values else None
    rec.item.collector_value = rec.market_value
    db.flush()
    text = "Discogs-Verkaufsstatistik " + ("eingetragen" if values else "gelöscht") + f" ({record_name(rec)})"
    audit.log(db, user_id, "update", "media_record", rec.id, text, audit.diff(before, audit.snapshot(rec)))


def sales_json(rec: MediaRecord) -> dict | None:
    if rec.sales_updated_at is None and rec.sales_low is None and rec.sales_median is None and rec.sales_high is None:
        return None
    return {"low": rec.sales_low, "median": rec.sales_median, "high": rec.sales_high, "currency": rec.sales_currency,
            "last_sold": rec.sales_last_sold.isoformat() if rec.sales_last_sold else None,
            "updated_at": rec.sales_updated_at.isoformat() if rec.sales_updated_at else None}


def inherited_barcodes(db: Session, rec: MediaRecord) -> tuple[list[str], MediaRecord | None]:
    """Weiteres Exemplar ohne eigene Barcodes: die Barcodes des ältesten Exemplars, das welche hat (v0.35)."""
    if rec.item.codes:
        return [], None
    for other in copies_of(db, rec):
        if other.item.codes:
            return [c.code for c in other.item.codes], other
    return [], None


def record_json(db: Session, rec: MediaRecord, tc=None) -> dict:
    loc = location_of(rec.item)
    inherited, original = inherited_barcodes(db, rec)
    extra = {"barcodes_from_original": inherited, "original_id": original.id} if original else {}
    return {
        "id": rec.id, "item_id": rec.item_id, "code": rec.item.code, "artist": rec.artist, "artist_sort": rec.artist_sort,
        "album": rec.album, "year": rec.year, "genre": rec.genre, "label": rec.label, "catalog_no": rec.catalog_no, "medium": rec.medium,
        "country": rec.country, "musicbrainz_id": rec.musicbrainz_id, "discogs_id": rec.discogs_id,
        "media_condition": rec.media_condition, "sleeve_condition": rec.sleeve_condition, "digitized": rec.digitized,
        "digitized_path": rec.digitized_path,
        "barcodes": [c.code for c in rec.item.codes] + inherited,
        "market": {"lowest": rec.market_lowest, "suggested": rec.market_suggested, "currency": rec.market_currency,
                   "for_sale": rec.market_for_sale, "checked_at": rec.market_checked_at.isoformat() if rec.market_checked_at else None,
                   "value": rec.market_value, "error": rec.market_error or None,
                   "value_currency": rec.value_currency, "source": rec.market_source or None},
        "sales": sales_json(rec),
        "tracks": [{"side": t.side, "position": t.position, "title": t.title, "artist": t.artist, "length_seconds": t.length_seconds}
                   for t in rec.tracks],
        "covers": covers_of(db, rec.item_id),
        "location_id": loc.id if loc else None, "location": (tc.path(loc.id) if tc else loc.name) if loc else None,
        "url": f"/sammlung/tontraeger/{rec.id}",
        **extra,
    }


# ------------------------------------------------------------------ Bücher
BOOK_FIELDS = ("title", "subtitle", "authors", "publisher", "year", "edition", "language", "pages", "series", "series_number", "genre",
               "binding", "condition", "signed", "read", "market_value", "market_currency")


def find_book_duplicate(db: Session, isbn13: str | None) -> BookRecord | None:
    if not isbn13:
        return None
    q = select(BookRecord).where(BookRecord.isbn13 == isbn13)
    ignore = disputed_holders(db, "book", {isbn13})  # v0.37.2: „Das ist ein anderes Buch“ – nicht erneut fragen
    if ignore:
        q = q.where(BookRecord.id.not_in(ignore))
    return db.scalar(q.order_by(BookRecord.id).limit(1))


def upsert_book(db: Session, data: dict, user_id: int | None, location_id: int | None = None, covers: dict | None = None,
                book_id: int | None = None, category_id: int | None = None, duplicate: str = "update") -> tuple[BookRecord, bool]:
    """Buch anlegen oder aktualisieren (gleiche ISBN-13 – das älteste Exemplar – bzw. book_id). Nur übergebene Felder
    werden geändert. duplicate="new" (v0.35): ohne book_id immer ein weiteres Exemplar; der ISBN-Code bleibt beim Original."""
    _check_mode(duplicate)
    isbn_raw = data.get("isbn13") or data.get("isbn") or data.get("isbn10")
    isbn13, isbn10 = normalize_isbn(isbn_raw)
    if isbn_raw and not isbn13:
        raise ValueError(f"„{isbn_raw}“ ist keine gültige ISBN.")
    if book_id:
        book = db.get(BookRecord, book_id)
    else:
        book = None if duplicate == "new" else find_book_duplicate(db, isbn13)
    if book_id and book is None:
        raise LookupError("Buch nicht gefunden")
    created = book is None
    if created:
        if not _str(data.get("title")) and not isbn13:
            raise ValueError("Titel oder ISBN angeben.")
        cat = db.get(Category, category_id) if category_id else ensure_category_path(db, CATEGORY_BOOKS)
        item = create_item(db, "Buch", user_id, kind="buch", category_id=cat.id if cat else None, unit="Stk")
        book = BookRecord(item_id=item.id)
        db.add(book)
        db.flush()  # Spalten-Defaults ("") setzen, bevor unten damit gerechnet wird
        before = {}
    else:
        item = book.item
        before = audit.snapshot(book)
        if category_id:
            item.category_id = category_id
    for f in BOOK_FIELDS:
        if f not in data:
            continue
        v = data[f]
        if f in ("year", "pages"):
            setattr(book, f, _int(v))
        elif f in ("signed", "read"):
            setattr(book, f, _bool(v))
        elif f == "market_value":
            if _float(v) != book.market_value or created:  # unverändert: Herkunft (Google Books, KI) behalten
                book.market_value = _float(v)
                book.market_checked_at = datetime.now().replace(microsecond=0) if book.market_value is not None else None
                item.value_meta = {"estimated": True, "source": "manuell", "date": datetime.now().date().isoformat()} if book.market_value is not None else None
        elif f == "market_currency":
            book.market_currency = (_str(v, 3) or "EUR").upper()
        elif f == "binding":
            b = _str(v, 20)
            book.binding = next((k for k in BOOK_BINDINGS if k.lower() == b.lower()), "Sonstiges" if b else "")
        elif f == "authors":
            book.authors = "; ".join(split_authors(v))[:500]
        else:
            setattr(book, f, _str(v, 300))
    if isbn13:
        book.isbn13, book.isbn10 = isbn13, isbn10
    book.author_sort = author_sort(book.authors)
    item.name = (book.title or (f"ISBN {book.isbn13}" if book.isbn13 else "Buch"))[:255]
    item.description = " · ".join(p for p in (book.authors.replace("; ", ", "), book.publisher, str(book.year or "")) if p)
    item.tags = ", ".join(p for p in ("Sammlung", "Buch", book.genre, book.series) if p)
    item.condition = book.condition[:40]
    item.collector_value = book.market_value
    if book.isbn13:
        _add_codes(db, item, [book.isbn13], "barcode", "isbn", only_free=duplicate == "new")
    for role, path in (covers or {}).items():
        set_cover(db, item, role, path)
    db.flush()
    db.refresh(item)
    place(db, item, location_id, user_id)
    db.flush()
    reindex(db, item)
    if created:
        audit.log(db, user_id, "create", "book_record", book.id, f"Buch {item.name}")
    else:
        audit.log(db, user_id, "update", "book_record", book.id, f"Buch {item.name} geändert", audit.diff(before, audit.snapshot(book)))
    return book, created


def book_json(db: Session, b: BookRecord, tc=None) -> dict:
    loc = location_of(b.item)
    return {
        "id": b.id, "item_id": b.item_id, "code": b.item.code, "title": b.title, "subtitle": b.subtitle, "authors": split_authors(b.authors),
        "author_sort": b.author_sort, "publisher": b.publisher, "year": b.year, "edition": b.edition, "isbn13": b.isbn13, "isbn10": b.isbn10,
        "language": b.language, "pages": b.pages, "series": b.series, "series_number": b.series_number, "genre": b.genre,
        "binding": b.binding, "condition": b.condition, "signed": b.signed, "read": b.read,
        "market": {"value": b.market_value, "currency": b.market_currency,
                   "checked_at": b.market_checked_at.isoformat() if b.market_checked_at else None},
        "covers": covers_of(db, b.item_id),
        "location_id": loc.id if loc else None, "location": (tc.path(loc.id) if tc else loc.name) if loc else None,
        "url": f"/sammlung/buecher/{b.id}",
    }


# ------------------------------------------------------------------ Listen & Summen
@dataclass
class Filters:
    q: str = ""
    artist: str = ""
    author: str = ""
    medium: str = ""
    genre: str = ""
    year: int | None = None
    digitized: str = ""  # "", "ja", "nein"
    series: str = ""
    language: str = ""
    read: str = ""  # "", "ja", "nein"
    location_id: int | None = None
    unplaced: bool = False  # v0.38.27: nur Medien ohne Lagerort


_ACTIVE_LOT = StockLot.status.notin_(("lost", "used"))


def location_filter(db: Session, item_col, f: Filters):
    """Bedingung für den Lagerort-Filter (Ort samt Unterorten bzw. „ohne Lagerort“) oder None."""
    if f.unplaced:
        return item_col.not_in(select(StockLot.item_id).where(StockLot.location_id.is_not(None), _ACTIVE_LOT))
    if not f.location_id:
        return None
    from .locations import TreeCache

    ids = [f.location_id, *TreeCache(db).descendants(f.location_id)]
    return item_col.in_(select(StockLot.item_id).where(StockLot.location_id.in_(ids), _ACTIVE_LOT))


def location_options(db: Session, item_ids: list[int], tc, selected: int | None = None) -> tuple[list[tuple[int, str, int]], int]:
    """Auswahl des Lagerort-Filters: [(ID, Pfad, Anzahl samt Unterorten)] und die Zahl der Medien ohne Lagerort (v0.38.27).
    Der gerade gewählte Ort steht immer dabei – sonst zeigte das Feld „alle“, obwohl gefiltert wird."""
    wanted, at = set(item_ids), {}
    for iid, lid in db.execute(select(StockLot.item_id, StockLot.location_id).where(StockLot.location_id.is_not(None), _ACTIVE_LOT)):
        if iid in wanted and lid in tc.nodes:
            for a in (lid, *tc.ancestors(lid)):
                at.setdefault(a, set()).add(iid)
    placed = set().union(*at.values()) if at else set()
    if selected in tc.nodes:
        at.setdefault(selected, set())
    return sorted(((i, tc.path(i), len(s)) for i, s in at.items()), key=lambda t: t[1].lower()), len(wanted - placed)


def _like(col, text: str):
    return func.lower(col).like(f"%{text.lower()}%")


def query_records(db: Session, f: Filters) -> list[MediaRecord]:
    q = select(MediaRecord)
    if f.q:
        for w in f.q.split():
            sub = select(ItemCode.item_id).where(ItemCode.code == normalize(w))
            q = q.where(_like(MediaRecord.artist, w) | _like(MediaRecord.album, w) | _like(MediaRecord.label, w)
                        | _like(MediaRecord.catalog_no, w) | MediaRecord.item_id.in_(sub)
                        | MediaRecord.id.in_(select(MediaTrack.record_id).where(_like(MediaTrack.title, w))))
    if f.artist:
        q = q.where(_like(MediaRecord.artist, f.artist))
    if f.medium:
        q = q.where(MediaRecord.medium == f.medium)
    if f.genre:
        q = q.where(_like(MediaRecord.genre, f.genre))
    if f.year:
        q = q.where(MediaRecord.year == f.year)
    if f.digitized in ("ja", "nein"):
        q = q.where(MediaRecord.digitized.is_(f.digitized == "ja"))
    where = location_filter(db, MediaRecord.item_id, f)
    if where is not None:
        q = q.where(where)
    rows = list(db.scalars(q).unique())
    rows.sort(key=lambda r: (sort_key(r.artist_sort), r.year or 9999, sort_key(r.album)))
    return rows


def query_books(db: Session, f: Filters) -> list[BookRecord]:
    q = select(BookRecord)
    if f.q:
        for w in f.q.split():
            isbn13, _ = normalize_isbn(w)
            cond = (_like(BookRecord.title, w) | _like(BookRecord.subtitle, w) | _like(BookRecord.authors, w) | _like(BookRecord.series, w)
                    | _like(BookRecord.publisher, w))
            if isbn13:
                cond = cond | (BookRecord.isbn13 == isbn13)
            q = q.where(cond)
    if f.author:
        q = q.where(_like(BookRecord.authors, f.author) | _like(BookRecord.author_sort, f.author))
    if f.genre:
        q = q.where(_like(BookRecord.genre, f.genre))
    if f.series:
        q = q.where(BookRecord.series == f.series)
    if f.language:
        q = q.where(BookRecord.language == f.language)
    if f.read in ("ja", "nein"):
        q = q.where(BookRecord.read.is_(f.read == "ja"))
    where = location_filter(db, BookRecord.item_id, f)
    if where is not None:
        q = q.where(where)
    rows = list(db.scalars(q).unique())
    rows.sort(key=book_order)
    return rows


def book_order(b: BookRecord) -> tuple:
    """Nach Autor, Reihen zusammenhängend in Bandreihenfolge, sonst nach Jahr/Titel."""
    if b.series:
        return (sort_key(b.author_sort), 0, sort_key(b.series), series_no_key(b.series_number), b.year or 9999, sort_key(b.title))
    return (sort_key(b.author_sort), 1, "", (0, 0, ""), b.year or 9999, sort_key(b.title))


def group_records(rows: list[MediaRecord]) -> list[tuple[str, list[tuple[str, list[MediaRecord]]]]]:
    """[(Buchstabe, [(Interpret, [Alben nach Jahr])])]"""
    letters: dict[str, dict[str, list]] = {}
    for r in rows:
        letters.setdefault(sort_letter(r.artist_sort), {}).setdefault(r.artist or "Unbekannt", []).append(r)
    return [(k, list(v.items())) for k, v in sorted(letters.items(), key=lambda kv: (kv[0] == "#", kv[0]))]


def group_books(rows: list[BookRecord]) -> list[tuple[str, list[tuple[str, list[BookRecord]]]]]:
    letters: dict[str, dict[str, list]] = {}
    for b in rows:
        letters.setdefault(sort_letter(b.author_sort), {}).setdefault(b.author_sort or "Ohne Autor", []).append(b)
    return [(k, list(v.items())) for k, v in sorted(letters.items(), key=lambda kv: (kv[0] == "#", kv[0]))]


def totals(db: Session) -> dict:
    recs = list(db.scalars(select(MediaRecord)).unique())
    books = list(db.scalars(select(BookRecord)).unique())
    vids = list(db.scalars(select(VideoRecord)).unique())
    rcur = {r.value_currency for r in recs if r.market_value is not None} or {"EUR"}
    return {
        "records": {"count": len(recs), "value": round(sum(r.market_value or 0 for r in recs), 2),
                    "currency": rcur.pop() if len(rcur) == 1 else "gemischt", "with_value": sum(1 for r in recs if r.market_value is not None)},
        "books": {"count": len(books), "value": round(sum(b.market_value or 0 for b in books), 2),
                  "with_value": sum(1 for b in books if b.market_value is not None)},
        "videos": {"count": len(vids), "value": round(sum(v.market_value or 0 for v in vids), 2),
                   "with_value": sum(1 for v in vids if v.market_value is not None)},
    }


def record_of_item(db: Session, item_id: int) -> MediaRecord | None:
    return db.scalar(select(MediaRecord).where(MediaRecord.item_id == item_id))


def book_of_item(db: Session, item_id: int) -> BookRecord | None:
    return db.scalar(select(BookRecord).where(BookRecord.item_id == item_id))


def search_text(db: Session, item: Item) -> list[str]:
    """Zusatztext für die Volltextsuche (Interpret, Titel, Label, Autoren, Reihe …)."""
    if item.kind == "tontraeger":
        r = record_of_item(db, item.id)
        if r:
            return [r.artist, r.album, r.label, r.catalog_no, r.genre, str(r.year or ""), r.medium] + [t.title for t in r.tracks]
    if item.kind == "buch":
        b = book_of_item(db, item.id)
        if b:
            return [b.title, b.subtitle, b.authors, b.publisher, b.series, b.genre, b.isbn13 or "", b.isbn10 or "", str(b.year or "")]
    if item.kind == "video":
        from . import videos

        v = videos.of_item(db, item.id)
        if v:
            return videos.search_text(v)
    return []


# ------------------------------------------------------------------ Weitere Exemplare (v0.35)
# Gleiche Regel wie die Dublettensuche: gleiche MusicBrainz-ID, Discogs-ID oder gemeinsamer Barcode; Interpret + Album +
# Jahr nur, wenn mindestens eine der beiden Platten weder MusicBrainz- noch Discogs-ID hat. Bücher: gleiche ISBN-13.
def _has_ids(rec: MediaRecord) -> bool:
    return bool(rec.musicbrainz_id or rec.discogs_id)


def _twin_key(rec: MediaRecord) -> tuple | None:
    a, b = _fold(rec.artist), _fold(rec.album)
    return (a, b, rec.year) if a and b else None


def copies_of(db: Session, entry: MediaRecord | BookRecord) -> list:
    """Weitere Exemplare desselben Mediums (ohne entry selbst), älteste zuerst."""
    if isinstance(entry, VideoRecord):
        from . import videos

        return [v for v in videos.copies_of(db, entry) if v.medium == entry.medium]
    if isinstance(entry, BookRecord):
        if not entry.isbn13:
            return []
        return list(db.scalars(select(BookRecord).where(BookRecord.isbn13 == entry.isbn13, BookRecord.id != entry.id)
                               .order_by(BookRecord.id)).unique())
    rec = entry
    conds = []
    if rec.musicbrainz_id:
        conds.append(MediaRecord.musicbrainz_id == rec.musicbrainz_id)
    if rec.discogs_id:
        conds.append(MediaRecord.discogs_id == rec.discogs_id)
    codes = [c.code for c in rec.item.codes]
    if codes:
        conds.append(MediaRecord.item_id.in_(select(ItemCode.item_id).where(ItemCode.code.in_(codes))))
    # Titel-Zwilling: nur, wenn eine der beiden Platten keine IDs hat (von Hand erfasst)
    found = {r.id: r for r in _title_twins(db, rec.artist, rec.album, rec.year, without_ids=_has_ids(rec))}
    if conds:
        found.update({r.id: r for r in db.scalars(select(MediaRecord).where(or_(*conds))).unique()})
    found.pop(rec.id, None)
    return [found[i] for i in sorted(found)]


def copy_counts(db: Session, rows: list) -> dict[int, int]:
    """{id: Anzahl Exemplare} für die Sammlungsliste (Badge „×2“) – nur Einträge mit mehr als einem Exemplar.
    Rechnet im Speicher mit derselben Regel wie copies_of (eine Abfrage statt einer je Zeile)."""
    if not rows:
        return {}
    if isinstance(rows[0], VideoRecord):
        from . import videos

        return videos.copy_counts(db, rows)
    if isinstance(rows[0], BookRecord):
        by_isbn: dict[str, int] = {}
        for isbn in db.scalars(select(BookRecord.isbn13).where(BookRecord.isbn13.is_not(None))):
            by_isbn[isbn] = by_isbn.get(isbn, 0) + 1
        return {b.id: by_isbn[b.isbn13] for b in rows if b.isbn13 and by_isbn.get(b.isbn13, 0) > 1}
    recs = list(db.scalars(select(MediaRecord)).unique())
    codes: dict[int, set[str]] = {}
    for item_id, code in db.execute(select(ItemCode.item_id, ItemCode.code).join(Item, Item.id == ItemCode.item_id)
                                    .where(Item.kind == "tontraeger")):
        codes.setdefault(item_id, set()).add(code)
    idx: dict[tuple, set[int]] = {}
    for r in recs:
        keys = [("mb", r.musicbrainz_id), ("dc", r.discogs_id), *(("bc", c) for c in codes.get(r.item_id, ()))]
        for k in keys:
            if k[1]:
                idx.setdefault(k, set()).add(r.id)
        tk = _twin_key(r)
        if tk:
            idx.setdefault(("tw", tk), set()).add(r.id)
    by_id = {r.id: r for r in recs}
    out = {}
    for r in rows:
        found = set()
        for k in [("mb", r.musicbrainz_id), ("dc", r.discogs_id), *(("bc", c) for c in codes.get(r.item_id, ()))]:
            if k[1]:
                found |= idx.get(k, set())
        tk = _twin_key(r)
        if tk:
            found |= {i for i in idx.get(("tw", tk), set()) if not _has_ids(r) or not _has_ids(by_id[i])}
        found.discard(r.id)
        if found:
            out[r.id] = len(found) + 1
    return out


def _hand_over_codes(db: Session, item: Item, entry) -> None:
    """Vor dem Löschen: Barcodes/ISBN-Code auf das älteste verbleibende Exemplar umhängen (Scanner findet es weiter)."""
    if entry is None or not item.codes:
        return
    others = copies_of(db, entry)
    if isinstance(entry, VideoRecord):  # der Barcode gehört zur Ausgabe: Steelbook und Standard-DVD sind verschieden
        others = [v for v in others if _fold(v.edition) == _fold(entry.edition)]
    if not others:
        return
    target = others[0].item
    db.flush()
    db.execute(update(ItemCode).where(ItemCode.item_id == item.id).values(item_id=target.id))
    db.expire(item, ["codes"])
    db.expire(target, ["codes"])
    db.flush()
    reindex(db, target)


# ------------------------------------------------------------------ Löschen (v0.34.4)
def _local_media(path: str | None) -> bool:
    """Nur eigene Dateien unter media/ – keine Katalog-Bilder („catalog:…“) oder Web-Adressen."""
    return bool(path) and ":" not in path and not path.startswith(("/", "\\")) and ".." not in path


def _file_in_use(db: Session, path: str) -> bool:
    """Dateien sind inhaltsadressiert (gleiches Bild = gleicher Name) – erst löschen, wenn nichts mehr darauf zeigt."""
    return bool(db.scalar(select(func.count()).select_from(Item).where(Item.image == path))
                or db.scalar(select(func.count()).select_from(Attachment).where(Attachment.filename == path)))


def delete_entry(db: Session, item: Item, user_id: int | None) -> list[str]:
    """Tonträger/Buch samt Artikel, Bestand, Barcodes/ISBN (ItemCode), Titelliste und Bild-Anhängen löschen.

    Liefert die Dateien (Pfade unter media/), die danach von keinem anderen Datensatz mehr benutzt werden; die
    löscht remove_files() erst nach dem Commit (schlägt der Commit fehl, bleiben die Bilder erhalten).
    """
    from .search import remove_from_index

    rec, book = record_of_item(db, item.id), book_of_item(db, item.id)
    video = db.scalar(select(VideoRecord).where(VideoRecord.item_id == item.id))
    entry = rec or book or video
    if item.kind == "tontraeger" and rec is not None:
        entity, oid, label = "media_record", rec.id, f"Tonträger {record_name(rec)}"
    elif video is not None:
        entity, oid, label = "video_record", video.id, f"Video {item.name}"
    else:
        entity, oid, label = "book_record", book.id if book else None, f"Buch {item.name}"
    atts = list(db.scalars(select(Attachment).where(Attachment.owner_type == "item", Attachment.owner_id == item.id)))
    files = {p for p in [item.image, *(a.filename for a in atts)] if _local_media(p)}
    audit.log(db, user_id, "delete", entity, oid, f"{label} gelöscht",
              {"snapshot": [audit.snapshot(entry) if entry else None, None]})
    _hand_over_codes(db, item, entry)
    forget_not_duplicates(db, "record" if rec is not None else "video" if video is not None else "book", oid)
    remove_from_index(db, item.id)
    for v in item.variants:
        v.variant_of_id = None
    for a in atts:
        db.delete(a)
    if rec is not None:
        db.delete(rec)  # Titel über cascade
    if book is not None:
        db.delete(book)
    if video is not None:
        db.delete(video)
    db.delete(item)  # Bestände, Codes (Barcode/ISBN) und Parameter über cascade
    db.flush()
    return sorted(p for p in files if not _file_in_use(db, p))


def cleanup_replaced(db: Session) -> int:
    """Nach dem Commit: durch ein neues Cover ersetzte Bilddateien löschen, wenn nichts anderes sie mehr benutzt."""
    paths = db.info.pop("cover_replaced", set())
    return remove_files(sorted(p for p in paths if _local_media(p) and not _file_in_use(db, p)))


def remove_files(paths: list[str]) -> int:
    """Bilddateien (und ihr Vorschaubild *.thumb.webp) unter media/ löschen; liefert die Zahl gelöschter Dateien."""
    from ..config import settings

    root = settings.media_dir.resolve()
    n = 0
    for p in paths:
        if not _local_media(p):
            continue
        targets = [root / p]
        if p.endswith(".webp"):
            targets.append(root / (p[:-5] + ".thumb.webp"))
        for t in targets:
            try:
                t = t.resolve()
                if t.is_relative_to(root) and t.is_file():
                    t.unlink()
                    n += 1
            except OSError:
                pass
    return n


# ------------------------------------------------------------------ Barcodes prüfen (v0.37.1)
def media_code_valid(code: str, item_kind: str) -> bool:
    """Gültiger Code an einem Medium: EAN-8/UPC-A/EAN-13 mit Prüfziffer; an Büchern zusätzlich ISBN-10/ISBN-13 mit
    gültiger ISBN-Prüfziffer (auch mit Bindestrichen, „X“ als Prüfziffer) – die werden nie als ungültig gezeigt/entfernt."""
    if gtin.is_valid(code):
        return True
    return item_kind == "buch" and bool(re.fullmatch(r"(ISBN[ :-]?)?[0-9X][0-9X \-]*", code or "")) and normalize_isbn(code)[0] is not None


def invalid_media_codes(db: Session) -> list[dict]:
    """Codes an Tonträgern/Büchern, die keine gültigen Barcodes sind (EAN-8/UPC-A/EAN-13 mit Prüfziffer) – z. B.
    Label-Codes oder Matrix-Nummern, die frühere Versionen aus der Discogs-Suche übernommen haben. Nur lesen."""
    rows = db.execute(select(ItemCode.id, ItemCode.code, ItemCode.kind, ItemCode.source, Item.id, Item.kind, Item.name)
                      .join(Item, Item.id == ItemCode.item_id).where(Item.kind.in_(MEDIA_KINDS))
                      .order_by(Item.name, ItemCode.code)).all()
    bad = [r for r in rows if not media_code_valid(r[1], r[5])]
    if not bad:
        return []
    item_ids = {r[4] for r in bad}
    recs = {r.item_id: r.id for r in db.scalars(select(MediaRecord).where(MediaRecord.item_id.in_(item_ids)))}
    books = {b.item_id: b.id for b in db.scalars(select(BookRecord).where(BookRecord.item_id.in_(item_ids)))}
    vids = {v.item_id: v.id for v in db.scalars(select(VideoRecord).where(VideoRecord.item_id.in_(item_ids)))}
    out = []
    for cid, code, kind, source, item_id, item_kind, name in bad:
        url = (f"/sammlung/tontraeger/{recs[item_id]}" if item_id in recs else
               f"/sammlung/buecher/{books[item_id]}" if item_id in books else
               f"/sammlung/videos/{vids[item_id]}" if item_id in vids else f"/artikel/{item_id}")
        out.append({"id": cid, "code": code, "kind": kind, "source": source, "item_id": item_id, "medium": item_kind,
                    "name": name, "url": url})
    return out


def remove_invalid_media_codes(db: Session, code_ids: list[int], user_id: int | None) -> int:
    """Nur die ausgewählten Codes entfernen – und nur, wenn sie (noch) ungültige Codes an einem Medium sind."""
    allowed = {c["id"]: c for c in invalid_media_codes(db)}
    chosen = [allowed[i] for i in dict.fromkeys(code_ids) if i in allowed]
    if not chosen:
        return 0
    db.execute(ItemCode.__table__.delete().where(ItemCode.id.in_([c["id"] for c in chosen])))
    db.flush()
    for item_id in {c["item_id"] for c in chosen}:
        item = db.get(Item, item_id)
        if item is not None:
            db.expire(item, ["codes"])
            reindex(db, item)
    audit.log(db, user_id, "delete", "item_code", None, f"Barcodes prüfen: {len(chosen)} ungültige Codes entfernt",
              {"codes": [[c["code"], c["name"]] for c in chosen]})
    return len(chosen)


# ------------------------------------------------------------------ „Das ist eine andere LP“ (v0.37.2)
NOT_DUP_KEY = "collection.not_duplicates"


def _not_dups(db: Session) -> list[dict]:
    from ..security import get_setting

    return list(get_setting(db, NOT_DUP_KEY, []) or [])


def remember_not_duplicate(db: Session, kind: str, holder_id: int, other_id: int, code: str) -> None:
    """Merken: holder (trägt/trug den Code) und other sind verschiedene Medien. Danach führt dieser Code bei holder
    nicht mehr zur Dubletten-Rückfrage. kind: „record“ oder „book“."""
    from ..security import set_setting

    pairs = [p for p in _not_dups(db) if not (p.get("kind") == kind and {p.get("a"), p.get("b")} == {holder_id, other_id})]
    pairs.append({"kind": kind, "a": holder_id, "b": other_id, "code": code, "at": datetime.now().isoformat(timespec="seconds")})
    set_setting(db, NOT_DUP_KEY, pairs)


def disputed_holders(db: Session, kind: str, codes: set[str]) -> set[int]:
    """Medien, die einen dieser Codes tragen, für den „andere LP/anderes Buch“ gemerkt ist (Rückfrage nicht erneut)."""
    if not codes:
        return set()
    variants = {v for c in codes for v in ([c, *barcode_variants(c)] if str(c).isdigit() else [c])}
    out = set()
    for p in _not_dups(db):
        if p.get("kind") != kind:
            continue
        pv = {p.get("code") or "", *barcode_variants(p.get("code") or "")}
        if pv & variants:
            out.add(p.get("a"))
    return out


def forget_not_duplicates(db: Session, kind: str, entry_id: int | None) -> None:
    """Beim Löschen: gemerkte Paare dieses Mediums vergessen (eine später wiederverwendete ID erbt sie nicht)."""
    from ..security import set_setting

    pairs = _not_dups(db)
    keep = [p for p in pairs if not (p.get("kind") == kind and entry_id in (p.get("a"), p.get("b")))]
    if entry_id is not None and len(keep) != len(pairs):
        set_setting(db, NOT_DUP_KEY, keep)


def not_duplicate_pairs(db: Session, kind: str, entry_id: int) -> list[int]:
    """IDs der Medien, die als „verschieden“ von diesem gemerkt sind."""
    return [p["b"] if p.get("a") == entry_id else p["a"] for p in _not_dups(db)
            if p.get("kind") == kind and entry_id in (p.get("a"), p.get("b"))]


def code_holder(db: Session, codes: list[str], item_id: int | None = None) -> tuple[MediaRecord | None, list[ItemCode]]:
    """Anderer Tonträger, an dem einer dieser Barcodes (alle Schreibweisen) hängt, mit den betroffenen Codes."""
    keys = {normalize(v) for c in valid_barcodes(codes) for v in barcode_variants(c) if gtin.is_valid(v)}
    if not keys:
        return None, []
    q = (select(ItemCode).join(Item, Item.id == ItemCode.item_id).where(ItemCode.code.in_(keys), Item.kind == "tontraeger")
         .order_by(ItemCode.id))
    if item_id:
        q = q.where(ItemCode.item_id != item_id)
    found = list(db.scalars(q))
    if not found:
        return None, []
    holder = record_of_item(db, found[0].item_id)
    return holder, [c for c in found if c.item_id == found[0].item_id]


def move_record_codes(db: Session, codes: list[ItemCode], source: MediaRecord, target: MediaRecord, user_id: int | None) -> list[str]:
    """Barcodes bewusst von source nach target umhängen – der einzige Weg, auf dem das noch erlaubt ist (v0.37.2).
    Im Verlauf beider Platten vermerkt."""
    moved = []
    for c in codes:
        if c.item_id == source.item_id:
            c.item_id = target.item_id
            moved.append(c.code)
    if not moved:
        return []
    db.flush()
    for it in (source.item, target.item):
        db.expire(it, ["codes"])
        reindex(db, it)
    shown = ", ".join(gtin.pretty(m) for m in moved)
    text = f"Barcode {shown} umgehängt von „{record_name(source)}“ nach „{record_name(target)}“ (andere LP)"
    for rec in (source, target):
        audit.log(db, user_id, "update", "media_record", rec.id, text, {"barcode": [record_name(source), record_name(target)],
                                                                         "codes": moved})
    return moved


def move_book_isbn(db: Session, source: BookRecord, target: BookRecord, user_id: int | None) -> str | None:
    """ISBN bewusst vom vorhandenen Buch auf das neue übertragen (Code und ISBN-Felder), im Verlauf beider Bücher."""
    isbn13, isbn10 = source.isbn13, source.isbn10
    if not isbn13:
        return None
    code = db.scalar(select(ItemCode).where(ItemCode.code == isbn13, ItemCode.item_id == source.item_id))
    source.isbn13 = source.isbn10 = None
    db.flush()
    target.isbn13, target.isbn10 = isbn13, isbn10
    if code is not None:
        code.item_id = target.item_id
    db.flush()
    for it in (source.item, target.item):
        db.expire(it, ["codes"])
        reindex(db, it)
    text = f"ISBN {isbn13} umgehängt von „{source.title or source.item.name}“ nach „{target.title or target.item.name}“ (anderes Buch)"
    for b in (source, target):
        audit.log(db, user_id, "update", "book_record", b.id, text, {"isbn13": [source.id, target.id]})
    return isbn13


# ------------------------------------------------------------------ Barcode einer vorhandenen Platte zuordnen (v0.37.3)
class CodeOwnedElsewhere(ValueError):
    """Der Barcode hängt an einem anderen Tonträger – erst nach Rückfrage umhängen (holder, codes)."""

    def __init__(self, holder: MediaRecord, codes: list[ItemCode], target: MediaRecord):
        self.holder, self.codes, self.target = holder, codes, target
        shown = ", ".join(dict.fromkeys(gtin.pretty(c.code) for c in codes))
        super().__init__(f"Barcode {shown} hängt an »{record_name(holder)}«. Der vorhandenen Platte »{record_name(target)}« zuordnen?")


def assign_record_barcode(db: Session, rec: MediaRecord, raw: str, user_id: int | None, move: bool = False) -> dict:
    """Barcode an eine vorhandene Platte hängen – „Das ist Led Zeppelin II“, „Platte aus meiner Sammlung wählen“,
    „Barcode zuordnen“. Nur gültige EAN/UPC (alle Speicherformen). Hängt er an einem anderen Tonträger:
    CodeOwnedElsewhere, mit move=True bewusst umhängen (Verlauf an beiden Platten, Paar gemerkt).
    Gehört er zu etwas anderem (Artikel, Lagerort …): CodeConflict. Ungültig: ValueError."""
    from .codes import resolve
    from .record_scan import storage_codes

    forms = storage_codes(raw)
    if not forms:
        raise ValueError(f"„{raw}“ ist kein gültiger Barcode (EAN-8, UPC-A oder EAN-13 mit Prüfziffer).")
    holder, held = code_holder(db, forms, item_id=rec.item_id)
    for f in forms:  # Lagerort, Bestand, normaler Artikel, Buch: nie umhängen
        r = resolve(db, f)
        if r.kind not in ("unknown", "item") or (r.kind == "item" and r.id != rec.item_id
                                                   and not (holder is not None and r.id == holder.item_id)):
            from .codes import describe_owner

            raise CodeConflict(f"Der Code {gtin.pretty(f)} gehört schon zu {describe_owner(db, r)} und wird nicht umgehängt.")
    if holder is not None and not move:
        raise CodeOwnedElsewhere(holder, held, rec)
    moved = move_record_codes(db, held, holder, rec, user_id) if holder is not None else []
    added = []
    for f in forms:
        if f not in moved and not db.scalar(select(ItemCode.id).where(ItemCode.code == normalize(f))):
            add_item_code(db, rec.item_id, f, kind="barcode", source="sammlung")
            added.append(f)
    if added:
        db.flush()
        db.expire(rec.item, ["codes"])
        reindex(db, rec.item)
        if not moved:
            audit.log(db, user_id, "update", "media_record", rec.id,
                      f"Barcode {gtin.pretty(added[0])} zugeordnet ({record_name(rec)})", {"codes": added})
    if holder is not None:
        remember_not_duplicate(db, "record", holder.id, rec.id, held[0].code if held else forms[0])
    return {"moved": moved, "added": added, "from": holder}
