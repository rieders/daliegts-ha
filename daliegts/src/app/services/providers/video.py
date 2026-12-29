"""Videos online (v0.38.27): Barcode -> Produkttitel (UPCitemdb, frei, ohne Konto) -> Filmdaten und Poster (TMDb, kostenloser Schlüssel).

Eine freie Datenbank „EAN -> Film“ gibt es nicht. UPCitemdb nennt zu einem Barcode den Händlertitel („Matrix [Blu-ray]“, 100 Anfragen
am Tag, 6 je Minute); parse_title trennt daraus Titel, Jahr, Medium, Ausgabe und Staffel, damit sucht TMDb weiter.
This product uses the TMDB API but is not endorsed or certified by TMDB.
"""
from __future__ import annotations

import re

import httpx

from . import ProviderError

TMDB = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p"
UPC_URL = "https://api.upcitemdb.com/prod/trial/lookup"
LANG = "de-DE"

_EDITIONS = re.compile(r"steel ?book|media ?book|digi ?pack|(?:limited|special|collector'?s?|ultimate|extended|anniversary|deluxe|premium|limitierte|final)"
                       r"(?:[ -](?:collector'?s?|special|extended|anniversary|deluxe))*[ -](?:edition|cut|version|box)|director'?s[ -]cut|jubil\w+[ -]edition", re.I)
_IMPORT = r"(?:(?:german|deutscher?|uk|us|usa|eu|english|italian|french|spanish|dutch|japan(?:ese)?|austrian|swiss)[ -])?import"
_NOISE = re.compile(rf"\b(?:4k|uhd|ultra[ -]?hd|blu[ -]?ray(?:[ -]disc)?|dvds?|vhs|video[ -]?cd|vcd|laser[ -]?disc|{_IMPORT}|region(?:al)?[ -]?(?:code)?[ -]?(?:free|[0-9abc])|"
                    r"widescreen|fullscreen|pal|ntsc|\d+[ -]?dis[ck]s?|\d+[ -]?dvds?|\d+[ -]?blu[ -]?rays?|fsk[ -]?(?:ab[ -]?)?\d+|uncut|neu|ovp)\b", re.I)
_GROUP = re.compile(r"\[([^\[\]]*)\]|\(([^()]*)\)")
_EDGE = re.compile(r"(?:\s*[-–—:,+/|&]\s*)+$|^(?:\s*[-–—:,+/|&]\s*)+")


def _strip_noise(s: str) -> str:
    return _EDGE.sub("", re.sub(r"\s+", " ", _NOISE.sub(" ", _EDITIONS.sub(" ", s)))).strip()


def parse_title(raw: str) -> dict:
    """Händlertitel zerlegen: „Der Pate (2 DVDs) [Special Edition] 1972“ -> Titel, Jahr, Medium, Ausgabe, Discs, Staffel.
    Klammern fallen immer weg (v0.38.29); steht darin etwas anderes als Handelszusätze, kommt es als „alts“ (weitere Suchbegriffe) mit."""
    from ..videos import medium_in

    s = re.sub(r"\s+", " ", (raw or "").replace("’", "'").replace("`", "'")).strip()
    ed = _EDITIONS.search(s)
    discs = re.search(r"\b(\d{1,2})[ -]?(?:dis[ck]s?|dvds?|blu[ -]?rays?)\b", s, re.I)
    season = re.search(r"\b(?:staffel|season|series)\s*(\d{1,2})\b|\b(\d{1,2})\.\s*staffel\b", s, re.I)
    year = re.search(r"[(\[]\s*((?:19|20)\d\d)\s*[)\]]|\b((?:19|20)\d\d)$", s)
    year = year if year and year.start() > 0 else None
    t = s
    for m in (season, year):
        if m:
            t = t.replace(m.group(0), " ")
    alts = [x for g in _GROUP.finditer(t) if len(re.sub(r"[\W\d_]", "", x := _strip_noise(g.group(1) or g.group(2) or ""))) >= 3]
    title = _strip_noise(_GROUP.sub(" ", t)) or _strip_noise(re.sub(r"[\[\]()]", " ", t)) or s
    head = re.split(r"\s+[-–—]\s+|:\s+", title)[0].strip()  # „Reihe - Untertitel“: notfalls nur der erste Teil
    alts = [a for a in alts if a != title]
    alts += [head] if head != title and len(head) >= 4 else []
    return {"title": title, "alts": alts, "year": int(year.group(1) or year.group(2)) if year else None, "medium": medium_in(s),
            "edition": ed.group(0).strip() if ed else "", "discs": int(discs.group(1)) if discs else None,
            "season": next((g for g in season.groups() if g), "") if season else ""}


async def _get(client: httpx.AsyncClient, name: str, url: str, params: dict, headers: dict | None = None) -> httpx.Response:
    try:
        return await client.get(url, params=params, headers={"Accept": "application/json", **(headers or {})})
    except httpx.HTTPError as e:  # nur die Art des Fehlers – die Adresse enthält den Schlüssel
        raise ProviderError(f"{name} nicht erreichbar: {e.__class__.__name__}") from None


_MUSIC = re.compile(r"\b(?:audio[ -]?cd|cds?|vinyl|lps?|schallplatte|maxi|soundtrack|musikkassette)\b", re.I)


def product_kind(title: str, category: str = "") -> str:
    """„video“, „music“, „book“, „other“ oder „“ (unklar) – nach Google-Produktkategorie, sonst nach dem Medium im Titel."""
    from ..videos import medium_in

    c = category.lower()
    if "dvds & videos" in c:
        return "video"
    if "music & sound" in c:
        return "music"
    if c.startswith("media") and "book" in c:
        return "book"
    if medium_in(title):
        return "video"
    if _MUSIC.search(title):
        return "music"
    return "other" if c and not c.startswith("media") else ""


async def product(conf: dict, barcode: str, client: httpx.AsyncClient) -> dict | None:
    """Barcode -> {title, year, medium, edition, …, product, thumb} oder None, wenn unbekannt."""
    from .sammlung import user_agent

    r = await _get(client, "UPCitemdb", UPC_URL, {"upc": barcode}, {"User-Agent": user_agent(conf)})
    if r.status_code == 429:
        raise ProviderError("UPCitemdb: Anfragelimit erreicht (100 am Tag, 6 je Minute) – später erneut oder den Titel eintippen.")
    if r.status_code in (400, 404):
        return None
    if r.status_code != 200:
        raise ProviderError(f"UPCitemdb: Fehler {r.status_code}.")
    items = (r.json() or {}).get("items") or []
    if not items or not items[0].get("title"):
        return None
    it = items[0]
    img = next((u for u in it.get("images") or [] if str(u).startswith("https://")), "")
    return {**parse_title(it["title"]), "product": it["title"], "thumb": img, "product_kind": product_kind(it["title"], str(it.get("category") or ""))}


class Tmdb:
    def __init__(self, conf: dict, client: httpx.AsyncClient):
        self.key, self.client = (conf.get("tmdb_key") or "").strip(), client

    @property
    def active(self) -> bool:
        return bool(self.key)

    async def _json(self, path: str, **params) -> dict:
        if not self.key:
            raise ProviderError("TMDb: kein Schlüssel eingetragen (Verwaltung › Sammlung).")
        headers = {}
        if len(self.key) > 40:  # „API-Lesezugriffstoken“ (v4), sonst API-Schlüssel (v3, 32 Zeichen)
            headers["Authorization"] = f"Bearer {self.key}"
        else:
            params["api_key"] = self.key
        r = await _get(self.client, "TMDb", TMDB + path, params, headers)
        if r.status_code == 401:
            raise ProviderError("TMDb: Schlüssel wird nicht angenommen – unter Verwaltung › Sammlung prüfen.")
        if r.status_code == 429:
            raise ProviderError("TMDb: Anfragelimit erreicht – gleich noch einmal versuchen.")
        if r.status_code == 404:
            raise ProviderError("TMDb: Eintrag nicht gefunden.")
        if r.status_code != 200:
            raise ProviderError(f"TMDb: Fehler {r.status_code}.")
        return r.json() or {}

    @staticmethod
    def _hit(x: dict) -> dict:
        date = x.get("release_date") or x.get("first_air_date") or ""
        poster = x.get("poster_path")
        return {"source": "tmdb", "id": str(x["id"]), "tmdb_type": x.get("media_type") or "movie", "title": x.get("title") or x.get("name") or "",
                "original_title": x.get("original_title") or x.get("original_name") or "", "year": int(date[:4]) if date[:4].isdigit() else None,
                "thumb": f"{TMDB_IMG}/w185{poster}" if poster else ""}

    async def search(self, title: str, year: int | None = None, limit: int = 8, language: str = LANG) -> list[dict]:
        """Filme und Serien. TMDb sucht in deutschen, originalen und alternativen Titeln; language bestimmt vor allem die Anzeige."""
        d = await self._json("/search/multi", query=title, language=language)
        hits = [self._hit(x) for x in d.get("results") or [] if x.get("media_type") in ("movie", "tv")]
        if year:  # Jahr der Hülle ist oft das der Ausgabe: nur sortieren, nicht wegfiltern
            hits.sort(key=lambda h: abs((h["year"] or 0) - year) if h["year"] else 9999)
        return hits[:limit]

    async def alt_titles(self, hit: dict) -> list[str]:
        d = await self._json(f"/{'tv' if hit['tmdb_type'] == 'tv' else 'movie'}/{int(hit['id'])}/alternative_titles")
        return [x.get("title") or "" for x in d.get("titles") or d.get("results") or []]

    async def details(self, tmdb_type: str, tmdb_id: str) -> dict:
        tv = tmdb_type == "tv"
        d = await self._json(f"/{'tv' if tv else 'movie'}/{int(tmdb_id)}", language=LANG,
                             append_to_response="credits,content_ratings" if tv else "credits,release_dates")
        cred = d.get("credits") or {}
        people = [c["name"] for c in d.get("created_by") or []] if tv else [c["name"] for c in cred.get("crew") or [] if c.get("job") == "Director"]
        if tv:
            fsk = next((r.get("rating") for r in (d.get("content_ratings") or {}).get("results") or [] if r.get("iso_3166_1") == "DE"), "")
        else:
            de = next((r for r in (d.get("release_dates") or {}).get("results") or [] if r.get("iso_3166_1") == "DE"), {})
            fsk = next((x["certification"] for x in de.get("release_dates") or [] if x.get("certification")), "")
        poster = d.get("poster_path")
        coll = d.get("belongs_to_collection") or {}
        return {**self._hit({**d, "media_type": "tv" if tv else "movie"}), "tmdb_id": str(d["id"]), "director": ", ".join(people[:3]),
                "actors": ", ".join(c["name"] for c in (cred.get("cast") or [])[:6]), "genre": ", ".join(g["name"] for g in (d.get("genres") or [])[:3]),
                "runtime": d.get("runtime") or None, "fsk": fsk or "", "studio": ((d.get("production_companies") or [{}])[0] or {}).get("name") or "",
                "series": (d.get("name") or "") if tv else re.sub(r"\s*(?:Filmreihe|Collection|Sammlung)$", "", coll.get("name") or "", flags=re.I),
                "cover_front": f"{TMDB_IMG}/w780{poster}" if poster else ""}
