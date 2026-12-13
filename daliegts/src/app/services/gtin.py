"""Gültige Barcodes für Tonträger und Bücher (v0.37.1): EAN-8, UPC-A oder EAN-13 mit korrekter Prüfziffer.

Discogs liefert in der Suche alle Kennungen einer Pressung (Barcode, Matrix, Label-Code „LC 0192“, „GEMA“ …) in
einer Liste. Daraus wurden früher kurze Ziffernfolgen als „Barcode“ gespeichert und im Dublettenvergleich benutzt.
Ab v0.37.1 wird nur noch übernommen, gespeichert und verglichen, was diese Prüfung besteht.
"""
from __future__ import annotations

import re

VALID_LENGTHS = (8, 12, 13)  # EAN-8, UPC-A, EAN-13
ADDON_CORE = {15: 13, 17: 12, 18: 13}  # EAN-13+2, UPC-A+5, EAN-13+5 -> Länge des eigentlichen Codes
_SEPARATED_DIGITS = re.compile(r"[0-9][0-9 \-.]*")


def check_digit_ok(d: str) -> bool:
    """Prüfziffer nach GS1 (Gewichte 3/1 von rechts) – gilt für EAN-8, UPC-A und EAN-13 gleich."""
    if not d.isdigit() or len(d) < 2:
        return False
    s = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(d[:-1])))
    return (10 - s % 10) % 10 == int(d[-1])


def is_valid(code: str | None) -> bool:
    """Genau 8, 12 oder 13 Ziffern (ohne Trennzeichen) mit korrekter Prüfziffer – für gespeicherte Codes."""
    d = code or ""
    return d.isdigit() and len(d) in VALID_LENGTHS and check_digit_ok(d)


def clean(raw: str | None) -> str:
    """Barcode aus einer Angabe: nur Ziffern mit Leerzeichen/Bindestrichen/Punkten („4 006381 333931“) werden zu
    Ziffern; alles mit Buchstaben („LC 0192“, „SD 8236 A“, „GEMA“) bleibt leer. Gültig oder „“."""
    s = (raw or "").strip()
    if not _SEPARATED_DIGITS.fullmatch(s):
        return ""
    d = re.sub(r"[^0-9]", "", s)
    return d if is_valid(d) else ""


def first_valid(values) -> str:
    """Erster gültiger Barcode einer Liste (Discogs: „barcode“ enthält alle Kennungen der Pressung)."""
    for v in values if isinstance(values, (list, tuple)) else [values]:
        d = clean(str(v or ""))
        if d:
            return d
    return ""


def storage_forms(digits: str | None) -> list[str]:
    """Gültige Schreibweisen eines gescannten Codes zum Speichern/Vergleichen: Zusatzcode (2/5 Stellen) ab,
    11-stelliger UPC-A ohne führende 0 und GTIN-14 mit führender 0 auf 12/13 Stellen, UPC-A und EAN-13 als Paar.
    Ungültiges -> []."""
    d = re.sub(r"[^0-9]", "", digits or "")
    if not d:
        return []
    core = d[:ADDON_CORE[len(d)]] if len(d) in ADDON_CORE else d
    upc_first = len(core) <= 12
    if 11 <= len(core) <= 14:
        g = core.zfill(14)
        if g[0] != "0":  # echte GTIN-14 (Umkarton) – kein Artikel-Barcode
            return []
        core = g[1:]  # 13 Stellen
    out = [core]
    if len(core) == 13 and core.startswith("0"):
        out = [core[1:], core] if upc_first else [core, core[1:]]  # wie gescannt zuerst
    elif len(core) == 12:
        out.append("0" + core)
    return [c for c in dict.fromkeys(out) if is_valid(c)]


def pretty(code: str) -> str:
    """Wie unter dem Strichcode gedruckt: „4 006381 333931“, „0 75678 16422 4“, „9638 5074“."""
    if not is_valid(code):
        return code
    if len(code) == 13:
        return f"{code[0]} {code[1:7]} {code[7:]}"
    if len(code) == 12:
        return f"{code[0]} {code[1:6]} {code[6:11]} {code[11]}"
    return f"{code[:4]} {code[4:]}"
