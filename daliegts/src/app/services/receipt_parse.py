"""Kassenbons lesen (v0.38.33): Text (PDF-eBon, z. B. REWE), HTML-Bon von Lidl Plus, KI-Antwort zum Foto -> einheitliche Positionen.

Position: {"text", "qty", "unit" (Stk|kg), "unit_price" (vor Rabatt, je Stück bzw. kg), "discount" (Summe, positiv), "ignore"}
"""
from __future__ import annotations

import io
import re
from datetime import date
from html.parser import HTMLParser

IGNORE = re.compile(r"\bpfand|leergut|trage?tasche|einkaufstasche|papiertasche|mehrwegtasche|\bt[üu]te\b|gutschein|payback|spende|treuepunkt", re.I)
SHOPS = [("rewe", "REWE"), ("lidl", "Lidl"), ("aldi", "ALDI"), ("edeka", "EDEKA"), ("kaufland", "Kaufland"), ("netto", "Netto"), ("penny", "PENNY"), ("dm-drogerie", "dm"), ("rossmann", "Rossmann"),
         ("norma", "NORMA"), ("globus", "Globus"), ("marktkauf", "Marktkauf"), ("konsum", "Konsum"), ("tegut", "tegut")]
_MONEY = r"-?\d{1,4}[.,]\d{2}"
_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})\b")
_END = re.compile(r"^\s*(?:zu zahlen|summe|gesamt|total|betrag)\b", re.I)
_WEIGHT = re.compile(rf"(\d+[.,]\d{{1,3}})\s*kg\s*[x*×@]\s*({_MONEY})", re.I)
_PIECES = re.compile(rf"^\s*(\d+)\s*(?:stk|st|x)\.?\s*[x*×]?\s*({_MONEY})\s*(?:eur|€)?\s*$", re.I)
_ITEM = re.compile(rf"^\s*(.+?)\s+({_MONEY})(?:\s*(?:eur|€))?\s*(?:[A-Z0-9]\b)?\s*\*?\s*$")
_INLINE = re.compile(rf"^(.+?)\s+({_MONEY})\s*[x*×]\s*(\d+)$")  # Lidl: „Milch 1,19 x 2   2,38 A“
_OFF = re.compile(r"rabatt|preisvorteil|nachlass|coupon|aktion|ersparnis|reduz", re.I)


def num(v) -> float:
    try:
        s = str(v).strip().replace("€", "").replace(" ", "")
        s = s.replace(".", "").replace(",", ".") if "," in s and "." in s else s.replace(",", ".")
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def line(text: str, qty: float = 1, unit: str = "Stk", unit_price: float = 0, discount: float = 0) -> dict:
    t = re.sub(r"\s+", " ", text).strip(" .*")[:200]
    return {"text": t, "qty": round(qty, 3), "unit": unit, "unit_price": round(unit_price, 4), "discount": round(discount, 2), "ignore": bool(IGNORE.search(t))}


def shop_of(text: str) -> str:
    low = text.lower()
    return next((name for k, name in SHOPS if k in low), "")


def date_of(text: str, today: date | None = None) -> str:
    today = today or date.today()
    for m in _DATE.finditer(text):
        try:
            y = int(m[3])
            d = date(y if y > 99 else 2000 + y, int(m[2]), int(m[1]))
        except ValueError:
            continue
        if date(2000, 1, 1) <= d <= today:
            return d.isoformat()
    return ""


def total_of(lines: list[dict]) -> float:
    return round(sum(x["qty"] * x["unit_price"] - x["discount"] for x in lines), 2)


def parse_text(text: str) -> dict:
    """Bon als Text. Positionen stehen vor der Summenzeile; Mengen-/Gewichtszeilen und Rabatte gehören zur Position darüber."""
    out: list[dict] = []
    total = None
    for raw in text.splitlines():
        s = raw.replace("\u00a0", " ").strip()
        if not s:
            continue
        if _END.match(s) and out:
            if m := re.search(_MONEY, s):
                total = num(m[0])
            break
        if (m := _WEIGHT.search(s)) and out:
            out[-1].update(qty=num(m[1]), unit="kg", unit_price=num(m[2]))
            continue
        if (m := _PIECES.match(s)) and out:
            out[-1].update(qty=float(m[1]), unit_price=num(m[2]))
            continue
        m = _ITEM.match(s)
        if not m or not re.search(r"[A-Za-zÄÖÜäöü]{2}", m[1]):
            continue
        name, amount = m[1], num(m[2])
        if amount < 0 and out and (_OFF.search(name) or not IGNORE.search(name)):
            out[-1]["discount"] = round(out[-1]["discount"] - amount, 2)
            continue
        if amount < 0:  # Leergut
            out.append(line(name, 1, "Stk", amount))
            continue
        if n := _INLINE.match(name):
            out.append(line(n[1], float(n[3]), "Stk", num(n[2])))
        else:
            out.append(line(name, 1, "Stk", amount))
    return {"shop": shop_of(text), "date": date_of(text), "total": total, "lines": out}


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > 20:
            raise ValueError("Das PDF hat mehr als 20 Seiten – das ist kein Kassenbon.")
        return "\n".join(p.extract_text() or "" for p in reader.pages)
    except (PyPdfError, OSError, KeyError, IndexError, RecursionError) as e:
        raise ValueError(f"Das PDF lässt sich nicht lesen ({type(e).__name__}).") from e


# ------------------------------------------------------------------ Lidl Plus
class _LidlHtml(HTMLParser):
    """htmlPrintedReceipt: span.article mit data-art-*-Attributen, mehrfach je Zeile; darunter Gewicht („0,692 kg x 1,19“) und Rabatte."""

    def __init__(self):
        super().__init__()
        self.lines: list[dict] = []
        self.last, self.span, self.row, self.label = None, None, None, ""

    def handle_starttag(self, tag, attrs):
        if tag != "span":
            return
        a = dict(attrs)
        self.span = a
        if a.get("id") != self.row:
            self.row, self.label = a.get("id"), ""
        if "article" not in (a.get("class") or "").split() or not a.get("data-art-description"):
            return
        key = (a["data-art-description"], a.get("data-art-id"), a.get("data-art-quantity"), a.get("data-unit-price"))
        rows = re.search(r"(\d+)$", a.get("id") or "")
        pos = int(rows[1]) if rows else None
        if self.last and self.last[0] == key and (pos is None or self.last[1] is None or pos - self.last[1] <= 1):
            self.last = (key, pos)
            return  # gleiche Zeile bzw. die Gewichtszeile darunter
        self.last = (key, pos)
        raw = a.get("data-art-quantity") or "1"
        weighed = not re.fullmatch(r"\d+", raw.strip())
        self.lines.append(line(a["data-art-description"], num(raw) or 1, "kg" if weighed else "Stk", num(a.get("data-unit-price"))))

    def handle_endtag(self, tag):
        if tag == "span":
            self.span = None

    def handle_data(self, data):
        s = data.strip()
        if self.span is None or not s or not self.lines or "article" in (self.span.get("class") or "").split():
            return
        if not (self.span.get("id") or "").startswith("purchase_list_line"):
            return
        if re.fullmatch(_MONEY, s) and num(s) < 0:
            self.lines[-1]["discount"] = round(self.lines[-1]["discount"] - num(s), 2)


def parse_lidl(d: dict) -> dict:
    t = d.get("ticket") if isinstance(d.get("ticket"), dict) else d
    store = t.get("store") if isinstance(t.get("store"), dict) else {}
    html = t.get("htmlPrintedReceipt") or ""
    if html:
        p = _LidlHtml()
        p.feed(html)
        lines = p.lines
    else:  # ältere Bons: strukturierte Positionen
        lines = []
        for x in t.get("itemsLine") or []:
            off = sum(num(o.get("amount")) for o in x.get("discounts") or [])
            lines.append(line(x.get("name") or "", num(x.get("quantity") or 1) or 1, "kg" if x.get("isWeight") else "Stk", num(x.get("currentUnitPrice")), abs(off)))
    total = t.get("totalAmount")
    total = num(total.get("value") if isinstance(total, dict) else total) or None
    return {"shop": "Lidl", "branch": store.get("name") or "", "date": str(t.get("date") or "")[:10], "total": total, "lines": [x for x in lines if x["text"]]}


# ------------------------------------------------------------------ KI
PROMPT = """Lies diesen Kassenbon ab{more}. Nur ablesen, nichts erfinden. Antworte NUR mit JSON:
{{"laden": "z. B. REWE", "datum": "TT.MM.JJJJ", "summe": 0.00,
 "positionen": [{{"text": "Artikeltext wörtlich wie gedruckt", "menge": 1, "einheit": "Stk oder kg", "einzelpreis": 0.00, "rabatt": 0.00}}]}}
Regeln: „einzelpreis“ ist der Preis je Stück bzw. je kg VOR Rabatt. Bei Gewichtsware Menge in kg. Rabattzeilen (z. B. „Preisvorteil -0,40“) nicht als
eigene Position, sondern als positiver Betrag bei „rabatt“ der Position darüber. Pfand und Tüten sind eigene Positionen. Summen-, Steuer- und
Zahlungszeilen weglassen."""


def from_ai(d: dict) -> dict:
    lines = []
    for x in d.get("positionen") or []:
        if isinstance(x, dict) and str(x.get("text") or "").strip():
            lines.append(line(str(x["text"]), num(x.get("menge") or 1) or 1, "kg" if str(x.get("einheit") or "").lower() == "kg" else "Stk", num(x.get("einzelpreis")), abs(num(x.get("rabatt")))))
    shop = str(d.get("laden") or "").strip()[:80]
    return {"shop": shop_of(shop) or shop, "date": date_of(str(d.get("datum") or "")), "total": num(d.get("summe")) or None, "lines": lines}
