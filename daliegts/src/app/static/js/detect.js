// v0.38.28: Sammlung automatisch erkennen – gemeinsam für die Scan-Seite und „Sammlung scannen“.
// Das Ergebnis der Erkennung geht über sessionStorage an die Anlegen-Seite, damit dort nicht noch einmal gesucht wird.
"use strict";

const LW_DETECT = "lw-detect", LW_STACK = "lw-coll-scan-done";
const LW_KINDS = { record: { icon: "💿", label: "Tonträger", url: "/sammlung/tontraeger/neu", param: "barcode" },
  book: { icon: "📖", label: "Buch", url: "/sammlung/buecher/neu", param: "isbn" },
  video: { icon: "🎬", label: "Video", url: "/sammlung/videos/neu", param: "barcode" },
  food: { icon: "🥫", label: "Lebensmittel", url: "/vorraete/erfassen", param: "barcode" } };
const lwCodeKey = (c) => String(c || "").toUpperCase().replace(/[^0-9X]/g, "").replace(/^0+/, "");

function lwDetect(code, fresh) { return api("/api/v1/collection/detect", { code, fresh: !!fresh }); }
// res: Antwort der Erkennung; hit: gewählter Treffer (sonst entscheidet die Anlegen-Seite); o: { ort, stapel, foto }
function lwDetectUrl(kind, res, hit, o) {
  const k = LW_KINDS[kind], q = new URLSearchParams({ [k.param]: res.code });
  o = o || {};
  if (o.ort) q.set("ort", o.ort);
  if (o.stapel) q.set("stapel", o.stapel === "scan" ? "scan" : "1");  // scan: danach zurück zum grünen Scanner (v0.38.31)
  if (o.foto) q.set("foto", "1");
  try {
    const all = (res[kind] || {}).hits || [];  // eindeutig: nur der eine Treffer, die Anlegen-Seite füllt sich damit gleich aus
    sessionStorage.setItem(LW_DETECT, JSON.stringify({ kind, code: res.code, t: Date.now(), book: res.book, notes: res.notes || [],
      hits: hit ? [hit] : res.sure && res.kind === kind ? all.slice(0, 1) : all }));
  } catch (_) { /* dann sucht die Seite selbst */ }
  return k.url + "?" + q;
}
function lwDetectOpen(kind, res, hit, o) { lwGo(lwDetectUrl(kind, res, hit, o)); }
// Auf der Anlegen-Seite: Ergebnis zu genau diesem Code einmal abholen, höchstens 10 min alt; sonst null
function lwDetectTake(kind, code) {
  try {
    const x = JSON.parse(sessionStorage.getItem(LW_DETECT) || "null");
    sessionStorage.removeItem(LW_DETECT);
    return x && x.kind === kind && lwCodeKey(x.code) === lwCodeKey(code) && Date.now() - x.t < 600000 ? x : null;
  } catch (_) { return null; }
}

// ---------------------------------------------------------------- Stapel („Sammlung scannen“)
const lwStack = {
  on() { return ["1", "scan"].includes(new URLSearchParams(location.search).get("stapel")); },
  list() { try { return JSON.parse(sessionStorage.getItem(LW_STACK) || "[]"); } catch (_) { return []; } },
  store(l) { try { sessionStorage.setItem(LW_STACK, JSON.stringify(l.slice(0, 500))); } catch (_) { /* egal */ } },
  entry(kind, x) {
    if (x.name && x.kind) return x;
    const name = kind === "record" ? [x.artist, x.album].filter(Boolean).join(" – ") : x.name || x.title;
    return { kind, name, sub: [x.year, x.medium].filter(Boolean).join(" · "), url: x.url, location: x.location || "", thumb: x.thumb || (x.covers || {}).front || "" };
  },
  // Anlegen-Seite aus dem Stapel heraus: nach dem Speichern bzw. Abbrechen zurück zum nächsten Code. false: normaler Weg
  back(kind, saved) {
    if (!this.on()) return false;
    if (new URLSearchParams(location.search).get("stapel") === "scan") { lwGo("/scan"); return true; }
    if (saved) this.store([this.entry(kind, saved), ...this.list()]);
    lwGo("/sammlung/scannen");
    return true;
  },
};
// Handscanner, während der Cursor in keinem Feld steht: der Code gehört der Sammlungs-Seite
function lwCollListen(cmp) { window.addEventListener("lw:scan", (e) => { e.preventDefault(); if (typeof beep === "function") beep(); cmp.handle(e.detail.code); }); }

function collScan(cfg) {
  const KEY = "lw-coll-scan";
  return {
    ...cameraMixin(),
    set: { location: "", auto_save: true }, input: "", queue: [], working: false, pending: [], done: [], seq: 0, kinds: LW_KINDS,
    init() {
      try { Object.assign(this.set, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (_) { /* egal */ }
      if (cfg.location || lwPlace.on()) this.set.location = cfg.location || lwPlace.code();
      window.addEventListener("lw:place", (e) => { if (e.detail) this.set.location = e.detail.code; });
      this.done = lwStack.list();
      this.$watch("set", (v) => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch (_) { /* egal */ } });
      this.$watch("done", (v) => lwStack.store(v));
      lwCollListen(this);
      this.camWatch();
      if (lwScanDevice() !== "hand") this.camAutostart(cfg.camAutostart);  // PC mit Handscanner: das Feld genügt
      this.focusScan();
    },
    focusScan() {
      setTimeout(() => {
        const a = document.activeElement, el = document.querySelector('[x-ref="scan"]');
        if (!el || (a && a !== el && a.matches("input, select, textarea"))) return;  // dort wird getippt
        lwFocus(el);
      }, 0);
    },
    handle(code) { this.openBefore = this.pending.length; this.enqueue({ code }); },
    camHint() { return { title: "Sammlung scannen", text: this.done.length + " erfasst" }; },
    async camSeries() {  // Scanner der HA-App: gleich weiter, solange keine neue Rückfrage offen ist
      while (this.working) await new Promise((r) => setTimeout(r, 100));
      return this.pending.length <= (this.openBefore || 0);
    },
    submitInput() { const v = this.input.trim(); this.input = ""; if (v) this.handle(v); this.focusScan(); },
    async enqueue(job) {
      this.queue.push(job);
      if (this.working) return;
      this.working = true;
      while (this.queue.length) await this.run(this.queue.shift());
      this.working = false;
      this.focusScan();
    },
    ask(p) {
      p = { key: ++this.seq, notes: [], ...p };
      this.pending.unshift(p);
      this.$nextTick(() => askShow(document.getElementById("ask-" + p.key), true));
    },
    drop(p) { this.pending = this.pending.filter((x) => x !== p); this.focusScan(); },
    // job: { code, dup } neuer Scan · { res, kind, hit, dup, extra } gewählten Treffer speichern
    async run(job) {
      const label = "Code " + (job.code || (job.res || {}).code);
      try {
        if (job.kind) { await this.save(job); return; }
        const r = await lwDetect(job.code, !!job.dup);
        if (r.status === "location") {
          const l = await lwPick.resolve(r.location, {});
          if (l && lwPlace.on()) await lwPlace.set(l);
          else if (l) { this.set.location = l.code; lwLoc.note(l); toast("📍 Lagerort für den Stapel: " + l.path); }
        } else if (r.status === "known") this.ask({ kind: "known", label, known: r, code: job.code });
        else if (r.status === "label") this.ask({ kind: "label", label, code: job.code });
        else if (r.kind && r.sure && this.set.auto_save) await this.save({ res: r, kind: r.kind, hit: r.kind === "book" ? r.book : r[r.kind].hits[0], dup: job.dup });
        else this.ask({ kind: "choose", label, res: r, notes: r.notes, dup: job.dup, item: { name: r.product || "", qty: 1 }, itemOpen: false });
      } catch (e) { this.ask({ kind: "error", label, message: e.message, job }); }
    },
    async save(job) {
      const { res, kind, hit } = job, dup = job.dup || "";
      let r;
      try {
        if (kind === "book") {
          const fd = new FormData();
          for (const k of ["title", "subtitle", "publisher", "year", "edition", "language", "pages", "series", "series_number", "genre", "binding"]) if (hit[k]) fd.set(k, hit[k]);
          fd.set("authors", (hit.authors || []).join("; ")); fd.set("isbn13", res.code); fd.set("location", this.set.location);
          if (hit.cover_url) fd.set("cover_front_url", hit.cover_url);
          fd.set("duplicate", dup || "ask");
          r = { status: "saved", entry: (await api("/api/v1/collection/books", fd)).book };
        } else if (kind === "item") {
          const fd = new FormData();
          fd.set("name", hit.name); fd.set("quantity", hit.qty || 1); fd.set("barcode", res.code); fd.set("location", this.set.location);
          const it = (await api("/api/v1/items/quick", fd)).item;
          r = { status: "saved", entry: { kind, name: it.name, sub: "Artikel", url: it.url, location: (it.lots[0] || {}).location || "", thumb: it.image || "" } };
        } else {
          const body = { scanned: res.code, location: this.set.location, duplicate: dup };
          if (kind === "record") Object.assign(body, { mbid: hit.musicbrainz_id || "", discogs_id: hit.discogs_id || "" });
          else Object.assign(body, { take: true, hit });
          r = await api(`/api/v1/collection/${kind}s/scan`, body);
          r.entry = r[kind];
        }
      } catch (e) {
        if (!isDupConflict(e)) throw e;
        r = { status: "duplicate", entry: e.data.existing, reason: e.data.reason };
      }
      if (r.status === "saved") {
        const x = lwStack.entry(kind, r.entry);
        this.done.unshift(x);
        beep();
        lwPlace.refresh();
        toast(`${(LW_KINDS[kind] || { icon: "📦" }).icon} Gespeichert: ${x.name} (${this.done.length} erfasst)`);
        (r.notes || []).forEach((n) => toast(n, 4000));
      } else {  // schon vorhanden bzw. gleicher Film auf anderem Medium
        const x = lwStack.entry(kind, r.entry || r.video || r.record);
        this.ask({ kind: "dup", label: "Code " + res.code, entry: x, reason: r.reason || "", medium: r.by === "medium", job });
      }
    },
    choose(p, kind, hit) { if (kind === "food") return this.form(p, kind); this.drop(p); this.enqueue({ res: p.res, kind, hit, dup: p.dup }); },
    again(p) { this.drop(p); this.enqueue(p.job ? { ...p.job, dup: "new" } : { code: p.code, dup: "new" }); },
    form(p, kind, foto) { const o = { ort: this.set.location, stapel: true, foto }; this.drop(p); lwDetectOpen(kind, p.res, null, o); },
  };
}
