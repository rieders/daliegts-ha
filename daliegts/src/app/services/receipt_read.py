"""Kassenbon-Dateien lesen (Foto oder PDF) -> Vorschlag zum Prüfen. Gemeinsam für Upload und Eingangsordner (v0.38.37)."""
from __future__ import annotations

import asyncio

from . import receipt_parse, vision

MAX_FILE = 15 * 1024 * 1024  # zusammen je Bon; der Ingress von Home Assistant nimmt höchstens 16 MiB je Anfrage an


class ReadError(Exception):
    """Meldung für den Nutzer, status = passender HTTP-Status."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


async def read(blobs: list[bytes], conf: dict, ai: bool) -> dict:
    """{"shop", "date", "total", "lines", "source", "warning"}. Speichert nichts."""
    if not blobs or not blobs[0]:
        raise ReadError("Die Datei ist leer.")
    if sum(len(b) for b in blobs) > MAX_FILE:
        raise ReadError("Die Datei ist zu groß (höchstens 15 MB).", 413)
    source, res = "foto", None
    try:
        if blobs[0][:5] == b"%PDF-":
            source = "pdf"
            text = await asyncio.to_thread(receipt_parse.pdf_text, blobs[0])
            if not text.strip():
                raise ReadError("Das PDF enthält keinen Text (eingescannt). Bitte den Bon als Foto hochladen.")
            res = receipt_parse.parse_text(text)
            ok = res["lines"] and (res["total"] is None or abs(receipt_parse.total_of(res["lines"]) - res["total"]) < 0.02)
            if not ok and ai:
                res = receipt_parse.from_ai(vision.extract_json(await vision.ask_text(receipt_parse.PROMPT.format(more="") + "\n\nText des Bons:\n" + text[:12000], conf, max_tokens=4000)))
        else:
            if not ai:
                raise ReadError("Für Fotos unter Verwaltung › Info-Provider die KI einrichten. PDF-Bons gehen auch ohne.", 400)
            more = f" ({len(blobs)} Fotos desselben Bons von oben nach unten, Überlappungen nur einmal)" if len(blobs) > 1 else ""
            res = receipt_parse.from_ai(vision.extract_json(await vision.ask(blobs, receipt_parse.PROMPT.format(more=more), conf, max_tokens=4000)))
    except vision.VisionError as e:
        if not (res and res["lines"]):
            raise ReadError(str(e), 502) from e
    except ValueError as e:
        raise ReadError(str(e)) from e
    if not res or not res["lines"]:
        raise ReadError("Auf dem Bon wurden keine Positionen erkannt.")
    got = receipt_parse.total_of(res["lines"])
    diff = res["total"] is not None and abs(got - res["total"]) >= 0.02
    return {**res, "source": source, "warning": f"Die Positionen ergeben {got:.2f} €, auf dem Bon stehen {res['total']:.2f} € – bitte prüfen.".replace(".", ",") if diff else ""}
