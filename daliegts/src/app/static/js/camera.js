// DaLiegt’s – Kamera in der Seite und Entwurfssicherung (v0.36.3, auf allen Seiten eingebunden).
// Hintergrund (v0.36.2): <input type="file" capture> startet die Kamera-App des Handys; dabei beendet Android die
// Home-Assistant-App bzw. den WebView, beim Zurückkommen lädt die Seite neu und alles ist weg. Deshalb:
//  - lwOpenCamera/lwStopStream: Rückkamera per getUserMedia (gemeinsam für Barcode-Scanner und Fotos),
//  - lwCamera.shoot(): Vollbild-Kamera in der Seite -> JPEG-Blob; lwCamera.intoInput(): Foto in ein <input type=file>,
//    Knöpfe mit data-camera="<Selektor des Datei-Felds>" funktionieren ohne weiteres JavaScript,
//  - Entwürfe in IndexedDB (30 min): lwFormDraft für normale Formulare (<form data-draft="schlüssel">), die
//    Alpine-Formulare der Sammlung nutzen dieselben Bausteine (collection.js).
"use strict";

// ------------------------------------------------------------------ Kamera
// Wirft Error mit deutschem Text: ohne HTTPS/getUserMedia (code "nosupport") bzw. wenn die Kamera verweigert wird.
async function lwOpenCamera(video) {
  if (typeof navigator === "undefined" || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.isSecureContext) {
    const e = new Error("Kamera braucht HTTPS. Bitte DaLiegt’s über https:// öffnen (siehe Anleitung „Zertifikat aufs Handy“).");
    e.code = "nosupport"; throw e;
  }
  try {
    return await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, ...(video || {}) }, audio: false });
  } catch (err) {
    const e = new Error("Kamera nicht verfügbar: " + ((err && err.message) || err)); e.code = "denied"; throw e;
  }
}
function lwStopStream(stream) {
  if (stream) try { stream.getTracks().forEach((t) => t.stop()); } catch (_) { /* egal */ }
}
// Foto-Kamera: höchste Auflösung, die die Kamera anbietet
async function lwOpenPhotoCamera() {
  const stream = await lwOpenCamera({ width: { ideal: 4096 }, height: { ideal: 3072 } });
  const track = stream.getVideoTracks && stream.getVideoTracks()[0];
  try {
    const c = track && track.getCapabilities && track.getCapabilities();
    if (c && c.width && c.width.max) await track.applyConstraints({ width: { ideal: c.width.max }, height: { ideal: c.height && c.height.max } });
  } catch (_) { /* dann eben die angebotene */ }
  return stream;
}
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
    let stream;
    try { stream = await lwOpenPhotoCamera(); } catch (e) {
      if (typeof toast === "function") toast(e.message + " – bitte „Bild wählen“ nutzen.", 6000);
      if (opts.onError) opts.onError(e);
      return null;
    }
    const ui = lwCamUi(opts);
    ui.video.srcObject = stream;
    if (ui.video.play) ui.video.play().catch(() => {});
    return new Promise((resolve) => {
      let done = false;
      const off = () => close(null);
      const vis = () => { if (document.visibilityState === "hidden") close(null); };
      const key = (e) => { if (e.key === "Escape") close(null); };
      const close = (blob) => {
        if (done) return;
        done = true;
        lwStopStream(stream);  // Kamera sofort aus
        ui.video.srcObject = null;
        ui.remove();
        window.removeEventListener("pagehide", off);
        document.removeEventListener("visibilitychange", vis);
        document.removeEventListener("keydown", key);
        if (lwCamera.current === close) lwCamera.current = null;
        resolve(blob);
      };
      this.current = close;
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
