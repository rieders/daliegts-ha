// v0.38.7: Seitenleiste „Ohne Lagerort“ – Bestände ohne Ort per Ziehen (Maus), Antippen („Ziel wählen“) oder
// Scannen eines Fach-Etiketts einlagern. Ziele: Fächer der Wand (.wcell/.wmod), Orte im Baum und Fächer der Fachansicht
// ([data-drop-loc]). Umschalt beim Ablegen oder Option „Teilmenge“ fragt die Menge ab. Danach „Rückgängig“ in der Meldung.
"use strict";

const LW_DROP_SEL = "[data-drop-loc], .wcell[data-id], .wmod[data-id]";

function lwDropTarget(el) {
  const t = el && el.closest && el.closest(LW_DROP_SEL);
  if (!t || t.closest("#unplaced")) return null;
  const id = Number(t.dataset.dropLoc || t.dataset.id);
  return id ? { el: t, id } : null;
}

function unplacedPanel(cfg) {
  return {
    ...cameraMixin(),
    lots: cfg.lots || [], canLed: !!cfg.canLed, q: "", sel: {}, partial: false, picking: false, busy: false,
    open: false, dlg: null, snack: null, dragIds: null, hover: null,

    init() {
      this.camWatch();  // v0.38.22: im Hintergrund und bei 📷/Foto anhalten
      try { this.open = localStorage.getItem("lw-unplaced-open") === "1" && this.lots.length > 0; } catch (_) { /* egal */ }
      this.$watch("open", (v) => { try { localStorage.setItem("lw-unplaced-open", v ? "1" : "0"); } catch (_) { /* egal */ } });
      // Ziehen (Maus): Ziel hervorheben, Ablegen = einlagern
      document.addEventListener("dragover", (ev) => {
        if (!this.dragIds) return;
        const t = lwDropTarget(ev.target);
        this.setHover(t && t.el);
        if (t) { ev.preventDefault(); ev.dataTransfer.dropEffect = "move"; }
      });
      document.addEventListener("drop", (ev) => {
        if (!this.dragIds) return;
        const t = lwDropTarget(ev.target);
        const ids = this.dragIds;
        this.endDrag();
        if (!t) return;
        ev.preventDefault(); ev.stopPropagation();
        this.choose(t.id, ids, ev.shiftKey || this.partial);
      });
      document.addEventListener("dragend", () => this.endDrag());
      // Antippen im Zielmodus: Klick auf ein Fach/einen Ort fängt die Leiste ab (vor Links und Wand-Klicks)
      document.addEventListener("click", (ev) => {
        if (!this.picking || ev.target.closest("#unplaced, dialog.lpk")) return;
        if (ev.target.closest(".caret, .tabbar, .topbar, header")) return;  // Baum aufklappen, Navigation bleibt nutzbar
        const t = lwDropTarget(ev.target);
        ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation();
        if (t) this.choose(t.id, this.selectedIds(), this.partial);
        else toast("Bitte ein Fach oder einen Lagerort antippen – oder „Abbrechen“.");
      }, true);
      // Handscanner im Zielmodus: Fach-Etikett = Ziel
      window.addEventListener("lw:scan", (ev) => {
        if (!this.picking) return;
        ev.preventDefault(); ev.stopImmediatePropagation();
        this.handle(ev.detail.code);
      }, true);
      window.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && (this.picking || this.dlg)) this.cancel(); });
    },

    // ------------------------------------------------------------ Liste
    filtered() {
      const words = this.q.toLowerCase().split(/\s+/).filter(Boolean);
      return words.length ? this.lots.filter((l) => words.every((w) => l.search.includes(w))) : this.lots;
    },
    selectedIds() { return this.lots.filter((l) => this.sel[l.lot]).map((l) => l.lot); },
    get nSel() { return this.selectedIds().length; },
    toggleSel(l) { this.sel[l.lot] = !this.sel[l.lot]; },
    allShown() { const f = this.filtered(); return f.length > 0 && f.every((l) => this.sel[l.lot]); },
    toggleAll() { const on = !this.allShown(); for (const l of this.filtered()) this.sel[l.lot] = on; },
    async reload() {
      try { const r = await api("/api/v1/ohne-lagerort", undefined, "GET"); this.lots = r.lots; } catch (_) { /* Liste bleibt */ }
      const keep = new Set(this.lots.map((l) => l.lot));
      for (const k of Object.keys(this.sel)) if (!keep.has(Number(k))) delete this.sel[k];
    },

    // ------------------------------------------------------------ Ziehen
    dragStart(ev, l) {
      const ids = this.sel[l.lot] ? this.selectedIds() : [l.lot];
      this.dragIds = ids;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", ids.length === 1 ? l.name : ids.length + " Bestände");
      document.body.classList.add("lw-dragging");
    },
    endDrag() { this.dragIds = null; this.setHover(null); document.body.classList.remove("lw-dragging"); },
    setHover(el) {
      if (this.hover === el) return;
      if (this.hover) this.hover.classList.remove("drop-hover");
      this.hover = el;
      if (el) el.classList.add("drop-hover");
    },

    // ------------------------------------------------------------ Antippen / Scannen
    startPick() {
      if (!this.nSel) { toast("Erst einen oder mehrere Einträge antippen."); return; }
      this.picking = true;
      if (window.matchMedia("(max-width: 900px)").matches) this.open = false;  // Blick auf Wand/Baum frei
      document.body.classList.add("lw-picking");
    },
    cancel() {
      this.picking = false; this.dlg = null;
      document.body.classList.remove("lw-picking");
      if (this.camOn) this.stopCamera();
    },
    camHint() { return { title: "Ziel-Etikett scannen", text: "Fach oder Lagerort" }; },  // Scanner der HA-App
    async pickLoc() {  // v0.38.36: Ziel ohne Etikett – der Unterort ist im Dialog schon gewählt
      if (this.camOn) this.stopCamera();
      const l = await lwPlace.pick();
      if (l) await this.choose(l.id, this.selectedIds(), this.partial, { ...l, children: 0 });
    },
    async handle(code) {  // gescannter Code (Kamera oder Handscanner)
      try {
        const t = await api("/api/v1/ohne-lagerort/ziel?code=" + encodeURIComponent(code), undefined, "GET");
        await this.choose(t.id, this.selectedIds(), this.partial, t);
      } catch (e) { toast(e.message || "Kein Lagerort-Etikett"); }
    },

    // ------------------------------------------------------------ Ziel bestätigen und buchen
    async choose(locId, ids, partial, info) {
      if (!ids || !ids.length) { toast("Nichts ausgewählt."); return; }
      if (this.camOn) this.stopCamera();
      let t = info;
      if (!t) {
        try { t = await api("/api/v1/ohne-lagerort/ziel?location_id=" + locId, undefined, "GET"); } catch (e) { toast(e.message); return; }
      }
      const lots = this.lots.filter((l) => ids.includes(l.lot));
      if (t.children) {  // v0.38.25: Unterort wählen (Kästchen, Abteil …); Abbrechen lässt die Auswahl der Bestände stehen
        const same = lots.length && lots.every((l) => l.item === lots[0].item);
        const p = await lwPick.resolve(t, { item: same ? lots[0].item : 0 });
        if (!p) return;
        if (p.id !== t.id) t = { ...t, ...p };
      }
      const ask = partial && lots.some((l) => l.exact);
      if (!ask) { this.book(t.id, lots.map((l) => ({ lot_id: l.lot, quantity: null }))); return; }
      this.dlg = { target: t, dest: t.id, lots: lots.map((l) => ({ ...l, take: l.exact ? l.qty : null })), ask };
    },
    confirmDlg() {
      const d = this.dlg;
      for (const l of d.lots) {
        if (d.ask && l.exact && !(Number(l.take) > 0 && Number(l.take) <= l.qty)) { toast(`Menge für „${l.name}“: 1 bis ${l.qty}`); return; }
      }
      const moves = d.lots.map((l) => ({ lot_id: l.lot, quantity: d.ask && l.exact && Number(l.take) < l.qty ? Number(l.take) : null }));
      this.dlg = null;
      this.book(Number(d.dest), moves);
    },
    async book(locId, moves) {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await api("/api/v1/ohne-lagerort/einlagern", { location_id: locId, moves, label: lwLabel.mode() });
        this.cancel();
        this.sel = {};
        await this.reload();
        this.showSnack(r.message + lwLabel.text(r.label), r.undo);
        if (this.canLed && r.location && r.location.lit) api("/api/v1/locate", { purpose: "suche", location_id: locId }).catch(() => {});
        window.dispatchEvent(new CustomEvent("lw:stock-changed", { detail: { location_id: locId } }));
      } catch (e) { toast(e.message || "Fehler beim Einlagern"); } finally { this.busy = false; }
    },
    showSnack(text, undo) {
      clearTimeout(this._snackT);
      this.snack = { text, undo };
      this._snackT = setTimeout(() => { this.snack = null; }, 12000);
    },
    async undo() {
      const id = this.snack && this.snack.undo;
      if (!id) return;
      try {
        const r = await api("/api/v1/ohne-lagerort/rueckgaengig/" + id);
        this.showSnack(r.message, null);
        await this.reload();
        window.dispatchEvent(new CustomEvent("lw:stock-changed", {}));
      } catch (e) { this.showSnack(e.message, null); }
    },
  };
}
