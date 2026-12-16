"""Suche ohne Hersteller-Nr. (v0.38.5): Wert, Bauform, Typ, Leistung/Spannung/Toleranz aus Artikelname, Beschreibung, Parametern
oder Shop-Titel erkennen, daraus einen Suchbegriff bauen und Shop-Treffer als „gleichwertig“ bewerten.

Treffer ohne exakte Nummer sind NIE sicher – sie werden nur als Entscheidung (bis zu 3 Vorschläge je Shop) angeboten.
Beispiele: „1/4W 12K“ -> Widerstand 12 kΩ, 0207, 250 mW · „KEM C0G1206 22P“ -> Kerko 22 pF, 1206, C0G ·
„RAD 220/25“ -> Elko 220 µF 25 V · „100nF 0603“ -> Kerko 100 nF 0603 · „1KOhm 1206“ -> Widerstand 1 kΩ 1206.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

KINDS = {"widerstand": "Widerstand", "kerko": "Keramikkondensator", "elko": "Elko", "folie": "Folienkondensator", "led": "LED"}
PACKAGES = r"(0201|0402|0603|0805|1206|1210|1812|2010|2512|0204|0207|0309|0411|0414|0617|SOT-?23|SOD-?\d{2,3}|TO-?92|TO-?220|DO-?35|DO-?41|MiniMELF|MELF)"
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3}


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _fmt(v: float) -> str:
    return f"{v:.3g}".replace(".", ",") if v < 1000 else f"{v:.0f}"


def fmt_ohm(v: float) -> str:
    for div, unit in ((1e6, "MOhm"), (1e3, "kOhm"), (1, "Ohm")):
        if v >= div:
            return f"{_fmt(v / div)} {unit}"
    return f"{_fmt(v)} Ohm"


def fmt_farad(v: float) -> str:
    for div, unit in ((1e-6, "µF"), (1e-9, "nF"), (1e-12, "pF")):
        if v >= div * 0.999:
            return f"{_fmt(v / div)} {unit}"
    return f"{_fmt(v / 1e-12)} pF"


def ohms_in(text: str) -> list[float]:
    """Widerstandswerte: „12 kOhm“, „12K“, „2,2K“, „4k7“, „1KOhm“, „100R“, „470 Ω“, „1,5 MOhm“."""
    out = []
    for m in re.finditer(r"(?<![\w.,/])(\d+)([kKMR])(\d+)(?![\w.,])", text):  # 4k7, 2R2
        mult = {"k": 1e3, "K": 1e3, "M": 1e6, "R": 1}[m.group(2)]
        out.append(_num(f"{m.group(1)}.{m.group(3)}") * mult)
    for m in re.finditer(r"(?<![\w.,/])(\d+(?:[.,]\d+)?)\s*(?:(k|K|M|m)\s*(?:Ohm|ohm|OHM|Ω)?|(R)|(?:Ohm|ohm|OHM|Ω))(?![a-zA-Z0-9])", text):
        unit = m.group(2) or ""
        if unit == "m":
            if not re.search(r"ohm|Ω", m.group(0), re.IGNORECASE):
                continue  # „5 m“ (Länge) ist kein Widerstand
            mult = 1e-3  # Milliohm (Shunt)
        else:
            mult = {"k": 1e3, "K": 1e3, "M": 1e6}.get(unit, 1)
        out.append(_num(m.group(1)) * mult)
    return out


def farads_in(text: str) -> list[float]:
    """Kapazitäten: „22P“, „22pF“, „100nF“, „100N“, „220µF“, „4,7µ“, „1u“, Elko-Kurzform „220/25“ (µF/V)."""
    out = []
    for m in re.finditer(r"(?<![\w.,/])(\d+(?:[.,]\d+)?)\s*([pPnNuUµμ])\s*(?:F|f)?(?![a-zA-Z0-9])", text):
        out.append(_num(m.group(1)) * _PREFIX[m.group(2).lower()])
    for m in re.finditer(r"(?<![\w.,])(\d+)([pnuµ])(\d+)(?![\w])", text):  # 4u7, 2n2
        out.append(_num(f"{m.group(1)}.{m.group(3)}") * _PREFIX[m.group(2)])
    return out


@dataclass
class PartSpec:
    kind: str = ""
    value: float | None = None
    package: str = ""
    power_mw: float | None = None
    voltage: float | None = None
    tolerance: float | None = None
    dielectric: str = ""
    color: str = ""
    sources: list = field(default_factory=list)

    @property
    def value_text(self) -> str:
        if self.value is None:
            return ""
        return fmt_ohm(self.value) if self.kind == "widerstand" else fmt_farad(self.value) if self.kind in ("kerko", "elko", "folie") else ""

    @property
    def usable(self) -> bool:
        """Reicht es für eine Suche? Wert + (Bauform oder Spannung) bzw. LED mit Größe/Farbe."""
        if self.kind == "led":
            return bool(self.package or self.color)
        return self.kind in ("widerstand", "kerko", "elko", "folie") and self.value is not None and bool(self.package or self.voltage or self.power_mw)

    def query(self) -> str:
        if self.kind == "led":
            return " ".join(x for x in ("LED", self.package, self.color) if x)
        parts = [KINDS.get(self.kind, ""), self.value_text]
        if self.kind == "elko" and self.voltage:
            parts.append(f"{self.voltage:g} V")
        if self.package:
            parts.append(self.package)
        return " ".join(p for p in parts if p)

    def describe(self) -> str:
        bits = [KINDS.get(self.kind, self.kind), self.value_text, self.package]
        if self.power_mw:
            bits.append(f"{self.power_mw:g} mW")
        if self.voltage:
            bits.append(f"{self.voltage:g} V")
        if self.tolerance:
            bits.append(f"{self.tolerance:g} %")
        if self.dielectric:
            bits.append(self.dielectric)
        if self.color:
            bits.append(self.color)
        return ", ".join(b for b in bits if b)


COLORS = {"rot": "rot", "rt": "rot", "red": "rot", "grün": "grün", "gn": "grün", "gruen": "grün", "green": "grün", "blau": "blau", "bl": "blau",
          "blue": "blau", "gelb": "gelb", "ge": "gelb", "yellow": "gelb", "weiß": "weiß", "ws": "weiß", "weiss": "weiß", "white": "weiß",
          "orange": "orange", "or": "orange", "rgb": "RGB"}


def parse(text: str) -> PartSpec:
    """Ein Text (Name, Beschreibung, Shop-Titel) -> PartSpec. Reihenfolge: Reichelt-Kurzformen, dann Wörter, dann Werte."""
    t = " " + (text or "") + " "
    low = t.lower()
    s = PartSpec(sources=[text])
    # --- Typ
    if re.search(r"\b(kerko|keramik|mlcc|c0g|np0|x7r|x5r|y5v|z5u)\b|\bkem\b", low):
        s.kind = "kerko"
    elif re.search(r"\b(elko|elektrolyt|rad|ax)\b", low) or re.search(r"\b\d+(?:[.,]\d+)?/\d+\b", t) and re.search(r"\b(rad|ax)\b", low):
        s.kind = "elko"
    elif re.search(r"\b(folie|mks|mkt|mkp)\b", low):
        s.kind = "folie"
    elif re.search(r"\bled\b", low):
        s.kind = "led"
    elif re.search(r"widerstand|resistor|\bohm\b|ω|\b\d+/\d+w\b|\bmetall\b", low) or ohms_in(t):
        s.kind = "widerstand"
    elif farads_in(t):
        caps = farads_in(t)
        s.kind = "elko" if max(caps) >= 1e-6 and re.search(r"\d\s*V\b", t) and not re.search(PACKAGES, t, re.IGNORECASE) else "kerko"
    # --- Werte
    if s.kind == "widerstand":
        vals = ohms_in(re.sub(r"\b\d+/\d+\s*W\b", " ", t))
        s.value = vals[0] if vals else None
    elif s.kind in ("kerko", "folie"):
        vals = farads_in(t)
        s.value = vals[0] if vals else None
    elif s.kind == "elko":
        m = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)?)/(\d+(?:[.,]\d+)?)(?![\w])", t)  # Reichelt „RAD 220/25“ = 220 µF / 25 V
        if m:
            s.value, s.voltage = _num(m.group(1)) * 1e-6, _num(m.group(2))
        else:
            vals = farads_in(t)
            s.value = vals[0] if vals else None
    # --- Bauform
    m = re.search(PACKAGES, t.replace("C0G", "C0G "), re.IGNORECASE) if s.kind != "led" else None
    if s.kind == "kerko":  # „C0G1206“: Dielektrikum direkt vor der Bauform
        m2 = re.search(r"(C0G|NP0|X7R|X5R|Y5V|Z5U)\s*(0402|0603|0805|1206|1210)", t, re.IGNORECASE)
        if m2:
            s.dielectric, s.package = m2.group(1).upper(), m2.group(2)
            m = None
    if m:
        s.package = m.group(1).upper().replace("-", "")
        s.package = {"SOT23": "SOT-23", "TO92": "TO-92", "TO220": "TO-220", "DO35": "DO-35", "DO41": "DO-41"}.get(s.package, s.package)
    if s.kind == "led":
        m = re.search(r"(\d(?:[.,]\d)?)\s*mm", low)
        s.package = f"{m.group(1)} mm" if m else ""
        for w in re.findall(r"[a-zäöüß]+", low):
            if w in COLORS and w != "led":
                s.color = COLORS[w]
                break
    # --- Leistung (Reichelt „1/4W“ = 250 mW, bedrahtet 0207)
    m = re.search(r"\b(\d+)/(\d+)\s*W\b", t, re.IGNORECASE)
    if m:
        s.power_mw = round(1000 * int(m.group(1)) / int(m.group(2)), 1)
    else:
        m = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(mW|W)\b", t)
        if m and s.kind == "widerstand":
            s.power_mw = _num(m.group(1)) * (1 if m.group(2) == "mW" else 1000)
    if s.kind == "widerstand" and not s.package and s.power_mw and re.search(r"\b\d+/\d+\s*W\b", t, re.IGNORECASE) and not re.search(r"\bsmd\b", low):
        s.package = {250.0: "0207", 500.0: "0309", 125.0: "0204", 1000.0: "0411"}.get(s.power_mw, "")
    if s.kind == "widerstand" and re.search(r"\bmetall\b", low) and not s.package:
        s.package = "0207"
    # --- Spannung, Toleranz, Dielektrikum
    if s.voltage is None:
        m = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(?:V|VDC|Volt)\b", t)
        if m and s.kind in ("elko", "kerko", "folie"):
            s.voltage = _num(m.group(1))
    m = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*%", t)
    s.tolerance = _num(m.group(1)) if m else None
    if not s.dielectric:
        m = re.search(r"\b(C0G|NP0|X7R|X5R|Y5V|Z5U)", t, re.IGNORECASE)
        s.dielectric = m.group(1).upper() if m else ""
    return s


def merge(*specs: PartSpec) -> PartSpec:
    """Erste Angabe gewinnt; spätere Quellen (Parameter, Shop-Titel) füllen Lücken."""
    out = PartSpec()
    for sp in specs:
        if not sp:
            continue
        if not out.kind and sp.kind:
            out.kind = sp.kind
        if sp.kind and out.kind and sp.kind != out.kind:
            continue
        for f in ("value", "package", "power_mw", "voltage", "tolerance", "dielectric", "color"):
            if getattr(out, f) in (None, "") and getattr(sp, f) not in (None, ""):
                setattr(out, f, getattr(sp, f))
        out.sources += sp.sources
    return out


PARAM_NAMES = {"widerstand": "Ohm", "kapazität": "F", "kapazitaet": "F", "bauform": "", "gehäuse": "", "gehaeuse": "", "footprint": "",
               "toleranz": "%", "leistung": "W", "spannung": "V", "nennspannung": "V", "farbe": ""}


def spec_for_item(item, extra_texts: list[str] | None = None) -> PartSpec:
    """Aus Name, Bauform (Footprint), Parametern, Beschreibung und weiteren Texten (z. B. Shop-Titel)."""
    texts = [item.name or ""]
    if getattr(item, "footprint", None) is not None and item.footprint.name:
        texts.append(item.footprint.name)
    params = []
    for p in getattr(item, "parameters", None) or []:
        name = (p.name or "").lower()
        if any(name.startswith(k) for k in PARAM_NAMES):
            params.append(f"{p.name} {p.value_text or ''}{p.unit or ''}".strip())
    specs = [parse(" ".join(texts)), parse(" ".join(params)) if params else None, parse(item.description or "")]
    specs += [parse(x) for x in (extra_texts or []) if x]
    return merge(*[s for s in specs if s])


# ------------------------------------------------------------------ Bewertung von Shop-Treffern
def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(abs(a), abs(b)) * 0.002


def equivalence(spec: PartSpec, text: str) -> int | None:
    """Passt ein Shop-Treffer (Titel/Beschreibung) zur Beschreibung? None = passt nicht; sonst Punktzahl (je mehr, desto ähnlicher)."""
    if not spec.usable:
        return None
    other = parse(text)
    if spec.kind != "led" and other.kind and other.kind != spec.kind:
        return None
    score = 0
    if spec.kind == "led":
        if spec.package and spec.package.replace(" ", "") not in (text or "").replace(" ", "").lower():
            return None
        if spec.color and spec.color not in (text or "").lower():
            return None
        return 1 + bool(spec.package) + bool(spec.color)
    vals = ohms_in(text) if spec.kind == "widerstand" else farads_in(text)
    if spec.kind == "elko" and other.value is not None:
        vals.append(other.value)
    if spec.value is None or not any(_close(spec.value, v) for v in vals):
        return None
    score += 3
    if spec.package:
        if other.package and other.package != spec.package:
            return None
        score += 2 if other.package == spec.package else 0
    if spec.voltage and other.voltage is not None:
        if other.voltage < spec.voltage:
            return None  # geringere Spannungsfestigkeit ist nicht gleichwertig
        score += 1
    if spec.power_mw and other.power_mw is not None:
        if other.power_mw < spec.power_mw:
            return None
        score += 1
    if spec.tolerance and other.tolerance is not None:
        if other.tolerance > spec.tolerance:
            return None
        score += 1
    if spec.dielectric and other.dielectric:
        if other.dielectric != spec.dielectric and not {other.dielectric, spec.dielectric} <= {"C0G", "NP0"}:
            return None
        score += 1
    return score


def rank_equivalents(spec: PartSpec, hits: list, qty: float = 1, top: int = 3) -> list:
    """Die besten (bis zu `top`) gleichwertigen Treffer: höchste Übereinstimmung, dann niedrigster Preis für die Menge."""
    scored = []
    for h in hits:
        sc = equivalence(spec, " ".join(x for x in (h.name, h.description, h.footprint) if x))
        if sc is not None:
            tot = h.total_for(qty)
            scored.append((-sc, tot is None, tot or 0, h))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored[:top]]
