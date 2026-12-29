// Lagerwerk – Handy-Scanner (Alpine-Komponente)
// Erkennung: native BarcodeDetector (Chrome/Android), sonst zxing-wasm (lokal eingebunden, offline).
"use strict";

const FORMATS = ["qr_code", "data_matrix", "ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39"];
let zxingReady = null;

function loadZxing() {
  if (zxingReady) return zxingReady;
  zxingReady = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = lwUrl("/static/vendor/zxing/zxing-reader-2.2.4.js");
    s.onload = () => {
      try {
        ZXingWASM.prepareZXingModule({
          overrides: { locateFile: (path, prefix) => (path.endsWith(".wasm") ? "/static/vendor/zxing/" + path : prefix + path) },
        });
        resolve(ZXingWASM);
      } catch (e) { reject(e); }
    };
    s.onerror = reject;
    document.head.appendChild(s);
  });
  return zxingReady;
}

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator(); const g = ctx.createGain();
    o.frequency.value = 1320; g.gain.value = 0.08; o.connect(g); g.connect(ctx.destination);
    o.start(); setTimeout(() => { o.stop(); ctx.close(); }, 90);
  } catch (_) { /* egal */ }
  if (navigator.vibrate) navigator.vibrate(60);
}

// v0.38.9: gewählte Kamera merken (leer = Rückkamera bevorzugt)
function lwCamDevice(id) {
  try {
    if (id === undefined) return localStorage.getItem("lw-cam-device") || "";
    if (id) localStorage.setItem("lw-cam-device", id); else localStorage.removeItem("lw-cam-device");
  } catch (_) { /* privat */ }
  return id || "";
}
async function lwCameraList() {
  try { return (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput"); } catch (_) { return []; }
}

// Kamera-Scan (BarcodeDetector bzw. zxing) – gemeinsam für Scanner- und Buchen-Seite. Erwartet this.handle(code) und $refs.video.
// v0.38.22: Die Kamera selbst verwaltet lwCam (camera.js). camRun zählt die Starts – eine Schleife endet, sobald ihr Start überholt ist.
let lwScanSeq = 0;
const LW_SCAN_MS = 150, LW_SCAN_MS_GENTLE = 200;  // höchstens 6–7 bzw. 5 Bilder/s
const LW_SCAN_PX = 960;  // längste Seite des untersuchten Bildes
// Bildausschnitt fürs Erkennen: Mitte (80 %), jedes dritte Mal das ganze Bild; verkleinert auf höchstens LW_SCAN_PX
function lwScanArea(w, h, n) {
  const part = n % 3 === 2 ? 1 : 0.8;
  const sw = Math.round(w * part), sh = Math.round(h * part);
  const f = Math.min(1, LW_SCAN_PX / Math.max(sw, sh));
  return { sx: Math.round((w - sw) / 2), sy: Math.round((h - sh) / 2), sw, sh, w: Math.max(1, Math.round(sw * f)), h: Math.max(1, Math.round(sh * f)) };
}
// Pause bis zum nächsten Bild: fester Takt, auf langsamen Geräten mindestens so lange wie das Erkennen selbst (höchstens 400 ms)
function lwScanWait(took, gentle) { return Math.max((gentle ? LW_SCAN_MS_GENTLE : LW_SCAN_MS) - took, Math.min(took, 400)); }

function cameraMixin() {
  return {
    camOn: false, camError: "", engine: "", stream: null, detector: null, torchAvailable: false, torch: false,
    lastCode: "", lastTime: 0, heldCode: "", heldTime: 0, busy: false, camResume: false, camStarting: false, camHanded: false,
    camOwner: "scan" + (++lwScanSeq), camRun: 0, camTimer: null,
    camNative: false, natCode: "", natTime: 0,  // v0.38.23: Scanner der HA-App
    async toggleCamera() {
      if (this.camStarting) return;  // Doppeltipp
      return this.camOn ? this.stopCamera() : this.startCamera();
    },
    // Autostart (v0.37.2): die reinen Scan-Seiten (Scanner, Buchen, Platten-Scan, ISBN-Serienscan) öffnen die Kamera
    // gleich beim Laden – abschaltbar unter Verwaltung › Einstellungen. Scheitert es (Berechtigung, kein HTTPS),
    // bleibt der Knopf „📷 Kamera starten“ mit Hinweis.
    async camAutostart(enabled) {
      if (enabled === false || this.camOn) return false;
      if (lwScanRoute() !== "page") return false;  // Der Scanner der HA-App verdeckt die ganze Seite: nur auf Tippen
      const ok = await this.startCamera();
      if (!ok && this.camError) this.camError += " – zum erneuten Versuch „📷 Kamera starten“ antippen.";
      return ok;
    },
    // Hintergrund: lwCam schaltet ab und meldet es (camLost). Zurück in der App startet die Kamera nach kurzer Pause wieder,
    // wenn sie vorher lief (v0.37.2) – nicht bei „Kamera schonend“. Seite verlassen: aus, ohne Neustart.
    camWatch() {
      document.addEventListener("visibilitychange", () => {
        clearTimeout(this.camTimer);
        if (document.visibilityState === "hidden" || !this.camResume) return;
        this.camTimer = setTimeout(() => {
          if (document.visibilityState === "hidden" || !this.camResume) return;
          this.camResume = false;
          if (!this.camOn && !this.camStarting) this.startCamera();
        }, lwCam.RESUME);
      });
      window.addEventListener("pagehide", () => { clearTimeout(this.camTimer); this.camResume = false; this.camHanded = false; this.stopCamera(); });
      // v0.38.9: Lagerort-Scan (📷 am Feld) oder Foto braucht die Kamera kurz für sich
      window.addEventListener("lw:locscan", (e) => {
        if (e.detail === "open") { if (this.camOn || this.camStarting) { this.camHanded = !lwCamGentle(); this.stopCamera(); } }
        else if (this.camHanded) { this.camHanded = false; this.startCamera(); }
      });
    },
    camLost(run, why) {  // Kamera von außen gestoppt: Hintergrund, Seitenwechsel, anderer Dialog, System
      if (run !== this.camRun) return;
      this.camRun++;
      this.camOn = false; this.camStarting = false; this.torch = false; this.stream = null;
      if (why === "hidden") this.camResume = !lwCamGentle();
      if (why === "ended") this.camError = "Die Kamera wurde vom Gerät beendet (evtl. nutzt sie eine andere App).";
      if (this.onCamLost) this.onCamLost(why);
    },
    async startCamera() {
      const run = ++this.camRun;
      this.camError = ""; this.camOn = false; this.camResume = false;
      const route = lwScanRoute();
      if (route === "native") return this.nativeOpen(run);
      if (route === "none") {
        this.camError = "Diese Version der Home-Assistant-App bietet keinen Scanner an. Verwaltung › Einstellungen › Scanner auf „in der Seite“ stellen.";
        return false;
      }
      this.camStarting = true;
      try {
        // v0.38.9: zuletzt gewählte Kamera (Kamera-Auswahl im Lagerort-Scan) – sonst Rückkamera
        const stream = await lwCam.open({ owner: this.camOwner, kind: "scan", device: lwCamDevice(), onStop: (why) => this.camLost(run, why),
                                          onBack: () => lwCamDevice(null) });  // gemerkte Kamera gibt es nicht mehr
        if (run !== this.camRun) return false;
        this.stream = stream;
      } catch (e) {
        if (run !== this.camRun) return false;
        if (e.code === "hidden") this.camResume = !lwCamGentle();  // beim Starten weggewechselt
        if (!e.silent) this.camError = e.message;
        return false;
      } finally { if (run === this.camRun) this.camStarting = false; }
      this.camOn = true;
      await this.$nextTick();
      if (run !== this.camRun || !(await lwCam.attach(this.camOwner, this.$refs.video)) || run !== this.camRun) return false;
      const track = this.stream.getVideoTracks()[0];
      try { this.torchAvailable = !!(track.getCapabilities && track.getCapabilities().torch); } catch (_) { this.torchAvailable = false; }
      if (!this.detector && "BarcodeDetector" in window) {
        try {
          const supported = await BarcodeDetector.getSupportedFormats();
          this.detector = new BarcodeDetector({ formats: FORMATS.filter((f) => supported.includes(f)) });
          this.engine = "nativ";
        } catch (_) { this.detector = null; }
      }
      if (!this.detector && !(await this.camZxing(run))) return false;
      if (run !== this.camRun) return false;
      this.loop(run);
      return true;
    },
    // ---------------- Scanner der HA-App (v0.38.23)
    // Liegt über der ganzen Seite, deshalb: Treffer -> schließen -> verarbeiten -> bei Serien (camSeries) mit dem Ergebnis im Text
    // wieder öffnen, bis „Fertig“/Abbruch oder bis die Seite eine Eingabe braucht. camHint(): { title, text }.
    nativeOpen(run, note) {
      lwCam.stop(undefined, "other");
      const h = (this.camHint && this.camHint()) || {};
      this.camNative = lwNative.open({
        owner: this.camOwner, title: h.title, description: [note, h.text].filter(Boolean).join(" – "), series: !!this.camSeries,
        onCode: (code) => this.nativeCode(run, code),
        onAbort: (why) => { if (run !== this.camRun) return; this.camRun++; this.camNative = false; if (this.onCamLost) this.onCamLost(why); },
      });
      if (!this.camNative) this.camError = "Der Scanner der Home-Assistant-App ließ sich nicht öffnen.";
      return this.camNative;
    },
    async nativeCode(run, code) {
      if (run !== this.camRun || !this.camNative) return;
      // Dasselbe Etikett liegt noch vor der Kamera (die App meldet es alle 1,5 s): erst wieder nach einer Lücke annehmen
      const now = Date.now(), again = code === this.natCode && now - this.natTime < 2500;
      this.natCode = code; this.natTime = now;
      if (again) return;
      this.camNative = false;
      lwNative.stop(this.camOwner, "result");
      beep();
      const said = window.lwToastSeq || 0;
      try { await this.handle(code); } catch (e) { toast("Fehler: " + e.message, 4000); }
      const more = run === this.camRun && this.camSeries ? await this.camSeries() : false;
      if (!more || run !== this.camRun) return;
      await new Promise((r) => setTimeout(r, lwCam.PAUSE));
      // Ältere App-Versionen: der Scanner ist ein eigenes Fenster, die Seite gilt nach dem Schließen noch kurz als verborgen
      for (let i = 0; i < 30 && document.visibilityState === "hidden"; i++) await new Promise((r) => setTimeout(r, 100));
      if (run !== this.camRun || document.visibilityState === "hidden") return;
      this.natTime = Date.now();
      this.nativeOpen(run, (window.lwToastSeq || 0) !== said ? window.lwToastText : "");
    },
    async camZxing(run) {
      this.detector = null;
      try { await loadZxing(); this.engine = "zxing"; return true; } catch (_) {
        zxingReady = null;
        if (run === this.camRun) { this.stopCamera(); this.camError = "Barcode-Erkennung konnte nicht geladen werden."; }
        return false;
      }
    },
    stopCamera() {
      this.camRun++;
      this.camOn = false; this.camStarting = false; this.torch = false; this.camNative = false;
      this.stream = null;
      lwCam.stop(this.camOwner, "user");
      lwNative.stop(this.camOwner, "user");
    },
    async toggleTorch() {
      const track = this.stream && this.stream.getVideoTracks()[0];
      if (!track) return;
      this.torch = !this.torch;
      try { await track.applyConstraints({ advanced: [{ torch: this.torch }] }); } catch (_) { toast("Taschenlampe nicht unterstützt"); }
    },
    async loop(run) {
      const v = this.$refs.video;
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      const active = () => this.camOn && this.camRun === run;
      let n = 0, errors = 0, beat = 0;
      while (active()) {
        const t0 = Date.now();
        if (t0 - beat > 5000) { beat = t0; lwCam.beat(this.camOwner, this.engine); }
        if (v.readyState >= 2 && v.videoWidth && !this.busy) {
          try {
            const a = lwScanArea(v.videoWidth, v.videoHeight, n++);
            if (canvas.width !== a.w) canvas.width = a.w;  // nur bei Größenwechsel neu anlegen
            if (canvas.height !== a.h) canvas.height = a.h;
            ctx.drawImage(v, a.sx, a.sy, a.sw, a.sh, 0, 0, a.w, a.h);
            let codes = [];
            if (this.detector) {
              codes = (await this.detector.detect(canvas)).map((b) => b.rawValue);
            } else {
              const res = await ZXingWASM.readBarcodes(ctx.getImageData(0, 0, a.w, a.h), { tryHarder: true, maxNumberOfSymbols: 1 });
              codes = res.filter((r) => r.isValid).map((r) => r.text);
            }
            errors = 0;
            if (codes.length && active()) this.onDetected(codes[0]);
          } catch (_) {  // nächstes Bild; versagt der eingebaute Erkenner dauerhaft (WebView ohne Play-Dienst), übernimmt zxing
            if (++errors >= 3 && this.detector && active()) { errors = 0; if (!(await this.camZxing(run))) break; }
          }
        }
        await new Promise((r) => setTimeout(r, lwScanWait(Date.now() - t0, lwCamGentle())));
      }
      canvas.width = canvas.height = 0;  // Bildspeicher sofort freigeben
    },
    // v0.38.25: Ort mit Unterorten -> erst auswählen. Solange erkennt die Kamera nichts, und der Scanner der HA-App (schon zu)
    // öffnet sich nicht wieder, weil nativeCode() auf handle() wartet. -> Ort wie von /resolve oder null (abgebrochen)
    async pickSub(loc, o) {
      if (!loc.children) return loc;
      this.busy = true;
      try {
        const l = await lwPick.resolve(loc, o);
        if (!l || l.id === loc.id) return l && loc;
        return await api(`/api/v1/locations/${l.id}`, undefined, "GET");
      } catch (e) { toast("Fehler: " + e.message, 4000); return null; } finally {
        this.busy = false;
        this.heldCode = this.lastCode; this.heldTime = Date.now();
      }
    },
    onDetected(code) {
      const now = Date.now();
      // Etikett liegt nach der Auswahl noch vor der Kamera: erst wieder nach einer Lücke annehmen
      if (code === this.heldCode && now - this.heldTime < 1500) { this.heldTime = now; return; }
      this.heldCode = "";
      if (code === this.lastCode && now - this.lastTime < 2500) return;
      this.lastCode = code; this.lastTime = now;
      beep();
      this.handle(code);
    },
  };
}

// v0.38.24: ?kamera=1|0 vom grünen Knopf einmal auslesen und aus der Adresse nehmen (Neuladen/„letzte Seite“ öffnet sonst wieder)
const LW_SCAN_GO = (() => {
  try {
    const q = new URLSearchParams(location.search), v = q.get("kamera") || "";
    if (v) { q.delete("kamera"); history.replaceState(history.state, "", location.pathname + (q.toString() ? "?" + q : "") + location.hash); }
    return v;
  } catch (_) { return ""; }
})();

function scanApp(cfg) {
  return {
    caps: cfg, mode: cfg.mode || "info",
    modes: [
      { id: "info", label: "Suchen", icon: "🔎", show: true },
      { id: "einlagern", label: "Einlagern", icon: "📥", show: cfg.canStock },
      { id: "entnehmen", label: "Entnehmen", icon: "📤", show: cfg.canStock },
      { id: "umlagern", label: "Umlagern", icon: "🔀", show: cfg.canStock },
      { id: "inventur", label: "Inventur", icon: "✅", show: cfg.canInv },
      { id: "neu", label: "Neu", icon: "➕", show: cfg.canCreate },
      { id: "zuordnen", label: "Etiketten", icon: "🏷", show: cfg.canAlias },
    ],
    ...cameraMixin(),
    placeId: 0,  // aktiver Ort „Hier einbuchen“ (v0.38.31)
    manualCode: "", searchResults: [], hand: false,  // hand: bereit für den Handscanner, keine Kamera (v0.38.24)
    item: null, loc: null, lot: null, target: null, moveWhole: null, unknownCode: null, unknownLabel: null, found: null, detecting: false, qty: 1, checked: {},
    qc: { name: "", key: "", catalog: [], category: "", location: "", qty: 1, barcode: "" },
    assign: { furniture: null, options: [], cells: [], idx: 0, rule: "rows", rules: {}, suggested: "", saved: false, started: false,
              history: [], msg: "", warn: "", conflict: null, seqInput: "", confirmTakeover: false, backupDone: false, stats: null },

    init() {
      const place = (st) => { this.placeId = st ? st.id : 0; if (st) { this.qc.location = st.code; lwLoc.note(st); } };
      place(lwPlace.on() ? lwPlace.st : null);
      window.addEventListener("lw:place", (e) => place(e.detail));
      window.addEventListener("lw:place-undo", () => { this.item = null; });
      if (cfg.unknown) this.handle(cfg.unknown);
      if (cfg.furniture) { this.mode = "zuordnen"; api(`/api/v1/locations/${cfg.furniture}`, undefined, "GET").then((l) => this.loadFurniture(l)); }
      // Hardware-Scanner (Tastatur-Emulation) landen im Eingabefeld
      this.$nextTick(() => lwFocus(this.$refs.manualInput));
      this.camWatch();
      this.hand = LW_SCAN_GO === "0" || (LW_SCAN_GO !== "1" && lwScanDevice() === "hand");
      if (LW_SCAN_GO === "1") lwWhenReady(() => { if (!this.camOn && !this.camStarting && !this.camNative) this.startCamera(); });
      else if (!this.hand) this.camAutostart(cfg.camAutostart);  // v0.37.2
      window.addEventListener("lw:scan-go", (e) => { e.preventDefault(); this.scanGo(); });
      // Handscanner, während der Cursor nicht im Eingabefeld steht
      window.addEventListener("lw:scan", (e) => { e.preventDefault(); beep(); this.handle(e.detail.code, true); });
    },
    focusField() { this.$nextTick(() => lwFocus(this.$refs.manualInput)); },
    scanGo() {  // grüner Knopf, während die Scan-Seite schon offen ist
      this.hand = lwScanDevice() === "hand";
      if (this.hand) { if (this.camOn) this.stopCamera(); window.scrollTo(0, 0); this.focusField(); }
      else if (!this.camOn && !this.camStarting) this.startCamera();
    },
    // v0.38.23: Scanner der HA-App – Text und ob nach einem Treffer gleich weitergescannt wird
    camHint() {
      const A = this.assign;
      if (this.mode === "zuordnen" && A.started) return { title: "Nächstes Etikett", text: [A.warn, A.msg || this.nextText()].filter(Boolean).join(" – ") };
      if (this.mode === "inventur" && this.loc) return { title: "Inventur: " + this.loc.name, text: `${Object.keys(this.checked).length} von ${(this.loc.lots || []).length} abgehakt – nächsten Artikel scannen` };
      return { title: this.prompt() };
    },
    camSeries() {
      const m = this.mode, A = this.assign;
      if (this.unknownCode) return false;  // Rückfrage auf der Seite
      if (m === "zuordnen") return A.started && !A.conflict && !!this.cellAt(A.idx);
      if (m === "inventur") return !!this.loc;
      if (m === "einlagern") return !!this.item !== !!this.loc;
      if (m === "umlagern") return !!(this.moveWhole || this.lot) && !this.target;
      return false;
    },
    placeDone() { this.item = null; if (this.hand) this.focusField(); },
    fmt(v) { return v === null || v === undefined ? "–" : String(+(+v).toFixed(3)).replace(".", ","); },
    setMode(m) { this.mode = m; this.reset(); if (this.hand && m !== "neu") this.focusField(); if (m === "zuordnen" && !this.assign.furniture) this.furnitureSearch(""); },
    reset() { this.item = this.loc = this.lot = this.target = this.moveWhole = this.unknownCode = this.unknownLabel = this.found = null; this.qty = 1; this.searchResults = []; this.checked = {}; },

    prompt() {
      const m = this.mode;
      if (m === "info") return "Etikett, Barcode oder Name";
      if (m === "einlagern") return !this.item ? "1. Artikel scannen/suchen" : !this.loc ? "2. Lagerort scannen" : "3. Menge bestätigen";
      if (m === "entnehmen") return !this.lot ? "Artikel oder Fach scannen, Bestand wählen" : "Menge bestätigen";
      if (m === "umlagern") return this.moveWhole ? "Ziel-Lagerort scannen" : !this.lot ? "Artikel scannen, Bestand wählen (oder ganzen Ort scannen)" : !this.target ? "Ziel-Lagerort scannen" : "Menge bestätigen";
      if (m === "inventur") return !this.loc ? "Lagerort/Fach scannen" : "Artikel scannen oder abhaken";
      if (m === "neu") return "Foto, Name, Ort – fertig";
      if (m === "zuordnen") return !this.assign.furniture ? "Möbel wählen oder sein Etikett scannen" : !this.assign.started ? "Reihenfolge prüfen, dann Start" : "Nächstes Etikett scannen";
      return "";
    },
    needsQty() {
      if (this.mode === "einlagern") return this.item && this.loc;
      if (this.mode === "entnehmen") return !!this.lot;
      if (this.mode === "umlagern") return this.lot && this.target;
      return false;
    },
    commitLabel() { return { einlagern: "Einlagern", entnehmen: "Entnehmen", umlagern: "Umlagern" }[this.mode] || "OK"; },

    async manual() {
      const v = this.manualCode.trim();
      this.manualCode = "";
      if (this.hand) this.focusField();  // „OK“ angeklickt: Feld bleibt bereit
      if (v) await this.handle(v, true);
    },

    // Welcher Vorschlag passt? Einlagern/Umlagern: wo der Artikel schon liegt, sonst leer; sonst nur nachsehen
    async chooseLoc(loc) {
      const m = this.mode, moving = m === "umlagern" && this.lot;
      const o = m === "einlagern" ? { item: this.item && this.item.id } : m === "neu" ? {} : moving ? { item: this.lot.item_id, from: this.lot.location_id } : { want: "look" };
      const l = await this.pickSub(loc, o);
      if (loc.children && (this.hand || lwScanDevice() === "hand") && m !== "neu") this.focusField();
      return l;
    },
    // v0.38.36: Ort ohne Etikett – in „Info“/„Neu“ der aktive Ort („Hier einbuchen“), sonst der Ort für den laufenden Schritt
    async pickLoc() {
      if (["info", "neu", "zuordnen"].includes(this.mode)) return lwPlace.choose();
      const moving = this.mode === "umlagern" && this.lot;
      const l = await lwPlace.pick({ item: ((moving ? { id: this.lot.item_id } : this.item) || {}).id, from: moving ? this.lot.location_id : 0 });
      if (l) this.onLocation(await api("/api/v1/locations/" + l.id, undefined, "GET"));
    },
    // Etiketten-Modus ohne gewähltes Möbel: das Etikett des Möbels (oder des Regals, in dem es steht) wählt es aus
    async furnitureScan(code) {
      const r = await scanResolve(code);
      if (!r || r.kind !== "location") { toast("Erst das Möbel wählen oder sein Etikett scannen"); return; }
      if (!r.location.children) { toast(`„${r.location.name}“ hat keine Fächer – bitte das Etikett des Möbels scannen`, 4000); return; }
      const l = await this.pickSub(r.location, { want: "look", furniture: true });
      if (l) await this.loadFurniture(l);
    },

    // ------------------------------------------------ Verarbeitung
    async handle(code, typed = false) {
      if (this.mode === "zuordnen") return this.assign.furniture ? this.assignCode(code) : this.furnitureScan(code);
      if (this.mode === "neu") {
        const r = await api("/api/v1/resolve?code=" + encodeURIComponent(code), undefined, "GET").catch(() => null);
        if (r && r.hint) { toast(r.hint, 8000); return; }
        if (r && r.kind === "location") { const l = await this.chooseLoc(r.location); if (l && lwPlace.on()) await lwPlace.set(l); else if (l) { this.qc.location = l.code; lwLoc.note(l); } }
        else if (typed && !this.qc.name) { this.qc.name = code; this.catalogSearch(); }
        else this.qc.barcode = code;
        return;
      }
      this.busy = true;
      let r;
      // getippt/Handscanner: auch mit falscher Tastaturbelegung (ß statt -, y/z)
      try { r = (typed && await scanResolve(code)) || await api("/api/v1/resolve?code=" + encodeURIComponent(code), undefined, "GET"); }
      catch (e) { toast(e.message); this.busy = false; return; }
      this.busy = false;
      if (r.hint) { this.unknownCode = null; toast(r.hint, 8000); return; }  // v0.38.24: Testdruck-Code
      if (r.kind === "unknown") {
        if (!r.label && lwMediaCode(code)) return this.detect(code);  // v0.38.28: EAN/UPC/ISBN – auch getippt bzw. vom Handscanner
        if (typed && !r.label) return this.search(code);
        this.found = null;
        this.unknownCode = code;
        this.unknownLabel = r.label || null;
        return;
      }
      this.unknownCode = null;
      this.searchResults = [];
      if (r.kind === "location") { const l = await this.chooseLoc(r.location); return l ? this.onLocation(l) : undefined; }
      if (r.kind === "item") return this.onItem(r.item);
      if (r.kind === "lot") { const p = this.onItem(r.item); this.pickLot(r.lot); return p; }
    },
    // Unbekannter EAN/UPC/ISBN (v0.38.28): Tonträger, Buch oder Video? Genau eine Art -> gleich die Anlegen-Seite mit den Daten.
    // Ist gerade ein Artikel, Ort oder Bestand gewählt, bleibt die Seite stehen: dann soll der Code vielleicht dorthin.
    async detect(code) {
      const chosen = !!(this.item || this.loc || this.lot);
      this.unknownCode = null; this.unknownLabel = null; this.found = null; this.searchResults = [];
      if (!this.caps.canCreate) { this.unknownCode = code; return; }
      this.busy = this.detecting = true;
      let r = null;
      try { r = await lwDetect(code); } catch (e) { toast(e.message, 4000); }
      this.busy = this.detecting = false;
      if (r && r.status === "found") {
        if (r.kind && this.mode === "info" && !chosen) {
          toast(`${LW_KINDS[r.kind].icon} ${LW_KINDS[r.kind].label} erkannt`);
          lwDetectOpen(r.kind, r, null, this.placeId ? { ort: lwPlace.code(), stapel: "scan" } : null);
          return;
        }
        this.found = r;
      }
      this.unknownCode = code;
    },
    openFound(kind, hit, foto) { lwDetectOpen(kind, this.found, hit, { ort: (this.loc && this.loc.code) || lwPlace.code(), foto, stapel: this.placeId ? "scan" : "" }); },
    async search(q) {
      const r = await api("/api/v1/search?q=" + encodeURIComponent(q) + "&limit=15", undefined, "GET");
      this.searchResults = r.items;
      if (!r.items.length) toast("Nichts gefunden");
    },
    useItem(it) { this.searchResults = []; this.onItem(it); },
    led(payload) {  // v0.38.0: Farbe je Anlass
      const purpose = { inventur: "inventur", einlagern: "ein", entnehmen: "aus", umlagern: "um" }[this.mode] || "suche";
      locate({ purpose, ...payload });
    },

    onLocation(loc) {
      const m = this.mode;
      if (this.placeId && (m === "info" || m === "einlagern")) lwPlace.set(loc);  // Etikett wechselt den aktiven Ort
      if (m === "info" || m === "inventur") {
        this.loc = loc; this.item = null; this.lot = null;
        if (loc.has_lights && this.caps.canLed) this.led({ location_id: loc.id });
        return;
      }
      if (m === "einlagern") {
        this.loc = loc;
        if (loc.has_lights && this.caps.canLed) this.led({ location_id: loc.id });
        if (!this.item) toast("Ort gewählt – jetzt Artikel scannen");
        return;
      }
      if (m === "entnehmen") { this.loc = loc; this.item = null; this.lot = null; if (loc.lots.length === 1) this.pickLot(loc.lots[0]); return; }
      if (m === "umlagern") {
        if (this.moveWhole) return this.moveLocation(loc);
        if (this.lot) {
          this.target = loc; this.qty = ""; toast("Ziel: " + loc.path);
          // Quelle in der Auslagern-, Ziel in der Einlagern-Farbe – gleichzeitig
          if (this.caps.canLed && (this.lot.location_id || loc.has_lights)) this.led({ location_id: this.lot.location_id, target_location_id: loc.id });
          return;
        }
        this.loc = loc;
      }
    },
    onItem(item) {
      const m = this.mode;
      if (m === "inventur" && this.loc) {
        const l = this.loc.lots.find((x) => x.item_id === item.id);
        if (l) return this.confirmLot(l);
        if (confirm(`„${item.name}“ ist hier nicht erwartet. Mit Menge 1 hier einlagern?`)) {
          return api("/api/v1/stock/add", { item_id: item.id, location: this.loc.id, quantity: 1, note: "Inventur: gefunden", label: lwLabel.mode() })
            .then((r) => { lwLabel.toast("Eingelagert", r.label); return this.refreshLoc(); });
        }
        return;
      }
      if (m === "info" && item.food_url) { lwGo(item.food_url); return; }  // Lebensmittel: Karte mit „Verbraucht“ … (v0.38.32)
      if (m === "info" && item.collection_url && !this.placeId) { lwGo(item.collection_url); return; }  // Platte/Buch -> Sammlung
      this.item = item;
      if (m === "info" && item.lots.length && this.caps.canLed) this.led({ item_id: item.id });
      if ((m === "entnehmen" || m === "umlagern") && item.lots.length === 1) this.pickLot(item.lots[0]);
    },
    pickLot(l) {
      this.lot = l;
      if (this.mode === "umlagern") { this.qty = ""; toast("Jetzt Ziel-Lagerort scannen"); }
      else this.qty = 1;
      if (l.location_id && this.caps.canLed) this.led({ location_id: l.location_id });
    },
    async refreshLoc() {
      if (!this.loc) return;
      const r = await api(`/api/v1/locations/${this.loc.id}`, undefined, "GET");
      this.loc = r;
    },
    async commit() {
      try {
        if (this.mode === "einlagern") {
          const r = await api("/api/v1/stock/add", { item_id: this.item.id, location: this.loc.id, quantity: +this.qty, label: lwLabel.mode() });
          lwLabel.toast(`✔ ${this.fmt(this.qty)} × ${this.item.name} → ${this.loc.name}`, r.label);
          this.item = null; this.qty = 1;  // Ort bleibt für weitere Artikel
          lwPlace.refresh();
        } else if (this.mode === "entnehmen") {
          const r = await api("/api/v1/stock/remove", { lot_id: this.lot.id, quantity: +this.qty });
          toast(`✔ entnommen – Rest ${this.fmt(r.lot.quantity)} ${r.lot.unit}`);
          this.reset();
        } else if (this.mode === "umlagern") {
          const r = await api("/api/v1/stock/move", { lot_id: this.lot.id, location: this.target.id, quantity: this.qty === "" ? null : +this.qty, label: lwLabel.mode() });
          lwLabel.toast("✔ umgelagert nach " + this.target.name, r.label);
          this.reset();
        }
      } catch (e) { toast("Fehler: " + e.message, 4000); }
    },
    async coarse(level) {
      await api("/api/v1/stock/coarse", { lot_id: this.lot.id, level });
      toast("✔ Füllstand gespeichert"); this.reset();
    },
    async moveLocation(target) {
      try {
        await api("/api/v1/stock/move", { from_location_id: this.moveWhole.id, location: target.id });
        toast(`✔ ${this.moveWhole.name} → ${target.path}`); this.reset();
      } catch (e) { toast("Fehler: " + e.message, 4000); }
    },
    async confirmLot(l) {
      await api("/api/v1/stock/confirm", { lot_id: l.id });
      this.checked[l.id] = true; l.needs_review = false; toast("✔ " + l.item);
    },
    async countLot(l, v) {
      await api("/api/v1/stock/count", { lot_id: l.id, quantity: +v });
      l.quantity = +v; this.checked[l.id] = true; l.needs_review = false; toast("✔ gezählt");
    },
    async assignAliasTo(body, msg) {
      try { await api("/api/v1/alias", body); toast("✔ " + msg); this.unknownCode = null; }
      catch (e) { toast(e.message, 5000); }
    },
    assignAliasToLoc(code) { return this.assignAliasTo({ location_id: this.loc.id, code }, "Etikett zugeordnet"); },
    assignAliasToItem(code) { return this.assignAliasTo({ item_id: this.item.id, code }, "Code zugeordnet"); },
    assignAliasToLot(code) { return this.assignAliasTo({ lot_id: this.lot.id, code }, "Code dem Bestand zugeordnet"); },

    // ------------------------------------------------ Schnell-Neuanlage
    startQuickCreate(code, name) { this.mode = "neu"; this.qc.barcode = code; if (name) { this.qc.name = name; this.qc.key = ""; } this.unknownCode = this.found = null; if (this.loc) { this.qc.location = this.loc.code; lwLoc.note(this.loc); } },
    async catalogSearch() {
      this.qc.key = "";
      if (this.qc.name.trim().length < 2) { this.qc.catalog = []; return; }
      this.qc.catalog = (await api("/api/v1/catalog?q=" + encodeURIComponent(this.qc.name), undefined, "GET")).slice(0, 8);
    },
    // Enter in der Schnell-Neuanlage (v0.36.3): USB-Scanner senden nach jedem Code ein Enter – das darf nicht absenden.
    // Reihenfolge der Felder [data-qc]: Barcode -> Name -> Kategorie -> Lagerort -> Menge; nur Enter in „Menge“ legt an.
    qcEnter(ev) {
      const t = ev.target;
      if (!t || t.tagName === "BUTTON" || t.tagName === "TEXTAREA") return;
      const order = [...this.$refs.qcForm.querySelectorAll("[data-qc]")];
      const i = order.indexOf(t);
      if (i >= 0 && i === order.length - 1) return;  // letztes Feld: Enter = Anlegen
      ev.preventDefault();
      const next = order[i + 1] || order[0];
      if (next && next.focus) next.focus();
    },
    async quickCreate() {
      const fd = new FormData();
      fd.append("name", this.qc.name); fd.append("catalog_key", this.qc.key); fd.append("location", this.qc.location);
      fd.append("quantity", this.qc.qty || 0); fd.append("barcode", this.qc.barcode); fd.append("label", lwLabel.mode());
      if (this.qc.category) fd.append("category_id", this.qc.category);
      const f = this.$refs.photo.files[0];
      if (f) fd.append("photo", f);
      try {
        const r = await api("/api/v1/items/quick", fd);
        lwLabel.toast("✔ angelegt: " + r.item.name, r.label);
        lwPlace.refresh();
        this.qc = { name: "", key: "", catalog: [], category: this.qc.category, location: this.qc.location, qty: 1, barcode: "" };
        this.$refs.photo.value = "";
        const pv = document.getElementById("qc-preview");
        if (pv) { pv.hidden = true; pv.textContent = ""; }
        const form = this.$refs.qcForm;
        if (form && form.lwDraft) form.lwDraft.clear();  // v0.36.3: gesicherte Eingaben/Fotos verwerfen
      } catch (e) { toast("Fehler: " + e.message, 4000); }
    },

    // ------------------------------------------------ Etiketten zuordnen
    async furnitureSearch(q) { this.assign.options = await api("/api/v1/locations?furniture=1&q=" + encodeURIComponent(q), undefined, "GET"); },
    // v0.38.1: Etiketten der Reihe nach (Fach 1, 2, …) nach Zählregel zuordnen – mit Vorschau, zurück, überspringen, Nummer setzen
    async loadFurniture(f) {
      Object.assign(this.assign, { furniture: f, started: false, history: [], msg: "", warn: "", conflict: null, seqInput: "", confirmTakeover: false });
      await this.loadOrder("");
      api("/api/v1/imported-locations", undefined, "GET").then((r) => { this.assign.stats = r; }).catch(() => {});
    },
    async loadOrder(rule) {
      const f = this.assign.furniture;
      const r = await api(`/api/v1/locations/${f.id}/label-order?rule=${encodeURIComponent(rule || "")}`, undefined, "GET");
      Object.assign(this.assign, { cells: r.cells, rule: r.rule, rules: r.rules, suggested: r.suggested, saved: r.saved });
      this.assign.idx = Math.max(0, r.cells.findIndex((c) => !c.aliases.length));
    },
    async startAssign() {
      if (this.caps.canAlias) api(`/api/v1/locations/${this.assign.furniture.id}/label-order`, { rule: this.assign.rule }).catch(() => {});  // je Magazin merken
      this.assign.started = true;
      this.assign.msg = "Los geht's: " + this.nextText();
      this.ledCell();
    },
    cellAt(i) { return this.assign.cells[i]; },
    nextText() {
      const c = this.cellAt(this.assign.idx);
      return c ? `als Nächstes: Fach ${c.seq} → ${c.name}` : "alle Fächer erledigt 🎉";
    },
    ledCell(purpose = "suche", cell = null) {
      const c = cell || this.cellAt(this.assign.idx);
      if (c && this.caps.canLed) api("/api/v1/locate", { location_id: c.id, duration: 60, purpose }).catch(() => {});
    },
    async assignCode(code, move = false, takeover = false) {
      const A = this.assign, c = this.cellAt(A.idx);
      if (!A.started) { toast("Erst die Reihenfolge prüfen und „Start“ drücken"); return; }
      if (!c) { toast("Alle Fächer erledigt"); return; }
      A.conflict = null; A.warn = ""; A.confirmTakeover = false;
      try {
        const body = { location_id: c.id, code, move, expect_seq: c.seq };
        if (takeover) Object.assign(body, { takeover: true, backup: !A.backupDone });  // erstes Übernehmen der Sitzung: vorher Backup
        const r = await api("/api/v1/alias", body);
        if (!c.aliases.includes(r.code)) c.aliases.push(r.code);
        A.idx++;
        if (r.taken_over) {
          // Übernahme (Zusammenführung) ist nicht rückgängig zu machen: „zurück“ reicht nicht mehr davor
          if (r.backup) A.backupDone = r.backup;
          A.history = [];
          const t = r.taken_over;
          A.msg = `Fach ${c.seq} → ${c.name} ✓ – „${t.name}“ übernommen (${t.items} Artikel, ${t.lots} Bestände${t.children ? ", " + t.children + " Unterorte" : ""}), ` + this.nextText();
          if (A.stats) A.stats = { total: Math.max(0, A.stats.total - 1), with_stock: Math.max(0, A.stats.with_stock - (t.lots ? 1 : 0)) };
        } else {
          A.history.push({ type: "assign", idx: A.idx - 1, cell: c, code: r.code, movedFrom: r.moved_from });
          A.msg = `Fach ${c.seq} → ${c.name} ✓` + (r.moved_from ? ` (umgehängt von „${r.moved_from.name}“)` : "") + ", " + this.nextText();
        }
        A.warn = r.check || "";
        this.ledCell("ein", c);  // Kontrolle: das eben zugeordnete Fach leuchtet in der Einlagern-Farbe
      } catch (e) {
        if (e.status === 409 && e.data && e.data.owner && e.data.owner.movable) {
          A.conflict = { code, owner: e.data.owner, check: e.data.check || "", message: e.data.detail };
          A.warn = e.data.check || "";
        } else toast("Fehler: " + e.message, 4000);
      }
    },
    moveConflict() { const k = this.assign.conflict; if (k) this.assignCode(k.code, true); },
    takeoverConflict() { const k = this.assign.conflict; if (k) this.assignCode(k.code, false, true); },
    hasContent(k) { const n = k && k.owner && k.owner.content; return !!n && (n.lots > 0 || n.children > 0); },
    takeoverPreview(k) {
      if (!k || !k.owner || !k.owner.content) return "";
      const n = k.owner.content, c = this.cellAt(this.assign.idx);
      return `${k.owner.name}${n.imported ? " (importiert)" : ""}: ${n.items} Artikel, ${n.lots} Bestände${n.children ? ", " + n.children + " Unterorte" : ""} → ${c ? c.name : "?"}`;
    },
    skipCell() {
      const A = this.assign, c = this.cellAt(A.idx);
      if (!c) return;
      A.history.push({ type: "skip", idx: A.idx });
      A.idx++; A.conflict = null; A.warn = "";
      A.msg = `Fach ${c.seq} → ${c.name} übersprungen, ` + this.nextText();
      this.ledCell();
    },
    setNumber() {
      const A = this.assign, n = parseInt(A.seqInput, 10);
      if (!(n >= 1 && n <= A.cells.length)) { toast(`Nummer 1–${A.cells.length} eingeben`); return; }
      A.history.push({ type: "jump", idx: A.idx });
      A.idx = n - 1; A.seqInput = ""; A.conflict = null; A.warn = "";
      A.msg = "Weiter bei " + this.nextText().replace("als Nächstes: ", "");
      this.ledCell();
    },
    async undoAssign() {
      // „zurück“: letzte Aktion rückgängig – eine Zuordnung wird dem Fach wieder abgenommen (umgehängte Etiketten gehen zurück)
      const A = this.assign, h = A.history.pop();
      if (!h) return;
      A.conflict = null; A.warn = "";
      if (h.type === "assign") {
        try {
          await api("/api/v1/alias/remove", { location_id: h.cell.id, code: h.code, restore_location_id: h.movedFrom ? h.movedFrom.id : null });
        } catch (e) { toast("Fehler: " + e.message, 4000); A.history.push(h); return; }
        h.cell.aliases = h.cell.aliases.filter((x) => x !== h.code);
      }
      A.idx = h.idx;
      A.msg = (h.type === "assign" ? `Zuordnung Fach ${h.cell.seq} → ${h.cell.name} zurückgenommen, ` : "Zurück, ") + this.nextText();
      this.ledCell();
    },
  };
}
