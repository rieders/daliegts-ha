"""Etiketten: QR/Code128 als SVG, Vorlagen in mm, Drucklisten in Rasterreihenfolge."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from functools import lru_cache

import segno

from ..config import settings


@dataclass
class LabelPreset:
    key: str
    name: str
    width_mm: float
    height_mm: float
    symbology: str = "qr"  # qr | code128 | qr+code128
    fields: list[str] = field(default_factory=lambda: ["short", "code"])
    # Bogen (0 = Einzeletikett/Endlos)
    sheet: bool = False
    cols: int = 1
    rows: int = 1
    margin_top: float = 0
    margin_left: float = 0
    gap_x: float = 0
    gap_y: float = 0


PRESETS = {
    p.key: p
    for p in [
        LabelPreset("drawer", "Schubladenfront 30×12 mm", 30, 12, "qr", ["short", "code"]),
        LabelPreset("inventree", "Wie bisher (13-mm-QR + Pfad) 62×17 mm", 62, 17, "qr", ["path"]),
        LabelPreset("tape12", "Band 12 mm (Länge 40 mm)", 40, 12, "qr", ["short", "code"]),
        LabelPreset("tape24", "Band 24 mm (Länge 60 mm)", 60, 24, "qr", ["name", "path", "code"]),
        LabelPreset("tape62", "Endlos 62×29 mm (Brother QL)", 62, 29, "qr", ["name", "path", "code"]),
        LabelPreset("brother55x16", "Brother Endlos 55×16 mm", 55, 16, "qr", ["short", "parent", "code"]),
        LabelPreset("box", "Kistenetikett 100×50 mm", 100, 50, "qr+code128", ["name", "path", "content", "code"]),
        LabelPreset("a4_3x8", "A4-Bogen 3×8 (70×37 mm)", 70, 37, "qr", ["name", "path", "code"], True, 3, 8, 0, 0, 0, 0),
        LabelPreset("a4_4x12", "A4-Bogen 4×12 (48,5×25,4 mm)", 48.5, 25.4, "qr", ["short", "path", "code"], True, 4, 12, 21.5, 8, 0, 0),
        LabelPreset("a4_5x13", "A4-Bogen 5×13 (38×21 mm)", 38.1, 21.2, "qr", ["short", "code"], True, 5, 13, 10.7, 4.65, 2.5, 0),
    ]
}


def qr_url(code: str) -> str:
    return f"{settings.base_url}/s/{code}"


QUIET_MIN, QUIET = 2, 4  # Ruhezone um den QR-Code in Modulen: mindestens / angestrebt (v0.38.21)
MODULE_OK_MM = 0.33  # ab dieser Modulgröße geht die volle Ruhezone vor größeren Modulen
PRINT_DPI = 300  # Druckraster für die HTML-Etiketten (Brother QL; Laserdrucker mit 600/1200 dpi sind Vielfache davon)


def make_qr(data: str) -> segno.QRCode:
    """QR-Code mit Fehlerkorrektur M (boost_error=False: segno nimmt sonst von sich aus Q oder H)."""
    return segno.make(data, error="m", micro=False, boost_error=False)


def qr_layout(n: int, size: int, dpi: int = PRINT_DPI) -> tuple[int, int]:
    """Modulgröße in ganzen Druckerpunkten und Ruhezone in Modulen für n×n Module in einem Feld von size Punkten.

    4 Module Ruhezone, wenn die Module dabei gleich groß oder mindestens 0,33 mm bleiben, sonst 2 Module und größere Module."""
    wide, tight = size // (n + 2 * QUIET), size // (n + 2 * QUIET_MIN)
    if wide and (wide == tight or wide / dpi * 25.4 >= MODULE_OK_MM):
        return wide, QUIET
    return max(1, tight), QUIET_MIN


@lru_cache(maxsize=4096)
def qr_svg(data: str, box_mm: float) -> str:
    """QR-Code samt Ruhezone als SVG für ein Feld von box_mm; Module sind ganze Druckerpunkte bei 300 dpi."""
    q = make_qr(data)
    n = len(q.matrix)
    mod, border = qr_layout(n, int(box_mm * PRINT_DPI / 25.4 + 1e-6))
    side = n + 2 * border
    mm = f"{side * mod * 25.4 / PRINT_DPI:.4f}mm"
    buf = io.BytesIO()
    q.save(buf, kind="svg", scale=1, border=border, xmldecl=False, svgns=True, nl=False, dark="#000")
    svg = re.sub(r'(width|height)="[^"]+"', "", buf.getvalue().decode(), count=2)
    return svg.replace("<svg ", f'<svg viewBox="0 0 {side} {side}" style="width:{mm};height:{mm}" shape-rendering="crispEdges" ', 1)


RASTER_LINE_MM = 0.2


def raster_rects(grid: dict, w: float, h: float, line: float) -> list[tuple[float, float, float, float]]:
    """Kästchen eines Möbels in einem Feld w×h (beliebige Einheit): (x, y, Breite, Höhe). Sehr feine Raster -> nur der Umriss."""
    uw, uh = w / grid["cols"], h / grid["rows"]
    if min(uw, uh) < 4 * line:
        return [(0, 0, w, h)]
    return [((c - 1) * uw, (r - 1) * uh, cs * uw, rs * uh) for r, c, rs, cs in grid["cells"]]


def raster_svg(grid: dict, w_mm: float, h_mm: float) -> str:
    ln = RASTER_LINE_MM
    rects = "".join(f'<rect x="{x + ln / 2:.2f}" y="{y + ln / 2:.2f}" width="{w - ln:.2f}" height="{h - ln:.2f}"/>'
                    for x, y, w, h in raster_rects(grid, w_mm, h_mm, ln))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_mm:g} {h_mm:g}" style="width:{w_mm:g}mm;height:{h_mm:g}mm;display:block" '
            f'fill="none" stroke="#000" stroke-width="{ln}">{rects}</svg>')


@lru_cache(maxsize=4096)
def code128_svg(data: str) -> str:
    from barcode import Code128
    from barcode.writer import SVGWriter

    buf = io.BytesIO()
    Code128(data, writer=SVGWriter()).write(buf, options={"write_text": False, "module_height": 8, "quiet_zone": 1, "module_width": 0.25})
    svg = buf.getvalue().decode()
    svg = re.sub(r"<\?xml[^>]*>", "", svg)
    svg = re.sub(r"<!DOCTYPE[^>]*>", "", svg)
    svg = re.sub(r'(<svg[^>]*?)\s(width|height)="[^"]+"', r"\1", svg)
    svg = re.sub(r'(<svg[^>]*?)\s(width|height)="[^"]+"', r"\1", svg)
    return svg.replace("<svg", '<svg preserveAspectRatio="none"', 1)


def sheet_pages(labels: list[dict], preset: LabelPreset, start_pos: int = 1) -> list[list[dict | None]]:
    """Verteilt Etiketten auf A4-Bögen; start_pos für angebrochene Bögen (1-basiert)."""
    per_page = preset.cols * preset.rows
    slots: list[dict | None] = [None] * max(0, start_pos - 1) + list(labels)
    return [slots[i:i + per_page] + [None] * (per_page - len(slots[i:i + per_page])) for i in range(0, len(slots), per_page)] or [[None] * per_page]


def custom_preset(width_mm: float, height_mm: float, base: LabelPreset | None = None) -> LabelPreset:
    """Eigene Etikettengröße (Endlosband/Einzeletikett), Inhalt wie die gewählte Vorlage."""
    w = max(10.0, min(float(width_mm), 200.0))
    h = max(6.0, min(float(height_mm), 150.0))
    fields = list(base.fields) if base and not base.sheet else (["short", "code"] if h < 14 else ["short", "path", "code"])
    return LabelPreset("eigen", f"Eigene Größe {w:g}×{h:g} mm", w, h, base.symbology if base and not base.sheet else "qr", fields)
