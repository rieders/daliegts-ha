// v0.38.31: „Hier einbuchen“ – aktiver Lagerort dieses Geräts. Leiste oben auf jeder Seite, gilt bis ✕ oder bis zu einem anderen Ort.
//   lwPlace.on() / lwPlace.code()     aktiv? / Ortscode zum Vorbelegen
//   lwPlace.set(ort)                  aktivieren bzw. wechseln, ort: { id, name, path?, code? }
//   lwPlace.choose()                  aktiven Ort ohne Etikett wählen: Suche, zuletzt benutzt, Favoriten, Durchklicken
//   await lwPlace.pick(o)             derselbe Dialog für ein Feld oder eine Buchung (v0.38.36): gewählter Ort oder null
//   lwPlace.refresh()                 Zähler neu holen (nach einer Buchung)
"use strict";

const lwPlace = {
  KEY: "lw-place", RECENT: "lw-place-recent",
  st: null, live: null, dlg: null, done: null, opts: null,

  load() { try { this.st = JSON.parse(localStorage.getItem(this.KEY) || "null"); } catch (_) { this.st = null; } },
  store() { try { if (this.st) localStorage.setItem(this.KEY, JSON.stringify(this.st)); else localStorage.removeItem(this.KEY); } catch (_) { /* privat */ } },
  recent() { try { return JSON.parse(localStorage.getItem(this.RECENT) || "[]"); } catch (_) { return []; } },
  remember(id) { try { localStorage.setItem(this.RECENT, JSON.stringify([id, ...this.recent().filter((x) => x !== id)].slice(0, 5))); } catch (_) { /* privat */ } },
  choices() { return api("/api/v1/place/choices?recent=" + this.recent().join(","), undefined, "GET"); },
  bar() { return document.getElementById("place-bar"); },
  on() { return !!(this.st && this.bar()); },
  code() { return this.on() ? this.st.code : ""; },
  short(path) { return String(path || "").split(" / ").join(" › "); },

  // keep: nur den Platz innerhalb des Orts wechseln (Setzkasten-Fach) – Zähler und Modus laufen weiter
  async set(loc, o) {
    o = o || {};
    const was = this.st, keep = o.keep && was;
    if (was && was.id === loc.id && !o.keep) { toast("📥 Hier wird schon eingebucht: " + was.name); return; }
    let r;
    try { r = await api(`/api/v1/place/${loc.id}` + (keep ? `?since=${was.since}&root=${was.root}` : ""), undefined, "GET"); }
    catch (e) { toast("Ort nicht übernommen: " + e.message, 4000); return; }
    this.st = { id: r.id, code: r.code, name: r.name, path: r.path, children: r.children, root: r.root, rootName: r.root_name, since: keep ? was.since : r.mark };
    this.store();
    this.remember(r.id);
    this.show(r);
    toast((was ? "📥 Aktiver Ort gewechselt: " : "📥 Einbuchen in: ") + r.name, 2500);
    window.dispatchEvent(new CustomEvent("lw:place", { detail: this.st }));
    this.fill(true);
  },
  clear() {
    this.st = null;
    this.store();
    this.show(null);
    window.dispatchEvent(new CustomEvent("lw:place", { detail: null }));
  },
  async refresh() {
    if (!this.on()) return;
    const st = this.st;
    let r;
    try { r = await api(`/api/v1/place/${st.id}?since=${st.since}&root=${st.root}`, undefined, "GET"); } catch (e) {
      if (e.status === 404 && this.st === st) { this.clear(); toast("Der aktive Ort wurde gelöscht.", 4000); }
      return;
    }
    if (this.st !== st) return;
    if (r.path !== st.path || r.name !== st.name) { Object.assign(st, { path: r.path, name: r.name, code: r.code }); this.store(); }
    this.show(r);
    const page = document.querySelector("[data-place-live]");  // Ort-Seite: neue Einträge sofort zeigen
    if (page && r.count !== undefined) {
      const seen = this.live;
      this.live = r.count;
      if (seen !== null && seen !== r.count && !document.querySelector("dialog[open]") && !document.activeElement.matches("input, textarea, select")) location.reload();
    }
  },
  show(r) {
    const b = this.bar();
    if (!b) return;
    b.hidden = !this.st;
    document.documentElement.classList.toggle("has-place", !!this.st);
    document.querySelectorAll("[data-place-set]").forEach((x) => { x.hidden = !!(this.st && JSON.parse(x.dataset.placeSet).id === this.st.id); });
    if (!this.st) return;
    const q = (s) => b.querySelector(s);
    q(".pb-path").textContent = this.short(this.st.path);
    q(".pb-path").href = lwUrl("/orte/" + this.st.id);
    q("[data-pb=sub]").hidden = !(r ? r.root_children : this.st.children || this.st.root !== this.st.id);
    const n = r ? r.count : 0;
    q(".pb-count").hidden = !n;
    q(".pb-count").textContent = n + " hier eingebucht";
    const u = q("[data-pb=undo]");
    u.hidden = !(r && r.last);
    if (r && r.last) { u.dataset.id = r.last.id; u.title = "Rückgängig: " + r.last.text; }
  },
  async undo(id) {
    try { const r = await api("/api/v1/place/undo", { movement_id: +id }); toast("↶ Zurückgenommen: " + r.name, 3000); }
    catch (e) { toast(e.message, 5000); }
    await this.refresh();
    window.dispatchEvent(new CustomEvent("lw:place-undo"));
  },
  async sub() {
    const l = await lwPick.open({ id: this.st.root, children: 1 }, { want: "in" });
    if (l && l.id !== this.st.id) await this.set(l, { keep: true });
  },

  // ---------------------------------------------------------------- Neuanlage: Ort und Menge 1 vorbelegen
  FORMS: /^\/(artikel\/(neu|erkennen)|sammlung\/(tontraeger|buecher|videos)\/neu|katalog)/,
  path() { return location.pathname.slice((window.LW_PREFIX || "").length) || "/"; },
  fill(changed) {
    if (!this.on() || !this.FORMS.test(this.path())) return;
    document.querySelectorAll("main form input[name=location]").forEach((inp) => {
      if (inp.value && !(changed && inp.dataset.placed === inp.value)) return;
      inp.value = inp.dataset.placed = this.st.code;
      inp.title = this.st.path;
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      const n = inp.form.querySelector("input[name=quantity]");
      if (n && !(+n.value)) n.value = 1;
    });
  },

  // ---------------------------------------------------------------- Auswahl ohne Etikett
  pick(o) {
    if (this.done) this.done(null);
    return new Promise((done) => { this.done = done; this.opts = { want: "in", ...o }; this.showDlg(); });
  },
  choose() { this.done = null; this.opts = { want: "in" }; return this.showDlg(); },
  async showDlg() {
    if (!this.dlg) this.build();
    const d = this.dlg;
    d.q("input").value = "";
    d.q(".plc-hits").textContent = "";
    d.showModal();
    lwFocus(d.q("input"));
    try {
      const r = await this.choices();
      this.list(d.q(".plc-lists"), [["📥 Aktiver Ort", this.done && this.on() ? [this.st] : []], ["⭐ Favoriten", r.favorites], ["🕘 Zuletzt benutzt", r.recent], ["Durchklicken", r.roots, true]]);
    } catch (e) { toast(e.message, 4000); }
  },
  list(box, groups) {
    box.textContent = "";
    groups.forEach(([title, rows, browse]) => {
      if (!rows.length) return;
      const h = document.createElement("div");
      h.className = "small muted plc-h"; h.textContent = title; box.append(h);
      rows.forEach((l) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "btn plc-i"; b.dataset.id = l.id;
        const n = document.createElement("b"), p = document.createElement("span");
        n.textContent = l.name + (browse && l.children ? " ›" : ""); p.className = "small muted"; p.textContent = browse ? "" : this.short(l.path);
        b.append(n, p);
        b.addEventListener("click", () => this.take(l));
        box.append(b);
      });
    });
  },
  async take(l) {  // Ort mit Unterorten: Stufe für Stufe weiter (Raster zum Antippen), „Hier“ nimmt den ganzen Ort
    const r = l.children ? await lwPick.open(l, this.opts) : l;
    if (!r) return;
    const done = this.done;
    this.done = null;
    this.dlg.close();
    if (done) { this.remember(r.id); done(r); } else await this.set(r);
  },
  build() {
    const d = this.dlg = document.createElement("dialog");
    d.className = "lpk plc";
    d.setAttribute("aria-label", "Ort wählen");
    d.innerHTML = `<div class="lpk-head"><b class="lpk-title">📍 Ort wählen</b><button type="button" class="btn sm ghost" data-x aria-label="Abbrechen">✕</button></div>
      <input type="search" placeholder="Suchen: Name, Code oder Pfad, z. B. „sideboard b1“" autocomplete="off" aria-label="Lagerort suchen">
      <div class="lpk-body"><div class="plc-hits"></div><div class="plc-lists"></div></div>`;
    d.q = (s) => d.querySelector(s);
    document.body.append(d);
    d.q("[data-x]").addEventListener("click", () => d.close());
    d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
    d.addEventListener("close", () => { const done = this.done; this.done = null; if (done) done(null); });  // abgebrochen
    d.addEventListener("keydown", (e) => {  // ↑/↓ durch die Einträge, Enter nimmt den markierten
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = [d.q("input"), ...d.querySelectorAll(".plc-i")].filter((x) => x.getClientRects().length), i = all.indexOf(document.activeElement);
      e.preventDefault();
      all[Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))].focus();
    });
    let t = 0, run = 0;
    const search = async (enter) => {
      const v = d.q("input").value.trim(), n = ++run;
      d.q(".plc-lists").hidden = !!v;
      if (!v) { d.q(".plc-hits").textContent = ""; return; }
      if (enter) { const r = await scanResolve(v); if (n === run && r && r.kind === "location") { this.take(r.location); return; } }
      const rows = await api("/orte/suche?q=" + encodeURIComponent(v), undefined, "GET").catch(() => []);
      if (n !== run) return;
      if (enter && rows.length && (rows.length === 1 || (rows[0].exact && !rows[1].exact))) { this.take(rows[0]); return; }
      this.list(d.q(".plc-hits"), [[rows.length ? "Treffer" : "Nichts gefunden", rows.length ? rows.slice(0, 12) : [{ id: 0 }]]]);
      if (!rows.length) d.q(".plc-hits .plc-i").remove();
    };
    d.q("input").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => search(false), 250); });
    d.q("input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(t); search(true); } });
  },

  // Etikett gescannt (Handscanner auf einer beliebigen Seite). true = erledigt
  async scanned(r, code) {
    if (!this.on() || !r) return false;
    if (r.kind === "location") { const l = await lwPick.resolve(r.location, { want: "in" }); if (l) await this.set(l); return true; }
    if (r.kind === "item" || r.kind === "lot") { lwGo("/scan?kamera=0&unbekannt=" + encodeURIComponent(code)); return true; }  // Karte „+1 hier“
    return false;
  },
};
lwPlace.load();
window.lwPlace = lwPlace;

document.addEventListener("DOMContentLoaded", () => {
  const b = lwPlace.bar();
  if (!b) return;
  lwPlace.show(null);
  document.addEventListener("click", (e) => {
    const s = e.target.closest("[data-place-set]");
    if (s) { e.preventDefault(); lwPlace.set(JSON.parse(s.dataset.placeSet)); return; }
    const x = e.target.closest("[data-pb]");
    if (!x) return;
    const f = x.dataset.pb;
    if (f === "off") { lwPlace.clear(); toast("Einbuchen beendet"); } else if (f === "undo") lwPlace.undo(x.dataset.id); else if (f === "sub") lwPlace.sub(); else lwPlace.choose();
  });
  lwPlace.refresh();
  lwPlace.fill();
  document.body.addEventListener("htmx:afterSwap", () => lwPlace.fill());
  setInterval(() => { if (lwVisible() && document.querySelector("[data-place-live]")) lwPlace.refresh(); }, 8000);
});
window.addEventListener("pageshow", (e) => { if (e.persisted) { lwPlace.load(); lwPlace.show(null); lwPlace.refresh(); } });
document.addEventListener("visibilitychange", () => { if (lwVisible()) lwPlace.refresh(); });
window.addEventListener("storage", (e) => { if (e.key === lwPlace.KEY) { lwPlace.load(); lwPlace.show(null); lwPlace.refresh(); } });  // anderer Tab

// Karte zu einem bekannten Artikel bei aktivem Ort: „+1 hier zubuchen“, „hierher umlagern“ – nichts ohne Tippen
function placeItem(itemId, done) {
  return {
    it: null, busy: false, on: lwPlace.on(), name: "",
    init() {
      const sync = () => { this.on = lwPlace.on(); this.name = this.on ? lwPlace.st.name : ""; };
      sync();
      window.addEventListener("lw:place", sync);
      this.reload();
    },
    async reload() { this.it = await api("/api/v1/items/" + itemId, undefined, "GET").catch(() => null); },
    others() { return this.it && this.on ? this.it.lots.filter((l) => l.location_id !== lwPlace.st.id && !["lost", "used"].includes(l.status) && (l.quantity > 0 || l.stock_mode !== "exact")) : []; },
    async book(path, body, text) {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await api(path, { ...body, location: lwPlace.st.id, label: window.lwLabel ? lwLabel.mode() : "" });
        if (window.lwLabel) lwLabel.toast(text, r.label); else toast(text);
        await lwPlace.refresh();
        if (done) done();
      } catch (e) { toast("Fehler: " + e.message, 4000); }
      this.busy = false;
    },
    add() { return this.book("/api/v1/stock/add", { item_id: itemId, quantity: 1, note: "Hier einbuchen" }, `✔ +1 ${this.it.name} → ${this.name}`); },
    move(l) { return this.book("/api/v1/stock/move", { lot_id: l.id }, `✔ ${this.it.name} → ${this.name}`); },
  };
}
