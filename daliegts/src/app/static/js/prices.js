// v0.38.33: Preise – Tooltip im Liniendiagramm, Kassenbon lesen und bestätigen, Bonzeilen zuordnen
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-linechart]").forEach((box) => {
    const pts = JSON.parse(box.dataset.linechart), svg = box.querySelector("svg"), tip = box.querySelector(".lc-tip"), cross = box.querySelector(".cross");
    const show = (ev) => {
      const r = svg.getBoundingClientRect(), k = svg.viewBox.baseVal.width / r.width, x = (ev.clientX - r.left) * k;
      const p = pts.reduce((a, b) => (Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a));
      cross.setAttribute("x1", p.x); cross.setAttribute("x2", p.x); cross.removeAttribute("hidden");
      tip.textContent = p.text; tip.hidden = false;
      tip.style.left = Math.max(0, Math.min(r.width - tip.offsetWidth, p.x / k - tip.offsetWidth / 2)) + "px";
    };
    svg.addEventListener("pointermove", show); svg.addEventListener("pointerdown", show);
    svg.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("hidden", ""); });
  });
});

const priceNum = (v) => { const s = String(v ?? "").trim(); return +(s.includes(",") ? s.replace(/\./g, "").replace(",", ".") : s) || 0; };
const priceEur = (v) => (+v).toFixed(2).replace(".", ",") + " €";
const priceIn = (v) => String(v).replace(".", ",");

// v0.38.37: Android kann die HA-App beenden, solange die Dateiauswahl davorliegt. Stand und Dateien bleiben deshalb 30 min gemerkt:
// der Stand in sessionStorage und (übersteht auch ein Ende der App) localStorage, die verkleinerten Dateien in IndexedDB.
const LW_BON = "lw-bon", LW_BON_MAX = 15 * 1024 * 1024;
const lwBon = {
  set(x) { const s = JSON.stringify({ ...x, t: Date.now() }); for (const n of ["sessionStorage", "localStorage"]) try { window[n].setItem(LW_BON, s); } catch (_) { /* voll/privat */ } },
  get() {
    for (const n of ["sessionStorage", "localStorage"]) try {
      const x = JSON.parse(window[n].getItem(LW_BON) || "null");
      if (x && Date.now() - x.t < LW_DRAFT_TTL) return x;
    } catch (_) { /* egal */ }
    return null;
  },
  clear() { for (const n of ["sessionStorage", "localStorage"]) try { window[n].removeItem(LW_BON); } catch (_) { /* egal */ } },
  store() { return lwDraftBackend("bon"); },
  async keep(files) { try { const recs = []; for (const f of files) recs.push(await lwBlobRec(f)); await this.store().put("files:bon", { ts: Date.now(), files: recs }); } catch (_) { /* ohne Absicherung weiter */ } },
  async files() { try { const d = await lwDraftRead(this.store()); return ((d && d.files.bon && d.files.bon.files) || []).map((r, i) => lwRecFile(r, i)); } catch (_) { return []; } },
  async forget() { this.clear(); try { await this.store().clear(); } catch (_) { /* egal */ } },
};

function receiptNew(cfg) {
  const edit = (r) => ({ ...r, date: r.date || "", total: r.total ? priceIn(r.total.toFixed(2)) : "", lines: r.lines.map((l) => ({ ...l, qty: priceIn(l.qty), unit_price: priceIn(l.unit_price), discount: priceIn(l.discount) })) });
  return {
    busy: false, err: "", r: cfg.preset ? edit(cfg.preset) : null, dup: false, step: "", pct: 0, secs: 0, lost: "", kept: [],
    async init() {
      if (cfg.inbox) return;  // liegt auf dem Server, nichts zu merken
      this.$watch("r", (r) => { if (r && !this.saved) lwBon.set({ phase: "check", r: JSON.parse(JSON.stringify(r)) }); });
      const pick = this.$root.querySelector("input[type=file]");
      pick.addEventListener("click", () => { if (!this.kept.length) lwBon.set({ phase: "pick" }); });
      pick.addEventListener("cancel", () => { if (!this.kept.length) lwBon.clear(); });
      const x = lwBon.get();
      if (!x) return;
      if (x.phase === "check" && x.r) { this.r = x.r; this.lost = "Nicht gespeicherter Bon von eben, hier geht es weiter."; return; }
      if (x.phase === "read") {
        this.lost = "Das Einlesen wurde unterbrochen, der Bon ist noch nicht gelesen.";
        this.kept = await lwBon.files();
        if (!this.kept.length) lwBon.clear();
        return;
      }
      this.lost = "Die Dateiauswahl wurde unterbrochen, die Datei kam nicht an.";
      lwBon.clear();  // Hinweis nur einmal
    },
    async read(ev) {
      const files = [...ev.target.files].slice(0, 3);
      ev.target.value = "";
      if (files.length) await this.send(files);
    },
    // verkleinern -> merken -> im Hintergrund hochladen und lesen. Die Seite wechselt dabei nie.
    async send(files) {
      if (this.busy) return;
      this.busy = true; this.err = this.lost = ""; this.secs = 0; this.pct = 5;
      const t0 = Date.now(), tick = setInterval(() => { this.secs = Math.round((Date.now() - t0) / 1000); if (this.pct >= 50 && this.pct < 95) this.pct += (95 - this.pct) * 0.04; }, 1000);
      try {
        const out = [];
        for (const [i, f] of files.entries()) {  // nacheinander: nie zwei große Fotos gleichzeitig im Speicher
          this.step = (files.length > 1 ? `Datei ${i + 1} von ${files.length}` : "Datei") + " wird vorbereitet …";
          out.push(await lwShrink(f));
          this.pct = 5 + 45 * (i + 1) / files.length;
        }
        if (out.reduce((a, f) => a + f.size, 0) > LW_BON_MAX) throw new Error("Zu groß: zusammen höchstens 15 MB.");
        this.kept = out;
        lwBon.set({ phase: "read" });
        await lwBon.keep(out);
        this.step = "Bon wird hochgeladen und gelesen …"; this.pct = 50;
        const fd = new FormData();
        out.forEach((f) => fd.append("files", f, f.name));
        const r = await api("/api/v1/receipts/read", fd);
        this.kept = []; this.r = edit(r);
      } catch (e) { this.err = e.status === 413 ? "Zu groß: zusammen höchstens 15 MB." : e instanceof TypeError ? "Keine Verbindung zu DaLiegt’s. Die Datei ist noch da, bitte „Nochmal einlesen“." : e.message; }
      if (this.err && !this.kept.length) lwBon.clear();  // nichts da zum Fortsetzen
      clearInterval(tick);
      this.busy = false;
    },
    async drop() { this.r = null; this.err = this.lost = ""; this.kept = []; await lwBon.forget(); },
    blank() { this.r = { source: "manuell", shop: "", date: cfg.today, total: "", warning: "", lines: [this.row()] }; },
    row() { return { text: "", qty: "1", unit: "Stk", unit_price: "", discount: "0" }; },
    amount(l) { return priceNum(l.qty) * priceNum(l.unit_price) - priceNum(l.discount); },
    sum() { return this.r.lines.reduce((a, l) => a + this.amount(l), 0); },
    async save(force) {
      this.busy = true; this.err = ""; this.dup = false;
      try {
        const url = (await api("/api/v1/receipts", { ...this.r, lines: this.r.lines.filter((l) => l.text.trim()), force: !!force, inbox: cfg.inbox })).url;
        this.saved = true;
        if (!cfg.inbox) await lwBon.forget();
        lwGo(url); return;
      }
      catch (e) { this.err = e.message; this.dup = e.status === 409; }
      this.busy = false;
    },
  };
}

function receiptLines(cfg) {
  return {
    lines: cfg.lines, find: 0, q: "", hits: [], neu: 0, name: "", pack: "", busy: false, place: lwPlace.code(), pick: [],
    init() { this.pick = this.lines.filter((l) => l.status === "mapped" && !l.stocked).map((l) => l.id); },
    openN() { return this.lines.filter((l) => l.status === "open").length; },
    async set(l, body) {
      this.busy = true;
      try {
        const r = await api("/api/v1/receipts/lines/" + l.id, body);
        this.find = this.neu = 0; this.q = ""; this.hits = [];
        const i = this.lines.findIndex((x) => x.id === l.id);
        this.lines[i] = r.line;
        this.lines.filter((x) => x.id !== l.id && x.status !== "mapped" && x.text === l.text && x.shop === l.shop && body.what !== "reopen").forEach((x) => { x.status = r.line.status; x.item = r.line.item; x.suggest = []; if (x.status === "mapped") this.pick.push(x.id); });
        this.pick = this.pick.filter((x) => x !== l.id);
        if (r.line.status === "mapped" && !r.line.stocked) this.pick.push(l.id);
        toast(body.what === "reopen" ? "Zuordnung aufgehoben" : body.what === "ignore" ? "Wird künftig ignoriert" : `✔ ${r.line.item.name}` + (r.count > 1 ? ` (${r.count} Zeilen)` : ""));
      } catch (e) { toast("Fehler: " + e.message, 4500); }
      this.busy = false;
    },
    async search() { this.hits = await api("/api/v1/receipts/foods?q=" + encodeURIComponent(this.q), undefined, "GET").catch(() => []); },
    startNew(l) { this.neu = this.neu === l.id ? 0 : l.id; this.find = 0; this.name = l.nice; this.pack = ""; },
    async stock() {
      if (!(await lwLoc.ok(this.$root))) return;
      this.busy = true;
      try {
        const r = await api(`/api/v1/receipts/${cfg.id}/stock`, { lines: this.pick, location: this.place });
        this.lines.forEach((l) => { if (this.pick.includes(l.id)) l.stocked = true; });
        this.pick = [];
        toast(`✔ ${r.count} als Vorrat eingebucht – MHD bitte unter Vorräte nachtragen`, 4500);
        lwPlace.refresh();
      } catch (e) { toast("Fehler: " + e.message, 4500); }
      this.busy = false;
    },
  };
}
