"""eBay Browse API (v0.38.30): aktuelle Festpreis-Angebote zu einem Barcode. Nur mit eigenem Schlüssel (App-ID und Cert-ID,
developer.ebay.com). Verkaufte Artikel gibt eBay über diese Schnittstelle nicht heraus – der Median der Angebote liegt
deshalb eher über dem erzielten Preis."""
from __future__ import annotations

import base64
import hashlib
import time

import httpx

from . import ProviderError

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
SCOPE = "https://api.ebay.com/oauth/api_scope"
_TOKENS: dict[str, tuple[str, float]] = {}  # Schlüssel-Hash -> (Zugriffstoken, gültig bis)


class Ebay:
    name = "eBay"

    def __init__(self, conf: dict, client: httpx.AsyncClient):
        self.app_id, self.cert_id = (conf.get("ebay_app_id") or "").strip(), (conf.get("ebay_cert_id") or "").strip()
        self.client = client

    @property
    def active(self) -> bool:
        return bool(self.app_id and self.cert_id)

    async def _send(self, method: str, url: str, **kw) -> httpx.Response:
        try:
            r = await self.client.request(method, url, **kw)
        except httpx.TimeoutException as e:
            raise ProviderError("eBay: keine Antwort (Zeitüberschreitung).") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"eBay nicht erreichbar: {type(e).__name__}") from e
        if r.status_code == 429:
            raise ProviderError("eBay: Anfragelimit erreicht – später erneut versuchen.")
        return r

    async def _token(self) -> str:
        if not self.active:
            raise ProviderError("eBay: kein Schlüssel eingetragen (Verwaltung › Sammlung).")
        key = hashlib.sha256(f"{self.app_id}:{self.cert_id}".encode()).hexdigest()
        tok, until = _TOKENS.get(key, ("", 0.0))
        if tok and until > time.time() + 60:
            return tok
        auth = base64.b64encode(f"{self.app_id}:{self.cert_id}".encode()).decode()
        r = await self._send("POST", TOKEN_URL, headers={"Authorization": f"Basic {auth}"}, data={"grant_type": "client_credentials", "scope": SCOPE})
        if r.status_code in (400, 401, 403):
            raise ProviderError("eBay: Schlüssel wird nicht angenommen – App-ID und Cert-ID (Produktion) unter Verwaltung › Sammlung prüfen.")
        if r.status_code != 200:
            raise ProviderError(f"eBay: Fehler {r.status_code} bei der Anmeldung.")
        d = r.json() or {}
        _TOKENS[key] = (str(d.get("access_token") or ""), time.time() + float(d.get("expires_in") or 0))
        return _TOKENS[key][0]

    async def offers(self, ean: str, limit: int = 50) -> list[float]:
        """Preise (Euro, ohne Versand) der aktuellen Festpreis-Angebote bei ebay.de, aufsteigend."""
        r = await self._send("GET", SEARCH_URL, params={"gtin": ean, "limit": limit, "filter": "buyingOptions:{FIXED_PRICE},priceCurrency:EUR"},
                             headers={"Authorization": f"Bearer {await self._token()}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_DE"})
        if r.status_code in (401, 403):
            raise ProviderError("eBay: Zugriff auf die Browse API abgelehnt.")
        if r.status_code != 200:
            raise ProviderError(f"eBay: Fehler {r.status_code}.")
        out = []
        for it in (r.json() or {}).get("itemSummaries") or []:
            p = it.get("price") or {}
            try:
                if p.get("currency") == "EUR" and float(p["value"]) > 0:
                    out.append(float(p["value"]))
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(out)
