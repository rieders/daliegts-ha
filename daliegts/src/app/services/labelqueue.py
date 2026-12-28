"""Etikett gleich mitdrucken und Druckwarteschlange (v0.38.20).

* „Etikett drucken“ beim Anlegen, Einlagern und Umlagern: je Benutzer gemerkt (an/aus, sofort oder in die Warteschlange).
* Passendes Etikett: Bestand mit Menge und Fach -> Bestands-Etikett, sonst Artikel-Etikett.
* Kein Drucker, Drucker nicht erreichbar oder A4-Vorlage -> das Etikett geht nicht verloren, sondern in die Warteschlange.
* Die Warteschlange speichert nur Verweise; gezeichnet wird beim Druck mit dem dann aktuellen Stand.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from itertools import groupby

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Item, LabelPrinter, LabelQueueEntry, LabelTemplate, Location, StockLot, now
from ..security import get_setting, set_setting
from . import labeldesign as ld
from . import printing as pr
from .labels import PRESETS, sheet_pages
from .license import has as lic_has
from .locations import TreeCache

log = logging.getLogger("lagerwerk.labels")

MAX_QUEUE = 2000
MAX_COPIES = 50
MODES = ("print", "queue")
SHEETS = {k: p for k, p in PRESETS.items() if p.sheet}

Job = tuple[str, int]  # (Etikettenart, ID)


# ------------------------------------------------------------------ Häkchen „Etikett drucken“ (je Benutzer gemerkt)
def _pref_key(user_id: int) -> str:
    return f"labels.auto.{user_id}"


def pref(db: Session, user_id: int | None) -> dict:
    v = get_setting(db, _pref_key(user_id), None) if user_id else None
    v = v if isinstance(v, dict) else {}
    return {"on": bool(v.get("on")), "mode": v.get("mode") if v.get("mode") in MODES else "print"}


def save_pref(db: Session, user_id: int | None, on: bool, mode: str) -> dict:
    new = {"on": bool(on), "mode": mode if mode in MODES else "print"}
    if user_id and new != pref(db, user_id):
        set_setting(db, _pref_key(user_id), new)
    return new


# ------------------------------------------------------------------ Datensätze
def default_printer(db: Session) -> LabelPrinter | None:
    return db.scalar(select(LabelPrinter).where(LabelPrinter.enabled.is_(True)).order_by(LabelPrinter.is_default.desc(), LabelPrinter.id).limit(1))


def label_record(db: Session, art: str, oid: int, tc: TreeCache | None = None) -> dict | None:
    """Datensatz für genau ein Etikett (gleicher Code wie beim ersten Druck – alte Etiketten bleiben gültig)."""
    tc = tc or TreeCache(db)
    if art == "location":
        lo = db.get(Location, oid)
        if lo is None:
            return None
        content = ", ".join(sorted({lt.item.name for lt in db.scalars(select(StockLot).where(StockLot.location_id == lo.id))}))
        return ld.location_record(lo, tc, content)
    if art == "item":
        it = db.get(Item, oid)
        return ld.item_record(db, it, tc) if it else None
    if art == "lot":
        lt = db.get(StockLot, oid)
        return ld.lot_record(db, lt, tc) if lt else None
    return None


def label_for(lot: StockLot | None, item: Item) -> Job:
    """Bestand mit Menge und Fach -> Bestands-Etikett, sonst Artikel-Etikett."""
    if lot is not None and lot.location_id is not None and (item.stock_mode != "exact" or (lot.quantity or 0) > 0):
        return "lot", lot.id
    return "item", item.id


def print_error(p: LabelPrinter, exc: Exception) -> str:
    msg = f"{type(exc).__name__}: {exc}"[:300]
    if isinstance(exc, OSError):
        msg = f"Drucker {p.host}:{p.port} nicht erreichbar ({msg}). Ist er eingeschaltet und im Netzwerk?"
    return msg


# ------------------------------------------------------------------ Drucken
@dataclass
class Label:
    kind: str
    ref_id: int
    rec: dict
    spec: ld.Spec
    copies: int = 1
    entry_id: int | None = None


def _template(db: Session, kind: str, tid: int | None) -> LabelTemplate | None:
    t = db.get(LabelTemplate, tid) if tid else None
    return t if t is not None and t.kind == kind else ld.default_template(db, kind)


def mark_printed(db: Session, labels: list[Label]) -> None:
    for x in labels:
        if x.kind == "location":
            lo = db.get(Location, x.ref_id)
            if lo is not None:
                lo.label_printed_at = now()


def send_labels(db: Session, p: LabelPrinter, labels: list[Label]) -> tuple[list[Label], str]:
    """Etiketten an den Drucker schicken; gleich große gemeinsam (TSPL kennt je Auftrag nur eine Größe).
    Ergebnis: (gedruckte Etiketten, Fehlertext) – bei einem Fehler bleibt der Rest ungedruckt. Schreibt committed."""
    done: list[Label] = []
    err = ""
    for _, grp in groupby(labels, key=lambda x: (x.spec.width_mm, x.spec.height_mm)):
        part = list(grp)
        try:
            images = []
            for x in part:
                images += [pr.render_label(ld.finish(x.rec, x.spec), x.spec, pr.dpi_of(p))] * x.copies
            pr.print_images(p, images)
        except Exception as exc:  # noqa: BLE001 – jeder Druckfehler führt in die Warteschlange
            err = print_error(p, exc)
            log.warning("Etikettendruck fehlgeschlagen: %s", err)
            break
        done += part
    mark_printed(db, done)
    if done or err:
        p.last_error = err[:300] or None
        if done:
            p.last_ok = now()
    db.commit()
    return done, err


def _n(n: int) -> str:
    return f"{n} Etikett{'en' if n != 1 else ''}"


@dataclass
class Result:
    ok: bool  # False: Druck gewünscht, aber (teilweise) in der Warteschlange gelandet
    message: str
    printed: int = 0
    queued: int = 0
    count: int = 0  # Einträge in der Warteschlange

    def as_dict(self) -> dict:
        return {"ok": self.ok, "message": self.message, "printed": self.printed, "queued": self.queued, "count": self.count}


def print_or_queue(db: Session, jobs: list[Job], user_id: int | None, mode: str = "print", template_id: int | None = None,
                   copies: int = 1, printer: LabelPrinter | None = None) -> Result:
    """Etiketten sofort drucken bzw. in die Warteschlange legen. Vorher muss die Buchung gespeichert (commit) sein."""
    copies = max(1, min(copies, MAX_COPIES))
    jobs = list(dict.fromkeys(jobs))[:MAX_QUEUE]
    tc = TreeCache(db)
    labels: list[Label] = []
    for kind, oid in jobs:
        rec, t = label_record(db, kind, oid, tc), _template(db, kind, template_id)
        if rec is not None and t is not None:
            labels.append(Label(kind, oid, rec, ld.spec_of(t), copies))
    if not labels:
        return Result(False, "Kein Etikett: Eintrag nicht gefunden.", count=count(db))
    total = sum(x.copies for x in labels)
    what = f"Etikett {labels[0].rec['code']}" if total == 1 else _n(total)
    if mode == "queue":
        enqueue(db, labels, user_id, template_id)
        n = count(db)
        return Result(True, f"{what} in der Druckwarteschlange (🖨 {n}).", queued=total, count=n)
    reason, done = "", []
    p = None
    if not lic_has(db, "labelprint"):
        reason = "Direktdruck ist Teil von Pro"
    else:
        p = printer or default_printer(db)
        if p is None:
            reason = "Kein Etikettendrucker eingerichtet"
    todo = [x for x in labels if not x.spec.sheet]
    if not reason and todo:
        done, reason = send_labels(db, p, todo)
        if "nicht erreichbar" in reason:  # kurz für die Meldung; Einzelheiten stehen beim Drucker
            reason = f"Drucker „{p.name}“ nicht erreichbar"
    if not reason and len(todo) < len(labels):
        reason = "Die Vorlage ist ein A4-Bogen"
    rest = [x for x in labels if x not in done]
    printed = sum(x.copies for x in done)
    if not rest:
        return Result(True, f"{what} an „{p.name}“ gesendet.", printed=printed, count=count(db))
    enqueue(db, rest, user_id, template_id, reason)
    n, q = count(db), sum(x.copies for x in rest)
    head = f"{_n(printed)} gedruckt. " if printed else ""
    return Result(False, f"{head}{reason.rstrip('.?')} – {what if not printed else _n(q)} in der Druckwarteschlange (🖨 {n}).", printed=printed, queued=q, count=n)


def after_save(db: Session, ctx, jobs: list[Job], mode: str) -> dict | None:
    """Nach dem Speichern: Etikett drucken, wenn gewünscht (mode „print“/„queue“) und erlaubt.
    Ein Fehler hier darf die bereits gespeicherte Buchung nie als gescheitert erscheinen lassen."""
    if mode not in MODES or not jobs or not ctx.can("labels", 1):
        return None
    try:
        return print_or_queue(db, jobs, ctx.user_id, mode).as_dict()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log.exception("Etikett nach dem Speichern")
        return Result(False, f"Etikett nicht gedruckt: {type(exc).__name__}: {exc}"[:300], count=count(db)).as_dict()


def form_mode(db: Session, ctx, form) -> str:
    """Häkchen aus einem Formular lesen (und merken). „etikett_opt“ zeigt, dass das Formular die Option überhaupt hat."""
    if not form.get("etikett_opt") or not ctx.can("labels", 1):
        return ""
    v = save_pref(db, ctx.user_id, bool(form.get("etikett")), str(form.get("etikett_ziel") or "print"))
    return v["mode"] if v["on"] else ""


# ------------------------------------------------------------------ Warteschlange
def count(db: Session) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(LabelQueueEntry.copies), 0))) or 0)


def enqueue(db: Session, labels: list[Label], user_id: int | None, template_id: int | None = None, reason: str = "") -> None:
    """Dasselbe Etikett liegt nur einmal in der Warteschlange (es wird ohnehin mit dem aktuellen Stand gedruckt)."""
    for x in labels:
        std = ld.default_template(db, x.kind)
        tid = None if std is not None and std.id == template_id else template_id
        e = db.scalar(select(LabelQueueEntry).where(LabelQueueEntry.kind == x.kind, LabelQueueEntry.ref_id == x.ref_id,
                                                    LabelQueueEntry.template_id.is_(None) if tid is None
                                                    else LabelQueueEntry.template_id == tid).limit(1))
        if e is None:
            db.add(LabelQueueEntry(kind=x.kind, ref_id=x.ref_id, template_id=tid, copies=x.copies, reason=reason[:300], user_id=user_id))
            db.flush()
        else:
            e.copies, e.reason = max(e.copies, x.copies), reason[:300]
    db.commit()


def forget(db: Session, ids: list[int]) -> int:
    n = 0
    for i in range(0, len(ids), 500):
        n += db.execute(delete(LabelQueueEntry).where(LabelQueueEntry.id.in_(ids[i:i + 500]))).rowcount or 0
    return n


def entries(db: Session, ids: list[int] | None = None, sheet: str = "", roll: bool = False) -> list[Label]:
    """Warteschlange als druckfertige Etiketten. Einträge, deren Artikel/Bestand/Ort es nicht mehr gibt, werden entfernt.

    sheet: Schlüssel eines A4-Bogens – alle Etiketten im Format dieses Bogens (eigene Vorlage dafür, falls vorhanden).
    roll: A4-Vorlagen durch eine Band-/Einzeletikett-Vorlage derselben Art ersetzen.
    """
    tc = TreeCache(db)
    out, gone = [], []
    wanted = set(ids) if ids is not None else None
    for e in db.scalars(select(LabelQueueEntry).order_by(LabelQueueEntry.id)):
        rec, t = label_record(db, e.kind, e.ref_id, tc), _template(db, e.kind, e.template_id)
        if rec is None or t is None:
            gone.append(e.id)
            continue
        if wanted is not None and e.id not in wanted:
            continue
        spec = ld.spec_of(t)
        if sheet in SHEETS and t.media != sheet:
            own = next((x for x in ld.templates_for(db, e.kind) if x.media == sheet), None)
            spec = ld.spec_of(own) if own is not None and e.template_id is None else _on_sheet(spec, sheet)
        elif roll and spec.sheet:
            own = next((s for s in map(ld.spec_of, ld.templates_for(db, e.kind)) if not s.sheet), None)
            spec = own or replace(spec, sheet=False)
        out.append(Label(e.kind, e.ref_id, rec, spec, e.copies, e.id))
    if gone:
        forget(db, gone)
        db.commit()
    return out


def _on_sheet(spec: ld.Spec, sheet: str) -> ld.Spec:
    p = SHEETS[sheet]
    return replace(spec, width_mm=p.width_mm, height_mm=p.height_mm, sheet=True, cols=p.cols, rows=p.rows, margin_top=p.margin_top,
                   margin_left=p.margin_left, gap_x=p.gap_x, gap_y=p.gap_y, media=sheet,
                   symbology="qr" if spec.symbology == "qr+code128" and p.height_mm < 30 else spec.symbology)


def pages(labels: list[Label], sheet: str, start: int = 1) -> list[list[dict | None]]:
    """A4-Bögen: jedes Feld {"l": Etikett, "s": Vorlage} – auf einem Bogen dürfen verschiedene Etikettenarten stehen."""
    cells = [{"l": ld.finish(x.rec, x.spec), "s": x.spec} for x in labels for _ in range(x.copies)]
    return sheet_pages(cells, SHEETS[sheet], start) if cells else []


def print_queue(db: Session, p: LabelPrinter, ids: list[int] | None = None) -> tuple[int, str]:
    """Warteschlange auf den Etikettendrucker geben. Gedrucktes verschwindet aus der Liste, der Rest bleibt."""
    labels = entries(db, ids, roll=True)
    done, err = send_labels(db, p, labels) if labels else ([], "")
    forget(db, [x.entry_id for x in done])
    db.commit()
    return sum(x.copies for x in done), err


def retarget_lot(db: Session, old_id: int, new_id: int) -> None:
    """Zusammengeführter Bestand: wartende Etiketten auf den neuen Bestand umhängen."""
    for e in db.scalars(select(LabelQueueEntry).where(LabelQueueEntry.kind == "lot", LabelQueueEntry.ref_id == old_id)).all():
        same = db.scalar(select(LabelQueueEntry.id).where(LabelQueueEntry.kind == "lot", LabelQueueEntry.ref_id == new_id,
                                                          LabelQueueEntry.template_id == e.template_id if e.template_id is not None
                                                          else LabelQueueEntry.template_id.is_(None)).limit(1))
        if same:
            db.delete(e)
        else:
            e.ref_id = new_id
        db.flush()
