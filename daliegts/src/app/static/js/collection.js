// DaLiegt’s – Sammlung (v0.33): Erfassen von Tonträgern und Büchern (Alpine-Komponenten, ohne Build-Schritt).
// Gespeichert wird über /api/v1/collection/… (Sitzung + X-Lagerwerk-Header über api()); unter Home Assistant
// setzt ingress.js den Ingress-Pfad vor alle „/…“-Adressen.
"use strict";

function fmtLen(s) {
  if (!s && s !== 0) return "";
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}
function parseLen(v) {
  v = String(v || "").trim();
  if (!v) return null;
  const p = v.split(":").map((x) => parseInt(x, 10)).filter((x) => !isNaN(x));
  if (!p.length) return null;
  return p.reduce((a, b) => a * 60 + b, 0);
}
function qs(params) {
  return Object.entries(params).filter(([, v]) => v !== undefined && v !== null && String(v).trim() !== "")
    .map(([k, v]) => encodeURIComponent(k) + "=" + encodeURIComponent(String(v).trim())).join("&");
}
function isbnDigits(code) { return String(code || "").toUpperCase().replace(/[^0-9X]/g, ""); }
function looksLikeIsbn(code) {
  const d = isbnDigits(code);
  return (d.length === 13 && (d.startsWith("978") || d.startsWith("979"))) || d.length === 10;
}

// ------------------------------------------------------------------ Dubletten-Rückfrage (v0.35)
// Neues Medium wird mit duplicate=ask gesendet; gibt es es schon, antwortet der Server 409 {status: "duplicate", existing}.
// v0.37.2: auch „code_owner“ – Barcode/ISBN hängt an einem anderen Medium („Das ist eine andere LP“ -> umhängen?)
// v0.37.3: auch „move_existing“ – die richtige Platte ist schon da, Barcode dorthin umhängen?
function isDupConflict(e) { return e && e.status === 409 && e.data && ["duplicate", "code_owner", "move_existing"].includes(e.data.status); }
function dupLabel(x, records) {
  if (!x) return "";
  if (records) {
    const extra = [x.year, x.medium].filter(Boolean).join(", ");
    return [x.artist, x.album].filter(Boolean).join(" – ") + (extra ? " (" + extra + ")" : "");
  }
  const authors = Array.isArray(x.authors) ? x.authors.join(", ") : (x.authors || "");
  return [x.title, authors].filter(Boolean).join(" – ");
}

// ------------------------------------------------------------------ Sammlungsliste: Mehrfachauswahl (v0.34.4)
// „☑ Auswählen“ blendet je Zeile/Kachel ein Häkchen ein; im Auswahlmodus wählt ein Tipp auf die Zeile aus, statt sie zu öffnen.
function collSelect(records, videos) {
  return {
    on: false, ids: [],
    boxes() { return [...this.$root.querySelectorAll("input.pick")]; },
    toggle() { this.on = !this.on; if (!this.on) this.ids = []; },
    all() { this.ids = this.boxes().map((b) => b.value); },
    rowClick(ev) {
      if (!this.on || ev.target.closest("input.pick")) return;
      const row = ev.target.closest("a.coll-row, a.cover-tile, tr.sel-row");
      const box = row && row.querySelector("input.pick");
      if (!box) return;
      ev.preventDefault();
      const i = this.ids.indexOf(box.value);
      if (i >= 0) this.ids.splice(i, 1); else this.ids.push(box.value);
    },
    question() {
      const n = this.ids.length;
      const what = videos ? (n === 1 ? "Video" : "Videos") : records ? "Tonträger" : (n === 1 ? "Buch" : "Bücher");
      return n + " " + what + " wirklich löschen? Das lässt sich nicht rückgängig machen.";
    },
  };
}

// ------------------------------------------------------------------ Platte per Foto erkennen (v0.36)
const VISION_MAX = 1568; // wie vision.prepare_image: größere Fotos schon im Browser verkleinern (schneller, günstiger)
const AI_FIELDS = ["artist", "album", "year", "medium", "label", "catalog_no", "country", "barcode"];

// Datei -> {blob (JPEG, max. 1568 px, EXIF-Drehung eingerechnet), url, w, h}
async function visionPrepare(file) {
  const url0 = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => {
      const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("Das Bild lässt sich nicht öffnen.")); i.src = url0;
    });
    const k = Math.min(1, VISION_MAX / Math.max(img.naturalWidth, img.naturalHeight));
    const w = Math.round(img.naturalWidth * k), h = Math.round(img.naturalHeight * k);
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    c.getContext("2d").drawImage(img, 0, 0, w, h);
    const blob = await new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error("Verkleinern fehlgeschlagen."))), "image/jpeg", 0.88));
    return { blob, url: URL.createObjectURL(blob), w, h };
  } finally { URL.revokeObjectURL(url0); }
}

// Titelvergleich wie record_vision.track_score (v0.36.1): gleiche Normalisierung (NFKD, Akzente/Umlaut-Punkte weg, ß -> ss,
// Klammerzusätze weg, nur a–z/0–9) und Ähnlichkeit wie difflib.SequenceMatcher.ratio() (Ratcliff/Obershelp) ab 0,82.
const AI_TRACK_MATCH = 0.82;
function aiNormTitle(t) {
  let s = String(t || "").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/ß/g, "ss");
  s = s.replace(/\(.*?\)|\[.*?\]/g, " ");
  return s.replace(/[^a-z0-9]+/g, " ").trim();
}
function aiMatchCount(a, b) {  // Summe der Längen gemeinsamer Blöcke (längster gemeinsamer Teilstring, rekursiv links/rechts)
  if (!a.length || !b.length) return 0;
  let best = 0, ai = 0, bi = 0;
  const prev = new Array(b.length + 1).fill(0);
  for (let i = 1; i <= a.length; i++) {
    let diag = 0;
    for (let j = 1; j <= b.length; j++) {
      const tmp = prev[j];
      prev[j] = a[i - 1] === b[j - 1] ? diag + 1 : 0;
      if (prev[j] > best) { best = prev[j]; ai = i - best; bi = j - best; }
      diag = tmp;
    }
  }
  if (!best) return 0;
  return best + aiMatchCount(a.slice(0, ai), b.slice(0, bi)) + aiMatchCount(a.slice(ai + best), b.slice(bi + best));
}
function aiTitlesMatch(a, b) {
  const x = aiNormTitle(a), y = aiNormTitle(b);
  if (!x || !y) return false;
  return x === y || (2 * aiMatchCount(x, y)) / (x.length + y.length) >= AI_TRACK_MATCH;
}
// Fehlende Längen im Treffer aus der vom Foto gelesenen Trackliste ergänzen: zuerst Seite + Position (A1 …), wenn dort
// ein anderer Titel steht oder nichts, über den Titel. Vorhandene Längen bleiben; ergänzte bekommen aiLen = true.
function aiFillLengths(tracks, read) {
  const pool = (read || []).filter((r) => r && r.length_seconds);
  const used = new Set();
  let n = 0;
  for (const t of tracks || []) {
    if (t.length_seconds) continue;
    const side = String(t.side || "").toUpperCase();
    let i = pool.findIndex((r, k) => !used.has(k) && String(r.side || "").toUpperCase() === side && Number(r.position) === Number(t.position)
      && (!r.title || !t.title || aiTitlesMatch(r.title, t.title)));
    if (i < 0) i = pool.findIndex((r, k) => !used.has(k) && aiTitlesMatch(r.title, t.title));
    if (i < 0) continue;
    used.add(i);
    t.length_seconds = pool[i].length_seconds;
    t.aiLen = true;
    n++;
  }
  return n;
}

// Gelesene Trackliste (A1 …) -> Formular-Titel
function aiTracks(tracks) {
  return (tracks || []).map((t, i) => ({ side: t.side || "A", position: t.position || i + 1, title: t.title || "", artist: t.artist || "",
    length_seconds: t.length_seconds ?? null }));
}

// ------------------------------------------------------------------ Foto-Kamera in der Seite (v0.36.2)
// „📷 Fotografieren“ startete bis v0.36.1 über <input capture> die Kamera-App des Handys; dabei beendet Android die
// Home-Assistant-App bzw. den WebView, und beim Zurückkommen war alles weg. Jetzt: Live-Bild in der Seite (getUserMedia
// wie der Barcode-Scanner), Auslösen greift ein Bild per Canvas ab. Der Stream wird nach Auslösen, Abbrechen und beim
// Verlassen/Verstecken der Seite sofort beendet.
function photoCamMixin() {
  let stream = null, run = 0;  // bewusst nicht in Alpine-Daten (kein Proxy um MediaStream)
  return {
    pc: { on: false, role: "", err: "", busy: false },
    pcStream() { return stream; },
    async pcStart(role) {
      this.pcStop();
      if (this.stopCamera) this.stopCamera();  // Barcode-Kamera freigeben
      if (this.draftTouch) this.draftTouch();  // ab jetzt sichern
      this.pc.err = "";
      if (lwInHaApp() || lwScanRoute() !== "page") {  // v0.38.23: HA-App – Dateidialog statt Kamera in der Seite
        const f = await lwPickPhoto();
        if (f) await this.photoSet(role, f);
        return !!f;
      }
      const mine = ++run;
      try {
        const s = await lwOpenPhotoCamera("pc", () => { if (mine === run) this.pcStop(); });  // camera.js: Rückkamera
        if (mine !== run) return false;
        stream = s;
      } catch (e) {
        if (e.silent) return false;
        this.pc.err = e.message + " – bitte „Bild wählen“ nutzen.";
        return false;
      }
      this.pc.on = true; this.pc.role = role;
      await this.$nextTick();
      const v = this.$refs && this.$refs.pcVideo;
      if (v && stream) await lwCam.attach("pc", v);
      return true;
    },
    pcStop() {
      run++;
      lwCam.stop("pc");
      stream = null;
      const v = this.$refs && this.$refs.pcVideo;
      if (v) v.srcObject = null;
      this.pc.on = false; this.pc.busy = false;
    },
    async pcShoot() {
      const v = this.$refs && this.$refs.pcVideo, role = this.pc.role;
      if (!stream || !v || !v.videoWidth) { toast("Kamera noch nicht bereit."); return; }
      this.pc.busy = true;
      let blob = null;
      try { blob = await lwGrabFrame(v); } catch (e) { toast("Fehler: " + e.message); }
      this.pcStop();  // Kamera sofort aus – auch wenn das Abgreifen schiefging
      if (blob) await this.photoSet(role, blob);
    },
  };
}

// ------------------------------------------------------------------ Absicherung gegen Neuladen (v0.36.2, v0.36.3 allgemein)
// Tonträger- und Buchformular: sobald ein Foto aufgenommen oder gewählt wird (die Kamera-/Galerie-App kann die HA-App
// beenden), liegen Fotos (photo:<rolle>), Cover (cover:<rolle>) und Formularzustand (state) in IndexedDB (camera.js),
// Bereich this.draftKey (z. B. „tontraeger-neu“, „buch-12“). Jünger als 30 min -> Banner „übernehmen?“.
function collDraftMixin(extraKeys) {
  let store, pending = null, timer = null;
  const saved = new Map();  // Cover-Blobs, die schon gesichert sind
  const ds = (key) => (store === undefined ? (store = lwDraftBackend(key)) : store);
  const plain = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));
  return {
    draftFound: null, draftActive: false,
    _ds() { return typeof lwDraftBackend === "function" ? ds(this.draftKey) : null; },
    async _safe(fn) { const st = this._ds(); if (!st) return; try { await fn(st); } catch (_) { /* ohne Absicherung weiter */ } },
    async draftCheck() {
      const d = await lwDraftRead(this._ds(), Date.now(), lwDraftDoneAt(this.draftKey));
      if (!d) return;
      pending = d;
      this.draftFound = { min: Math.max(1, Math.round((Date.now() - d.ts) / 60000)),
                          photos: Object.keys(d.photos).length + Object.keys(d.covers).length };
    },
    async draftRestore() {
      const d = pending;
      this.draftFound = null; pending = null;
      if (!d) return;
      if (this.ph) for (const [role, r] of Object.entries(d.photos)) {
        const blob = lwRecBlob(r);
        this.ph[role] = { blob, url: URL.createObjectURL(blob), w: r.w, h: r.h };
      }
      for (const [role, r] of Object.entries(d.covers)) {
        const blob = lwRecBlob(r);
        saved.set(role, blob);
        this.cropped[role] = blob; this.files[role] = true; this.preview[role] = URL.createObjectURL(blob);
      }
      const s = d.state || {};
      if (s.d) Object.assign(this.d, s.d);
      for (const k of extraKeys || []) if (s[k] !== undefined) this[k] = s[k];
      if (s.urls) { this.urls = { ...s.urls }; for (const [r, u] of Object.entries(s.urls)) if (!this.files[r]) this.preview[r] = u; }
      this.draftActive = true;
      toast("Fotos und Eingaben wiederhergestellt.");
    },
    async draftDiscard() {
      this.draftFound = null; pending = null; this.draftActive = false; saved.clear();
      await this._safe((st) => st.clear());
    },
    // Foto-/Galerie-Aufnahme beginnt: ab jetzt sichern (ein offenes „übernehmen?“ ist damit erledigt)
    async draftTouch() {
      if (pending) await this.draftDiscard();
      this.draftActive = true;
      await this.draftSave();
    },
    async draftPhoto(role, p) {
      if (pending) await this.draftDiscard();
      this.draftActive = true;
      await this._safe(async (st) => st.put("photo:" + role, await lwBlobRec(p.blob, { w: p.w, h: p.h })));
      await this.draftSave();
    },
    async draftSave() {
      if (!this.draftActive) return;
      await this._safe(async (st) => {
        for (const [role, blob] of Object.entries(this.cropped || {})) {
          if (!(blob instanceof Blob) || saved.get(role) === blob) continue;
          await st.put("cover:" + role, await lwBlobRec(blob));
          saved.set(role, blob);
        }
        const state = { ts: Date.now(), d: plain(this.d), urls: plain(this.urls) };
        for (const k of extraKeys || []) state[k] = plain(this[k]);
        await st.put("state", state);
      });
    },
    draftSoon() {
      if (!this.draftActive) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => this.draftSave(), 500);
    },
    async draftClear() {  // darf Speichern/Abbrechen nie aufhalten
      try {
        if (timer) clearTimeout(timer);
        timer = null; this.draftActive = false; pending = null; saved.clear();
        await this._safe((st) => st.clear());
      } catch (_) { /* egal */ }
    },
    draftWatch() {
      this.draftCheck();
      if (this.$watch) { this.$watch("d", () => this.draftSoon()); this.$watch("preview", () => this.draftSoon()); }
    },
  };
}

// ------------------------------------------------------------------ v0.37.6: Barcode direkt aus dem Foto (ZXing, vor der KI)
const PB_FORMATS = ["EAN-13", "UPC-A", "EAN-8"];
// GS1-Prüfziffer wie gtin.py: nur EAN-8, UPC-A, EAN-13
function gtinOk(d) {
  d = String(d || "");
  if (!/^\d+$/.test(d) || ![8, 12, 13].includes(d.length)) return false;
  const ds = [...d].map(Number), check = ds.pop();
  let sum = 0;
  ds.reverse().forEach((x, i) => { sum += x * (i % 2 === 0 ? 3 : 1); });
  return (10 - (sum % 10)) % 10 === check;
}
function gtinPretty(d) {
  d = String(d || "");
  if (d.length === 13 && d[0] === "0") d = d.slice(1);  // EAN-13 mit führender 0 = UPC-A
  if (d.length === 12) return d[0] + " " + d.slice(1, 6) + " " + d.slice(6, 11) + " " + d[11];
  if (d.length === 13) return d[0] + " " + d.slice(1, 7) + " " + d.slice(7);
  if (d.length === 8) return d.slice(0, 4) + " " + d.slice(4);
  return d;
}
// Bild (Blob) -> Canvas, gedreht (0/90/180/270) und/oder Ausschnitt (Bruchteile x, y, w, h) vergrößert
function pbCanvas(img, rot, crop, scale) {
  const c = crop || { x: 0, y: 0, w: 1, h: 1 };
  const sx = c.x * img.width, sy = c.y * img.height, sw = c.w * img.width, sh = c.h * img.height;
  const w = Math.round(sw * (scale || 1)), h = Math.round(sh * (scale || 1));
  const cv = document.createElement("canvas");
  const turn = rot === 90 || rot === 270;
  cv.width = turn ? h : w; cv.height = turn ? w : h;
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  ctx.translate(cv.width / 2, cv.height / 2);
  ctx.rotate((rot || 0) * Math.PI / 180);
  ctx.drawImage(img, sx, sy, sw, sh, -w / 2, -h / 2, w, h);
  return cv;
}
async function pbRead(cv) {
  const zx = await loadZxing();
  const data = cv.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, cv.width, cv.height);
  const res = await zx.readBarcodes(data, { formats: PB_FORMATS, tryHarder: true, tryRotate: true, tryInvert: false, maxNumberOfSymbols: 4 });
  return (res || []).filter((r) => r.isValid !== false).map((r) => String(r.text || "").replace(/\D/g, "")).filter(gtinOk);
}
// Versuche je Foto: ganz (ZXing dreht selbst mit), dann ausdrücklich 90/180/270°, dann vergrößerte Ausschnitte
const PB_TRIES = [
  { rot: 0 }, { rot: 90 }, { rot: 180 }, { rot: 270 },
  { crop: { x: 0.2, y: 0.2, w: 0.6, h: 0.6 }, scale: 2 },
  ...[[0, 0], [0.4, 0], [0, 0.4], [0.4, 0.4]].map(([x, y]) => ({ crop: { x, y, w: 0.6, h: 0.6 }, scale: 2 })),
];
async function photoBarcode(photos) {
  for (const role of ["back", "front", "label"]) {  // der Barcode steht meist hinten
    const p = photos && photos[role];
    if (!p || !p.blob) continue;
    const img = await createImageBitmap(p.blob);
    for (const t of PB_TRIES) {
      let codes = [];
      try { codes = await pbRead(pbCanvas(img, t.rot || 0, t.crop, t.scale)); } catch (_) { codes = []; }
      if (codes.length) return { code: codes[0], role, pretty: gtinPretty(codes[0]) };
    }
  }
  return null;
}

function recordVisionMixin(cfg) {
  return {
    photoOpen: !!cfg.foto, ph: { front: null, back: null, label: null }, phase: "", ai: null, aiHits: [], aiNotes: [], aiUnsure: [],
    aiCode: "", aiBarcode: "", aiBusy: null, aiSuggest: false, aiTimer: null,
    async photoChosen(role, ev) {
      const f = ev.target.files && ev.target.files[0];
      ev.target.value = "";
      if (f) await this.photoSet(role, f);
    },
    // Foto (Datei aus „Bild wählen“ oder Blob aus der Kamera in der Seite) -> max. 1568 px JPEG -> ph[role] + sofort sichern
    async photoSet(role, file) {
      try {
        const p = await visionPrepare(file);
        if (this.ph[role]) URL.revokeObjectURL(this.ph[role].url);
        this.ph[role] = p;
        if (this.draftPhoto) await this.draftPhoto(role, p);
      } catch (e) { toast("Fehler: " + e.message); }
    },
    photoClose() { if (this.pcStop) this.pcStop(); this.photoOpen = false; },
    // v0.37.6: erst den Barcode mit ZXing direkt aus den Fotos lesen. Gefunden: Barcode-Suche sofort (wie im Platten-Scan),
    // die KI liest parallel nur noch Trackliste/Jahr/Land/Label; der Foto-Barcode gilt vor dem der KI. Sonst wie bisher.
    async recognize() {
      if (!this.ph.front) { toast("Bitte zuerst die Vorderseite fotografieren."); return; }
      this.aiBusyStop();
      this.ai = null; this.aiHits = []; this.aiNotes = []; this.aiCode = ""; this.aiBarcode = ""; this.aiBusy = null; this.aiSuggest = false;
      this.phase = "barcode";
      let found = null;
      try { found = await photoBarcode(this.ph); } catch (_) { found = null; }  // ohne ZXing: wie bisher
      if (found) {
        this.aiCode = found.code; this.aiBarcode = found.pretty;
        this.phase = "read";
        const search = this.aiMatch({ fields: {}, tracks: [] });  // Barcode-Suche sofort …
        const read = await this.aiRead().catch((e) => { this.aiNote("KI: " + e.message); return null; });  // … KI parallel
        await search;
        if (read && !this.aiBusy) {
          this.phase = "match";  // gefunden: nur nach Trackliste bewerten; nichts gefunden: KI-Felder (Kat.-Nr., Interpret/Album)
          const fields = { ...read.fields, barcode: read.barcode_read || read.fields.barcode || "" };  // Server meldet Abweichung
          await this.aiMatch(this.aiHits.length ? { fields, tracks: read.tracks, hits: this.aiHits } : { fields, tracks: read.tracks });
        }
        if (this.ai) this.ai.fields.barcode = this.aiCode;  // „Aus dem Foto anlegen“: der Barcode aus dem Foto gilt
      } else {
        this.phase = "read";
        try {
          const read = await this.aiRead();
          this.phase = "match";
          await this.aiMatch({ fields: read.fields, tracks: read.tracks });
        } catch (e) { this.aiNote("Fehler: " + e.message); }
      }
      this.phase = "";
      if (this.draftSave) await this.draftSave();
    },
    aiNote(n) { if (n && !this.aiNotes.includes(n)) this.aiNotes.push(n); },
    async aiRead() {
      const fd = new FormData();
      for (const role of ["front", "back", "label"]) if (this.ph[role]) fd.append(role, this.ph[role].blob, role + ".jpg");
      const r = await api("/api/v1/collection/records/vision", fd);
      const read = r.read;
      let notes = read.notes || [];
      if (this.aiCode) notes = notes.filter((n) => !/^Barcode „/.test(n));  // Barcode aus dem Foto gilt (Abweichung meldet der Abgleich)
      this.ai = read;
      notes.forEach((n) => this.aiNote(n));
      return read;
    },
    async aiMatch(body) {
      try {
        const fields = { ...(body.fields || {}) };
        const m = await api("/api/v1/collection/records/vision/match", { ...body, fields, photo_barcode: this.aiCode || "" });
        this.aiHits = m.hits || [];
        (m.notes || []).filter((n) => !(m.busy && m.busy.length && /überlastet|drosselt|Anfragelimit/.test(n))).forEach((n) => this.aiNote(n));
        this.aiSuggest = !!this.aiCode && this.aiHits.length === 1;
        if (m.busy && m.busy.length) this.aiBusyStart(m.busy, body); else this.aiBusy = null;
      } catch (e) { this.aiNote("Fehler: " + e.message); }
    },
    // MusicBrainz/Discogs überlastet (v0.37.6): sichtbar, Knopf „Nochmal versuchen“, von selbst nach 30 s
    aiBusyStart(names, body) {
      this.aiBusyStop();
      this.aiBusy = { names, left: 30, body };
      this.aiTimer = setInterval(() => {
        if (!this.aiBusy) { this.aiBusyStop(); return; }
        this.aiBusy.left -= 1;
        if (this.aiBusy.left <= 0) this.aiRetry();
      }, 1000);
    },
    aiBusyStop() { if (this.aiTimer) clearInterval(this.aiTimer); this.aiTimer = null; },
    async aiRetry() {
      const b = this.aiBusy && this.aiBusy.body;
      this.aiBusyStop();
      this.aiBusy = null;
      if (!b) return;
      this.phase = "match";
      await this.aiMatch(this.ai ? { fields: { ...this.ai.fields, barcode: this.aiCode || this.ai.fields.barcode }, tracks: this.ai.tracks } : b);
      this.phase = "";
    },
    aiCls(field) { return this.aiUnsure.includes(field) ? "ai-unsure" : ""; },
    aiTip(field) { return this.aiUnsure.includes(field) ? "von der KI unsicher gelesen" : ""; },
    aiSeen(name) { if (name && this.aiUnsure.includes(name)) this.aiUnsure = this.aiUnsure.filter((x) => x !== name); },
    // eigene Fotos als Hüllenbilder (werden erst mit „Speichern“ hochgeladen)
    aiOwnPhoto(role, p) {
      if (!p) return;
      this.cropped[role] = p.blob; this.files[role] = true; this.preview[role] = p.url;
    },
    // Treffer gewählt: Daten, Trackliste und offizielles Cover wie beim Platten-Scan, dazu das Foto der Vorderseite als „Eigenes Foto“
    async aiPick(h) {
      this.aiUnsure = [];
      await this.pick(h);
      if (!this.d.barcode && this.ai && this.ai.fields.barcode) this.d.barcode = this.ai.fields.barcode;
      const filled = this.ai ? aiFillLengths(this.d.tracks, this.ai.tracks) : 0;  // v0.36.1
      if (filled) toast(filled + " Tracklänge(n) vom Foto ergänzt (gelb markiert).", 4000);
      this.aiOwnPhoto("foto", this.ph.front);
      if (this.ph.label) this.aiOwnPhoto("label", this.ph.label);
      this.photoOpen = false;
      if (this.draftSave) await this.draftSave();
    },
    // Keiner passt: gelesene Felder + Trackliste; Cover = Foto der Vorderseite, mit cover_warp gerade gezogen (Zuschnitt zum Nachjustieren)
    async fromPhoto() {
      const a = this.ai;
      if (!a) return;
      for (const k of AI_FIELDS) {
        const v = a.fields[k];
        if (v !== null && v !== undefined && v !== "") this.d[k] = String(v);
      }
      if (!a.fields.medium) this.d.medium = this.d.medium || "LP";
      if (a.tracks && a.tracks.length) this.d.tracks = aiTracks(a.tracks);
      this.aiUnsure = [...(a.unsure || [])];
      this.d.musicbrainz_id = ""; this.d.discogs_id = ""; this.urls = {};
      if (this.ph.back) this.aiOwnPhoto("back", this.ph.back);
      if (this.ph.label) this.aiOwnPhoto("label", this.ph.label);
      this.photoOpen = false;
      toast("Aus dem Foto übernommen – gelb markierte Felder bitte prüfen.");
      await this.aiWarpFront(a.corners);
    },
    async aiWarpFront(corners) {
      const f = this.ph.front;
      if (!f || typeof cropFresh !== "function") return;
      const pts = corners && corners.length === 4 ? corners.map(([x, y]) => ({ x: x * f.w, y: y * f.h })) : cropInset(f.w, f.h, 0);
      this.cr = { ...cropFresh(this.sleeveSquare !== false), open: true, role: "front", label: "Vorderseite (aus dem Foto)", upload: f.blob,
                  src: URL.createObjectURL(f.blob), w: f.w, h: f.h, pts, busy: true };
      await this.cropApply();  // -> Vorschau; „Zuschnitt ändern“ zum Nachjustieren
      if (this.cr.blob) {  // gleich ins Formular übernehmen – der Dialog bleibt zum Prüfen offen
        this.cropped.front = this.cr.blob; this.files.front = true; this.preview.front = this.cr.result;
      } else { this.cr.step = "crop"; this.$nextTick(() => this.cropMeasure && this.cropMeasure()); }
      if (this.draftSave) await this.draftSave();
    },
  };
}

// ------------------------------------------------------------------ Tonträger
// v0.37.4: Rückfrage sichtbar machen – weich dorthin scrollen und kurz hervorheben; loud (Platten-Scan): zusätzlich
// Vibration und der Hinweis-Ton wie beim Scan.
function askShow(el, loud) {
  if (!el) return;
  try { el.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (_) { /* alter Browser */ }
  if (el.classList) {
    el.classList.remove("ask-flash");
    void el.offsetWidth;  // Animation neu starten
    el.classList.add("ask-flash");
    setTimeout(() => el.classList.remove("ask-flash"), 1600);
  }
  if (loud) {
    try { if (navigator.vibrate) navigator.vibrate(150); } catch (_) { /* egal */ }
    if (typeof beep === "function") beep();
  }
}

// Barcode aus der Dubletten-Begründung („gleicher Barcode 0 75678 16422 4“) – v0.37.3
function dupCode(reason) { const m = /^gleicher Barcode (.+)$/.exec(reason || ""); return m ? m[1].replace(/\s/g, "") : ""; }

// v0.37.3: Barcode einer VORHANDENEN Platte zuordnen – „Gehört zu einer anderen Platte in meiner Sammlung …“ (Suche in
// der eigenen Sammlung, ohne Online-Suche), „Das ist Led Zeppelin II“ beim Scan, „Barcode zuordnen“ auf der Detailseite.
// Hängt der Code an einem anderen Tonträger, kommt erst die Frage (bc); „Ja, umhängen“ hängt um und öffnet die Platte.
function barcodeMoveMixin() {
  return {
    pick: { open: false, code: "", fromId: null, q: "", results: [], busy: false, searched: false },
    bc: null, bcBusy: false, askLoud: false,
    pickStart(code, fromId) {
      this.pick = { open: true, code: code || "", fromId: fromId || null, q: "", results: [], busy: false, searched: false };
      this.$nextTick && this.$nextTick(() => {
        if (this.$refs.pickQ) this.$refs.pickQ.focus({ preventScroll: true });
        askShow(this.$refs.pickBox, false);
      });
    },
    async pickSearch() {
      const q = String(this.pick.q || "").trim();
      if (!q) return;
      this.pick.busy = true;
      try {
        const r = await api("/api/v1/collection/records?limit=30&q=" + encodeURIComponent(q), undefined, "GET");
        this.pick.results = (r.records || []).filter((x) => x.id !== this.pick.fromId);
        this.pick.searched = true;
      } catch (e) { toast("Fehler: " + e.message, 5000); } finally { this.pick.busy = false; }
    },
    pickChoose(rec) { this.pick.open = false; return this.bcAssign(rec, this.pick.code, false); },
    async bcAssign(target, code, move) {
      this.bcBusy = true;
      try {
        const r = await api("/api/v1/collection/records/" + target.id + "/barcode", { code, move: !!move });
        this.bc = null;
        const c = (r.moved && r.moved[0]) || (r.added && r.added[0]) || code;
        toast("Barcode " + c + (r.from ? " umgehängt" : " zugeordnet") + ": " + [r.record.artist, r.record.album].filter(Boolean).join(" – "));
        if (typeof this.bcDone === "function") this.bcDone(r);
        lwGo(r.record.url);
        return r;
      } catch (e) {
        if (e.status === 409 && e.data && e.data.status === "code_owner") {
          this.bc = { detail: e.data.detail, target, code };
          if (this.$nextTick) this.$nextTick(() => askShow(this.$refs.bcBox, this.askLoud));
          return null;
        }
        toast("Fehler: " + e.message, 6000);
        return null;
      } finally { this.bcBusy = false; }
    },
    bcConfirm() { return this.bc && this.bcAssign(this.bc.target, this.bc.code, true); },
  };
}

// v0.37.5: Discogs-Verkaufsstatistik einfügen (Detailseite, Kasten „Marktwert“). Der Text wird auf dem Server gelesen
// (Vorschau in den Feldern), gespeichert wird, was in den Feldern steht – so lässt sich jede Erkennung korrigieren.
function salesStats(cfg) {
  const val = (x) => (x === null || x === undefined ? "" : String(x).replace(".", ","));
  return {
    open: false, busy: false, err: "", text: "", recognized: false,
    f: { low: val(cfg.low), median: val(cfg.median), high: val(cfg.high), currency: cfg.currency || "EUR", last_sold: cfg.last_sold || "" },
    start() {
      this.open = true;
      this.$nextTick(() => { if (this.$refs.text) this.$refs.text.focus({ preventScroll: true }); askShow(this.$refs.panel, false); });
    },
    async recognize() {
      if (!this.text.trim()) return;
      this.busy = true; this.err = ""; this.recognized = false;
      try {
        const r = await api("/api/v1/collection/records/" + cfg.id + "/sales/parse", { text: this.text });
        const s = r.sales;
        this.f = { low: val(s.low), median: val(s.median), high: val(s.high), currency: s.currency || this.f.currency, last_sold: s.last_sold || "" };
        this.recognized = true;
      } catch (e) { this.err = e.message; } finally { this.busy = false; }
    },
    async save() {
      this.busy = true; this.err = "";
      try {
        await api("/api/v1/collection/records/" + cfg.id + "/sales", { low: this.f.low, median: this.f.median, high: this.f.high,
          currency: this.f.currency, last_sold: this.f.last_sold });
        toast("Verkaufsstatistik gespeichert.");
        window.location.hash = "markt";
        window.location.reload();
      } catch (e) { this.err = e.message; this.busy = false; }
    },
  };
}

function recordDetail(cfg) {  // Detailseite eines Tonträgers (v0.37.3): „Falsche Platte?“ und „Barcode zuordnen“
  return {
    ...cameraMixin(),
    ...barcodeMoveMixin(),
    rec: cfg.record, wrong: false, assign: false, code: "",
    init() { this.camWatch(); },
    handle(code) { this.code = code; this.stopCamera(); this.assignCode(); },
    assignCode() {
      const c = String(this.code || "").trim();
      if (!c) return;
      return this.bcAssign(this.rec, c, false);
    },
  };
}

function recordForm(cfg) {
  const data = cfg.data || {};
  return {
    ...cameraMixin(),
    ...barcodeMoveMixin(),
    ...(typeof coverCrop === "function" ? coverCrop(true) : {}),
    ...recordVisionMixin(cfg),
    ...photoCamMixin(),
    ...collDraftMixin(["ai", "aiHits", "aiNotes", "aiUnsure", "photoOpen"]),
    id: cfg.id,
    draftKey: cfg.id ? "tontraeger-" + cfg.id : "tontraeger-neu",
    d: {
      artist: data.artist || "", album: data.album || "", year: data.year || "", medium: data.medium || "LP", genre: data.genre || "",
      label: data.label || "", catalog_no: data.catalog_no || "", country: data.country || "", barcode: data.barcode || "",
      media_condition: data.media_condition || "", sleeve_condition: data.sleeve_condition || "", digitized: !!data.digitized,
      digitized_path: data.digitized_path || "", musicbrainz_id: data.musicbrainz_id || "", discogs_id: data.discogs_id || "",
      tracks: (data.tracks || []).map((t) => ({ ...t })),
    },
    s: { q: "", artist: "", album: "", barcode: data.barcode || "", catno: "" },
    hits: [], notes: [], message: "", variants: [], busy: false, searched: false, saving: false,
    preview: { ...(cfg.covers || {}) }, urls: {}, files: {},
    dup: null,  // Rückfrage „gibt es schon“ (v0.35)
    fmtLen, parseLen, dupLabel,
    init() {
      const known = !this.id && this.s.barcode && typeof lwDetectTake === "function" ? lwDetectTake("record", this.s.barcode) : null;
      if (known) {  // v0.38.28: beim Scannen schon nachgeschlagen
        this.hits = known.hits; this.notes = known.notes; this.searched = true;
        if (known.hits.length === 1) this.pick(known.hits[0]);
      } else if (!this.id && this.s.barcode) this.search();
      this.draftWatch();  // v0.36.2/v0.36.3: Fotos/Eingaben von eben (App neu geladen?) anbieten und laufend sichern
      // Kamera nie im Hintergrund weiterlaufen lassen (Seitenwechsel, App verlassen, Bildschirm aus). Die Barcode-Kamera
      // startet beim Zurückkommen wieder, wenn sie lief (camWatch, v0.37.2); die Foto-Kamera erst auf Tippen.
      if (this.camWatch) this.camWatch();
      const off = () => this.pcStop();
      window.addEventListener("pagehide", off);
      document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") off(); });
    },
    handle(code) {
      this.stopCamera();
      const c = rsIsBarcode(code) ? rsClean(code) : String(code || "").trim();
      this.s.barcode = c; this.d.barcode = c; this.search();
    },
    async search() {
      this.busy = true; this.notes = []; this.hits = []; this.message = ""; this.variants = [];
      try {
        const r = await api("/api/v1/collection/records/search?" + qs(this.s), undefined, "GET");
        this.hits = r.hits || []; this.notes = r.notes || []; this.message = r.message || "";
        this.variants = (r.query && r.query.variants) || [];
        if (r.query && r.query.barcode) this.s.barcode = r.query.barcode;  // bereinigte Zahl anzeigen
      } catch (e) { this.notes = [e.message]; }
      this.busy = false; this.searched = true;
    },
    async pick(h) {
      this.busy = true;
      try {
        const r = await api("/api/v1/collection/records/release?" + qs({ source: h.source, id: h.id }), undefined, "GET");
        const x = r.hit;
        for (const k of ["artist", "album", "year", "genre", "label", "catalog_no", "country", "barcode"]) if (x[k]) this.d[k] = x[k];
        if (x.medium) this.d.medium = x.medium;
        if (x.musicbrainz_id) this.d.musicbrainz_id = x.musicbrainz_id;
        if (x.discogs_id) this.d.discogs_id = x.discogs_id;
        if (x.tracks && x.tracks.length) this.d.tracks = x.tracks;
        if (x.cover_front) { this.urls.front = x.cover_front; if (!this.files.front) this.preview.front = x.cover_front; }
        if (x.cover_back) { this.urls.back = x.cover_back; if (!this.files.back) this.preview.back = x.cover_back; }
        this.hits = [];
        toast("Übernommen – bitte Zustand und Lagerort ergänzen.");
      } catch (e) { toast("Fehler: " + e.message); }
      this.busy = false;
    },
    fileChosen(role, ev) {
      const f = ev.target.files && ev.target.files[0];
      this.files[role] = !!f;
      if (f) this.preview[role] = URL.createObjectURL(f);
    },
    addTrack() {
      const last = this.d.tracks[this.d.tracks.length - 1];
      this.d.tracks.push({ side: last ? last.side : "A", position: last ? (last.position || 0) + 1 : 1, title: "", artist: "", length_seconds: null });
    },
    async save(duplicate, move) {
      this.saving = true;
      const fd = new FormData(this.$refs.form);
      if (this.id) fd.set("id", this.id);
      else fd.set("duplicate", duplicate || "ask");  // Bearbeiten (mit id): keine Rückfrage
      if (move) fd.set("move_code", move);  // v0.37.2: Antwort auf „Barcode hängt an …“
      fd.set("strict", "1");  // v0.37.1: ungültiger Barcode -> Fehlermeldung zum Korrigieren (die API verwirft ihn nur)
      fd.set("digitized", this.d.digitized ? "1" : "0");
      if (!this.d.digitized) fd.set("digitized_path", "");
      fd.set("tracks", JSON.stringify(this.d.tracks.filter((t) => (t.title || "").trim())));
      for (const role of ["front", "back"]) if (this.urls[role] && !this.files[role]) fd.set("cover_" + role + "_url", this.urls[role]);
      for (const [k, v] of [...fd.entries()]) if (v instanceof File && !v.name) fd.delete(k);
      if (this.cropAttach) this.cropAttach(fd);  // zugeschnittene Cover (v0.34.4)
      try {
        const r = await api("/api/v1/collection/records", fd);
        this.dup = null;
        await this.draftClear();  // gespeichert -> gesicherte Fotos im Browser löschen
        toast(r.created ? "Tonträger angelegt." : "Tonträger aktualisiert.");
        if (!this.id && typeof lwStack !== "undefined" && lwStack.back("record", r.record)) return;
        lwGo(r.record.url);
      } catch (e) {
        this.saving = false;
        if (isDupConflict(e)) { this.dup = e.data; this.$nextTick(() => askShow(this.$refs.dup, false)); return; }
        toast("Fehler: " + e.message, 5000);
      }
    },
    addAgain() { return this.save("new"); },  // „Nochmal hinzufügen“: gleiche Eingaben, weiteres Exemplar
    otherRecord() { return this.save("other"); },  // v0.37.2 „Das ist eine andere LP“: als neue Platte, Barcode-Frage folgt
    moveCode(yes) { return this.save("other", yes ? "yes" : "no"); },
    async cancelDup() { await this.draftClear(); if (typeof lwStack === "undefined" || !lwStack.back()) lwGo("/sammlung?art=tontraeger"); },
  };
}

// ------------------------------------------------------------------ Bücher (Serien-Scan, Suche ohne ISBN, Formular)
const BOOK_EMPTY = { title: "", subtitle: "", authors: "", publisher: "", year: "", edition: "", isbn13: "", language: "", pages: "",
  series: "", series_number: "", genre: "", binding: "", condition: "", signed: false, read: false, market_value: "" };

function bookForm(cfg) {
  const data = cfg.data || {};
  const d = { ...BOOK_EMPTY };
  for (const k of Object.keys(BOOK_EMPTY)) if (data[k] !== undefined && data[k] !== null) d[k] = data[k];
  if (Array.isArray(data.authors)) d.authors = data.authors.join("; ");
  if (data.market && data.market.value !== null && data.market.value !== undefined) d.market_value = String(data.market.value).replace(".", ",");
  return {
    ...cameraMixin(),
    ...(typeof coverCrop === "function" ? coverCrop(false) : {}),
    ...collDraftMixin(["mode"]),  // v0.36.3: Eingaben + Cover-Fotos überstehen ein Neuladen
    id: cfg.id,
    draftKey: cfg.id ? "buch-" + cfg.id : "buch-neu",
    mode: cfg.id ? "form" : "scan",
    d, isbnInput: "", existing: null, sources: [], notes: [], busy: false, saving: false,
    autoSave: false, saved: [],
    dup: null, held: [],  // Rückfrage „gibt es schon“; Scans, die währenddessen kommen, warten (v0.35)
    dupLabel,
    s: { q: "", title: "", author: "" }, hits: [], searched: false,
    preview: { ...(cfg.covers || {}) }, urls: {}, files: {},
    init() {
      try { this.autoSave = localStorage.getItem("lw-book-autosave") === "1"; } catch (_) { /* egal */ }
      this.$watch("autoSave", (v) => { try { localStorage.setItem("lw-book-autosave", v ? "1" : "0"); } catch (_) { /* egal */ } });
      const known = !this.id && d.isbn13 && typeof lwDetectTake === "function" ? lwDetectTake("book", d.isbn13) : null;
      if (known) {  // v0.38.28
        this.notes = known.notes; this.mode = "form";
        if (known.book) this.fill(known.book);
      } else if (!this.id && d.isbn13) this.lookup(d.isbn13);
      this.draftWatch();
      this.camWatch();
      if (!this.id && this.mode === "scan") this.camAutostart(cfg.camAutostart);  // ISBN-Serienscan (v0.37.2)
    },
    camHint() { return { title: "ISBN-Barcode scannen" }; },
    camSeries() { return this.serial && !this.dup; },  // Scanner der HA-App: Serienscan
    handle(code) {
      if (!looksLikeIsbn(code)) { toast("Kein ISBN-Barcode: " + code); return; }
      return this.lookup(code);
    },
    get serial() { return this.autoSave && this.mode === "scan" && !this.id; },
    resetBook() {
      this.d = { ...BOOK_EMPTY }; this.existing = null; this.sources = []; this.notes = [];
      this.preview = {}; this.urls = {}; this.files = {}; this.cropped = {};
      this.$refs.form.querySelectorAll("input[type=file]").forEach((i) => { i.value = ""; });
      this.draftClear();  // Formular leer -> nichts mehr zu sichern
    },
    async lookup(raw) {
      const isbn = isbnDigits(raw);
      if (!isbn) return;
      if (this.dup) {  // Serie angehalten, bis die Rückfrage beantwortet ist
        this.held.push(isbn);
        toast("Serie angehalten – erst die Rückfrage beantworten (" + this.held.length + " wartet).");
        return;
      }
      this.resetBook();
      this.d.isbn13 = isbn;
      this.busy = true;
      try {
        const r = await api("/api/v1/collection/books/lookup?" + qs({ isbn }), undefined, "POST");
        this.notes = r.notes || [];
        this.existing = r.existing;
        if (r.book) this.fill(r.book);
        else this.notes.unshift("Zu dieser ISBN nichts gefunden – bitte von Hand eintragen.");
        if (r.book && this.serial) {
          if (this.existing) {
            this.dup = { status: "duplicate", existing: this.existing, serial: true, by: "barcode",
              reason: "gleiche ISBN " + (this.existing.isbn13 || isbn) };  // nicht still speichern
            this.$nextTick(() => askShow(this.$refs.dup, false));
          }
          else await this.save();
        }
      } catch (e) { this.notes = [e.message]; }
      this.busy = false;
    },
    fill(b) {
      for (const k of ["title", "subtitle", "publisher", "year", "edition", "language", "pages", "series", "series_number", "genre", "binding"]) {
        if (b[k]) this.d[k] = b[k];
      }
      if (b.isbn13) this.d.isbn13 = b.isbn13;
      if (b.authors && b.authors.length) this.d.authors = Array.isArray(b.authors) ? b.authors.join("; ") : b.authors;
      if (b.cover_url) { this.urls.front = b.cover_url; this.preview.front = b.cover_url; }
      this.sources = b.sources || (b.source ? [b.source] : []);
    },
    async search() {
      this.busy = true; this.hits = []; this.notes = [];
      try {
        const r = await api("/api/v1/collection/books/search?" + qs(this.s), undefined, "GET");
        this.hits = r.hits; this.notes = r.notes || [];
      } catch (e) { this.notes = [e.message]; }
      this.busy = false; this.searched = true;
    },
    pick(h) {
      this.resetBook();
      this.fill(h);
      this.hits = [];
      this.mode = "form";
      toast("Übernommen – Lagerort wählen und speichern.");
    },
    fileChosen(role, ev) {
      const f = ev.target.files && ev.target.files[0];
      this.files[role] = !!f;
      if (f) this.preview[role] = URL.createObjectURL(f);
    },
    imgBroken(role) { if (this.urls[role] && !this.files[role]) { delete this.preview[role]; delete this.urls[role]; } },
    async save(duplicate, move) {
      if (!String(this.d.title || "").trim() && !this.d.isbn13) { toast("Titel oder ISBN fehlt."); return; }
      this.saving = true;
      const fd = new FormData(this.$refs.form);
      if (this.id) fd.set("id", this.id);
      else fd.set("duplicate", duplicate || "ask");
      if (move) fd.set("move_code", move);  // v0.37.2
      fd.set("strict", "1");  // v0.37.1: ungültige ISBN -> Fehlermeldung (die API verwirft sie nur)
      fd.set("signed", this.d.signed ? "1" : "0");
      fd.set("read", this.d.read ? "1" : "0");
      for (const role of ["front", "back"]) if (this.urls[role] && !this.files[role]) fd.set("cover_" + role + "_url", this.urls[role]);
      for (const [k, v] of [...fd.entries()]) if (v instanceof File && !v.name) fd.delete(k);
      if (this.cropAttach) this.cropAttach(fd);  // zugeschnittene Cover (v0.34.4)
      if (!fd.get("isbn13")) fd.delete("isbn13");
      try {
        const r = await api("/api/v1/collection/books", fd);
        await this.draftClear();
        if (this.id) { lwGo(r.book.url); return; } // Bearbeiten: zurück zur Detailseite; Neu: auf der Seite bleiben (Serien-Scan)
        this.dup = null;
        if (typeof lwStack !== "undefined" && lwStack.back("book", r.book)) return;
        this.saved.unshift({ title: r.book.title, url: r.book.url, created: r.created, location: r.book.location,
          copy: duplicate === "new" });
        toast((r.created ? "📖 Gespeichert: " : "📖 Aktualisiert: ") + r.book.title);
        this.resetBook();
        this.mode = "scan";
        this.saving = false;
        this.resume();
      } catch (e) {
        this.saving = false;
        if (isDupConflict(e)) { this.dup = { ...e.data, serial: this.serial }; this.$nextTick(() => askShow(this.$refs.dup, false)); return; }
        toast("Fehler: " + e.message, 5000);
      }
    },
    addAgain() { this.dup = null; return this.save("new"); },
    otherRecord() { return this.save("other"); },  // v0.37.2 „Das ist ein anderes Buch“
    moveCode(yes) { return this.save("other", yes ? "yes" : "no"); },
    skipDup() { this.dup = null; this.resetBook(); this.mode = "scan"; toast("Übersprungen."); this.resume(); },
    async cancelDup() { await this.draftClear(); if (typeof lwStack === "undefined" || !lwStack.back()) lwGo("/sammlung?art=buecher"); },
    resume() {  // Serie fortsetzen: angehaltene Scans abarbeiten
      if (this.dup || !this.held.length) return;
      this.lookup(this.held.shift());
    },
  };
}

// ------------------------------------------------------------------ Platten scannen (Serien-Scan, v0.34)
// Jeder Scan landet in einer Warteschlange und wird nacheinander abgearbeitet (MusicBrainz: 1 Anfrage/s), damit ein
// USB-Handscanner ohne Warten weiterscannen kann. Mehrere/keine Treffer bleiben als offene Karte stehen.
const RS_SETTINGS = "lw-record-scan";
const RS_DONE = "lw-record-scan-done";
// Wie record_scan.clean_code: Steuerzeichen (CR/LF/ESC) weg; fast nur Ziffern (≥ 8 Ziffern, ≤ 3 andere Zeichen,
// keine zwei Buchstaben hintereinander) -> nur die Ziffern.
function rsClean(code) {
  const s = String(code || "").replace(/[\u0000-\u001f\u007f-\u009f]/g, "").trim();
  const d = s.replace(/\D/g, "");
  return d.length >= 8 && s.length - d.length <= 3 && !/\p{L}{2}/u.test(s) ? d : s;
}
function rsIsBarcode(code) { const d = rsClean(code); return /^\d+$/.test(d) && [8, 11, 12, 13, 14, 15, 17, 18].includes(d.length); }

function recordScan(cfg) {
  return {
    ...cameraMixin(),
    ...barcodeMoveMixin(),
    set: { location: "", medium: "", media_condition: "", sleeve_condition: "", auto_save: true },
    input: "", queue: [], working: false, pending: [], done: [], seq: 0, askLoud: true,
    // v0.37.4: offene Rückfragen (alles, was auf eine Entscheidung wartet) – Zähler oben, antippbar
    get openAsks() { return this.pending.filter((p) => p.kind !== "error").length; },
    showAsks() {
      const first = this.pending.find((p) => p.kind !== "error");
      askShow((first && document.getElementById("ask-" + first.key)) || document.getElementById("rueckfragen"), false);
    },
    askNew(key) { this.$nextTick(() => askShow(document.getElementById("ask-" + key), true)); },
    init() {
      try { Object.assign(this.set, JSON.parse(localStorage.getItem(RS_SETTINGS) || "{}")); } catch (_) { /* egal */ }
      if (cfg.location || lwPlace.on()) this.set.location = cfg.location || lwPlace.code();
      window.addEventListener("lw:place", (e) => { if (e.detail) this.set.location = e.detail.code; });
      try { this.done = JSON.parse(sessionStorage.getItem(RS_DONE) || "[]"); } catch (_) { this.done = []; }
      this.$watch("set", (v) => { try { localStorage.setItem(RS_SETTINGS, JSON.stringify(v)); } catch (_) { /* egal */ } });
      this.$watch("done", (v) => { try { sessionStorage.setItem(RS_DONE, JSON.stringify(v.slice(0, 300))); } catch (_) { /* egal */ } });
      this.camWatch();
      this.camAutostart(cfg.camAutostart);  // v0.37.2
      if (typeof lwCollListen === "function") lwCollListen(this);  // v0.38.28: Handscanner ohne Cursor im Feld
      if (cfg.code) this.enqueue({ code: cfg.code, other: !!cfg.other });  // „Falsche Platte?“ von der Detailseite (v0.37.2)
      this.focusScan();
    },
    focusScan() {
      this.$nextTick(() => {
        const a = document.activeElement;
        // Nicht wegspringen, während jemand in einem anderen Feld tippt (Lagerort, Kat.-Nr. …)
        if (a && a !== this.$refs.scan && a !== document.body && a.matches("input, select, textarea")) return;
        lwFocus(this.$refs.scan);
      });
    },
    handle(code) { this.openBefore = this.pending.length; this.enqueue({ code }); },  // Kamera
    // v0.38.23: Scanner der HA-App – weiter, wenn die Platte ohne neue Rückfrage verarbeitet ist
    camHint() { return { title: "Platten-Barcode scannen" }; },
    async camSeries() {
      while (this.working) await new Promise((r) => setTimeout(r, 100));
      return this.pending.length <= (this.openBefore || 0);
    },
    submitInput() {
      const v = this.input.trim();
      this.input = "";
      if (v) this.enqueue({ code: v });
      lwFocus(this.$refs.scan);
    },
    label(body) {
      if (body.code && rsIsBarcode(body.code)) { const d = rsClean(body.code); return "Barcode " + d + " (" + d.length + " Ziffern)"; }
      const parts = [body.catno || (body.code && !rsIsBarcode(body.code) ? body.code : ""), body.artist, body.album].filter(Boolean);
      return parts.length ? "Suche: " + parts.join(" · ") : "Scan";
    },
    enqueue(body) {
      this.queue.push(body);
      if (!this.working) this.work();
    },
    async work() {
      this.working = true;
      while (this.queue.length) {
        const body = this.queue.shift();
        await this.run(body);
      }
      this.working = false;
      this.focusScan();
    },
    async run(body) {
      const barcode = body.scanned || (rsIsBarcode(body.code) ? rsClean(body.code) : "");
      const base = { key: ++this.seq, label: this.label(body), barcode, notes: [], duplicate: body.duplicate || "", other: !!body.other };
      try {
        const r = await api("/api/v1/collection/records/scan", { ...this.set, ...body, scanned: barcode });
        const notes = r.notes || [];
        if (r.status === "location") {
          const l = await lwPick.resolve({ id: r.id, code: r.location, path: r.path, children: r.children }, {});  // v0.38.25
          if (l && lwPlace.on()) await lwPlace.set(l);
          else if (l) { this.set.location = l.code; lwLoc.note(l); toast("📍 Lagerort für die Serie: " + l.path); }
        } else if (r.status === "saved") {
          this.done.unshift({ ...r.record, status: body.duplicate === "new" ? "copy" : "neu" });
          beep();
          toast("💿 Gespeichert: " + [r.record.artist, r.record.album].filter(Boolean).join(" – "));
          notes.forEach((n) => toast(n, 4000));
        } else if (r.status === "duplicate") {
          this.done.unshift({ ...r.record, status: "dup", reason: r.reason || "", by: r.by || "", menu: false,
            body: { ...body, scanned: barcode } });
          if (r.by === "barcode") {  // v0.37.4: Barcode-Dublette ist eine echte Rückfrage – oben als Karte, nicht nur in der Liste
            this.pending.unshift({ ...base, kind: "dup", entry: this.done[0], notes });
            this.askNew(base.key);
          }
          toast("⚠ Schon in der Sammlung: " + [r.record.artist, r.record.album].filter(Boolean).join(" – ")
            + (r.reason ? " (" + r.reason + ")" : ""), 5000);
        } else if (r.status === "move_existing") {  // v0.37.3: richtige Platte schon da – Barcode dorthin umhängen?
          this.pending.unshift({ ...base, kind: "move_existing", message: r.message, target: r.record, code: r.code, notes });
          this.askNew(base.key);
        } else if (r.status === "move_code") {  // v0.37.2: Barcode hängt an einer anderen Platte – umhängen?
          this.pending.unshift({ ...base, kind: "move", message: r.message, retry: r.retry || {}, notes });
          this.askNew(base.key);
        } else if (r.status === "choose") {
          this.pending.unshift({ ...base, kind: "choose", hits: r.hits, notes });
          this.askNew(base.key);
        } else if (r.busy && r.busy.length) {  // v0.37.6: Quelle überlastet – nicht still aufgeben, nach 30 s von selbst wiederholen
          const p = { ...base, kind: "busy", message: r.message || "", names: r.busy, left: 30, body, notes: notes.filter((n) => !/überlastet|drosselt|Anfragelimit/.test(n)) };
          this.pending.unshift(p);
          this.busyTick(this.pending[0]);
          this.askNew(base.key);
        } else {
          this.pending.unshift({ ...base, kind: "none", notes, message: r.message || "", variants: (r.query && r.query.variants) || [],
            catno: "", artist: "", album: "" });
          this.askNew(base.key);
        }
      } catch (e) {
        this.pending.unshift({ ...base, kind: "error", message: "Fehler: " + e.message, body });
      }
      this.focusScan();
    },
    drop(p) { this.pending = this.pending.filter((x) => x !== p); this.focusScan(); },
    pick(p, h) {
      this.drop(p);
      this.enqueue({ mbid: h.musicbrainz_id || "", discogs_id: h.discogs_id || "", scanned: p.barcode, duplicate: p.duplicate || "",
        other: !!p.other });
      lwFocus(this.$refs.scan);
    },
    retry(p) {
      if (!String(p.catno || p.artist || p.album || "").trim()) { toast("Katalognummer oder Interpret/Album eingeben."); return; }
      this.drop(p);
      this.enqueue({ catno: p.catno, artist: p.artist, album: p.album, scanned: p.barcode, duplicate: p.duplicate || "", other: !!p.other });
      lwFocus(this.$refs.scan);
    },
    again(p) { if (p.timer) clearInterval(p.timer); this.drop(p); this.enqueue(p.body); },
    busyTick(p) {
      p.timer = setInterval(() => {
        if (!this.pending.includes(p)) { clearInterval(p.timer); return; }
        p.left -= 1;
        if (p.left <= 0) this.again(p);
      }, 1000);
    },
    // „Nochmal hinzufügen“ bei „schon vorhanden“ (v0.35): gleiche Pressung als weiteres Exemplar, Serien-Einstellungen gelten
    addAgain(r) {
      r.status = "dup-added";
      const body = r.musicbrainz_id || r.discogs_id
        ? { mbid: r.musicbrainz_id || "", discogs_id: r.discogs_id || "", scanned: (r.body && r.body.scanned) || "" }
        : { ...(r.body || {}) };
      this.enqueue({ ...body, duplicate: "new" });
    },
    // „Das ist eine andere LP“ (v0.37.2): die vorhandene Platte trägt den Barcode fälschlich – Scan weiterführen, als gäbe
    // es keine Dublette (Online-Suche, Trefferauswahl); beim Speichern kommt die Frage, ob der Barcode umgehängt wird.
    otherLp(r) {
      r.status = "dup-other";
      const b = r.body || {};
      this.enqueue({ code: b.code || "", scanned: b.scanned || "", catno: b.catno || "", artist: b.artist || "", album: b.album || "",
        mbid: "", discogs_id: "", other: true });
    },
    moveAnswer(p, yes) {
      this.drop(p);
      this.enqueue({ ...p.retry, other: true, move_code: yes ? "yes" : "no" });
    },
    clearDone() { this.done = []; },
  };
}
