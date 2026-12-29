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

function receiptNew(today) {
  return {
    busy: false, err: "", r: null, dup: false,
    async read(ev) {
      const files = [...ev.target.files].slice(0, 3);
      if (!files.length) return;
      this.busy = true; this.err = "";
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      ev.target.value = "";
      try {
        const r = await api("/api/v1/receipts/read", fd);
        this.r = { ...r, date: r.date || "", total: r.total ? priceIn(r.total.toFixed(2)) : "", lines: r.lines.map((l) => ({ ...l, qty: priceIn(l.qty), unit_price: priceIn(l.unit_price), discount: priceIn(l.discount) })) };
      } catch (e) { this.err = e.message; }
      this.busy = false;
    },
    blank() { this.r = { source: "manuell", shop: "", date: today, total: "", warning: "", lines: [this.row()] }; },
    row() { return { text: "", qty: "1", unit: "Stk", unit_price: "", discount: "0" }; },
    amount(l) { return priceNum(l.qty) * priceNum(l.unit_price) - priceNum(l.discount); },
    sum() { return this.r.lines.reduce((a, l) => a + this.amount(l), 0); },
    async save(force) {
      this.busy = true; this.err = ""; this.dup = false;
      try { lwGo((await api("/api/v1/receipts", { ...this.r, lines: this.r.lines.filter((l) => l.text.trim()), force: !!force })).url); return; }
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
