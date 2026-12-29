"""v0.38.28: Unbekannter EAN/UPC/ISBN – Tonträger, Buch oder Video? Nur nachschlagen, nichts speichern.

ISBN -> Buch. Sonst fragen Musik (MusicBrainz, Discogs) und Film (UPCitemdb -> TMDb) gleichzeitig, mit gemeinsamem Zeitlimit.
„kind“ steht nur in der Antwort, wenn genau eine Art sicher passt; sonst wählt der Mensch, mit den Vorschlägen beider Seiten.
Elektronik-Shops werden bei EAN nie gefragt; Tüten-Etiketten von Lieferanten erkennt schon codes.resolve.
"""
from __future__ import annotations

import asyncio

import httpx

from . import collection as col
from . import record_scan as rscan
from . import video_lookup
from .providers import ProviderError
from .providers import books as bookprov
from .providers import food as foodprov

TIMEOUT = 8.0  # Sekunden für alle Dienste zusammen
NAMES = {"record": "Musiksuche (MusicBrainz/Discogs)", "video": "Filmsuche (UPCitemdb/TMDb)", "book": "Büchersuche", "food": "Lebensmittel (Open Food Facts)"}


def isbn_of(code: str) -> str:
    """ISBN-13 oder „“. EAN mit 2-/5-stelligem Zusatzcode zählt mit dem eigentlichen Code."""
    for c in (code, *rscan.storage_codes(code)):
        if col.looks_like_isbn(c):
            return col.normalize_isbn(c)[0] or ""
    return ""


def is_media_code(code: str) -> bool:
    return bool(isbn_of(code) or rscan.storage_codes(code))


async def _gather(jobs: dict, notes: list[str], limit: float) -> tuple[dict, list[str]]:
    """Alle Abfragen gleichzeitig; was nach dem Zeitlimit noch läuft, wird abgebrochen. -> (Ergebnisse, ausgefallene Arten)"""
    tasks = {k: asyncio.ensure_future(j) for k, j in jobs.items()}
    try:
        await asyncio.wait(tasks.values(), timeout=limit)
    finally:
        for t in tasks.values():
            t.cancel()
    done, missing = {}, []
    for k, t in tasks.items():
        if not t.done() or t.cancelled():
            missing.append(k)
            notes.append(f"{NAMES[k]} hat nicht rechtzeitig geantwortet.")
        elif t.exception() is not None:
            missing.append(k)
            e = t.exception()
            notes.append(str(e) if isinstance(e, ProviderError) else f"{NAMES[k]} fehlgeschlagen ({type(e).__name__}).")
        else:
            done[k] = t.result()
    await asyncio.gather(*tasks.values(), return_exceptions=True)  # Abbruch abwarten, bevor der Client schließt
    return done, missing


async def detect(conf: dict, client: httpx.AsyncClient, code: str, limit: float | None = None) -> dict:
    """{kind, kinds, sure, code, book, record: {hits}, video: {hits}, product, notes}
    kind: die eine sichere Art oder „“. kinds: Arten mit Vorschlag. sure: genau ein eindeutiger Treffer, alle Dienste haben geantwortet."""
    limit = TIMEOUT if limit is None else limit
    notes: list[str] = []
    out = {"kind": "", "kinds": [], "sure": False, "code": code, "book": None, "record": {"hits": []}, "video": {"hits": []}, "food": {"hits": []}, "product": "", "need_key": False, "notes": notes}
    isbn = isbn_of(code)
    if isbn:
        done, _ = await _gather({"book": bookprov.lookup_isbn(conf, isbn, client)}, notes, limit)
        book, more = done.get("book") or (None, [])
        notes += more
        if not book and not notes:
            notes.append("Zu dieser ISBN nichts gefunden – bitte von Hand eintragen.")
        return {**out, "kind": "book", "kinds": ["book"], "code": isbn, "book": book, "sure": bool(book and book.get("title"))}
    out["code"] = code = rscan.storage_codes(code)[0]
    done, missing = await _gather({"record": rscan.lookup(conf, client, barcode=code),
                                   "video": video_lookup.lookup(conf, client, code, strict=True),
                                   "food": foodprov.lookup(conf, client, code)}, notes, limit)
    rec, vid = done.get("record") or {}, done.get("video") or {}
    for r in (rec, vid):
        notes += [n for n in r.get("notes") or [] if n not in notes]
    r_hits, v_hits = rec.get("hits") or [], vid.get("hits") or []
    if r_hits and not vid.get("product_kind") and not vid.get("sure"):
        v_hits = []  # Musik gefunden, und der Händlertitel nennt weder Medium noch genau einen Film: kein Film-Vorschlag
    f_hits = [done["food"]] if done.get("food") else []
    if f_hits and vid.get("product_kind") != "video":
        v_hits = []  # Lebensmittel erkannt: ein gleichnamiger Film ist kein Vorschlag
    need_key = bool(vid.get("need_key") and v_hits)  # eigener, deutlicher Hinweis in der Auswahl
    notes[:] = [n for n in notes if n != video_lookup.KEY_NOTE]
    kinds = [k for k, h in (("record", r_hits), ("video", v_hits), ("food", f_hits)) if h]
    # Ein Händlertitel ohne Medium („Cars“) kann auch ein Spielzeug sein: dann nur Vorschlag, keine Entscheidung
    certain = len(kinds) == 1 and (kinds[0] in ("record", "food") or vid.get("product_kind") == "video")
    one = len(r_hits) == 1 if kinds == ["record"] else bool(vid.get("sure"))
    failed = bool(missing or rec.get("busy"))
    if kinds == ["food"]:
        one = False  # das Datum fehlt noch: immer ins Formular
    return {**out, "kind": kinds[0] if certain else "", "kinds": kinds, "sure": certain and one and not failed,
            "need_key": need_key, "record": {"hits": r_hits}, "video": {"hits": v_hits}, "food": {"hits": f_hits}, "product": vid.get("product") or ""}
