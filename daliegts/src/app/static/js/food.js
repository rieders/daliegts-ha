// v0.38.32: Vorräte – Karte je Bestand mit „Verbraucht“, „½ übrig“, „Weggeworfen“, „Eingefroren“, dazu Scannen und Erfassen.
"use strict";

function foodPlus(n, unit) {  // Kurzwahl: heute + n Wochen/Monate/Jahre als JJJJ-MM-TT
  const d = new Date(), day = d.getDate();
  if (unit === "W") d.setDate(day + 7 * n);
  else { d.setDate(1); d.setMonth(d.getMonth() + n * (unit === "J" ? 12 : 1)); d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())); }
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}
const foodDate = (iso) => (iso ? iso.split("-").reverse().join(".") : "");
const foodNum = (v) => String(+(+v).toFixed(3)).replace(".", ",");

// Schnelleingabe fürs Datum (partials/mhd.html), beim Erfassen und beim Ändern gleich (v0.38.35). mhd(): Ziel {expiry, expiry_kind}
function mhdInput() {
  return {
    dateText: "", dateErr: "", photoBusy: false,
    mhdSet(iso) { this.mhd().expiry = iso; this.dateText = foodDate(iso); this.dateErr = ""; },
    quick(n, u) { this.mhdSet(foodPlus(n, u)); },
    wheel(iso) { this.mhdSet(iso); },
    async typed() {
      const o = this.mhd();
      this.dateErr = "";
      if (!this.dateText.trim()) { o.expiry = ""; return true; }
      if (this.dateText === foodDate(o.expiry)) return true;
      try { o.expiry = (await api("/api/v1/food/date", { raw: this.dateText })).date; this.dateText = foodDate(o.expiry); return true; }
      catch (e) { o.expiry = ""; this.dateErr = e.message; return false; }
    },
    async photo(ev) {
      const f = ev.target.files[0];
      ev.target.value = "";
      if (!f) return;
      this.photoBusy = true; this.dateErr = "";
      const fd = new FormData(); fd.append("photo", f);
      try { const r = await api("/api/v1/food/mhd-foto", fd); this.mhdSet(r.date); this.mhd().expiry_kind = r.kind; } catch (e) { this.dateErr = e.message; }
      this.photoBusy = false;
    },
  };
}

// Aktionen eines Bestands. after(item): Seite nachführen
function foodLot(lot, after) {
  return {
    ...mhdInput(),
    lot, busy: false, ask: "", reason: "abgelaufen", date: "", place: "", ed: { expiry: "", expiry_kind: "mhd" },
    mhd() { return this.ed; },
    async saveDate() {
      if (!(await this.typed())) return;
      if (!this.ed.expiry) { this.dateErr = "Bitte ein Datum angeben."; return; }
      await this.act("date", { ...this.ed });
    },
    open(what) {
      this.ask = this.ask === what ? "" : what;
      if (what === "frozen") this.date = foodPlus(3, "M");
      if (what === "date") { this.ed = { expiry: "", expiry_kind: this.lot.kind || "mhd" }; this.mhdSet(this.lot.expiry || ""); }
      if (what === "good") this.date = foodPlus(1, "W");
      if (what === "waste") this.reason = this.lot.state === "expired" ? "abgelaufen" : "verdorben";
    },
    async act(what, extra) {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await api(`/api/v1/food/lots/${this.lot.id}/action`, { what, ...(extra || {}) });
        toast({ used: "✅ Verbraucht: ", half: "½ verbraucht: ", waste: "🗑 Weggeworfen: ", frozen: "❄️ Eingefroren: ", good: "👍 Neues Datum: ", date: "📅 Datum gespeichert: ", nodate: "📅 Datum entfernt: " }[what] + this.lot.name);
        this.ask = "";
        this.lot = r.item.lots.find((l) => l.id === this.lot.id) || this.lot;
        if (after) after(r.item);
      } catch (e) { toast("Fehler: " + e.message, 4500); }
      this.busy = false;
    },
  };
}

// Laden an der Artikelseite: Grundpreis schon beim Tippen
function foodShop(d) {
  const num = (v) => { const s = String(v ?? "").trim(); return +(s.includes(",") ? s.replace(/\./g, "").replace(",", ".") : s) || 0; };
  return {
    ...d, all: false,
    base() {
      const p = num(this.price), q = num(this.size);
      if (!(p > 0)) return "";
      const eur = (v, u) => v.toFixed(2).replace(".", ",") + " €/" + u;
      if (this.unit === "kg") return eur(p, "kg");
      if (!(q > 0)) return "";
      const [u, n] = { g: ["kg", 1000], kg: ["kg", 1], ml: ["l", 1000], l: ["l", 1], Stk: ["Stk", 1] }[this.sizeUnit] || ["Stk", 1];
      return eur((p / q) * n, u);
    },
  };
}

// Liste (Vorräte, Läuft bald ab)
function foodList(rows) {
  return {
    rows,
    done(row, item) {
      const by = new Map(item.lots.map((l) => [l.id, l]));
      this.rows = this.rows.map((r) => (r.item_id === item.id ? by.get(r.id) : r)).filter((r) => r && (document.body.dataset.food !== "ablauf" || ["expired", "soon"].includes(r.state)));
      const have = new Set(this.rows.map((r) => r.id));
      if (document.body.dataset.food !== "ablauf") item.lots.filter((l) => !have.has(l.id)).forEach((l) => this.rows.push(l));
    },
  };
}

// Scannen: bekanntes Lebensmittel -> Karte, unbekanntes -> Formular mit Vorschlag von Open Food Facts
function foodScan(cfg) {
  const empty = () => ({ item_id: null, name: "", ingredient: "", brand: "", pack: "", unit: "Stk", quantity: 1, expiry: "", expiry_kind: "mhd", barcode: "", category: "", image_url: "" });
  return {
    ...cameraMixin(),
    ...mhdInput(),
    mhd() { return this.form; },
    input: "", busy: false, item: null, lotId: null, form: null, note: "", location: cfg.location || "", saved: [],
    init() {
      if (!this.location) this.location = lwPlace.code();
      window.addEventListener("lw:place", (e) => { if (e.detail) this.location = e.detail.code; });
      lwCollListen(this);
      this.camWatch();
      if (cfg.item) this.load({ item: cfg.item });
      else if (cfg.barcode) this.handle(cfg.barcode);
      else if (lwScanDevice() !== "hand") this.camAutostart(cfg.camAutostart);
      if (!cfg.item && !cfg.barcode) this.$nextTick(() => lwFocus(this.$refs.scan));
    },
    camHint() { return { title: "Lebensmittel scannen", text: this.saved.length ? this.saved.length + " erfasst" : "" }; },
    submitInput() { const v = this.input.trim(); this.input = ""; if (v) this.handle(v); },
    handle(code) { return this.load({ code }); },
    async load(q) {
      this.busy = true; this.note = "";
      let r;
      try { r = await api("/api/v1/food/lookup?" + new URLSearchParams(q), undefined, "GET"); }
      catch (e) {
        this.busy = false; this.note = e.message;
        if (q.code && !/^\d+$/.test(q.code)) { this.fresh({ name: q.code }); this.note = ""; }  // Name getippt: lose Ware
        return;
      }
      this.busy = false;
      if (r.status === "location") {
        const l = await this.pickSub(r.location, {});
        if (!l) return;
        if (lwPlace.on()) await lwPlace.set(l); else { this.location = l.code; lwLoc.note(l); toast("📍 Lagerort: " + (l.path || l.name)); }
      } else if (r.status === "other") this.note = `„${r.name}“ ist kein Lebensmittel.`;
      else if (r.status === "known") {
        this.lotId = r.lot; this.form = null; this.item = r.item;
        if (!r.item.lots.length || !r.item.food) this.again();
      } else {
        this.fresh({ barcode: r.code, ...(r.hit ? { name: r.hit.name, ingredient: r.hit.ingredient, brand: r.hit.brand, category: r.hit.category, image_url: r.hit.image_url,
          pack: r.hit.pack_qty ? foodNum(r.hit.pack_qty) + " " + r.hit.pack_unit : "" } : {}) });
        this.note = r.note;
      }
    },
    fresh(d) { this.item = null; this.lotId = null; this.dateText = ""; this.dateErr = ""; this.form = { ...empty(), ...(d || {}) }; },
    again() {  // bekannter Artikel, weitere Packung mit eigenem Datum
      const i = this.item;
      this.dateText = ""; this.dateErr = "";
      this.form = { ...empty(), item_id: i.id, name: i.name, ingredient: i.ingredient, brand: i.brand, unit: i.unit, pack: i.pack_qty ? foodNum(i.pack_qty) + " " + i.pack_unit : "" };
    },
    async save() {
      if (this.busy || !(await this.typed())) return;
      if (!this.form.name.trim()) { toast("Name fehlt."); return; }
      const f = this.form, m = /^\s*([\d.,]+)\s*([a-zäöü]+)\s*$/i.exec(f.pack);
      if (f.pack.trim() && !m) { toast("Packungsgröße bitte wie „500 g“ oder „1,5 l“.", 3500); return; }
      this.busy = true;
      try {
        const r = await api("/api/v1/food", { ...f, pack: undefined, pack_qty: m ? +m[1].replace(",", ".") : null, pack_unit: m ? m[2] : "", quantity: +String(f.quantity).replace(",", "."),
          location: this.location, label: lwLabel.mode() });
        lwLabel.toast(`✔ ${r.item.name}${f.expiry ? " bis " + foodDate(f.expiry) : ""}`, r.label);
        this.saved.unshift({ name: r.item.name, expiry: foodDate(f.expiry), id: r.item.id, k: Date.now() });
        this.form = null; this.item = null; this.note = "";
        lwPlace.refresh();
        this.$nextTick(() => lwFocus(this.$refs.scan));
      } catch (e) { toast("Fehler: " + e.message, 4500); }
      this.busy = false;
    },
  };
}
