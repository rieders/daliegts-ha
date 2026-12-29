"""Bauteil-Erkennung per Foto (v0.4): Bilderkennung über den eigenen API-Schlüssel.

Anbieter (v0.37): Anthropic Claude (Standard, auch für alte Installationen) oder Google Gemini (kostenlose Stufe über
einen Schlüssel aus Google AI Studio). vision.ask/check sind die einzige Schnittstelle; darunter je ein Backend.

Die KI liefert einen Vorschlag (Typ, Wert, Gehäuse, Aufdruck, Hersteller-Nr. …) mit Sicherheitswerten.
Lagerwerk prüft Farbringe selbst nach, zeigt unsichere Felder markiert an und fragt bei fehlenden Angaben nach.
Nichts wird ohne Bestätigung angelegt.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re

import httpx

log = logging.getLogger("lagerwerk.ki")

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"
OLD_DEFAULT_MODELS = {"claude-sonnet-5"}  # früherer Standard (bis v0.36.2): gespeicherte Einstellung -> neuer Standard
MAX_SIDE = 1568  # längste Bildseite beim Senden (ca. 1600 px; Anthropic empfiehlt ≤ 1568)
JPEG_QUALITY = 85
# v0.38.6: großzügig lesen (Bild-Modelle „denken“ teils lange), Verbindungsaufbau kurz -> „kein Internet“ fällt schnell auf
TIMEOUT = httpx.Timeout(connect=15.0, read=90.0, write=60.0, pool=15.0)
RETRY_KINDS = {"timeout", "overloaded"}  # einmal automatisch wiederholen

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_FALLBACK_MODEL = "gemini-flash-latest"  # nur wenn kein Modell gewählt ist und die Modellliste nicht abrufbar ist
GEMINI_THINKING_HEADROOM = 8192  # „denkende“ Gemini-Modelle verbrauchen Ausgabe-Tokens fürs Nachdenken
GEMINI_SKIP = ("embedding", "tts", "image", "imagen", "live", "audio", "aqa", "veo", "computer-use", "robotics", "learnlm")

PROVIDERS = {"anthropic": "Anthropic Claude", "gemini": "Google Gemini", "homeassistant": "Home Assistant (KI-Aufgabe)"}
DEFAULT_PROVIDER = "anthropic"  # bestehende Installationen ohne Angabe bleiben bei Anthropic


class VisionError(Exception):
    """Fehler der Bilderkennung mit deutscher Meldung. kind (v0.38.6): offline, tls, timeout, key, quota, overloaded, model,
    image, answer oder other – danach richten sich automatische Wiederholung und Hinweis in der Oberfläche."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


def _cause(e: BaseException) -> str:
    """Eigentliche Ursache eines Verbindungsfehlers (v0.38.30): tls | dns | refused | timeout | ''."""
    import socket
    import ssl

    seen: list[str] = [str(e)]
    x: BaseException | None = e
    for _ in range(8):
        if isinstance(x, ssl.SSLError):
            return "tls"
        if isinstance(x, socket.gaierror):
            return "dns"
        if isinstance(x, ConnectionRefusedError):
            return "refused"
        x = (x.__cause__ or x.__context__) if x is not None else None
        if x is None:
            break
        seen.append(str(x))
    text = " ".join(seen).lower()
    if "certificate" in text or "ssl" in text:
        return "tls"
    if "name or service" in text or "getaddrinfo" in text or "name resolution" in text:
        return "dns"
    return "timeout" if isinstance(e, httpx.ConnectTimeout) else ""


CAUSES = {"dns": "der Name des Dienstes lässt sich nicht auflösen (DNS)", "refused": "die Verbindung wurde abgelehnt",
          "timeout": "kein Verbindungsaufbau innerhalb von 15 s"}


def network_error(e: Exception) -> VisionError:
    """Netzfehler -> verständliche Meldung (v0.38.6): kein Internet vs. KI zu langsam vs. Verbindung abgebrochen."""
    name = type(e).__name__
    cause = _cause(e) if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) else ""
    if cause == "tls":  # v0.38.30: hieß bis dahin fälschlich „Kein Internet“
        return VisionError("Verbindung fehlgeschlagen: Das Sicherheitszertifikat der KI wird auf dem Server nicht anerkannt. Meist schaltet sich "
                           "ein Virenscanner, Proxy oder Werbefilter in die HTTPS-Verbindung ein, oder die Uhrzeit des Servers ist falsch.", "tls")
    if isinstance(e, (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
        return VisionError("Zeitüberschreitung – die KI hat nicht rechtzeitig geantwortet (sie ist gerade langsam, "
                           "die Internetverbindung ist in Ordnung).", "timeout")
    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
        return VisionError(f"Kein Internet – die KI ist vom Server aus nicht erreichbar ({CAUSES.get(cause, name)}). Netzwerk/DNS des Servers "
                           "(bei Home Assistant: Einstellungen › System › Netzwerk) prüfen.", "offline")
    if isinstance(e, (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)):
        return VisionError(f"Die Verbindung zur KI ist abgebrochen ({name}).", "timeout")
    return VisionError(f"KI nicht erreichbar ({name}: {e})"[:300], "offline")


def load_config(db) -> dict:
    """Einstellungen der Bilderkennung. Öffentlich (Setting „vision“): enabled, provider, model (Anthropic), gemini_model;
    geheim („secret.vision“, nie in Backups): api_key (Anthropic), gemini_api_key. Jeder Anbieter behält Schlüssel und
    Modell, auch wenn der andere gewählt ist. Ergebnis: flach mit provider/api_key/model des aktiven Anbieters und
    zusätzlich je Anbieter {"api_key", "model"} unter "anthropic" bzw. "gemini"."""
    from ..security import get_setting

    pub = {"enabled": False, **(get_setting(db, "vision", {}) or {})}
    sec = get_setting(db, "secret.vision", {}) or {}
    a_model = str(pub.get("model") or "").strip()
    if not a_model or a_model in OLD_DEFAULT_MODELS:
        a_model = DEFAULT_MODEL
    a_key = os.environ.get("LAGERWERK_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or sec.get("api_key") or ""
    g_key = os.environ.get("LAGERWERK_VISION_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or sec.get("gemini_api_key") or ""
    from . import ha

    hc = ha.conn(db)
    conf = {"enabled": bool(pub.get("enabled")), "provider": pub.get("provider") if pub.get("provider") in PROVIDERS else DEFAULT_PROVIDER,
            "anthropic": {"api_key": a_key, "model": a_model},
            "gemini": {"api_key": g_key, "model": clean_gemini_model(pub.get("gemini_model"))},
            # v0.38.30: KI-Aufgabe in Home Assistant – kein eigener Schlüssel, nur der Zugang zu HA („api_key“ = eingerichtet)
            "homeassistant": {"api_key": "ha" if hc else "", "model": clean_entity(pub.get("ha_entity")), "ha": hc}}
    return use_provider(conf, conf["provider"])


def use_provider(conf: dict, provider: str) -> dict:
    """Kopie von conf mit provider/api_key/model des gewünschten Anbieters (für „Verbindung testen“ vor dem Speichern)."""
    provider = provider if provider in PROVIDERS else DEFAULT_PROVIDER
    out = dict(conf)
    sub = conf.get(provider) or {}
    out.update(provider=provider, api_key=sub.get("api_key", ""), model=sub.get("model", ""))
    return out


def clean_entity(v) -> str:
    s = str(v or "").strip().lower()
    return s if re.fullmatch(r"ai_task\.[a-z0-9_]{1,120}", s) else ""


def clean_gemini_model(v) -> str:
    """„models/gemini-2.5-flash“ -> „gemini-2.5-flash“; nur erlaubte Zeichen (der Name steht in der URL)."""
    s = str(v or "").strip()
    s = s[len("models/"):] if s.startswith("models/") else s
    return s[:80] if re.fullmatch(r"[A-Za-z0-9._-]+", s) else ""


def active(db) -> bool:
    c = load_config(db)
    return bool(c.get("enabled") and c.get("api_key"))


# ------------------------------------------------------------------ Bilder
def prepare_image(data: bytes) -> str:
    """Dreht nach EXIF, verkleinert auf max. 1568 px und liefert JPEG als Base64 (spart Kosten und Zeit)."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise VisionError(f"Bild kann nicht gelesen werden ({type(e).__name__}).", "image")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


# ------------------------------------------------------------------ Farbringe (eigene Prüfung)
COLORS = {"schwarz": 0, "braun": 1, "rot": 2, "orange": 3, "gelb": 4, "grün": 5, "gruen": 5, "blau": 6, "violett": 7, "lila": 7,
          "grau": 8, "weiß": 9, "weiss": 9, "gold": -1, "silber": -2}
TOLERANCE = {"braun": 1, "rot": 2, "grün": 0.5, "gruen": 0.5, "blau": 0.25, "violett": 0.1, "grau": 0.05, "gold": 5, "silber": 10}


def format_ohm(v: float) -> str:
    for div, suffix in ((1e6, "M"), (1e3, "k"), (1, "")):
        if v >= div:
            x = v / div
            s = f"{x:.3g}"
            return (s.replace(".", suffix) if "." in s and suffix else s + suffix) if suffix else s.replace(".", ",")
    return f"{v:g}".replace(".", ",")


def decode_bands(bands: list[str]) -> tuple[float, float | None] | None:
    """4 oder 5 Ringe -> (Ohm, Toleranz %)."""
    b = [str(x).strip().lower() for x in bands or [] if str(x).strip()]
    if len(b) not in (4, 5) or any(x not in COLORS for x in b):
        return None
    digits, mult, tol = (b[:2], b[2], b[3]) if len(b) == 4 else (b[:3], b[3], b[4])
    if any(COLORS[d] < 0 for d in digits):
        return None
    value = int("".join(str(COLORS[d]) for d in digits)) * (10 ** COLORS[mult])
    return float(value), TOLERANCE.get(tol)


# ------------------------------------------------------------------ Anfrage
def build_prompt(hint: str, categories: list[str], params: list[str]) -> str:
    cats = "\n".join(f"- {c}" for c in categories[:120])
    return f"""Du bist Experte für elektronische Bauteile (auch alte DDR-/Osteuropa-Typen) und Werkzeug.
Analysiere die Fotos eines Teils für eine Lagerverwaltung. Lies Aufdrucke, Farbringe, Gehäuseform und Beschriftungen.
Rate nicht: Was du nicht sicher erkennst, lässt du leer und stellst dazu eine kurze Rückfrage.
{('Hinweis des Benutzers: ' + hint) if hint else ''}

Antworte NUR mit einem JSON-Objekt:
{{
 "art": "bauteil|werkzeug|geraet|verbrauch|sonstiges",
 "typ": "z. B. Widerstand, Keramikkondensator, Elko, IC, Transistor, Diode, LED, Spannungsregler, Relais, Stecker",
 "name": "kurzer deutscher Artikelname, z. B. 'Widerstand 4,7 kΩ 0,25 W 1 %' oder 'NE555 Timer DIP-8'",
 "beschreibung": "1–2 Sätze",
 "kategorie": "passender Pfad aus der Liste unten (mit / getrennt) oder neuer Vorschlag",
 "hersteller": "", "mpn": "Hersteller-Teilenummer, nur wenn lesbar/eindeutig", "aufdruck": "gelesener Text wörtlich",
 "gehaeuse": "z. B. TO-92, TO-220, DIP-8, SOIC-8, 0805, axial, radial",
 "farbringe": ["nur bei Widerständen, von links, deutsche Farbnamen"],
 "parameter": [{{"name": "…", "wert": "…", "einheit": "…"}}],
 "herkunft": "DDR|UdSSR|West|… nur wenn erkennbar",
 "norm": "Normbezeichnung wörtlich, z. B. 'TGL 200-3796', 'GOST …', 'DIN …'",
 "typcode": "Typ-/Bestellcode des Herstellers wörtlich, z. B. '30.1-112' (Relais) oder 'KU 607'",
 "aufdruck_lesbar": true,
 "sicherheit": {{"typ": 0.0, "wert": 0.0, "mpn": 0.0, "gehaeuse": 0.0, "hersteller": 0.0}},
 "rueckfragen": ["was fehlt oder unsicher ist, als Frage an den Benutzer"],
 "suchbegriff": "beste Suchanfrage für Elektronik-Shops (MPN, sonst Wert + Gehäuse)"
}}
"aufdruck_lesbar": false, wenn auf den Fotos kein Aufdruck/keine Beschriftung scharf zu lesen ist.

Alte DDR-/Ostblock-Teile: „RFT“ (auch im Rautenlogo) ist der Hersteller(verbund) -> "hersteller": "RFT" (oder der genannte VEB-Betrieb).
„TGL …“ ist die DDR-Norm -> Feld "norm" und Parameter {{"name": "Norm", "wert": "TGL 200-3796"}}.
Typcodes wie „30.1-112“ -> Feld "typcode" und Parameter "Typ". Lies auch Datumscodes, Gütezeichen und Werte (z. B. „12V“, „6V=“).
Bei Relais als Parameter ausgeben, soweit lesbar: Spulenspannung (V, = für Gleichspannung), Spulenwiderstand (Ω), Kontakte
(z. B. „2 Wechsler“, „1 Schließer“), Schaltstrom/-spannung, Bauform (z. B. „Kleinrelais, Steckanschluss, Kappe“).
Auch ohne Hersteller-Nr. einen aussagekräftigen Namen bilden, z. B. „Relais RFT 30.1-112 12 V, 2 Wechsler“.

Parameter-Namen möglichst aus dieser Liste: {", ".join(params)}.
Werte ohne Einheit im Feld "wert" (z. B. "4,7k", "100n", "25"), Einheit separat (Ω, F, V, W, %, A, Hz).

Vorhandene Kategorien:
{cats}"""


def extract_json(text: str) -> dict:
    """JSON-Objekt aus der Antwort. Gemini liefert im JSON-Modus reines JSON (evtl. als Liste mit einem Objekt),
    Claude oft mit Text oder ```json drumherum – dann der Bereich von der ersten { bis zur letzten }."""
    try:
        data = json.loads((text or "").strip())
    except ValueError:
        data = None
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if isinstance(data, dict):
        return data
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise VisionError("Die KI hat kein verwertbares Ergebnis geliefert.")
    try:
        return json.loads(m.group(0))
    except ValueError:
        raise VisionError("Die KI-Antwort war nicht lesbar – bitte erneut versuchen.")


def api_message(r: httpx.Response) -> str:
    """Fehlermeldung der Anthropic-API im Klartext ({"error": {"type", "message"}}), sonst der Anfang der Antwort."""
    try:
        err = (r.json() or {}).get("error") or {}
        msg = str(err.get("message") or "").strip()
        typ = str(err.get("type") or "").strip()
        return f"{typ}: {msg}" if typ and msg else msg or typ
    except ValueError:
        return (r.text or "").strip()[:200]


def api_error(r: httpx.Response, model: str) -> VisionError:
    """HTTP-Fehler der API -> VisionError mit deutscher Erklärung und der Original-Meldung der API (v0.36.3)."""
    raw = api_message(r)
    low = raw.lower()
    kind = "other"
    if r.status_code == 401:
        text, kind = "API-Schlüssel ungültig.", "key"
    elif r.status_code == 403:
        text, kind = "Der API-Schlüssel hat keine Berechtigung dafür.", "key"
    elif "credit balance" in low or "billing" in low:
        text, kind = "Kein Guthaben auf dem Anthropic-Konto (console.anthropic.com › Billing).", "quota"
    elif r.status_code == 404 or "not_found" in low or ("model" in low and "not" in low and "found" in low):
        text, kind = f"Modell „{model}“ nicht gefunden – unter Verwaltung › Info-Provider ein anderes eintragen.", "model"
    elif r.status_code == 429:
        text, kind = "Anfragelimit erreicht – bitte gleich noch einmal versuchen.", "quota"
    elif r.status_code == 529 or "overloaded" in low:
        text, kind = "KI gerade ausgelastet – bitte gleich noch einmal versuchen.", "overloaded"
    else:
        text = f"KI-Fehler {r.status_code}."
        kind = "overloaded" if r.status_code in (500, 502, 503, 504) else "other"  # Serverpanne: einmal wiederholen
    return VisionError(f"{text} Meldung der API: {raw}"[:500] if raw else text, kind)


def gemini_message(r: httpx.Response) -> str:
    """Fehlermeldung der Gemini-API ({"error": {"code", "status", "message", "details": [{"reason"}]}}) im Klartext."""
    try:
        data = r.json()
        err = (data[0] if isinstance(data, list) and data else data or {}).get("error") or {}
        msg = str(err.get("message") or "").strip()
        status = str(err.get("status") or "").strip()
        reasons = [str(d.get("reason")) for d in err.get("details") or [] if isinstance(d, dict) and d.get("reason")]
        head = ", ".join(x for x in [status, *reasons] if x)
        return f"{head}: {msg}" if head and msg else msg or head
    except (ValueError, AttributeError):
        return (r.text or "").strip()[:200]


def gemini_error(r: httpx.Response, model: str) -> VisionError:
    """HTTP-Fehler der Gemini-API -> VisionError mit deutscher Erklärung (wie api_error für Anthropic)."""
    raw = gemini_message(r)
    low = raw.lower()
    kind = "other"
    if "api_key_invalid" in low or "api key not valid" in low or "api key expired" in low or r.status_code == 401:
        text, kind = "API-Schlüssel ungültig (Google AI Studio › Get API key).", "key"
    elif r.status_code == 429 or "resource_exhausted" in low or "quota" in low:
        text, kind = "Tageslimit der kostenlosen Stufe erreicht, später erneut versuchen.", "quota"
    elif r.status_code == 403:
        text, kind = "Der API-Schlüssel hat keine Berechtigung dafür (Schlüssel eingeschränkt oder Gemini-API im Projekt nicht aktiv).", "key"
    elif r.status_code == 404 or ("model" in low and "not found" in low):
        text, kind = f"Modell „{model}“ nicht gefunden – „Verbindung testen“ zeigt die verfügbaren Modelle.", "model"
    elif "location is not supported" in low:
        text = "Die Gemini-API ist von diesem Standort aus nicht verfügbar."
    elif r.status_code in (500, 502, 503, 504) or "overloaded" in low or "unavailable" in low:
        text, kind = "Gemini gerade überlastet – bitte gleich noch einmal versuchen.", "overloaded"
    elif r.status_code == 400 and "thinking" in low:
        text, kind = "Das Modell kennt die Denk-Einstellung nicht.", "thinking"
    else:
        text = f"KI-Fehler {r.status_code}."
    return VisionError(f"{text} Meldung der API: {raw}"[:500] if raw else text, kind)


def _open(timeout, second: bool = False) -> httpx.AsyncClient:
    """HTTP-Client der KI-Aufrufe. Zweiter Versuch (v0.38.30): nur IPv4 und zusätzlich die Zertifikate des Betriebssystems –
    hilft bei halb kaputtem IPv6 im Heimnetz und bei eigenen Stammzertifikaten."""
    if not second:
        return httpx.AsyncClient(timeout=timeout)
    import ssl

    import certifi

    ctx = ssl.create_default_context()
    ctx.load_verify_locations(certifi.where())
    return httpx.AsyncClient(timeout=timeout, transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0", verify=ctx))  # noqa: S104


async def _send(method: str, url: str, headers: dict, body: dict | None, timeout) -> httpx.Response:
    first: Exception | None = None
    for second in (False, True):
        try:
            async with _open(timeout, second) as client:
                return await client.request(method, url, json=body, headers=headers)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:  # Anfrage kam nie an: Wiederholen ist gefahrlos
            log.warning("KI: Verbindung zu %s fehlgeschlagen (%s, %s)%s", httpx.URL(url).host, type(e).__name__, _cause(e) or "unbekannt",
                        "" if second else " – neuer Versuch über IPv4")
            first = first or e
        except httpx.HTTPError as e:
            raise network_error(e) from e
    raise network_error(first) from first


async def _request(method: str, url: str, headers: dict, body: dict | None, client: httpx.AsyncClient | None,
                   on_error, model: str, timeout: float | httpx.Timeout = TIMEOUT) -> dict:
    """Gemeinsamer HTTP-Weg beider Backends: Netzfehler und HTTP-Fehler -> VisionError im Klartext (mit kind)."""
    if client is not None:
        try:
            r = await client.request(method, url, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise network_error(e) from e
    else:
        r = await _send(method, url, headers, body, timeout)
    if r.status_code >= 400:
        raise on_error(r, model)
    try:
        return r.json()
    except ValueError:
        raise VisionError("Die Antwort der KI war nicht lesbar.", "answer")


# ------------------------------------------------------------------ Backend: Anthropic Claude
async def _post(body: dict, conf: dict, client: httpx.AsyncClient | None = None) -> dict:
    headers = {"x-api-key": conf["api_key"], "anthropic-version": "2023-06-01", "content-type": "application/json"}
    return await _request("POST", API_URL, headers, body, client, api_error, body.get("model", ""))


async def _anthropic_ask(b64_images: list[str], prompt: str, conf: dict, client, max_tokens: int) -> str:
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in b64_images]
    content.append({"type": "text", "text": prompt})
    body = {"model": conf.get("model") or DEFAULT_MODEL, "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}]}
    data = await _post(body, conf, client)
    return "".join(part.get("text", "") for part in data.get("content", []) if part.get("type") == "text")


async def _anthropic_check(conf: dict, client) -> dict:
    model = conf.get("model") or DEFAULT_MODEL
    data = await _post({"model": model, "max_tokens": 5, "messages": [{"role": "user", "content": "Antworte nur mit: OK"}]}, conf, client)
    used = data.get("model") or model
    return {"ok": True, "model": used, "message": f"Verbindung OK – Modell {used} antwortet."}


# ------------------------------------------------------------------ Backend: Google Gemini (REST, generateContent)
def _gemini_headers(conf: dict) -> dict:
    # Schlüssel nur im Header, nie in der URL (sonst landet er in Logs und Proxys)
    return {"x-goog-api-key": conf["api_key"], "content-type": "application/json"}


def gemini_vision_models(data: dict) -> list[str]:
    """Modellliste der API -> Gemini-Modelle mit generateContent, die Bilder lesen (ohne Embedding/TTS/Bild-/Audio-Ausgabe)."""
    out = []
    for m in (data or {}).get("models") or []:
        name = clean_gemini_model(m.get("name"))
        if not name.startswith("gemini") or "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        if any(w in name.lower() for w in GEMINI_SKIP):
            continue
        out.append(name)
    return sorted(dict.fromkeys(out), key=_gemini_sort_key)


def _gemini_version(name: str) -> float:
    m = re.match(r"gemini-(\d+(?:\.\d+)?)", name)
    return float(m.group(1)) if m else 0.0


def _gemini_sort_key(name: str):
    """Reihenfolge der Auswahl: neueste Version zuerst, stabile vor Vorschau, Flash vor Pro, ohne Datumsanhang zuerst."""
    low = name.lower()
    return (-_gemini_version(low), any(w in low for w in ("preview", "exp")), "flash" not in low, "lite" in low,
            bool(re.search(r"-\d{3}$|-\d{2}-\d{2}", low)), len(low), low)


def default_gemini_model(models: list[str]) -> str:
    """Standard = aktuelles „flash“-Modell: stabil vor Vorschau, dann neueste Version, Flash vor Flash-Lite, „-latest“-Aliase zuletzt."""
    flash = [m for m in models if "flash" in m.lower()]
    if not flash:
        return models[0] if models else ""

    def key(n: str):
        low = n.lower()
        return (any(w in low for w in ("preview", "exp")), "latest" in low, -_gemini_version(low), "lite" in low,
                bool(re.search(r"-\d{3}$|-\d{2}-\d{2}", low)), len(low), low)
    return sorted(flash, key=key)[0]


async def gemini_models(conf: dict, client: httpx.AsyncClient | None = None) -> list[str]:
    """Alle Modelle mit Bildeingabe, die dieser Schlüssel nutzen darf (prüft dabei auch den Schlüssel)."""
    names: list[str] = []
    token = ""
    for _ in range(5):  # Seiten zu je 1000 Modellen – praktisch immer nur eine
        url = f"{GEMINI_BASE}/models?pageSize=1000" + (f"&pageToken={token}" if token else "")
        data = await _request("GET", url, _gemini_headers(conf), None, client, gemini_error, "", timeout=30)
        names += gemini_vision_models(data)
        token = str(data.get("nextPageToken") or "")
        if not re.fullmatch(r"[A-Za-z0-9._~-]+", token):
            break
    return sorted(dict.fromkeys(names), key=_gemini_sort_key)


_GEMINI_AUTO: dict[str, str] = {}  # Schlüssel-Hash -> automatisch gewähltes Modell (wenn keins eingestellt ist)


async def _gemini_model(conf: dict, client) -> str:
    model = clean_gemini_model(conf.get("model"))
    if model:
        return model
    import hashlib

    h = hashlib.sha256(conf["api_key"].encode()).hexdigest()
    if h not in _GEMINI_AUTO:
        try:
            _GEMINI_AUTO[h] = default_gemini_model(await gemini_models(conf, client)) or GEMINI_FALLBACK_MODEL
        except VisionError:
            return GEMINI_FALLBACK_MODEL
    return _GEMINI_AUTO[h]


def gemini_thinking(model: str) -> dict | None:
    """Denkzeit begrenzen (v0.38.6): Gemini 3 denkt ohne Vorgabe ausführlich („high“) – bei Fotos oft über eine Minute.
    Für das Ablesen eines Aufdrucks reicht „low“; Gemini 2.5 Flash bekommt ein kleines Budget. Andere Modelle: Vorgabe."""
    low = (model or "").lower()
    v = _gemini_version(low)
    if v >= 3:
        return {"thinkingLevel": "low"}
    if v >= 2.5 and "flash" in low:
        return {"thinkingBudget": 1024}
    return None


def gemini_sampling(model: str) -> bool:
    """Darf „temperature“ mit? Neue Modelle (ab 3.6, 3.5 Flash-Lite, „-latest“) wollen sie nicht mehr – wie in der
    Gemini-Integration von Home Assistant (v0.38.30)."""
    low = (model or "").lower()
    if low.startswith("gemini-3.5-flash-lite") or low.endswith("-latest"):
        return False
    m = re.match(r"gemini-(\d+)(?:\.(\d+))?", low)
    return not m or (int(m.group(1)), int(m.group(2) or 0)) < (3, 6)


def gemini_body(b64_images: list[str], prompt: str, max_tokens: int, json_mode: bool = True, model: str = "") -> dict:
    parts: list[dict] = [{"inline_data": {"mime_type": "image/jpeg", "data": b}} for b in b64_images]
    parts.append({"text": prompt})
    gen: dict = {"maxOutputTokens": max_tokens + GEMINI_THINKING_HEADROOM}
    if gemini_sampling(model):
        gen["temperature"] = 0.1
    if json_mode:
        gen["responseMimeType"] = "application/json"
    if thinking := gemini_thinking(model):
        gen["thinkingConfig"] = thinking
    return {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen}


def gemini_text(data: dict) -> str:
    """Antworttext aus generateContent (Gedanken-Teile ausgelassen); blockiert/abgeschnitten -> VisionError."""
    block = ((data or {}).get("promptFeedback") or {}).get("blockReason")
    if block:
        raise VisionError(f"Google hat die Anfrage abgelehnt ({block}).")
    cands = (data or {}).get("candidates") or []
    if not cands:
        raise VisionError("Die KI hat kein verwertbares Ergebnis geliefert.", "answer")
    cand = cands[0] or {}
    text = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or [])
                   if isinstance(p, dict) and not p.get("thought"))
    reason = str(cand.get("finishReason") or "")
    if not text.strip():
        if reason == "MAX_TOKENS":
            raise VisionError("Die Antwort der KI wurde abgeschnitten – bitte erneut versuchen oder ein anderes Modell wählen.")
        if reason and reason not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
            raise VisionError(f"Google hat die Antwort zurückgehalten ({reason}).")
        raise VisionError("Die KI hat kein verwertbares Ergebnis geliefert.")
    return text


async def _gemini_generate(conf: dict, model: str, body: dict, client) -> dict:
    url = f"{GEMINI_BASE}/models/{model}:generateContent"
    return await _request("POST", url, _gemini_headers(conf), body, client, gemini_error, model)


async def _gemini_ask(b64_images: list[str], prompt: str, conf: dict, client, max_tokens: int) -> str:
    model = await _gemini_model(conf, client)
    body = gemini_body(b64_images, prompt, max_tokens, model=model)
    try:
        data = await _gemini_generate(conf, model, body, client)
    except VisionError as e:
        extra = {"thinkingConfig", "temperature"} & set(body["generationConfig"])
        if e.kind not in ("thinking", "other") or not extra or (e.kind == "other" and "400" not in str(e)):
            raise
        for k in extra:  # Modell kennt eine der Einstellungen nicht -> ohne
            body["generationConfig"].pop(k)
        data = await _gemini_generate(conf, model, body, client)
    return gemini_text(data)


async def _gemini_check(conf: dict, client) -> dict:
    """Modellliste abrufen (prüft den Schlüssel), Modell wählen (eingestelltes, sonst aktuelles Flash) und einmal kurz
    aufrufen (prüft Modell und Kontingent)."""
    models = await gemini_models(conf, client)
    default = default_gemini_model(models)
    model = clean_gemini_model(conf.get("model")) or default or GEMINI_FALLBACK_MODEL
    # v0.38.30: derselbe Weg wie echte Anfragen (Denkzeit, JSON …) – vorher war der Test grün, obwohl echte Aufrufe scheiterten
    await _gemini_ask([], 'Antworte nur mit dem JSON-Objekt {"ok": true}', {**conf, "model": model}, client, 64)
    hint = "" if not models or model in models else " (nicht in der Modellliste, funktioniert aber)"
    return {"ok": True, "provider": "gemini", "model": model, "models": models, "default": default,
            "message": f"Verbindung OK – Modell {model} antwortet{hint}. {len(models)} Modelle mit Bildeingabe verfügbar."}


# ------------------------------------------------------------------ Backend: Home Assistant (ai_task, v0.38.30)
def _ha_error(e) -> VisionError:
    low = str(e).lower()
    if e.kind == "failed" and ("quota" in low or "429" in low or "resource_exhausted" in low):
        return VisionError(f"Kontingent der KI in Home Assistant erschöpft. {e}", "quota")
    return VisionError(str(e), {"timeout": "timeout", "offline": "offline", "config": "key", "auth": "key"}.get(e.kind, "other"))


async def _ha_entity(conf: dict) -> str:
    """Gewählte KI-Aufgabe; ohne Wahl die einzige bzw. erste vorhandene."""
    from . import ha

    if conf.get("model"):
        return conf["model"]
    rows = sorted(s["entity_id"] for s in await ha.states(conf["homeassistant"]["ha"], "ai_task"))
    if not rows:
        raise VisionError("In Home Assistant ist keine KI-Aufgabe (ai_task) eingerichtet – dort z. B. die Integration „Google Gemini“ hinzufügen.", "model")
    return rows[0]


async def _ha_ask(b64_images: list[str], prompt: str, conf: dict, client, max_tokens: int) -> str:
    """Derselbe Weg wie im Rezeptbuch: ai_task.generate_data. Fotos liegen dafür kurz im Medienordner von Home Assistant."""
    from uuid import uuid4

    from . import ha

    c = (conf.get("homeassistant") or {}).get("ha")
    if not c:
        raise VisionError("Keine Verbindung zu Home Assistant eingerichtet.", "key")
    media: list[str] = []
    try:
        data = {"task_name": "DaLiegt’s", "instructions": prompt, "entity_id": await _ha_entity(conf)}
        for b in b64_images:
            up = await ha.request(c, "POST", "/media_source/local_source/upload", data={"media_content_id": "media-source://media_source/local/."},
                                  files={"file": (f"daliegts-{uuid4().hex}.jpg", base64.b64decode(b), "image/jpeg")})
            media.append(up["media_content_id"])
        if media:
            data["attachments"] = [{"media_content_id": m, "media_content_type": "image/jpeg"} for m in media]
        out = (await ha.call(c, "ai_task", "generate_data", data, response=True, timeout=100)).get("data")
    except ha.HaError as e:
        raise _ha_error(e) from e
    finally:
        for m in media:
            try:
                await ha.ws_command(c, {"type": "media_source/local_source/remove", "media_content_id": m})
            except ha.HaError as e:
                log.warning("KI: Foto-Kopie in Home Assistant nicht gelöscht: %s", e)
    text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False) if out else ""
    if not text.strip():
        raise VisionError("Die KI hat kein verwertbares Ergebnis geliefert.", "answer")
    return text


async def _ha_check(conf: dict, client) -> dict:
    from . import ha

    try:
        rows = sorted(s["entity_id"] for s in await ha.states(conf["homeassistant"]["ha"], "ai_task"))
        entity = await _ha_entity(conf)
    except ha.HaError as e:
        raise _ha_error(e) from e
    await _ha_ask([], "Antworte nur mit: OK", {**conf, "model": entity}, client, 20)
    return {"ok": True, "provider": "homeassistant", "model": entity, "models": rows, "default": rows[0] if rows else "",
            "message": f"Verbindung OK – {entity} antwortet."}


BACKENDS = {"anthropic": (_anthropic_ask, _anthropic_check), "gemini": (_gemini_ask, _gemini_check), "homeassistant": (_ha_ask, _ha_check)}


def _backend(conf: dict):
    return BACKENDS.get(conf.get("provider") or DEFAULT_PROVIDER, BACKENDS[DEFAULT_PROVIDER])


async def check(conf: dict, client: httpx.AsyncClient | None = None) -> dict:
    """„Verbindung testen“ (v0.36.3): ein winziger Text-Aufruf (ohne Bild) prüft Schlüssel, Modell und Guthaben/Kontingent.
    Liefert {"ok": True, "model", "message"} – bei Gemini zusätzlich "provider", "models" (mit Bildeingabe) und "default";
    Fehler als VisionError mit der Meldung der API."""
    if not conf.get("api_key"):
        raise VisionError("Keine Verbindung zu Home Assistant eingerichtet." if conf.get("provider") == "homeassistant" else "Kein API-Schlüssel hinterlegt.", "key")
    return await _backend(conf)[1](conf, client)


async def ask(images: list[bytes], prompt: str, conf: dict, client: httpx.AsyncClient | None = None, max_tokens: int = 1500,
              max_images: int = 3, progress=None, retry_wait: float = 2.0) -> str:
    """Ein Aufruf an die Bilderkennung (Bilder + Text) – gemeinsamer Weg für Bauteil- und Plattenerkennung (v0.36),
    beim in conf gewählten Anbieter (v0.37). Liefert den Antworttext; Fehler als VisionError mit verständlicher Meldung.
    v0.38.6: bei Zeitüberschreitung oder Überlastung (503/529) einmal automatisch wiederholen; progress(text) meldet den Stand."""
    if not conf.get("api_key"):
        raise VisionError("Kein API-Schlüssel für die Bilderkennung hinterlegt (Verwaltung › Info-Provider).", "key")
    if not images:
        raise VisionError("Bitte mindestens ein Foto aufnehmen.", "image")
    say = progress or (lambda text: None)
    say("Foto wird verkleinert …")
    b64 = [prepare_image(b) for b in images[:max_images]]
    name = PROVIDERS.get(conf.get("provider") or DEFAULT_PROVIDER, "KI")
    for attempt in (1, 2):
        say(f"{name} liest das Foto …" if attempt == 1 else f"{name} war zu langsam – zweiter Versuch …")
        try:
            return await _backend(conf)[0](b64, prompt, conf, client, max_tokens)
        except VisionError as e:
            if attempt == 2 or e.kind not in RETRY_KINDS:
                if attempt == 2:
                    e.args = (str(e) + " Auch der automatische zweite Versuch kam nicht durch – bitte gleich „Nochmal versuchen“.",)
                raise
            if retry_wait:
                import asyncio

                await asyncio.sleep(retry_wait)
    raise AssertionError("unreachable")


async def ask_text(prompt: str, conf: dict, client: httpx.AsyncClient | None = None, max_tokens: int = 800) -> str:
    """v0.38.11: reine Textanfrage (ohne Foto) beim gewählten Anbieter – z. B. für die Wertschätzung."""
    if not conf.get("api_key"):
        raise VisionError("Kein API-Schlüssel für die KI hinterlegt (Verwaltung › Info-Provider).", "key")
    return await _backend(conf)[0]([], prompt, conf, client, max_tokens)


async def analyze(images: list[bytes], conf: dict, hint: str = "", categories: list[str] | None = None, params: list[str] | None = None,
                  client: httpx.AsyncClient | None = None, progress=None, retry_wait: float = 2.0) -> dict:
    text = await ask(images, build_prompt(hint, categories or [], params or []), conf, client, progress=progress, retry_wait=retry_wait)
    return normalize_result(extract_json(text))


def confidence(v) -> float | None:
    """Sicherheitswert der KI -> 0–1. Akzeptiert Zahlen und Texte („0,9“, „90 %“); Prozentangaben (> 1) werden umgerechnet."""
    if isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = v.strip().rstrip("%").strip().replace(",", ".")
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:  # NaN
        return None
    if 1.0 < x <= 100.0:
        x /= 100
    return min(1.0, max(0.0, x))


def normalize_result(d: dict) -> dict:
    """Ergänzt/prüft den KI-Vorschlag: Farbringe selbst dekodieren, Sicherheit und Rückfragen vereinheitlichen."""
    out = {
        "art": str(d.get("art") or "bauteil").lower(), "typ": str(d.get("typ") or ""), "name": str(d.get("name") or "").strip(),
        "beschreibung": str(d.get("beschreibung") or ""), "kategorie": str(d.get("kategorie") or ""), "hersteller": str(d.get("hersteller") or ""),
        "mpn": str(d.get("mpn") or "").strip(), "aufdruck": str(d.get("aufdruck") or ""), "gehaeuse": str(d.get("gehaeuse") or ""),
        "farbringe": [str(x) for x in (d.get("farbringe") or []) if x], "herkunft": str(d.get("herkunft") or ""),
        "parameter": [p for p in (d.get("parameter") or []) if isinstance(p, dict) and p.get("name") and str(p.get("wert", "")).strip()],
        "sicherheit": {k: c for k, c in ((str(k), confidence(v)) for k, v in (d.get("sicherheit") or {}).items()
                                          if isinstance(d.get("sicherheit"), dict)) if c is not None},
        "rueckfragen": [str(q) for q in (d.get("rueckfragen") or []) if q][:6], "suchbegriff": str(d.get("suchbegriff") or ""),
        "hinweise": [], "norm": str(d.get("norm") or "").strip(), "typcode": str(d.get("typcode") or "").strip(),
        "unreadable": d.get("aufdruck_lesbar") is False or str(d.get("aufdruck_lesbar")).lower() in ("false", "nein", "0"),
    }
    if out["art"] not in ("bauteil", "werkzeug", "geraet", "verbrauch", "sonstiges", "filament"):
        out["art"] = "bauteil"
    # v0.38.6: Norm (z. B. TGL) und Typcode als Parameter, falls die KI sie nur in den eigenen Feldern nennt
    have = {str(p["name"]).strip().lower() for p in out["parameter"]}
    if out["norm"] and "norm" not in have:
        out["parameter"].append({"name": "Norm", "wert": out["norm"], "einheit": ""})
    if out["typcode"] and not have & {"typ", "typcode", "typenbezeichnung"}:
        out["parameter"].insert(0, {"name": "Typ", "wert": out["typcode"], "einheit": ""})
    if not out["herkunft"] and (out["norm"].upper().startswith("TGL") or out["hersteller"].upper().startswith(("RFT", "VEB"))):
        out["herkunft"] = "DDR"
    dec = decode_bands(out["farbringe"])
    if dec:
        ohm, tol = dec
        wert = format_ohm(ohm)
        existing = next((p for p in out["parameter"] if p["name"].lower() == "widerstand"), None)
        if existing is None:
            out["parameter"].insert(0, {"name": "Widerstand", "wert": wert, "einheit": "Ω"})
        elif not _same_value(existing.get("wert"), ohm):
            out["hinweise"].append(f"Farbringe ergeben {wert} Ω, die KI schrieb {existing.get('wert')} – bitte prüfen.")
            out["sicherheit"]["wert"] = min(out["sicherheit"].get("wert", 0.5), 0.4)
        if tol is not None and not any(p["name"].lower() == "toleranz" for p in out["parameter"]):
            out["parameter"].append({"name": "Toleranz", "wert": f"{tol:g}".replace(".", ","), "einheit": "%"})
    # Feld mit Inhalt, aber ohne Sicherheitsangabe (manche Modelle lassen sie weg) -> als unsicher behandeln (v0.37)
    filled = {"typ": out["typ"], "wert": out["parameter"], "mpn": out["mpn"], "gehaeuse": out["gehaeuse"], "hersteller": out["hersteller"]}
    for k, v in filled.items():
        if v and k not in out["sicherheit"]:
            out["sicherheit"][k] = 0.0
    if not out["name"]:
        out["name"] = " ".join(x for x in (out["typ"], out["hersteller"] if out["typcode"] else "", out["mpn"] or out["typcode"] or out["aufdruck"][:30])
                               if x) or "Unbekanntes Teil"
    if not out["beschreibung"] and (out["norm"] or out["typcode"]):
        out["beschreibung"] = ", ".join(x for x in (out["typ"], out["hersteller"], out["typcode"], out["norm"]) if x)
    if out["unreadable"]:
        out["hinweise"].insert(0, "Kein Aufdruck lesbar – bitte die Seite mit dem Aufdruck scharf fotografieren.")
    old_part = out["herkunft"].upper() in ("DDR", "UDSSR") or bool(out["norm"])
    if (not out["mpn"] and out["art"] == "bauteil" and not old_part and not out["unreadable"]
            and not any(p["name"].lower() in ("widerstand", "kapazität") for p in out["parameter"])):
        out["rueckfragen"].append("Welche Hersteller-Nr. steht auf dem Teil oder der Verpackung?")
    out["suchbegriff"] = out["suchbegriff"] or out["mpn"] or " ".join(x for x in (out["hersteller"], out["typcode"]) if x and out["typcode"]) or " ".join(
        [str(p.get("wert", "")) + str(p.get("einheit", "")) for p in out["parameter"][:2]] + [out["gehaeuse"]]).strip()
    return out


def _same_value(text, ohm: float) -> bool:
    from .params import parse_value

    v = parse_value(str(text or "").replace("Ω", "").replace("Ohm", "").strip())
    return v is not None and abs(v - ohm) <= ohm * 0.001


def unsure_fields(result: dict, threshold: float = 0.6) -> set[str]:
    return {k for k, v in (result.get("sicherheit") or {}).items() if v < threshold}
