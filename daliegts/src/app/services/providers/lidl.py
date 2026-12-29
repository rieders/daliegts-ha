"""Lidl Plus: digitale Kassenbons abrufen (v0.38.33). INOFFIZIELL – die Schnittstelle der App ist nicht dokumentiert und kann jederzeit ausfallen.

Eigener kleiner Client nach dem Protokoll von FaserF/ha-lidl (MIT), siehe THIRD_PARTY.md. „ilidl“ (0.4.0) kennt nur Lidl Großbritannien und braucht
Browser-Cookies, „lidl-plus“ (0.3.5) wird seit 2024 nicht mehr gepflegt. Tokens stehen nie in Meldungen, Adressen oder Protokollen.
"""
from __future__ import annotations

import httpx

from . import ProviderError

AUTH = "https://accounts.lidl.com/connect/token"
TICKETS = "https://tickets.lidlplus.com/api"
CLIENT = ("LidlPlusNativeClient", "secret")  # öffentliche Kennung der App, kein Geheimnis
VERSION = "17.0.5"
NAME = "Lidl Plus"


class Lidl:
    def __init__(self, refresh_token: str, client: httpx.AsyncClient, country: str = "DE"):
        self.refresh_token, self.client, self.country = refresh_token.strip(), client, country
        self.rotated = ""  # neues Refresh-Token, falls Lidl eines ausgibt
        self._access = ""

    async def _send(self, method: str, url: str, **kw) -> httpx.Response:
        headers = {"User-Agent": f"LidlPlus/{VERSION} Android okhttp/4.12.0", "Accept": "application/json", **kw.pop("headers", {})}
        try:
            r = await self.client.request(method, url, headers=headers, **kw)
        except httpx.TimeoutException as e:
            raise ProviderError(f"{NAME}: keine Antwort (Zeitüberschreitung).") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"{NAME} nicht erreichbar ({type(e).__name__}).") from e
        if r.status_code == 429:
            raise ProviderError(f"{NAME}: zu viele Anfragen – später erneut versuchen.")
        if r.status_code == 403:
            raise ProviderError(f"{NAME} lehnt den Zugriff ab (403). Möglicherweise hat Lidl die Schnittstelle geändert.")
        return r

    async def _login(self) -> None:
        if not self.refresh_token:
            raise ProviderError(f"{NAME}: kein Refresh-Token eingetragen (Verwaltung › Vorräte).")
        r = await self._send("POST", AUTH, auth=CLIENT, data={"grant_type": "refresh_token", "refresh_token": self.refresh_token})
        if r.status_code in (400, 401):
            raise ProviderError(f"{NAME}: Das Refresh-Token ist abgelaufen oder ungültig – bitte ein neues eintragen.")
        try:
            d = r.json() if r.status_code == 200 else {}
        except ValueError:
            d = {}
        if not d.get("access_token"):
            raise ProviderError(f"{NAME}: Anmeldung fehlgeschlagen (Fehler {r.status_code}).")
        self._access = d["access_token"]
        if d.get("refresh_token") and d["refresh_token"] != self.refresh_token:
            self.refresh_token = self.rotated = d["refresh_token"]

    async def _get(self, path: str, **params) -> dict:
        if not self._access:
            await self._login()
        r = await self._send("GET", TICKETS + path, params=params, headers={
            "Authorization": f"Bearer {self._access}", "Accept-Language": "de-DE", "App-Version": VERSION, "Operating-System": "Android", "App": "com.lidlplus.app", "Country": self.country})
        if r.status_code != 200:
            raise ProviderError(f"{NAME}: Fehler {r.status_code} beim Abruf der Bons.")
        try:
            d = r.json()
        except ValueError as e:
            raise ProviderError(f"{NAME}: unerwartete Antwort – die Schnittstelle hat sich vermutlich geändert.") from e
        return d if isinstance(d, dict) else {"tickets": d}

    async def ids(self, known: set[str], limit: int = 200) -> list[str]:
        """Neue Bons, neueste zuerst; hört bei der ersten Seite auf, die nur Bekanntes enthält."""
        out: list[str] = []
        seen: set[str] = set()
        for page in range(1, 101):
            d = await self._get(f"/v2/{self.country}/tickets", pageNumber=page, onlyFavorite="false")
            if "tickets" not in d and "items" not in d:
                raise ProviderError(f"{NAME}: unerwartete Antwort – die Schnittstelle hat sich vermutlich geändert.")
            rows = [str(t.get("id") or "") for t in d.get("tickets") or d.get("items") or []]
            fresh = [i for i in rows if i and i not in seen]
            seen.update(fresh)
            new = [i for i in fresh if i not in known]
            out += new
            if not new or len(out) >= limit or (d.get("totalCount") is not None and len(seen) >= int(d["totalCount"])):
                break
        return out[:limit]

    async def ticket(self, tid: str) -> dict:
        return await self._get(f"/v3/{self.country}/tickets/{tid}")
