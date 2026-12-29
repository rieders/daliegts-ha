// v0.38.27: Sammlung › Videos – Formular mit Online-Suche und Foto-Erkennung, Serien-Scan. Nutzt die Bausteine aus
// collection.js (Fotos, Barcode im Foto, Entwurf), cover_crop.js und scan.js.
"use strict";

const VIDEO_API = "/api/v1/collection/videos";
const VIDEO_KEYS = ["title", "original_title", "year", "director", "actors", "genre", "runtime", "fsk", "studio", "region", "languages", "subtitles",
  "aspect_ratio", "discs", "edition", "series", "season", "episode", "medium", "condition", "tmdb_id", "tmdb_type", "digitized_path", "barcode", "notes"];
const videoLine = (h) => [h.year, h.tmdb_type === "tv" ? "Serie" : "", h.original_title !== h.title ? h.original_title : "", h.medium, h.edition].filter(Boolean).join(" · ");

function videoForm(cfg) {
  const data = cfg.data || {}, d = {};
  for (const k of VIDEO_KEYS) d[k] = data[k] === null || data[k] === undefined ? "" : String(data[k]);
  d.medium = d.medium || "DVD";
  d.digitized = !!data.digitized;
  const val = data.market && data.market.value;
  d.market_value = val === null || val === undefined ? "" : String(val).replace(".", ",");
  return {
    ...cameraMixin(),
    ...(typeof coverCrop === "function" ? coverCrop(false) : {}),
    ...recordVisionMixin(cfg),
    ...photoCamMixin(),
    ...collDraftMixin(["ai", "aiHits", "aiNotes", "aiUnsure", "photoOpen"]),
    id: cfg.id, draftKey: cfg.id ? "video-" + cfg.id : "video-neu", sleeveSquare: false,
    d, s: { title: d.title && !cfg.id ? d.title : "", year: "", barcode: cfg.id ? "" : d.barcode },
    hits: [], notes: [], message: "", busy: false, searched: false, saving: false,
    preview: { ...(cfg.covers || {}) }, urls: {}, files: {}, dup: null,
    videoLine,
    init() {
      const known = !this.id && this.s.barcode && !this.s.title ? lwDetectTake("video", this.s.barcode) : null;
      if (known) {  // v0.38.28: beim Scannen schon nachgeschlagen
        this.hits = known.hits; this.notes = known.notes; this.searched = true;
        if (known.hits.length === 1) this.pick(known.hits[0]);
      } else if (!this.id && (this.s.barcode || this.s.title)) this.search();
      this.draftWatch();
      this.camWatch();
      const off = () => this.pcStop();
      window.addEventListener("pagehide", off);
      document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") off(); });
    },
    camHint() { return { title: "Barcode der Hülle scannen" }; },
    handle(code) {
      this.stopCamera();
      this.s.barcode = rsClean(code); this.s.title = "";
      if (!this.id) this.d.barcode = this.s.barcode;
      return this.search();
    },
    async search() {
      this.busy = true; this.hits = []; this.notes = []; this.message = "";
      try {
        const r = await api(VIDEO_API + "/search?" + qs(this.s), undefined, "GET");
        this.hits = r.hits; this.notes = r.notes; this.message = r.message;
      } catch (e) { this.message = e.message; }
      this.busy = false; this.searched = true;
    },
    // Treffer übernehmen; Angaben von der Hülle bzw. aus dem Händlertitel (Medium, Ausgabe …) gelten vor denen von TMDb
    async pick(h) {
      this.busy = true;
      let x = h;
      try {
        if (h.source === "tmdb") x = { ...h, ...(await api(VIDEO_API + "/details?" + qs({ type: h.tmdb_type, id: h.id }), undefined, "GET")).hit };
      } catch (e) { x = { ...h, tmdb_id: h.id }; toast("Nur Titel und Jahr übernommen: " + e.message, 5000); }
      for (const k of VIDEO_KEYS) if (x[k]) this.d[k] = String(x[k]);
      const img = x.cover_front || x.thumb;
      if (img) { this.urls.front = img; if (!this.files.front) this.preview.front = img; }
      this.hits = []; this.busy = false;
      toast("Übernommen – bitte Medium und Lagerort prüfen.");
    },
    // ---------------------------------------------------------------- Foto: Barcode mit ZXing, dann KI, dann TMDb
    async recognize() {
      if (!this.ph.front) { toast("Bitte zuerst die Vorderseite fotografieren."); return; }
      this.ai = null; this.aiHits = []; this.aiNotes = []; this.aiBarcode = "";
      this.phase = "barcode";
      const found = await photoBarcode(this.ph).catch(() => null);
      if (found) this.aiBarcode = found.pretty;
      this.phase = "read";
      try {
        const fd = new FormData();
        for (const role of ["front", "back"]) if (this.ph[role]) fd.append(role, this.ph[role].blob, role + ".jpg");
        this.ai = (await api(VIDEO_API + "/vision", fd)).read;
        this.ai.notes.filter((n) => !found || !/^Barcode/.test(n)).forEach((n) => this.aiNote(n));
      } catch (e) { this.aiNote("KI: " + e.message); }
      const fields = { ...(this.ai ? this.ai.fields : {}) };
      if (found) {  // der Barcode aus dem Foto gilt vor dem der KI
        fields.barcode = found.code;
        if (this.ai) { this.ai.fields.barcode = found.code; this.ai.unsure = this.ai.unsure.filter((k) => k !== "barcode"); }
      }
      if (fields.title || fields.barcode) {
        this.phase = "match";
        try {
          const m = await api(VIDEO_API + "/vision/match", { fields });
          this.aiHits = m.hits;
          m.notes.forEach((n) => this.aiNote(n));
        } catch (e) { this.aiNote("Fehler: " + e.message); }
      }
      this.phase = "";
      await this.draftSave();
    },
    aiFill(onlyEmpty) {
      const f = (this.ai && this.ai.fields) || {};
      for (const k of VIDEO_KEYS) if (f[k] && (!onlyEmpty || !this.d[k])) this.d[k] = String(f[k]);
    },
    async aiPick(h) {
      this.aiUnsure = [];
      await this.pick(h);
      if (this.ai && this.ai.fields.medium) this.d.medium = this.ai.fields.medium;
      this.aiFill(true);
      this.aiOwnPhoto("foto", this.ph.front);
      if (this.ph.back) this.aiOwnPhoto("back", this.ph.back);
      this.photoOpen = false;
      await this.draftSave();
    },
    async fromPhoto() {
      if (!this.ai) return;
      this.aiFill(false);
      this.aiUnsure = [...this.ai.unsure];
      this.d.tmdb_id = ""; this.d.tmdb_type = ""; this.urls = {};
      if (this.ph.back) this.aiOwnPhoto("back", this.ph.back);
      this.photoOpen = false;
      toast("Aus dem Foto übernommen – gelb markierte Felder bitte prüfen.");
      await this.aiWarpFront(this.ai.corners);
    },
    // ---------------------------------------------------------------- Speichern
    async save(duplicate, move) {
      this.saving = true;
      const fd = new FormData(this.$refs.form);
      if (this.id) fd.set("id", this.id); else fd.set("duplicate", duplicate || "ask");
      if (move) fd.set("move_code", move);
      fd.set("strict", "1");
      fd.set("digitized", this.d.digitized ? "1" : "0");
      if (!this.d.digitized) fd.set("digitized_path", "");
      for (const role of ["front", "back"]) if (this.urls[role] && !this.files[role]) fd.set("cover_" + role + "_url", this.urls[role]);
      for (const [k, v] of [...fd.entries()]) if (v instanceof File && !v.name) fd.delete(k);
      if (this.cropAttach) this.cropAttach(fd);
      try {
        const r = await api(VIDEO_API, fd);
        this.dup = null;
        await this.draftClear();
        toast(r.created ? "Video angelegt." : "Video aktualisiert.");
        if (!this.id && lwStack.back("video", r.video)) return;
        lwGo(r.video.url);
      } catch (e) {
        this.saving = false;
        if (isDupConflict(e)) { this.dup = e.data; this.$nextTick(() => askShow(this.$refs.dup, false)); return; }
        toast("Fehler: " + e.message, 5000);
      }
    },
  };
}

const VS_SETTINGS = "lw-video-scan", VS_DONE = "lw-video-scan-done";
function videoScan(cfg) {
  return {
    ...cameraMixin(),
    set: { location: "", medium: "", condition: "", auto_save: true },
    input: "", queue: [], working: false, pending: [], done: [], seq: 0, videoLine,
    init() {
      try { Object.assign(this.set, JSON.parse(localStorage.getItem(VS_SETTINGS) || "{}")); } catch (_) { /* egal */ }
      if (cfg.location) this.set.location = cfg.location;
      try { this.done = JSON.parse(sessionStorage.getItem(VS_DONE) || "[]"); } catch (_) { this.done = []; }
      this.$watch("set", (v) => { try { localStorage.setItem(VS_SETTINGS, JSON.stringify(v)); } catch (_) { /* egal */ } });
      this.$watch("done", (v) => { try { sessionStorage.setItem(VS_DONE, JSON.stringify(v.slice(0, 300))); } catch (_) { /* egal */ } });
      lwCollListen(this);
      this.camWatch();
      this.camAutostart(cfg.camAutostart);
      this.focusScan();
    },
    focusScan() {  // nicht über $refs: nach „Ja“ auf einer Rückfrage ist deren Karte schon weg, $refs wäre leer
      setTimeout(() => {
        const a = document.activeElement, el = document.querySelector('[x-ref="scan"]');
        if (!el || (a && a !== el && a.matches("input, select, textarea"))) return;  // dort wird getippt
        lwFocus(el);
      }, 0);
    },
    handle(code) { this.openBefore = this.pending.length; this.enqueue({ code }); },
    camHint() { return { title: "Barcode der Hülle scannen" }; },
    async camSeries() {  // Scanner der HA-App: weiter, wenn keine neue Rückfrage offen ist
      while (this.working) await new Promise((r) => setTimeout(r, 100));
      return this.pending.length <= (this.openBefore || 0);
    },
    submitInput() {
      const v = this.input.trim();
      this.input = "";
      if (v) this.enqueue({ code: v });
      lwFocus(this.$refs.scan);
    },
    async enqueue(body) {
      this.queue.push(body);
      if (this.working) return;
      this.working = true;
      while (this.queue.length) await this.run(this.queue.shift());
      this.working = false;
      this.focusScan();
    },
    async run(body) {
      const scanned = body.scanned || (rsIsBarcode(body.code) ? rsClean(body.code) : "");
      const send = { ...body, scanned };
      const base = { key: ++this.seq, label: scanned ? "Barcode " + gtinPretty(scanned) : body.title || body.code || (body.hit || {}).title, body: send, notes: [] };
      const ask = (p) => { this.pending.unshift({ ...base, ...p }); this.$nextTick(() => askShow(document.getElementById("ask-" + base.key), true)); };
      try {
        const r = await api(VIDEO_API + "/scan", { ...this.set, ...send });
        if (r.status === "location") {
          const l = await lwPick.resolve({ id: r.id, code: r.location, path: r.path, children: r.children }, {});
          if (l) { this.set.location = l.code; toast("📍 Lagerort für die Serie: " + l.path); }
        } else if (r.status === "saved") {
          this.done.unshift(r.video);
          beep();
          toast("🎬 Gespeichert: " + r.video.name);
          r.notes.forEach((n) => toast(n, 4000));
        } else if (r.status === "duplicate") ask({ kind: "dup", video: r.video, reason: r.reason, by: r.by, hit: r.hit, notes: r.notes });
        else if (r.status === "move_code") ask({ kind: "move", message: r.message, hit: r.hit, notes: r.notes });
        else ask({ kind: r.status, hits: r.hits, message: r.message, product: r.product, notes: r.notes, title: "", year: "" });
      } catch (e) { ask({ kind: "error", message: "Fehler: " + e.message }); }
    },
    drop(p) { this.pending = this.pending.filter((x) => x !== p); this.focusScan(); },
    // Antwort auf eine Rückfrage: denselben Scan mit Zusatzangaben noch einmal schicken
    answer(p, extra) { this.drop(p); this.enqueue({ ...p.body, ...extra }); },
    pick(p, h) { this.answer(p, { take: true, hit: { ...h } }); },
    retry(p) {
      if (!String(p.title || "").trim()) { toast("Titel eingeben."); return; }
      this.answer(p, { code: p.body.scanned || "", title: p.title, year: Number(p.year) || null, take: false });
    },
    addAgain(p) { this.answer(p, (p.hit || {}).title ? { take: true, hit: p.hit, duplicate: "new" } : { duplicate: "new" }); },
    otherVideo(p) { this.answer(p, { other: true }); },
    moveAnswer(p, yes) { this.answer(p, { take: true, hit: p.hit, other: true, move_code: yes ? "yes" : "no" }); },
  };
}

// Detailseite: Wert schätzen lassen, Vorschlag übernehmen oder verwerfen (Wege aus v0.38.11)
function videoValue(itemId) {
  return {
    busy: false, note: "",
    async estimate() {
      this.busy = true; this.note = "Die KI schätzt …";
      try {
        const r = await api(`/artikel/${itemId}/wert-schaetzen`);
        if (r.ok) { location.reload(); return; }
        this.note = r.message;
      } catch (e) { this.note = "Fehler: " + e.message; }
      this.busy = false;
    },
    async answer(what) {
      this.busy = true;
      try {
        const r = await fetch(`/artikel/${itemId}/${what}`, { method: "POST", credentials: "same-origin", headers: { "X-Lagerwerk": "1" } });
        if (!r.ok) throw new Error(r.statusText);
        location.reload();
      } catch (e) { this.note = "Fehler: " + e.message; this.busy = false; }
    },
  };
}
