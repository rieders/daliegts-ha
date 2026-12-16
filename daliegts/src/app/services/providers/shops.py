"""Webshops ohne offizielle Schnittstelle (Reichelt, Pollin): Auslesen der Shopseiten.

Achtung: Kein offizielles API – wenn ein Shop seine Seiten umbaut, liefert der Provider eine Fehlermeldung,
bis der Parser angepasst ist. Abrufe erfolgen sparsam (nur auf Knopfdruck bzw. langsam im Nachtlauf).
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from . import Hit, Provider, ProviderError, currency_code, normalize_mpn, parse_int, parse_price


def _meta(soup, **attrs) -> str:
    el = soup.find("meta", attrs=attrs)
    return (el.get("content") or "").strip() if el else ""


def _main_image(soup, page_url: str) -> str:
    """Hauptbild der Artikelseite, falls kein og:image da ist (itemprop=image bzw. das erste Produktbild)."""
    el = soup.select_one('[itemprop="image"]')
    src = (el.get("content") or el.get("src") or el.get("href") or "") if el else ""
    return urljoin(page_url, src) if src else ""


def _text(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


def json_ld_products(soup) -> list[dict]:
    """schema.org-Product-Blöcke (JSON-LD) – viele Shops liefern sie zusätzlich aus."""
    out = []
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                if d.get("@type") in ("Product", ["Product"]):
                    out.append(d)
                stack.extend(v for k, v in d.items() if k == "@graph")
    return out


def apply_json_ld(hit: Hit, p: dict) -> None:
    hit.name = hit.name or str(p.get("name") or "")
    hit.sku = hit.sku or str(p.get("sku") or "")
    hit.mpn = hit.mpn or str(p.get("mpn") or "")
    brand = p.get("brand")
    hit.manufacturer = hit.manufacturer or (brand.get("name", "") if isinstance(brand, dict) else str(brand or ""))
    img = p.get("image")
    hit.image = hit.image or (img[0] if isinstance(img, list) and img else img if isinstance(img, str) else "")
    hit.description = hit.description or str(p.get("description") or "")[:500]
    offers = p.get("offers")
    offers = offers[0] if isinstance(offers, list) and offers else offers
    if isinstance(offers, dict) and not hit.prices:
        price = parse_price(offers.get("price") or offers.get("lowPrice"))
        if price is not None:
            hit.prices = [(1.0, price)]
            hit.currency = currency_code(offers.get("priceCurrency"))


REICHELT_SKU_PREFIXES = ("1/4W", "1/2W", "1/8W", "1W", "2W", "METALL", "SMD", "KEM", "RAD", "AX", "KERKO", "Z5U", "X7R", "MKS", "MKT", "MKP",
                         "LED", "BC", "BD", "BF", "BS", "BU", "NE", "LM", "1N", "ZF", "ZD", "BZX", "IRF", "IRL", "TL", "UA", "MAX", "ATMEGA",
                         "ATTINY", "PIC", "SDS", "VAR", "PT", "PIHER", "RM", "SPK", "VK", "DIL", "GS", "MPE", "WSL", "PS", "BL", "SL", "STL",
                         "FSB", "KS", "ELKO", "TAN", "VI", "NTC", "PTC", "S1M", "BAT", "BAV", "BAS", "SMD-", "MOS", "OPA", "CD", "74HC", "74LS")


def reichelt_sku_from_name(name: str) -> str:
    """v0.38.5: Reichelt-Artikelnummer am Anfang des Artikelnamens erkennen („1/4W 12K“, „1/4W 2,2K Widerstand…“, „KEM C0G1206 22P“,
    „RAD 220/25“). Regel: führende Wörter ohne Kleinbuchstaben (Großbuchstaben, Ziffern, / , . - µ), erstes Wort ein typisches
    Reichelt-Präfix oder mit „/“. Ergebnis ist nur ein Suchbegriff – sicher ist erst die exakt gleiche Artikelnummer beim Shop."""
    words = (name or "").strip().split()
    run = []
    for w in words:
        if re.fullmatch(r"[A-Z0-9/,.\-+µ%]+", w) and re.search(r"[A-Z0-9]", w):
            run.append(w)
        else:
            break
    if not run or len(" ".join(run)) > 30:
        return ""
    first = run[0].upper()
    known = any(first == p or first.startswith(p) for p in REICHELT_SKU_PREFIXES)
    if not (known or "/" in first):
        return ""
    if len(run) == 1 and not ("/" in first and re.search(r"\d", first) and len(first) > 4):
        return ""  # einzelnes Wort wie „LED“ reicht nicht
    return " ".join(run)


def _composed_price(el) -> float | None:
    """Preis aus der sichtbaren Darstellung: Euro-Teil + hochgestellte Cent in eigenem Element („0,<sup>12</sup> €“)."""
    if el is None:
        return None
    sup = el.find("sup")
    if sup is not None:
        cents = _text(sup)
        euro = "".join(t for t in el.find_all(string=True, recursive=False)).strip()
        euro = re.sub(r"[^0-9.,]", "", euro)
        if euro and re.fullmatch(r"\d{1,3}", cents or ""):
            joined = euro + cents if euro[-1] in ",." else f"{euro},{cents}"
            return parse_price(joined)
    return parse_price(el.get_text("", strip=True))


def _reichelt_availability(soup) -> str:
    el = soup.select_one("a.availability") or soup.select_one(".availability")
    t = re.sub(r"\s+", " ", _text(el)) if el else ""
    if t:
        return t[:120]
    link = soup.select_one('link[itemprop="availability"]')
    href = (link.get("href") or "") if link else ""
    return {"InStock": "ab Lager", "OutOfStock": "nicht vorrätig", "PreOrder": "bestellt", "BackOrder": "nachbestellt"}.get(href.rsplit("/", 1)[-1], "")


class ReicheltProvider(Provider):
    key = "reichelt"
    name = "Reichelt"
    supplier_name = "Reichelt"
    kind = "webshop"
    delay = 5.0
    base = "https://www.reichelt.de/de/de"
    website = "https://www.reichelt.de"
    note = "Liest die Shopseiten aus (kein offizielles API). Preise inkl. MwSt."
    test_query = "1/4W 12K"

    async def search(self, query: str, limit: int = 8) -> list[Hit]:
        http = await self._http()
        r = await http.get(f"{self.base}/shop/suche/{quote(query.strip(), safe='')}")
        self.check(r, "Reichelt-Suche")
        hits = self.parse_search(r.text, str(r.url))
        if not hits and "/shop/produkt/" in str(r.url):  # direkte Weiterleitung auf ein Produkt
            h = self.parse_product(r.text, str(r.url))
            return [h] if h else []
        # v0.38.5: Preis und Staffel stehen schon in der Trefferliste; Artikelseite nur für Hersteller-Nr., Bild, Datenblatt (erste 2)
        details = []
        want = normalize_mpn(query)
        ordered = sorted(hits, key=lambda h: normalize_mpn(h.sku) != want)  # exakte Artikelnummer zuerst
        for h in ordered[: min(limit, 2)]:
            d = None
            if h.url:
                try:
                    d = await self._product(h.url)
                except ProviderError:
                    d = None
            details.append(self._merge(d, h) if d else h)
        return (details + ordered[len(details):])[:limit]

    @staticmethod
    def _merge(page: Hit, listed: Hit) -> Hit:
        for f in ("sku", "name", "manufacturer", "availability"):
            if not getattr(page, f):
                setattr(page, f, getattr(listed, f))
        if not page.prices:
            page.prices = listed.prices
        return page

    async def _product(self, url: str) -> Hit | None:
        http = await self._http()
        r = await http.get(url)
        self.check(r, "Reichelt-Produktseite")
        return self.parse_product(r.text, str(r.url))

    async def get(self, sku: str, url: str = "") -> Hit | None:
        """Gespeicherte Bezugsquelle: direkt die Artikelseite (Link) – sonst Suche nach der Artikelnummer, nur exakter Treffer."""
        if url and "reichelt." in url:
            h = await self._product(url)
            if h:
                return h
        if not sku.strip():
            return None
        hits = await self.search(sku, 4)
        want = normalize_mpn(sku)
        return next((h for h in hits if normalize_mpn(h.sku) == want), None)

    def parse_search(self, html: str, page_url: str = "") -> list[Hit]:
        soup = BeautifulSoup(html, "html.parser")
        out = []
        for box in soup.select("div.al_gallery_article"):
            # v0.38.5: Artikelnummer steht in itemprop="productID"; itemprop="sku" enthält in der Liste den HERSTELLER (z. B. „YAGEO“)
            art = _meta(box, itemprop="productID")
            sku_meta = _meta(box, itemprop="sku")
            sku = art or sku_meta
            maker = sku_meta if art and sku_meta and normalize_mpn(sku_meta) != normalize_mpn(art) else ""
            link = box.select_one("a.al_artinfo_link")
            img = box.select_one("div.al_artlogo img")
            if not sku and not link:
                continue
            h = Hit(self.key, sku=sku, manufacturer=maker, name=_meta(box, itemprop="name") or _text(link),
                    url=urljoin(page_url or self.base, link.get("href", "")) if link else "",
                    image=(img.get("data-original") or img.get("data-src") or img.get("src") or "") if img else "", vat_included=True)
            price = parse_price(_meta(box, itemprop="price"))
            if price is None:
                price = _composed_price(box.select_one("p.productPrice"))
            prices = [(1.0, price)] if price is not None else []
            for q_el in box.select("[data-discquant]"):
                p_el = q_el.find_next_sibling(attrs={"data-discprice": True})
                q, pr = parse_int(q_el.get("data-discquant")), parse_price(p_el.get("data-discprice")) if p_el else None
                if q and pr is not None:
                    prices.append((float(q), round(pr, 4)))
            h.prices = sorted(set(prices))
            h.currency = currency_code(_meta(box, itemprop="priceCurrency") or "EUR")
            h.availability = _reichelt_availability(box)
            out.append(h)
        return out

    def parse_product(self, html: str, page_url: str = "") -> Hit | None:
        soup = BeautifulSoup(html, "html.parser")
        sku_el = soup.select_one('[itemprop="sku"]')
        sku = (sku_el.get("content") or _text(sku_el)) if sku_el else ""
        h = Hit(self.key, sku=sku.strip(), url=page_url, from_page=True, vat_included=True)
        title = soup.select_one('h1[itemprop="name"]')
        h.name = _text(title) or _meta(soup, itemprop="name") or (_meta(soup, property="og:title") or _meta(soup, name="og:title")).split(" | ")[0]
        desc = soup.select_one('[itemprop="description"]')
        h.description = (_text(desc) or _meta(soup, name="description"))[:500]
        # Reichelt schreibt <meta name="og:image"> (nicht property=)
        h.image = _meta(soup, property="og:image") or _meta(soup, name="og:image") or _main_image(soup, page_url)
        mpn_el = soup.select_one('[itemprop="mpn"]')
        h.mpn = (mpn_el.get("content") or _text(mpn_el)).strip() if mpn_el else ""
        if not h.mpn:
            m = re.search(r"(?:Hst\.?-?Teile-Nr\.?|Herst\.?-?Nr\.?)\s*:?\s*(?:<[^>]+>\s*)*([A-Za-z0-9][\w.\-/+#]*)", html)
            h.mpn = m.group(1) if m else ""
        brand = soup.select_one('[itemprop="brand"]')
        h.manufacturer = (brand.get("content") or _text(brand)).strip() if brand else ""
        # Preis: 1. JSON-LD/itemprop (maschinenlesbar) 2. sichtbare Darstellung mit hochgestellten Cent 3. Text
        price = parse_price(_meta(soup, itemprop="price"))
        if price is None:
            price = _composed_price(soup.select_one(".productPriceArea p.productPrice") or soup.select_one("p.productPrice"))
        if price is None:
            m = re.search(r"(\d+,\d{2,3})\s*(?:€|&euro;)", html)
            price = parse_price(m.group(1)) if m else None
        if price is not None:
            h.prices = [(1.0, price)]
        h.currency = currency_code(_meta(soup, itemprop="priceCurrency") or "EUR")
        breaks = []
        for a in soup.select("div.discountValue a.inline-block"):
            label = _text(a.select_one("span.block"))
            p = _composed_price(a.select_one("p.productPrice"))
            q = 1 if "einzel" in label.lower() else parse_int(label)
            if q and p is not None:
                breaks.append((float(q), p))
        if breaks:
            h.prices = sorted({*h.prices, *breaks})
        h.availability = _reichelt_availability(soup)
        ds = soup.select_one("div.articleDatasheet a")
        h.datasheet = urljoin(page_url, ds.get("href", "")) if ds else ""
        for p in json_ld_products(soup):
            apply_json_ld(h, p)
        if not h.sku:
            m = re.search(r"Art(?:ikel)?\.?-?Nr\.?:?\s*(?:<[^>]+>\s*)*([A-Z0-9][\w .\-/]+?)\s*<", html)
            h.sku = m.group(1).strip() if m else ""
        return h if (h.sku or h.name) else None

    @staticmethod
    def explain_no_price(h: Hit | None) -> str:
        if h is None:
            return "kein Treffer"
        if not h.prices:
            return ("Treffer gefunden, aber kein Preis auf der Seite erkannt (weder itemprop=price noch die Preisanzeige) – "
                    "vermutlich hat Reichelt die Seite umgebaut.")
        return ""


class PollinProvider(Provider):
    key = "pollin"
    name = "Pollin"
    supplier_name = "Pollin"
    kind = "webshop"
    delay = 5.0
    base = "https://www.pollin.de"
    website = "https://www.pollin.de"
    note = "Liest die Shopseiten aus (kein offizielles API). Preise inkl. MwSt."

    async def search(self, query: str, limit: int = 8) -> list[Hit]:
        http = await self._http()
        r = await http.get(f"{self.base}/search", params={"search": query.strip()})
        self.check(r, "Pollin-Suche")
        hits = self.parse_search(r.text, str(r.url))
        if not hits and "/p/" in str(r.url):
            h = self.parse_product(r.text, str(r.url))
            return [h] if h else []
        details = []
        for h in hits[: min(limit, 4)]:
            try:
                d = await self._product(h.url) if h.url else None
            except ProviderError:
                d = None
            details.append(d or h)
        return details + hits[len(details):limit]

    async def _product(self, url: str) -> Hit | None:
        http = await self._http()
        r = await http.get(url)
        self.check(r, "Pollin-Produktseite")
        return self.parse_product(r.text, str(r.url))

    async def get(self, sku: str, url: str = "") -> Hit | None:
        if url and "pollin." in url:
            h = await self._product(url)
            if h:
                return h
        hits = await self.search(sku, 6)
        want = normalize_mpn(sku)
        return next((h for h in hits if normalize_mpn(h.sku) == want), None)

    def parse_search(self, html: str, page_url: str = "") -> list[Hit]:
        soup = BeautifulSoup(html, "html.parser")
        out = []
        for box in soup.select("div.product-box"):
            link = box.select_one("a.product-name")
            if not link:
                continue
            img = box.select_one("img.product-image")
            m = re.search(r"-(\d{6})(?:/|$|\?)", link.get("href", ""))
            out.append(Hit(self.key, sku=m.group(1) if m else _meta(box, itemprop="productID"), name=_text(link),
                           url=urljoin(page_url or self.base, link.get("href", "")), image=img.get("src", "") if img else "", vat_included=True))
        return out

    def parse_product(self, html: str, page_url: str = "") -> Hit | None:
        soup = BeautifulSoup(html, "html.parser")
        h = Hit(self.key, sku=_text(soup.select_one('span[itemprop="sku"]')), url=_meta(soup, property="product:product_link") or page_url,
                from_page=True, vat_included=True)
        h.name = _meta(soup, property="og:title")
        h.description = _meta(soup, property="og:description")[:500]
        h.manufacturer = _meta(soup, property="product:brand")
        h.image = _meta(soup, property="og:image") or _main_image(soup, page_url)
        price = parse_price(_meta(soup, itemprop="highPrice") or _meta(soup, property="product:price:amount"))
        if price is not None:
            h.prices = [(1.0, price)]
        h.currency = currency_code(_meta(soup, property="product:price:currency") or "EUR")
        ds = soup.select_one("div.pol-product-detail-download-files a")
        h.datasheet = urljoin(page_url, ds.get("href", "")) if ds else ""
        for row in soup.select("table.product-detail-properties-table tr.properties-row"):
            label, value = _text(row.select_one("th.properties-label")).lower(), _text(row.select_one("td.properties-value"))
            if "hersteller" in label and ("nummer" in label or "teil" in label or "bezeichnung" in label):
                h.mpn = value
        for p in json_ld_products(soup):
            apply_json_ld(h, p)
        if not h.sku:
            m = re.search(r"-(\d{6})(?:/|$|\?)", page_url)
            h.sku = m.group(1) if m else ""
        return h if (h.sku or h.name) else None


# ------------------------------------------------------------------ v0.38.5: weitere Shops
class BerrybaseProvider(Provider):
    """Berrybase (Shopware 6): die Suchseite enthält je Treffer `data-product-information` (Name, Hersteller, Preis, Artikelnummer)."""
    key = "berrybase"
    name = "Berrybase"
    supplier_name = "Berrybase"
    kind = "webshop"
    delay = 5.0
    base = "https://www.berrybase.de"
    website = "https://www.berrybase.de"
    note = "Maker/Raspberry/Arduino; liest die Suchseite (robots.txt erlaubt sie). Preise inkl. MwSt."

    async def search(self, query: str, limit: int = 8) -> list[Hit]:
        http = await self._http()
        r = await http.get(f"{self.base}/search", params={"search": query.strip()})
        self.check(r, "Berrybase-Suche")
        return self.parse_search(r.text, str(r.url))[:limit]

    def parse_search(self, html: str, page_url: str = "") -> list[Hit]:
        soup = BeautifulSoup(html, "html.parser")
        out = []
        for box in soup.select("div.product-box"):
            try:
                info = json.loads(box.get("data-product-information") or "{}")
            except ValueError:
                info = {}
            link = box.select_one("a.product-name") or box.select_one("a[href]")
            if not info.get("sku") and not link:
                continue
            img = box.select_one("img.product-image")
            h = Hit(self.key, sku=str(info.get("sku") or ""), name=str(info.get("name") or _text(link)), manufacturer=str(info.get("brand") or ""),
                    url=urljoin(page_url or self.base, link.get("href", "")) if link else "", image=img.get("src", "") if img else "",
                    vat_included=True)
            price = parse_price(info.get("price"))
            if price is None:
                price = parse_price(_text(box.select_one(".product-price")))
            h.prices = [(1.0, price)] if price is not None else []
            out.append(h)
        return out


class EcksteinProvider(Provider):
    """Eckstein (JTL-Shop): die Suchseite liefert eine schema.org-ItemList (JSON-LD) mit Name, Hersteller, Bild und Preis."""
    key = "eckstein"
    name = "Eckstein"
    supplier_name = "Eckstein"
    kind = "webshop"
    delay = 5.0
    base = "https://eckstein-shop.de"
    website = "https://eckstein-shop.de"
    note = "Module/Maker-Bedarf; liest die Suchseite (robots.txt erlaubt sie). Preise inkl. MwSt."

    async def search(self, query: str, limit: int = 8) -> list[Hit]:
        http = await self._http()
        r = await http.get(f"{self.base}/", params={"qs": query.strip()})
        self.check(r, "Eckstein-Suche")
        return self.parse_search(r.text, str(r.url))[:limit]

    def parse_search(self, html: str, page_url: str = "") -> list[Hit]:
        soup = BeautifulSoup(html, "html.parser")
        products = []
        for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                data = json.loads(tag.string or "")
            except (ValueError, TypeError):
                continue
            if isinstance(data, dict) and data.get("@type") == "ItemList":
                for el in data.get("itemListElement") or []:
                    it = el.get("item") if isinstance(el, dict) else None
                    if isinstance(it, dict) and it.get("@type") == "Product":
                        products.append(it)
        out = []
        for p in products:
            h = Hit(self.key, sku=str(p.get("sku") or p.get("gtin13") or ""), vat_included=True)
            apply_json_ld(h, p)
            offers = p.get("offers") if isinstance(p.get("offers"), dict) else {}
            h.url = str(p.get("url") or offers.get("url") or "")
            avail = str(offers.get("availability") or "")
            h.availability = {"InStock": "auf Lager", "OutOfStock": "nicht vorrätig"}.get(avail.rsplit("/", 1)[-1], "")
            if not h.sku:
                h.sku = h.url.rstrip("/").rsplit("/", 1)[-1][:120]
            if h.sku or h.name:
                out.append(h)
        return out


class LinkShop(Provider):
    """Shop „nur Suchlink“: kein Abruf (keine Schnittstelle, Seiten nicht zuverlässig/erlaubt lesbar) – Knopf unter „Im Web suchen“."""
    kind = "link"
    reason = ""

    async def search(self, query: str, limit: int = 8) -> list[Hit]:
        return []

    async def get(self, sku: str, url: str = "") -> Hit | None:
        return None

    @classmethod
    def link(cls, query: str) -> str:
        from urllib.parse import quote_plus

        return cls.search_url.replace("{query}", quote_plus(query.strip())) if query and query.strip() else ""


def _link_shop(key: str, name: str, website: str, search_url: str, reason: str, marketplace: bool = False) -> type[LinkShop]:
    return type(f"{name.replace(' ', '')}Link", (LinkShop,), {"key": key, "name": name, "supplier_name": name, "website": website,
                                                              "search_url": search_url, "note": reason, "reason": reason,
                                                              "marketplace": marketplace})


LINK_SHOPS = [
    _link_shop("conrad", "Conrad", "https://www.conrad.de", "https://www.conrad.de/de/search.html?search={query}",
               "Partner-API nur für Geschäftskunden; Seiten blocken automatische Abrufe (403)."),
    _link_shop("rs", "RS Components", "https://de.rs-online.com", "https://de.rs-online.com/web/c/?searchTerm={query}",
               "Keine frei zugängliche Produkt-API; Suchseiten per robots.txt gesperrt."),
    _link_shop("buerklin", "Bürklin", "https://www.buerklin.com", "https://www.buerklin.com/de/search/?text={query}",
               "Keine öffentliche API; Shop lädt Ergebnisse per JavaScript."),
    _link_shop("voelkner", "Völkner", "https://www.voelkner.de", "https://www.voelkner.de/search/?q={query}",
               "Keine API; Suche per robots.txt gesperrt."),
    _link_shop("elv", "ELV", "https://de.elv.com", "https://de.elv.com/search?sSearch={query}",
               "Keine API; Suche per robots.txt gesperrt."),
    _link_shop("segor", "Segor electronics", "https://www.segor.de", "https://www.segor.de/#Q={query}",
               "Keine API; Suche per robots.txt gesperrt (Crawl-delay 20 s)."),
    _link_shop("aliexpress", "AliExpress", "https://www.aliexpress.com", "https://www.aliexpress.com/wholesale?SearchText={query}",
               "Marktplatz – nur zum Vergleich (Lieferzeit/Versand beachten).", marketplace=True),
    _link_shop("amazon", "Amazon", "https://www.amazon.de", "https://www.amazon.de/s?k={query}",
               "Marktplatz – API nur für Partnerprogramm mit Umsätzen; nur zum Vergleich.", marketplace=True),
    _link_shop("ebay", "eBay", "https://www.ebay.de", "https://www.ebay.de/sch/i.html?_nkw={query}",
               "Marktplatz – nur zum Vergleich (Lieferzeit/Versand beachten).", marketplace=True),
]
