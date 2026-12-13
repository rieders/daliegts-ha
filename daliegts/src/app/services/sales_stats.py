"""Discogs-Verkaufsstatistik aus kopiertem Text lesen (v0.37.5).

Discogs zeigt auf der Release-Seite die Statistik der letzten Verkäufe („Zuletzt verkauft / Niedrig / Durchschnitt /
Hoch“ bzw. „Last Sold / Low / Median / High“). Die API gibt sie nicht heraus, und automatisches Auslesen der Seite
verbieten die Nutzungsbedingungen – deshalb kopiert man den Block selbst und fügt ihn ein. Hier wird nur dieser Text
gelesen; nichts wird abgerufen.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from itertools import pairwise

CURRENCIES = {"€": "EUR", "EUR": "EUR", "$": "USD", "US$": "USD", "USD": "USD", "£": "GBP", "GBP": "GBP", "CHF": "CHF",
              "A$": "AUD", "AUD": "AUD", "CA$": "CAD", "CAD": "CAD", "¥": "JPY", "JPY": "JPY", "SEK": "SEK", "DKK": "DKK",
              "NOK": "NOK", "PLN": "PLN"}
KNOWN = ("EUR", "USD", "GBP", "CHF", "AUD", "CAD", "JPY", "SEK", "DKK", "NOK", "PLN")

LABELS = {
    "last_sold": r"zuletzt\s+verkauft|last\s+sold",
    "low": r"niedrig(?:ster)?|low(?:est)?|min(?:imum)?",
    "median": r"durchschnitt(?:lich)?|median|mittel(?:wert)?|average|avg",
    "high": r"hoch|h[öo]chster|high(?:est)?|max(?:imum)?",
}
_LABEL_RE = re.compile("|".join(f"(?P<{k}>\\b(?:{v}))" for k, v in LABELS.items()), re.IGNORECASE)
_CUR = r"US\$|A\$|CA\$|€|\$|£|¥|EUR|USD|GBP|CHF|AUD|CAD|JPY|SEK|DKK|NOK|PLN"
_MONEY_RE = re.compile(rf"(?P<pre>{_CUR})?\s*(?P<num>\d[\d.,'   ]*\d|\d)\s*(?P<post>{_CUR})?", re.IGNORECASE)

MONTHS = {  # deutsch/englisch, kurz/lang -> Monat
    "jan": 1, "januar": 1, "january": 1, "jän": 1, "jänner": 1, "feb": 2, "februar": 2, "february": 2, "mar": 3, "mär": 3,
    "märz": 3, "march": 3, "maerz": 3, "apr": 4, "april": 4, "may": 5, "mai": 5, "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "okt": 10,
    "oktober": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "dez": 12, "dezember": 12, "december": 12,
}


class SalesParseError(ValueError):
    """Text nicht als Verkaufsstatistik erkannt."""


def parse_number(raw: str) -> float:
    """„20,45“ „20.45“ „1.234,56“ „1,234.56“ „1.234“ (Tausenderpunkt) „1 234,5“ -> float."""
    s = re.sub(r"[\s  ']", "", raw)
    if "," in s and "." in s:  # das letzte Zeichen ist das Dezimaltrennzeichen
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] not in ("", "0")):  # 1.234 / 1,234 / 1.234.567: Tausender
            s = s.replace(sep, "")
        else:
            s = s.replace(sep, ".")
    try:
        return float(s)
    except ValueError as e:
        raise SalesParseError(f"„{raw.strip()}“ ist kein Betrag.") from e


def parse_date(raw: str) -> date | None:
    """Gängige Formate: „Oct 25, 2025“, „25. Okt. 2025“, „25 October 2025“, „25.10.2025“, „2025-10-25“, „10/25/2025“."""
    t = raw.strip().strip(".,;").lower()
    if not t or re.match(r"^(never|nie|noch nie|-+|–)$", t):
        return None
    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t):
        y, mo, d = map(int, m.groups())
    elif m := re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", t):
        d, mo, y = map(int, m.groups())
    elif m := re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", t):  # Discogs (englisch): Monat/Tag/Jahr
        mo, d, y = map(int, m.groups())
    elif m := re.search(r"([a-zäö]+)\.?\s+(\d{1,2}),?\s+(\d{4})", t):  # Oct 25, 2025
        mo, d, y = MONTHS.get(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := re.search(r"(\d{1,2})\.?\s+([a-zäö]+)\.?,?\s+(\d{4})", t):  # 25. Okt. 2025 / 25 October 2025
        d, mo, y = int(m.group(1)), MONTHS.get(m.group(2)), int(m.group(3))
    else:
        raise SalesParseError(f"Datum „{raw.strip()}“ nicht erkannt.")
    if not mo:
        raise SalesParseError(f"Monat in „{raw.strip()}“ nicht erkannt.")
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError as e:
        raise SalesParseError(f"Datum „{raw.strip()}“ ist ungültig.") from e


def _currency(tok: str | None) -> str | None:
    return CURRENCIES.get((tok or "").upper()) or CURRENCIES.get(tok or "") if tok else None


def parse(text: str) -> dict:
    """Text -> {low, median, high, currency, last_sold}. Wirft SalesParseError mit verständlicher Meldung; mindestens
    einer der drei Beträge muss erkannt werden."""
    text = (text or "").replace(" ", " ").replace(" ", " ")
    if not text.strip():
        raise SalesParseError("Nichts eingefügt. Den Block „Zuletzt verkauft … Niedrig … Durchschnitt … Hoch …“ von der "
                              "Discogs-Release-Seite kopieren und hier einfügen.")
    hits = [(m.start(), m.end(), m.lastgroup) for m in _LABEL_RE.finditer(text)]
    out: dict = {"low": None, "median": None, "high": None, "currency": None, "last_sold": None}
    currencies = set()
    for i, (_s, e, key) in enumerate(hits):
        seg = text[e: hits[i + 1][0] if i + 1 < len(hits) else len(text)].lstrip(" :：\t\r\n-–")
        if key == "last_sold":
            out["last_sold"] = parse_date(seg.splitlines()[0] if seg.strip() else "")
            continue
        m = _MONEY_RE.search(seg)
        if not m or out[key] is not None:
            continue
        out[key] = round(parse_number(m.group("num")), 2)
        cur = _currency(m.group("pre")) or _currency(m.group("post"))
        if cur:
            currencies.add(cur)
    if all(out[k] is None for k in ("low", "median", "high")):
        raise SalesParseError("Keine Werte erkannt. Erwartet wird z. B. „Niedrig: 20,45 € Durchschnitt: 22,39 € Hoch: 24,31 €“ "
                              "(oder englisch „Low / Median / High“). Sonst die Werte unten von Hand eintragen.")
    if len(currencies) > 1:
        raise SalesParseError(f"Unterschiedliche Währungen erkannt ({', '.join(sorted(currencies))}).")
    out["currency"] = currencies.pop() if currencies else None
    check(out)
    return out


def check(v: dict) -> None:
    """Plausibel? Beträge ≥ 0, Niedrig ≤ Durchschnitt ≤ Hoch (soweit vorhanden)."""
    vals = [(k, v.get(k)) for k in ("low", "median", "high") if v.get(k) is not None]
    for k, x in vals:
        if x < 0:
            raise SalesParseError(f"{NAMES[k]} darf nicht negativ sein.")
    for (k1, a), (k2, b) in pairwise(vals):
        if a > b:
            raise SalesParseError(f"{NAMES[k1]} ({a:g}) ist größer als {NAMES[k2]} ({b:g}).")


NAMES = {"low": "Niedrig", "median": "Durchschnitt", "high": "Hoch"}


def clean_input(low, median, high, currency, last_sold) -> dict:
    """Werte aus den Feldern (Text oder Zahl) prüfen -> wie parse(). Leere Felder = None."""
    def num(x):
        if x is None or str(x).strip() == "":
            return None
        return round(parse_number(str(x)), 2) if isinstance(x, str) else round(float(x), 2)

    out = {"low": num(low), "median": num(median), "high": num(high)}
    if all(x is None for x in out.values()):
        raise SalesParseError("Mindestens einen Wert eintragen (Niedrig, Durchschnitt oder Hoch).")
    cur = (str(currency or "EUR").strip().upper() or "EUR")
    cur = CURRENCIES.get(cur, cur)
    if not re.fullmatch(r"[A-Z]{3}", cur):
        raise SalesParseError(f"Währung „{currency}“ nicht erkannt (z. B. EUR, USD, GBP).")
    out["currency"] = cur
    if isinstance(last_sold, date):
        out["last_sold"] = last_sold
    elif last_sold and str(last_sold).strip():
        out["last_sold"] = parse_date(str(last_sold))
    else:
        out["last_sold"] = None
    check(out)
    return out


def as_json(v: dict) -> dict:
    return {**v, "last_sold": v["last_sold"].isoformat() if v.get("last_sold") else None}


def stamp() -> datetime:
    return datetime.now().replace(microsecond=0)
