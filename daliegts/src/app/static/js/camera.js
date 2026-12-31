// DaLiegt’s – Kamera in der Seite und Entwurfssicherung (v0.36.3, auf allen Seiten eingebunden).
// Hintergrund (v0.36.2): <input type="file" capture> startet die Kamera-App des Handys; dabei beendet Android die
// Home-Assistant-App bzw. den WebView, beim Zurückkommen lädt die Seite neu und alles ist weg. Deshalb:
//  - lwCam: die eine Kamera der Seite per getUserMedia (gemeinsam für Barcode-Scanner und Fotos),
//  - lwCamera.shoot(): Vollbild-Kamera in der Seite -> JPEG-Blob; lwCamera.intoInput(): Foto in ein <input type=file>,
//    Knöpfe mit data-camera="<Selektor des Datei-Felds>" funktionieren ohne weiteres JavaScript,
//  - Entwürfe in IndexedDB (30 min): lwFormDraft für normale Formulare (<form data-draft="schlüssel">), die
//    Alpine-Formulare der Sammlung nutzen dieselben Bausteine (collection.js).
"use strict";

// ------------------------------------------------------------------ Kamera
// v0.38.22: lwCam verwaltet die Kamera für die ganze Seite – es gibt nie mehr als einen Stream. Mehrere Streams, 12-Megapixel-
// Bilder und eine im Hintergrund weiterlaufende Kamera haben die Home-Assistant-App (WebView) auf manchen Handys beendet.
//  - open(): stoppt zuerst, was läuft, wartet kurz (PAUSE) und öffnet dann; überholte Starts werden sofort wieder gestoppt.
//  - Seite verborgen oder verlassen: Kamera sofort aus. Der Besitzer erfährt es über onStop(grund).
//  - Start/Stopp/Fehler gehen ins Protokoll (Verwaltung › Audit-Log › Kamera-Diagnose). Der Merker lw-cam-live bleibt liegen,
//    wenn die App bei laufender Kamera beendet wurde – das wird beim nächsten Öffnen gemeldet.
const LW_CAM_LIVE = "lw-cam-live";
function lwCamGentle() { return typeof window !== "undefined" && window.LW_CAM_GENTLE === true; }
function lwStopStream(stream) {
  if (stream) try { stream.getTracks().forEach((t) => t.stop()); } catch (_) { /* egal */ }
}
function lwCamError(text, code, silent) { const e = new Error(text); e.code = code; e.silent = !!silent; return e; }

const lwCam = {
  PAUSE: 300, RESUME: 500,  // ms: zwischen Stopp und Start / nach der Rückkehr in die App
  cur: null,  // { owner, kind, onStop, stream, video, since }
  _lastStop: 0, _turn: Promise.resolve(), _off: null,

  // Versuche der Reihe nach: gewünschte Auflösung, dann 640×480, dann (gemerkte Kamera weg) die Rückkamera
  tries(kind, device) {
    const size = (w, h, fps) => ({ width: { ideal: w, max: 1920 }, height: { ideal: h, max: 1080 }, frameRate: { ideal: fps, max: 30 } });
    const back = { facingMode: { ideal: "environment" } };
    const small = { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 30 } };
    const gentle = lwCamGentle();
    const first = kind === "photo" ? (gentle ? size(1280, 720, 15) : size(1920, 1080, 24)) : (gentle ? null : size(1280, 720, 24));
    const cam = device && !gentle ? { deviceId: { exact: device } } : back;
    const out = [];
    if (first) out.push({ ...cam, ...first });
    out.push({ ...cam, ...small });
    if (cam !== back) out.push({ ...back, ...small, lwBack: true });
    return out;
  },

  // o: { owner, kind: "scan"|"photo", device, onStop(grund), onBack() } -> MediaStream. e.silent: überholt/verborgen, keine Meldung nötig.
  async open(o) {
    if (typeof navigator === "undefined" || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.isSecureContext) {
      throw lwCamError("Kamera braucht HTTPS. Bitte DaLiegt’s über https:// öffnen (siehe Anleitung „Zertifikat aufs Handy“).", "nosupport");
    }
    this.stop(undefined, "other");
    if (document.visibilityState === "hidden") throw lwCamError("Seite im Hintergrund", "hidden", true);
    const me = { owner: o.owner, kind: o.kind || "scan", onStop: o.onStop, stream: null, video: null, since: Date.now() };
    this.cur = me;
    this._listen();
    const before = this._turn;
    let done;
    this._turn = new Promise((r) => { done = r; });
    try {
      await before;  // nie zwei getUserMedia-Aufrufe gleichzeitig
      me.stream = await this._get(me, o);
      return me.stream;
    } catch (e) {
      if (this.cur === me) { this.cur = null; this._unlisten(); this._mark(null); }
      if (!e.silent) this.log("error", { kind: me.kind, message: e.message });
      throw e;
    } finally { done(); }
  },
  async _get(me, o) {
    let last = null;
    const tries = this.tries(me.kind, o.device);
    for (let i = 0; i < tries.length; i++) {
      const wait = this._lastStop ? this._lastStop + this.PAUSE - Date.now() : 0;
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      if (this.cur !== me) throw lwCamError("Kamera-Start abgebrochen", "other", true);
      const { lwBack, ...video } = tries[i];
      this._mark({ phase: "open", kind: me.kind, since: Date.now() });
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ video, audio: false }); } catch (err) {
        if (this.cur !== me) throw lwCamError("Kamera-Start abgebrochen", "other", true);
        last = err;
        this._lastStop = Date.now();
        const text = String((err && err.message) || err);
        if ((err && (err.name === "NotAllowedError" || err.name === "SecurityError")) || /denied|not allowed/i.test(text)) break;  // verweigert
        continue;
      }
      if (this.cur !== me) {  // inzwischen geschlossen, überholt oder im Hintergrund
        lwStopStream(stream); this._lastStop = Date.now();
        throw lwCamError("Kamera-Start abgebrochen", "other", true);
      }
      if (lwBack && o.onBack) o.onBack();
      const track = stream.getVideoTracks && stream.getVideoTracks()[0];
      if (track && track.addEventListener) track.addEventListener("ended", () => { if (this.cur === me) this.stop(undefined, "ended"); });
      let s = {};
      try { s = (track && track.getSettings && track.getSettings()) || {}; } catch (_) { /* egal */ }
      me.since = Date.now();
      me.info = { kind: me.kind, width: s.width, height: s.height, fps: s.frameRate && Math.round(s.frameRate), fallback: i > 0 };
      this._mark({ phase: "run", since: me.since, ...me.info });
      this.log("start", me.info);
      return stream;
    }
    throw lwCamError("Kamera nicht verfügbar: " + ((last && last.message) || last), "denied");
  },

  // Stream im <video> zeigen; false, wenn die Kamera inzwischen gestoppt wurde
  async attach(owner, video) {
    const c = this.cur;
    if (!c || c.owner !== owner || !c.stream || !video) return false;
    c.video = video;
    video.srcObject = c.stream;
    try { if (video.play) await video.play(); } catch (_) { /* gestoppt oder Autoplay gesperrt */ }
    return this.cur === c;
  },

  // Mit owner: nur, wenn die Kamera ihm gehört (ohne Rückmeldung). Ohne owner: immer, der Besitzer wird benachrichtigt.
  stop(owner, why) {
    const c = this.cur;
    if (!c || (owner !== undefined && c.owner !== owner)) return false;
    this.cur = null;
    this._unlisten();
    if (c.stream) {
      lwStopStream(c.stream);
      this._lastStop = Date.now();
      this.log("stop", { ...c.info, engine: c.engine, reason: why || "user", seconds: Math.round((Date.now() - c.since) / 1000) });
    }
    const v = c.video;
    if (v) {
      try { if (v.pause) v.pause(); } catch (_) { /* egal */ }
      v.srcObject = null;
      try { if (v.removeAttribute && v.load) { v.removeAttribute("src"); v.load(); } } catch (_) { /* egal */ }
    }
    this._mark(null);
    if (owner === undefined && c.onStop) try { c.onStop(why); } catch (_) { /* egal */ }
    return true;
  },

  _listen() {
    this._unlisten();
    const vis = () => { if (document.visibilityState === "hidden") this.stop(undefined, "hidden"); };
    const hide = () => this.stop(undefined, "pagehide");
    document.addEventListener("visibilitychange", vis);
    window.addEventListener("pagehide", hide);
    this._off = () => {
      if (document.removeEventListener) document.removeEventListener("visibilitychange", vis);
      if (window.removeEventListener) window.removeEventListener("pagehide", hide);
    };
  },
  _unlisten() { if (this._off) this._off(); this._off = null; },

  // ---------------- Diagnose
  _mark(x) {
    try {
      if (x) localStorage.setItem(LW_CAM_LIVE, JSON.stringify({ ...x, seen: Date.now(), page: this._page() }));
      else if (localStorage.removeItem) localStorage.removeItem(LW_CAM_LIVE);
    } catch (_) { /* privat */ }
  },
  beat(owner, engine) {  // vom Scanner alle paar Sekunden: wie lange lief die Kamera vor einem Absturz?
    const c = this.cur;
    if (!c || c.owner !== owner || !c.stream) return;
    c.engine = engine;
    this._mark({ phase: "run", since: c.since, engine, ...c.info });
  },
  crashCheck() {
    let x = null;
    try { x = JSON.parse(localStorage.getItem(LW_CAM_LIVE) || "null"); } catch (_) { /* egal */ }
    if (!x || this.cur) return false;
    this._mark(null);
    this.log("crash", { ...x, seconds: x.phase === "file" ? null : Math.max(0, Math.round((x.seen - x.since) / 1000)), reason: x.phase });
    return true;
  },
  _page() { try { return location.pathname.slice((window.LW_PREFIX || "").length) || "/"; } catch (_) { return ""; } },
  log(event, info) {
    try {
      if (typeof fetch !== "function") return;
      const i = info || {};
      fetch("/api/v1/camera/log", {
        method: "POST", keepalive: true, credentials: "same-origin", lwQuiet: true,
        headers: { "Content-Type": "application/json", "X-Lagerwerk": "1" },
        body: JSON.stringify({ event, page: i.page || this._page(), kind: i.kind || "", width: i.width || null, height: i.height || null, fps: i.fps || null,
                               engine: i.engine || "", route: i.route || "page", reason: i.reason || "", seconds: i.seconds ?? null, fallback: !!i.fallback,
                               gentle: lwCamGentle(), message: String(i.message || "").slice(0, 300) }),
      }).catch(() => {});
    } catch (_) { /* Diagnose darf nie stören */ }
  },
};
if (typeof window !== "undefined") {
  window.lwCam = lwCam;
  lwCam.crashCheck();  // gleich beim Laden: der Autostart der Scan-Seiten überschreibt sonst den Merker
}

// ------------------------------------------------------------------ Scanner der Home-Assistant-App (v0.38.23)
// Auf manchen Handys stürzt die WebView ab, sobald eine Webseite die Kamera öffnet (getUserMedia). Die Companion-App hat einen
// eigenen Barcode-Scanner, den das HA-Frontend über seinen „External Bus“ steuert (hass.auth.external):
//   bar_code/scan { title, description, alternative_option_label } -> bar_code/scan_result { rawValue, format } | bar_code/aborted { reason }
// Der Scanner liegt über der ganzen Seite und bleibt nach einem Treffer offen, bis bar_code/close kommt. DaLiegt’s läuft per
// Ingress im iframe derselben Herkunft: Senden über fireMessage(), Antworten durch Mithören an receiveMessage() – das Frontend
// verarbeitet und quittiert jede Nachricht weiterhin selbst.
const lwNative = {
  cur: null,  // { owner, onCode, onAbort, since, off }
  bus() {
    try {
      for (let w = window, i = 0; i < 5 && w.parent && w.parent !== w; i++) {
        w = w.parent;
        const el = w.document.querySelector("home-assistant");
        const x = el && el.hass && el.hass.auth && el.hass.auth.external;
        if (x) return x.config && x.config.hasBarCodeScanner && typeof x.fireMessage === "function" && typeof x.receiveMessage === "function" ? x : null;
      }
    } catch (_) { /* fremde Herkunft */ }
    return null;
  },
  // o: { owner, title, description, series, onCode(code, format), onAbort(grund) }
  open(o) {
    const x = this.bus();
    if (!x) return false;
    this.stop(undefined, "other");
    const me = { owner: o.owner, onCode: o.onCode, onAbort: o.onAbort, since: Date.now(), x };
    const own = Object.prototype.hasOwnProperty.call(x, "receiveMessage"), orig = x.receiveMessage;
    const listen = (...args) => {
      const msg = args[0];
      if (this.cur === me && msg && msg.type === "command" && /^bar_code\//.test(msg.command || "")) setTimeout(() => this._message(me, msg), 0);
      return orig.apply(x, args);
    };
    const hide = () => this.stop(undefined, "pagehide");  // Seite weg: nichts im Elternfenster zurücklassen
    x.receiveMessage = listen;
    window.addEventListener("pagehide", hide);
    me.off = () => {
      if (x.receiveMessage === listen) { if (own) x.receiveMessage = orig; else delete x.receiveMessage; }
      if (window.removeEventListener) window.removeEventListener("pagehide", hide);
    };
    this.cur = me;
    const payload = { title: o.title || "Etikett scannen", description: o.description || "Code in den Rahmen halten." };
    if (o.series) payload.alternative_option_label = "Fertig";
    try { x.fireMessage({ type: "bar_code/scan", payload }); } catch (_) { this.cur = null; me.off(); return false; }
    lwCam._mark({ phase: "native", since: me.since });
    lwCam.log("start", { route: "native" });
    return true;
  },
  _message(me, msg) {
    if (this.cur !== me) return;
    const p = msg.payload || {};
    if (msg.command === "bar_code/scan_result") { const code = String(p.rawValue || ""); if (code) me.onCode(code, p.format || ""); }
    else if (msg.command === "bar_code/aborted") this._end(me, "canceled", true);
  },
  _end(me, why, tell) {
    this.cur = null;
    me.off();
    lwCam._mark(null);
    lwCam.log("stop", { route: "native", reason: why, seconds: Math.round((Date.now() - me.since) / 1000) });
    if (tell && me.onAbort) try { me.onAbort(why); } catch (_) { /* egal */ }
  },
  // wie lwCam.stop(): mit owner nur, wenn der Scanner ihm gehört; ohne owner immer, mit Rückmeldung
  stop(owner, why) {
    const me = this.cur;
    if (!me || (owner !== undefined && me.owner !== owner)) return false;
    try { me.x.fireMessage({ type: "bar_code/close" }); } catch (_) { /* egal */ }
    this._end(me, why || "user", owner === undefined);
    return true;
  },
};
// Welcher Weg? Einstellung „Scanner“: auto | native | page. -> "native" | "page" | "none" (nativ erzwungen, aber die HA-App bietet keinen)
function lwScanRoute() {
  const mode = window.LW_SCANNER || "auto";
  if (mode === "page") return "page";
  if (lwNative.bus()) return "native";
  return mode === "native" && lwInHaApp() ? "none" : "page";
}
// Läuft die Seite in der Home-Assistant-App (nicht nur in HA im Browser)? Kennung der App oder ihr „External Bus“ im Elternfenster
function lwInHaApp() {
  try { if (/Home ?Assistant\//.test(navigator.userAgent || "")) return true; } catch (_) { /* egal */ }
  try {
    for (let w = window, i = 0; i < 5 && w.parent && w.parent !== w; i++) {
      w = w.parent;
      const el = w.document.querySelector("home-assistant");
      if (el && el.hass && el.hass.auth && el.hass.auth.external) return true;
    }
  } catch (_) { /* fremde Herkunft */ }
  return false;
}
// v0.38.29: Die HA-App (Android, seit Herbst 2026) bietet bei jedem Datei-Feld, das Bilder annimmt, selbst die Kamera-App an – auch
// ohne „capture“. Wer sie wählt, riskiert, dass Android die HA-App beendet. Ohne „accept“ öffnet sich nur die Dateiauswahl;
// ob es ein Bild ist, prüfen Seite und Server ohnehin. Einen eigenen Foto-Befehl hat der External Bus der App nicht.
// v0.38.35: Foto-Felder tragen von Haus aus keinen Filter, nur data-photo (partials/photo.html). Den Bildfilter gibt es erst hier und
// nur außerhalb der HA-App. Gilt für alle Foto-Uploads, auch für Felder, die Alpine erst später einfügt.
function lwPhotoInputs(root) {
  const app = lwInHaApp();
  if (app) document.documentElement.classList.add("ha-app");
  (root.matches && root.matches("input") ? [root] : root.querySelectorAll('input[type="file"]')).forEach((i) => {
    const photo = i.getAttribute("data-photo");
    if (!app) { if (photo !== null && !i.getAttribute("accept")) i.setAttribute("accept", photo || "image/*"); return; }
    if (/image|video/.test(i.getAttribute("accept") || "")) i.removeAttribute("accept");
    i.removeAttribute("capture");
  });
}
// Tipp auf ein Datei-Feld. In der HA-App vor der Dateiauswahl die Kamera der Seite stoppen: Läuft der Scanner daneben weiter,
// kann Android die App beenden, sobald sich die Auswahl davorlegt.
function lwPhotoClick(i) {
  lwPhotoInputs(i);
  if (!lwInHaApp() || i.getAttribute("data-photo") === null) return;
  lwCam.stop(undefined, "photo");
  lwCam.log("start", { route: "file", kind: "photo" });
  // v0.38.37: Merker wie bei laufender Kamera. Beendet Android die App während der Auswahl, steht das danach in der Kamera-Diagnose.
  lwFilePick = true;
  lwCam._mark({ phase: "file", kind: "photo", since: Date.now() });
}
let lwFilePick = false;
function lwFileBack() { if (lwFilePick) { lwFilePick = false; if (!lwCam.cur) lwCam._mark(null); } }

// v0.38.37: Foto vor dem Hochladen verkleinern (längste Seite max, JPEG). PDFs, kleine und nicht lesbare Bilder bleiben, wie sie sind.
async function lwShrink(file, max = 2000, quality = 0.85) {
  let url = "", c = null;
  try {
    if (/pdf/.test(file.type) || (await file.slice(0, 5).text()) === "%PDF-") return file;
    url = URL.createObjectURL(file);
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error("kein lesbares Bild")); img.src = url; });
    const k = Math.min(1, max / Math.max(img.naturalWidth, img.naturalHeight));
    if (k === 1 && file.size < 1024 * 1024) return file;
    c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
    const g = c.getContext("2d");
    g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);  // durchsichtige PNGs
    g.drawImage(img, 0, 0, c.width, c.height);  // dreht nach EXIF
    const blob = await new Promise((res) => c.toBlob(res, "image/jpeg", quality));
    return blob ? new File([blob], (file.name || "foto").replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
  } catch (_) { return file; } finally {
    if (url) URL.revokeObjectURL(url);
    if (c) c.width = c.height = 0;  // Bildspeicher sofort frei
  }
}
if (typeof document !== "undefined" && document.addEventListener && document.documentElement) {
  try { lwPhotoInputs(document); } catch (_) { /* Tests ohne DOM */ }
  document.addEventListener("DOMContentLoaded", () => lwPhotoInputs(document));
  document.addEventListener("click", (e) => { const i = e.target; if (i && i.matches && i.matches('input[type="file"]')) lwPhotoClick(i); }, true);  // auch später eingefügte Felder
  for (const ev of ["change", "cancel"]) document.addEventListener(ev, lwFileBack, true);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") lwFileBack(); });
}

// ------------------------------------------------------------------ Tastatur (v0.38.29)
// Auf Touch-Geräten setzt DaLiegt’s den Cursor nicht von selbst in ein Feld – sonst klappt nach jedem Scan die Tastatur auf.
// Ausnahme: Am Gerät ist „Handscanner“ eingestellt, dann muss das Feld bereit sein.
function lwAutoFocus() {
  if (lwScanPref() === "hand") return true;
  try { return !(lwInHaApp() || (window.matchMedia && window.matchMedia("(pointer: coarse)").matches)); } catch (_) { return true; }
}
function lwFocus(el, opts) { if (el && lwAutoFocus()) el.focus(opts); }
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("DOMContentLoaded", () => {
    const el = document.querySelector && document.querySelector("[data-autofocus]");
    if (el && (!document.activeElement || document.activeElement === document.body)) lwFocus(el);
  });
}

// ------------------------------------------------------------------ Grüner Scan-Knopf (v0.38.24)
// Je Gerät: "camera" (Scanner der HA-App oder Kamera in der Seite) oder "hand" (Feld bereit für den Handscanner, keine Kamera).
// automatisch: HA-App und Geräte mit Touch-Bedienung -> camera, sonst (Maus/Tastatur) -> hand. Gemerkt je Gerät.
const LW_SCAN_BUTTON = "lw-scan-button";
function lwScanPref() { try { return localStorage.getItem(LW_SCAN_BUTTON) || "auto"; } catch (_) { return "auto"; } }
function lwScanDevice() {
  const pref = lwScanPref();
  if (pref === "camera" || pref === "hand") return pref;
  if (lwScanRoute() !== "page" || lwInHaApp() || !window.matchMedia) return "camera";
  return window.matchMedia("(pointer: coarse)").matches ? "camera" : "hand";
}
// Ziel des Knopfs. kamera=1: Scanner nach dem Laden öffnen, kamera=0: Handscanner; ohne: Autostart-Einstellung gilt (Handy-Browser)
function lwScanTarget() {
  if (lwScanDevice() === "hand") return "/scan?kamera=0";
  return lwScanPref() === "camera" || lwScanRoute() === "native" ? "/scan?kamera=1" : "/scan";
}
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", (e) => {
    const a = e.target && e.target.closest && e.target.closest("a[data-scan-go]");
    if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    // schon auf der Scan-Seite: nicht neu laden, die Seite öffnet selbst
    if (window.dispatchEvent(new CustomEvent("lw:scan-go", { cancelable: true }))) lwGo(lwScanTarget());
  });
}
// fn erst ausführen, wenn die Seite fertig geladen und sichtbar ist; nicht mehr, wenn sie inzwischen verlassen wurde
function lwWhenReady(fn) {
  let gone = false;
  window.addEventListener("pagehide", () => { gone = true; });
  const go = () => setTimeout(() => {
    if (gone) return;
    if (document.visibilityState !== "hidden") { fn(); return; }
    const vis = () => { if (document.visibilityState === "hidden") return; document.removeEventListener("visibilitychange", vis); go(); };
    document.addEventListener("visibilitychange", vis);
  }, 250);
  if (document.readyState === "complete") go(); else window.addEventListener("load", go, { once: true });
}

// Foto über den Dateidialog (ohne capture): in der HA-App statt der Kamera in der Seite. -> Datei oder null
function lwPickPhoto() {
  return new Promise((resolve) => {
    const i = document.createElement("input");
    i.type = "file"; i.hidden = true;
    i.setAttribute("data-photo", "");
    const done = (f) => { i.remove(); resolve(f || null); };
    i.addEventListener("change", () => done(i.files && i.files[0]));
    i.addEventListener("cancel", () => done(null));
    document.body.append(i);  // im Dokument, damit die WebView die Auswahl sicher zustellt
    if (typeof toast === "function") toast("Foto vorher mit der Kamera-App aufnehmen, dann hier aus der Galerie wählen.", 6000);
    i.click();  // Filter und Kamera-Stopp: lwPhotoClick
  });
}

// Ein anderer Dialog (Lagerort-Feld, Foto) braucht die Kamera kurz: Scanner der Seite hält an ("open") bzw. läuft weiter ("close")
function lwCamHand(detail) {
  try { window.dispatchEvent(new CustomEvent("lw:locscan", { detail })); } catch (_) { /* egal */ }
}
// Foto-Kamera: bis 1920×1080 (vor v0.38.22 das Maximum der Kamera, 12 Megapixel und mehr)
function lwOpenPhotoCamera(owner, onStop) { return lwCam.open({ owner, kind: "photo", onStop }); }
// aktuelles Videobild -> JPEG-Blob in voller Auflösung
function lwGrabFrame(v, quality) {
  return new Promise((res, rej) => {
    try {
      const c = document.createElement("canvas");
      c.width = v.videoWidth; c.height = v.videoHeight;
      c.getContext("2d").drawImage(v, 0, 0, c.width, c.height);
      c.toBlob((b) => (b ? res(b) : rej(new Error("Bild konnte nicht abgegriffen werden."))), "image/jpeg", quality || 0.92);
    } catch (e) { rej(e); }
  });
}

// Oberfläche des Kamera-Dialogs (eigene Funktion, damit Tests sie ersetzen können)
function lwCamUi(opts) {
  const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text) x.textContent = text; return x; };
  const box = el("div", "cam-modal");
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", "Kamera");
  const inner = el("div", "cam-box");
  const title = el("div", "cam-title", opts.title || "Foto aufnehmen");
  const stage = el("div", "scanner cam-stage");
  const video = el("video");
  video.setAttribute("playsinline", ""); video.setAttribute("muted", ""); video.setAttribute("autoplay", ""); video.muted = true;
  stage.append(video, el("div", "frame" + (opts.square ? " sleeve" : "")), el("div", "hint", opts.hint || "Gerade von oben, ohne Blitz-Spiegelung"));
  const row = el("div", "row cam-controls");
  const cancel = el("button", "btn ghost", "Abbrechen"); cancel.type = "button";
  const shoot = el("button", "btn primary shutter", "●"); shoot.type = "button"; shoot.setAttribute("aria-label", "Auslösen");
  row.append(cancel, shoot);
  inner.append(title, stage, row);
  box.append(inner);
  document.body.appendChild(box);
  return { box, video, shoot, cancel, remove: () => box.remove() };
}

const lwCamera = {
  current: null,
  // Live-Kamera öffnen; Ergebnis: JPEG-Blob oder null (Abbrechen, Seite verlassen, keine Kamera).
  // Ohne Kamera (kein HTTPS, verweigert): Hinweis, auf „Bild wählen“ auszuweichen.
  async shoot(opts) {
    opts = opts || {};
    if (this.current) this.current(null);
    if (lwInHaApp() || lwScanRoute() !== "page") return lwPickPhoto();  // v0.38.23: HA-App – keine Kamera in der Seite
    let closeUi = null;
    lwCamHand("open");  // Scanner der Seite hält solange an
    try { await lwOpenPhotoCamera("shoot", () => closeUi && closeUi(null)); } catch (e) {
      if (e.code !== "other") lwCamHand("close");
      if (e.silent) return null;
      if (typeof toast === "function") toast(e.message + " – bitte „Bild wählen“ nutzen.", 6000);
      if (opts.onError) opts.onError(e);
      return null;
    }
    const ui = lwCamUi(opts);
    lwCam.attach("shoot", ui.video);
    return new Promise((resolve) => {
      let done = false;
      const off = () => close(null);
      const vis = () => { if (document.visibilityState === "hidden") close(null); };
      const key = (e) => { if (e.key === "Escape") close(null); };
      const close = (blob) => {
        if (done) return;
        done = true;
        lwCam.stop("shoot");  // Kamera sofort aus
        ui.video.srcObject = null;
        ui.remove();
        window.removeEventListener("pagehide", off);
        document.removeEventListener("visibilitychange", vis);
        document.removeEventListener("keydown", key);
        if (lwCamera.current === close) lwCamera.current = null;
        lwCamHand("close");
        resolve(blob);
      };
      this.current = closeUi = close;
      window.addEventListener("pagehide", off);
      document.addEventListener("visibilitychange", vis);
      document.addEventListener("keydown", key);
      ui.cancel.addEventListener("click", () => close(null));
      ui.shoot.addEventListener("click", async () => {
        if (!ui.video.videoWidth) { if (typeof toast === "function") toast("Kamera noch nicht bereit."); return; }
        ui.shoot.disabled = true;
        let blob = null;
        try { blob = await lwGrabFrame(ui.video); } catch (e) { if (typeof toast === "function") toast("Fehler: " + e.message); }
        close(blob);
      });
    });
  },
  // Foto aufnehmen und in ein Datei-Feld legen (bei multiple zu den vorhandenen dazu); löst „change“ aus.
  async intoInput(input, opts) {
    if (!input) return false;
    const blob = await this.shoot(opts);
    if (!blob) return false;
    const file = new File([blob], "foto-" + Date.now() + ".jpg", { type: "image/jpeg" });
    try {
      const dt = new DataTransfer();
      if (input.multiple) for (const f of input.files || []) dt.items.add(f);
      dt.items.add(file);
      input.files = dt.files;
    } catch (_) {
      if (typeof toast === "function") toast("Dieser Browser kann das Foto nicht ins Formular legen – bitte „Bild wählen“ nutzen.", 6000);
      return false;
    }
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  },
};

// <button type="button" data-camera="input[name=photo]" data-camera-title="…" data-camera-square="1">📷 Fotografieren</button>
function lwCameraButton(btn) {
  const scope = btn.closest("form") || document;
  const input = scope.querySelector(btn.dataset.camera) || document.querySelector(btn.dataset.camera);
  const form = input && input.form;
  if (form && form.lwDraft) form.lwDraft.touch();  // ab jetzt Eingaben sichern
  return lwCamera.intoInput(input, { title: btn.dataset.cameraTitle, hint: btn.dataset.cameraHint, square: btn.dataset.cameraSquare === "1" });
}
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", (e) => {
    const b = e.target && e.target.closest && e.target.closest("[data-camera]");
    if (b) { e.preventDefault(); lwCameraButton(b); }
  });
}

// ------------------------------------------------------------------ Entwürfe (IndexedDB, 30 min)
// Datenbank „daliegts-entwurf“, Objektspeicher „draft“, Schlüssel „<bereich>|<eintrag>“ (z. B. „tontraeger-neu|photo:front“).
const LW_DRAFT_TTL = 30 * 60 * 1000;
let lwDraftDb = null;
function lwDraftBackend(scope) {
  try {
    const idb = typeof window !== "undefined" && window.indexedDB;
    if (!idb) return null;
    const open = () => lwDraftDb || (lwDraftDb = new Promise((res, rej) => {
      try { idb.deleteDatabase("daliegts-foto"); } catch (_) { /* Speicher aus v0.36.2 */ }
      const r = idb.open("daliegts-entwurf", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("draft");
      r.onsuccess = () => res(r.result);
      r.onerror = () => { lwDraftDb = null; rej(r.error); };
    }));
    const run = async (mode, fn) => {
      const db = await open();
      return new Promise((res, rej) => {
        const t = db.transaction("draft", mode);
        const out = fn(t.objectStore("draft"));
        t.oncomplete = () => res(out && out.value ? out.value() : undefined);
        t.onerror = () => rej(t.error); t.onabort = () => rej(t.error);
      });
    };
    const pre = scope + "|";
    const range = () => (typeof IDBKeyRange !== "undefined" ? IDBKeyRange.bound(pre, pre + "￿") : undefined);
    return {
      put: (k, v) => run("readwrite", (st) => { st.put(v, pre + k); }),
      del: (k) => run("readwrite", (st) => { st.delete(pre + k); }),
      clear: () => run("readwrite", (st) => { st.delete(range()); }),
      all: () => run("readonly", (st) => {
        const ks = st.getAllKeys(range()), vs = st.getAll(range());
        return { value: () => ks.result.map((k, i) => [String(k).slice(pre.length), vs.result[i]]) };
      }),
    };
  } catch (_) { return null; }
}
// „Erledigt“-Marke (synchron, localStorage): ein normales Formular navigiert beim Absenden sofort weg, das Löschen in
// IndexedDB kann dabei abbrechen. Entwürfe, die nicht jünger als die Marke sind, gelten als erledigt.
function lwDraftDone(scope) { try { localStorage.setItem("lw-draft-done:" + scope, String(Date.now())); } catch (_) { /* egal */ } }
function lwDraftDoneAt(scope) { try { return Number(localStorage.getItem("lw-draft-done:" + scope)) || 0; } catch (_) { return 0; } }
// Entwurf lesen: null, wenn nichts da, kein Speicher, erledigt oder der jüngste Eintrag älter als 30 min (dann gelöscht).
async function lwDraftRead(store, now, doneAt) {
  if (!store) return null;
  try {
    const all = (await store.all()) || [];
    if (!all.length) return null;
    const ts = Math.max(...all.map(([, v]) => (v && v.ts) || 0));
    if (!ts || (now ?? Date.now()) - ts > LW_DRAFT_TTL || ts <= (doneAt || 0)) { await store.clear(); return null; }
    const d = { ts, photos: {}, covers: {}, files: {}, state: null };
    for (const [k, v] of all) {
      if (k.startsWith("photo:")) d.photos[k.slice(6)] = v;
      else if (k.startsWith("cover:")) d.covers[k.slice(6)] = v;
      else if (k.startsWith("files:")) d.files[k.slice(6)] = v;
      else if (k === "state") d.state = v;
    }
    return Object.keys(d.photos).length || Object.keys(d.covers).length || Object.keys(d.files).length || d.state ? d : null;
  } catch (_) { return null; }
}
async function lwBlobRec(blob, extra) {
  const buf = blob.arrayBuffer ? await blob.arrayBuffer() : await new Response(blob).arrayBuffer();
  return { buf, type: blob.type || "image/jpeg", name: blob.name || "", ts: Date.now(), ...(extra || {}) };
}
function lwRecBlob(rec) { return new Blob([rec.buf], { type: rec.type || "image/jpeg" }); }
function lwRecFile(rec, i) {
  const ext = rec.type === "image/png" ? ".png" : rec.type === "image/webp" ? ".webp" : ".jpg";
  return new File([rec.buf], rec.name || "foto-" + (i || 0) + ext, { type: rec.type || "image/jpeg" });
}

// Normales Formular (<form data-draft="schlüssel">): sobald ein Foto aufgenommen/gewählt wird, werden Eingaben und
// Dateien gesichert; beim nächsten Öffnen (30 min) Banner „übernehmen?“. Absenden löscht den Entwurf.
const LW_SKIP_TYPES = ["hidden", "password", "submit", "button", "reset", "image"];
function lwFormDraft(form, store) {
  const scope = form.dataset.draft;
  if (store === undefined) store = lwDraftBackend(scope);
  if (!store) return null;
  let active = false, timer = null, pending = null, banner = null;
  const fields = () => [...form.elements].filter((el) => el.name && !LW_SKIP_TYPES.includes(el.type) && el.type !== "file" &&
    !(el.closest && el.closest("[data-labelopt]")));  // v0.38.20: „Etikett drucken“ ist je Benutzer gemerkt, nicht Teil des Entwurfs
  const fileInputs = () => [...form.elements].filter((el) => el.type === "file" && el.name);
  const safe = async (fn) => { try { await fn(); } catch (_) { /* ohne Absicherung weiter */ } };
  const ctl = {
    scope,
    get active() { return active; },
    async touch() { active = true; await ctl.save(); },
    async save() {
      if (!active) return;
      await safe(() => store.put("state", { ts: Date.now(),
        fields: fields().map((el) => [el.name, el.type, el.type === "checkbox" || el.type === "radio" ? el.checked : el.value, el.value]) }));
    },
    async saveFiles(input) {
      active = true;
      await safe(async () => {
        const recs = [];
        for (const f of input.files || []) recs.push(await lwBlobRec(f, { name: f.name }));
        await store.put("files:" + input.name, { ts: Date.now(), files: recs });
      });
      await ctl.save();
    },
    soon() { if (!active) return; if (timer) clearTimeout(timer); timer = setTimeout(() => ctl.save(), 500); },
    async check() {
      const d = await lwDraftRead(store, Date.now(), lwDraftDoneAt(scope));
      if (!d) return null;
      pending = d;
      ctl.showBanner(d);
      form.dispatchEvent(new CustomEvent("lwdraft", { bubbles: true, detail: d }));
      return d;
    },
    showBanner(d) {
      if (!form.ownerDocument || !form.prepend) return;
      const n = Object.values(d.files).reduce((a, x) => a + ((x && x.files) || []).length, 0);
      banner = form.ownerDocument.createElement("div");
      banner.className = "card draft-banner";
      const b = form.ownerDocument.createElement("b");
      b.textContent = "Eingaben" + (n ? " und Fotos" : "") + " von eben gefunden – übernehmen?";
      const info = form.ownerDocument.createElement("span");
      info.className = "small muted";
      info.textContent = " (vor " + Math.max(1, Math.round((Date.now() - d.ts) / 60000)) + " min" + (n ? ", " + n + " Foto(s)" : "") + ")";
      const row = form.ownerDocument.createElement("div");
      row.className = "row"; row.style.marginTop = "6px";
      const ok = form.ownerDocument.createElement("button"); ok.type = "button"; ok.className = "btn primary sm"; ok.textContent = "Übernehmen";
      const no = form.ownerDocument.createElement("button"); no.type = "button"; no.className = "btn ghost sm"; no.textContent = "Verwerfen";
      ok.addEventListener("click", () => ctl.restore());
      no.addEventListener("click", () => ctl.discard());
      row.append(ok, no); banner.append(b, info, row);
      form.prepend(banner);
      const det = form.closest && form.closest("details");  // z. B. „Bearbeiten“ am Lagerort
      if (det) det.open = true;
    },
    hideBanner() { if (banner) { banner.remove(); banner = null; } },
    async restore() {
      const d = pending; pending = null; ctl.hideBanner();
      if (!d) return;
      const list = fields();
      for (const [i, [name, type, val, raw]] of ((d.state && d.state.fields) || []).entries()) {
        const el = list[i] && list[i].name === name ? list[i] : list.find((x) => x.name === name && (type !== "radio" || x.value === raw));
        if (!el) continue;
        if (type === "checkbox" || type === "radio") el.checked = !!val; else el.value = val;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }
      for (const input of fileInputs()) {
        const x = d.files[input.name];
        if (!x || !x.files || !x.files.length) continue;
        try {
          const dt = new DataTransfer();
          x.files.forEach((r, i) => dt.items.add(lwRecFile(r, i)));
          input.files = dt.files;
          input.dispatchEvent(new Event("change", { bubbles: true }));
        } catch (_) { /* Browser kann keine Dateien setzen */ }
      }
      active = true;
      if (typeof toast === "function") toast("Eingaben wiederhergestellt.");
    },
    async discard() { pending = null; active = false; ctl.hideBanner(); await safe(() => store.clear()); },
    async clear() { if (timer) clearTimeout(timer); pending = null; active = false; lwDraftDone(scope); await safe(() => store.clear()); },
  };
  form.lwDraft = ctl;
  // Foto aufnehmen/auswählen beginnt -> sichern (die Galerie kann die App genauso beenden wie die Kamera)
  form.addEventListener("click", (e) => { const t = e.target; if (t && t.type === "file") ctl.touch(); }, true);
  form.addEventListener("change", (e) => { const t = e.target; if (t && t.type === "file") ctl.saveFiles(t); else ctl.soon(); });
  form.addEventListener("input", (e) => { if (e.target && e.target.type !== "file") ctl.soon(); });
  form.addEventListener("submit", () => { ctl.clear(); });
  ctl.check();
  return ctl;
}
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("DOMContentLoaded", () => {
    if (document.querySelectorAll) document.querySelectorAll("form[data-draft]").forEach((f) => lwFormDraft(f));
  });
}
