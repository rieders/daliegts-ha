"""Open Food Facts (v0.38.32): Lebensmittel zum Barcode – frei, ohne Konto. Daten unter ODbL, Quelle wird genannt."""
from __future__ import annotations

import re

import httpx

from . import ProviderError
from .sammlung import user_agent

URL = "https://world.openfoodfacts.org/api/v2/product/{}.json"
FIELDS = "product_name,product_name_de,generic_name_de,brands,quantity,product_quantity,product_quantity_unit,categories_tags,image_front_url,image_front_small_url"
NAME = "Open Food Facts"


def parse_pack(text: str) -> tuple[float | None, str]:
    """„500 g“ -> (500, g), „1,5 l“ -> (1500, ml), „6 x 1,5 l“ -> (9000, ml), „10 Stück“ -> (10, Stk)."""
    m = re.search(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|ml|cl|dl|l|liter|stück|stk|st)\b", (text or "").lower())
    if not m:
        return None, ""
    v = float(m.group(2).replace(",", ".")) * int(m.group(1) or 1)
    f, u = {"kg": (1000, "g"), "g": (1, "g"), "l": (1000, "ml"), "liter": (1000, "ml"), "dl": (100, "ml"), "cl": (10, "ml"), "ml": (1, "ml")}.get(m.group(3), (1, "Stk"))
    return round(v * f, 3), u


async def lookup(conf: dict, client: httpx.AsyncClient, ean: str) -> dict | None:
    from ..food_names import suggest

    try:
        r = await client.get(URL.format(ean), params={"fields": FIELDS}, headers={"User-Agent": user_agent(conf)})
    except httpx.TimeoutException as e:
        raise ProviderError(f"{NAME}: keine Antwort (Zeitüberschreitung).") from e
    except httpx.HTTPError as e:
        raise ProviderError(f"{NAME} nicht erreichbar: {type(e).__name__}") from e
    if r.status_code == 404:
        return None
    if r.status_code == 429:
        raise ProviderError(f"{NAME}: Anfragelimit erreicht – gleich noch einmal versuchen.")
    if r.status_code != 200:
        raise ProviderError(f"{NAME}: Fehler {r.status_code}.")
    try:
        p = (r.json() or {}).get("product") or {}
    except ValueError as e:
        raise ProviderError(f"{NAME}: unerwartete Antwort.") from e
    name = (p.get("product_name_de") or p.get("product_name") or p.get("generic_name_de") or "").strip()
    if not name:
        return None
    brand = (p.get("brands") or "").split(",")[0].strip()
    cats = [c for c in p.get("categories_tags") or [] if isinstance(c, str)]
    qty, unit = parse_pack(p.get("quantity") or "")
    if qty is None and str(p.get("product_quantity") or "").replace(".", "").isdigit():
        qty, unit = parse_pack(f"{p['product_quantity']} {p.get('product_quantity_unit') or 'g'}")
    img = lambda k: p[k] if str(p.get(k) or "").startswith("https://") else ""  # noqa: E731
    full = name if not brand or brand.lower() in name.lower() else f"{brand} {name}"
    return {"source": "off", "id": ean, "barcode": ean, "name": full[:200], "brand": brand[:120], "pack_qty": qty, "pack_unit": unit,
            "ingredient": suggest(name, cats, brand), "category": cats[-1].split(":", 1)[-1][:120] if cats else "", "image_url": img("image_front_url"),
            "thumb": img("image_front_small_url")}
