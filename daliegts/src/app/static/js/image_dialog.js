// DaLiegt’s – Bild-Dialog für Artikelfotos (v0.38.4): Bild wählen oder fotografieren -> zuschneiden (frei/quadratisch),
// 90° drehen, zoomen (zwei Finger / Mausrad) -> im Browser auf max. 1600 px verkleinern (JPEG/WebP ~0,85, < 2 MB) ->
// entweder sofort hochladen (POST /artikel/<id>/bild, JSON) oder in ein Datei-Feld legen (neuer Artikel).
// Hintergrund: Handyfotos (8–12 MB, HEIC) gingen bisher unverändert mit dem ganzen Formular raus; Home-Assistant-Ingress
// lehnt Anfragen über 16 MB mit 413 ab und im WebView blieb das ohne sichtbare Meldung.
//
// Auslöser: <button data-image-dialog data-upload="/artikel/5/bild"> bzw. data-target="input[name=image_file]".
// Optional data-preview="<Selektor>" (Vorschau im Formular), data-title.
"use strict";

const IMG_MAX_EDGE = 1600;
const IMG_QUALITY = 0.85;
const IMG_TARGET_BYTES = 2 * 1024 * 1024;
const IMG_WORK_EDGE = 3200; // Arbeitskopie im Dialog (spart Speicher bei 50-MP-Fotos)
const IMG_HANDLE = 28; // Fangbereich der Eckpunkte (Bildschirmpixel)

// ------------------------------------------------------------------ reine Rechenfunktionen (auch in Node getestet)
// Zielgröße beim Verkleinern: längste Kante höchstens max, nie vergrößern
function lwFitSize(w, h, max) {
  const k = Math.min(1, (max || IMG_MAX_EDGE) / Math.max(w, h, 1));
  return { w: Math.max(1, Math.round(w * k)), h: Math.max(1, Math.round(h * k)) };
}
// Zuschnitt im Bild halten; quadratisch = Seitenlänge = kleinere Kante
function lwClampCrop(c, W, H, square, minSize) {
  const m = minSize || 16;
  let { x, y, w, h } = c;
  w = Math.max(m, Math.min(w, W)); h = Math.max(m, Math.min(h, H));
  if (square) { const s = Math.min(w, h, W, H); w = s; h = s; }
  x = Math.max(0, Math.min(x, W - w)); y = Math.max(0, Math.min(y, H - h));
  return { x, y, w, h };
}
// Startzuschnitt: ganzes Bild (frei) bzw. größtes mittiges Quadrat
function lwInitialCrop(W, H, square) {
  if (!square) return { x: 0, y: 0, w: W, h: H };
  const s = Math.min(W, H);
  return { x: (W - s) / 2, y: (H - s) / 2, w: s, h: s };
}
// Ziehen an einem Eckpunkt (nw/ne/sw/se) um dx/dy in Bildpixeln
function lwResizeCrop(c, corner, dx, dy, W, H, square) {
  let x0 = c.x, y0 = c.y, x1 = c.x + c.w, y1 = c.y + c.h;
  if (corner.includes("w")) x0 += dx; else x1 += dx;
  if (corner.includes("n")) y0 += dy; else y1 += dy;
  x0 = Math.max(0, Math.min(x0, x1 - 16)); x1 = Math.min(W, Math.max(x1, x0 + 16));
  y0 = Math.max(0, Math.min(y0, y1 - 16)); y1 = Math.min(H, Math.max(y1, y0 + 16));
  if (square) {
    const s = Math.min(x1 - x0, y1 - y0);
    if (corner.includes("w")) x0 = x1 - s; else x1 = x0 + s;
    if (corner.includes("n")) y0 = y1 - s; else y1 = y0 + s;
  }
  return lwClampCrop({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 }, W, H, square);
}
// Fehlermeldung für eine Upload-Antwort (status, JSON-Fehlertext)
function lwUploadError(status, msg) {
  if (status >= 200 && status < 300) return "Unerwartete Antwort vom Server – vermutlich abgemeldet. Seite neu laden und erneut versuchen.";
  if (status === 413) return "Bild zu groß für die Übertragung (Home Assistant nimmt höchstens 16 MB an). Bitte Zuschnitt verkleinern oder ein anderes Foto wählen.";
  if (msg) return msg;
  if (status === 401 || status === 403) return "Keine Berechtigung, das Foto zu ändern (Admin-Modus/Recht „Artikel bearbeiten“).";
  if (status >= 500) return "Serverfehler " + status + " – Foto nicht gespeichert.";
  return "Foto nicht gespeichert (Fehler " + status + ").";
}
function lwIsHeic(file) {
  return /heic|heif/i.test((file && file.type) || "") || /\.(heic|heif)$/i.test((file && file.name) || "");
}

// ------------------------------------------------------------------ Bild laden (EXIF-Drehung) und ausgeben
async function lwDecodeImage(file) {
  // createImageBitmap mit imageOrientation dreht nach EXIF; Rückfall: <img> (moderne Browser drehen dort ebenfalls)
  if (typeof createImageBitmap === "function") {
    try { return await createImageBitmap(file, { imageOrientation: "from-image" }); } catch (_) { /* Rückfall */ }
  }
  const url = URL.createObjectURL(file);
  try {
    return await new Promise((res, rej) => {
      const img = new Image();
      img.onload = () => res(img);
      img.onerror = () => rej(new Error("decode"));
      img.src = url;
    });
  } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
}
// Quelle (gedreht um rot*90°) als Arbeits-Canvas, höchstens IMG_WORK_EDGE
function lwWorkCanvas(src, rot) {
  const sw = src.naturalWidth || src.width, sh = src.naturalHeight || src.height;
  const f = lwFitSize(sw, sh, IMG_WORK_EDGE);
  const turned = rot % 2 === 1;
  const c = document.createElement("canvas");
  c.width = turned ? f.h : f.w; c.height = turned ? f.w : f.h;
  const g = c.getContext("2d");
  g.translate(c.width / 2, c.height / 2);
  g.rotate((rot * Math.PI) / 2);
  g.drawImage(src, -f.w / 2, -f.h / 2, f.w, f.h);
  return c;
}
function lwToBlob(canvas, type, q) {
  return new Promise((res) => canvas.toBlob((b) => res(b), type, q));
}
// Zuschnitt -> verkleinertes Bild (WebP, sonst JPEG), notfalls mit weniger Qualität/Größe unter 2 MB
async function lwExport(work, crop) {
  let edge = IMG_MAX_EDGE, q = IMG_QUALITY, blob = null;
  for (let i = 0; i < 4; i++) {
    const t = lwFitSize(crop.w, crop.h, edge);
    const c = document.createElement("canvas");
    c.width = t.w; c.height = t.h;
    const g = c.getContext("2d");
    g.fillStyle = "#fff"; g.fillRect(0, 0, t.w, t.h); // transparente PNGs nicht schwarz
    g.imageSmoothingQuality = "high";
    g.drawImage(work, crop.x, crop.y, crop.w, crop.h, 0, 0, t.w, t.h);
    blob = await lwToBlob(c, "image/webp", q);
    if (!blob || blob.type !== "image/webp") blob = await lwToBlob(c, "image/jpeg", q);
    if (blob && blob.size <= IMG_TARGET_BYTES) break;
    edge = Math.round(edge * 0.8); q = Math.max(0.6, q - 0.1);
  }
  if (!blob) throw new Error("Bild konnte nicht erzeugt werden.");
  return blob;
}

// ------------------------------------------------------------------ Dialog
function lwImageUi(opts) {
  const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text) x.textContent = text; return x; };
  const btn = (cls, text, title) => { const b = el("button", "btn " + cls, text); b.type = "button"; if (title) b.title = title; return b; };
  const box = el("div", "cam-modal imgdlg");
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", opts.title || "Foto");
  const inner = el("div", "cam-box imgdlg-box");
  const title = el("div", "cam-title", opts.title || "Foto");
  const pick = el("div", "row imgdlg-pick");
  const file = el("input"); file.type = "file"; file.setAttribute("data-photo", ""); file.hidden = true; file.name = "imgdlg-file";
  const choose = btn("primary", lwInHaApp() ? "🖼 Aus Galerie wählen" : "🖼 Bild wählen"), cam = btn("not-ha", "📷 Fotografieren");
  pick.append(choose, cam, file);
  const stage = el("div", "imgdlg-stage");
  const canvas = el("canvas", "imgdlg-canvas");
  const empty = el("div", "imgdlg-empty muted", lwInHaApp() ? "Foto vorher mit der Kamera-App aufnehmen, dann hier auswählen" : "Bild wählen oder fotografieren");
  stage.append(canvas, empty);
  const tools = el("div", "row imgdlg-tools");
  const free = btn("sm primary", "Frei"), square = btn("sm", "Quadrat");
  const left = btn("sm", "⟲", "90° nach links drehen"), right = btn("sm", "⟳", "90° nach rechts drehen");
  const reset = btn("sm ghost", "Zurücksetzen");
  tools.append(free, square, left, right, reset);
  const status = el("div", "small imgdlg-status");
  status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
  const row = el("div", "row cam-controls");
  const cancel = btn("ghost", "Abbrechen"), save = btn("primary", opts.upload ? "Speichern" : "Übernehmen");
  row.append(cancel, save);
  inner.append(title, pick, stage, tools, status, row);
  box.append(inner);
  document.body.appendChild(box);
  return { box, file, choose, cam, stage, canvas, empty, free, square, left, right, reset, status, cancel, save, remove: () => box.remove() };
}

function lwImageDialog(opts) {
  opts = opts || {};
  const ui = lwImageUi(opts);
  const st = { src: null, rot: 0, square: false, work: null, crop: null, view: { s: 1, x: 0, y: 0 }, busy: false };
  const say = (text, kind) => { ui.status.textContent = text || ""; ui.status.className = "small imgdlg-status" + (kind ? " " + kind : ""); };
  const ready = () => !!st.work;
  const sync = () => {
    ui.empty.hidden = ready();
    for (const b of [ui.free, ui.square, ui.left, ui.right, ui.reset, ui.save]) b.disabled = !ready() || st.busy;
    ui.free.classList.toggle("primary", !st.square); ui.square.classList.toggle("primary", st.square);
  };

  // Ansicht: Bild ins Feld einpassen, Zoom/Verschieben über view {s, x, y} (Bild -> Bildschirm: p*s + x)
  // Größe des Bildfelds jedes Mal neu messen (Drehen des Handys, Tastatur, Adressleiste)
  const size = () => ({ width: ui.stage.clientWidth || 320, height: ui.stage.clientHeight || 320 });
  const fitView = () => {
    const r = size();
    const W = st.work.width, H = st.work.height;
    const s = Math.min(r.width / W, r.height / H) * 0.94;
    st.view = { s, x: (r.width - W * s) / 2, y: (r.height - H * s) / 2, min: s * 0.5, max: s * 8 };
  };
  const draw = () => {
    const c = ui.canvas, r = size(), dpr = window.devicePixelRatio || 1;
    if (c.width !== Math.round(r.width * dpr) || c.height !== Math.round(r.height * dpr)) {
      c.width = Math.round(r.width * dpr); c.height = Math.round(r.height * dpr);
    }
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, c.width, c.height);
    if (!st.work) return;
    const v = st.view, k = st.crop;
    g.drawImage(st.work, v.x, v.y, st.work.width * v.s, st.work.height * v.s);
    const cx = v.x + k.x * v.s, cy = v.y + k.y * v.s, cw = k.w * v.s, ch = k.h * v.s;
    g.fillStyle = "rgba(0,0,0,.55)";
    g.beginPath(); g.rect(0, 0, r.width, r.height); g.rect(cx, cy, cw, ch); g.fill("evenodd");
    g.strokeStyle = "#fff"; g.lineWidth = 2; g.strokeRect(cx, cy, cw, ch);
    g.strokeStyle = "rgba(255,255,255,.35)"; g.lineWidth = 1;
    for (let i = 1; i < 3; i++) {
      g.beginPath(); g.moveTo(cx + (cw * i) / 3, cy); g.lineTo(cx + (cw * i) / 3, cy + ch); g.stroke();
      g.beginPath(); g.moveTo(cx, cy + (ch * i) / 3); g.lineTo(cx + cw, cy + (ch * i) / 3); g.stroke();
    }
    g.fillStyle = "#fff";
    for (const [px, py] of [[cx, cy], [cx + cw, cy], [cx, cy + ch], [cx + cw, cy + ch]]) g.fillRect(px - 7, py - 7, 14, 14);
    const out = lwFitSize(k.w, k.h, IMG_MAX_EDGE);
    if (!st.busy && !ui.status.classList.contains("err")) say("Ergebnis " + out.w + " × " + out.h + " px · Ecken ziehen, Ausschnitt verschieben, zwei Finger/Mausrad zoomen");
  };
  const rebuild = (keepCrop) => {
    st.work = lwWorkCanvas(st.src, st.rot);
    if (!keepCrop || !st.crop) st.crop = lwInitialCrop(st.work.width, st.work.height, st.square);
    fitView(); sync(); draw();
  };

  const load = async (file) => {
    if (!file) return;
    st.busy = true; sync(); say("Bild wird geöffnet …");
    try {
      st.src = await lwDecodeImage(file);
      st.rot = 0; st.crop = null; st.busy = false;
      say("");
      rebuild(false);
    } catch (_) {
      st.busy = false; sync();
      say(lwIsHeic(file)
        ? "HEIC-Foto (iPhone): Dieser Browser kann das Format nicht öffnen. Am iPhone unter Einstellungen › Kamera › Formate „Maximale Kompatibilität“ wählen oder das Foto als JPEG teilen/exportieren."
        : "Diese Datei lässt sich nicht als Bild öffnen (erlaubt: JPEG, PNG, WebP, GIF).", "err");
    }
  };

  // ---------------- Gesten: Ecken ziehen, Ausschnitt verschieben, Bild verschieben, zwei Finger zoomen
  const pts = new Map();
  let drag = null;
  const local = (e) => { const r = ui.canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const toImg = (p) => ({ x: (p.x - st.view.x) / st.view.s, y: (p.y - st.view.y) / st.view.s });
  const zoomAt = (p, factor) => {
    const v = st.view, s = Math.max(v.min, Math.min(v.max, v.s * factor)), k = s / v.s;
    v.x = p.x - (p.x - v.x) * k; v.y = p.y - (p.y - v.y) * k; v.s = s;
    draw();
  };
  ui.canvas.addEventListener("pointerdown", (e) => {
    if (!ready()) return;
    ui.canvas.setPointerCapture && ui.canvas.setPointerCapture(e.pointerId);
    pts.set(e.pointerId, local(e));
    if (pts.size === 2) { const [a, b] = [...pts.values()]; drag = { mode: "pinch", d: Math.hypot(a.x - b.x, a.y - b.y) }; return; }
    const p = local(e), v = st.view, k = st.crop;
    const corners = { nw: [k.x, k.y], ne: [k.x + k.w, k.y], sw: [k.x, k.y + k.h], se: [k.x + k.w, k.y + k.h] };
    let corner = null;
    for (const [name, [ix, iy]] of Object.entries(corners)) {
      if (Math.abs(v.x + ix * v.s - p.x) <= IMG_HANDLE && Math.abs(v.y + iy * v.s - p.y) <= IMG_HANDLE) { corner = name; break; }
    }
    const ip = toImg(p);
    const inside = ip.x >= k.x && ip.x <= k.x + k.w && ip.y >= k.y && ip.y <= k.y + k.h;
    drag = { mode: corner ? "corner" : inside ? "move" : "pan", corner, last: p };
    e.preventDefault();
  });
  ui.canvas.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId) || !drag) return;
    const p = local(e);
    pts.set(e.pointerId, p);
    const W = st.work.width, H = st.work.height;
    if (drag.mode === "pinch" && pts.size >= 2) {
      const [a, b] = [...pts.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
      if (drag.d) zoomAt({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, d / drag.d);
      drag.d = d;
      return;
    }
    const dx = (p.x - drag.last.x) / st.view.s, dy = (p.y - drag.last.y) / st.view.s;
    drag.last = p;
    if (drag.mode === "corner") st.crop = lwResizeCrop(st.crop, drag.corner, dx, dy, W, H, st.square);
    else if (drag.mode === "move") st.crop = lwClampCrop({ ...st.crop, x: st.crop.x + dx, y: st.crop.y + dy }, W, H, st.square);
    else { st.view.x += dx * st.view.s; st.view.y += dy * st.view.s; }
    draw();
  });
  const up = (e) => { pts.delete(e.pointerId); if (pts.size < 2 && drag && drag.mode === "pinch") drag = null; if (!pts.size) drag = null; };
  ui.canvas.addEventListener("pointerup", up);
  ui.canvas.addEventListener("pointercancel", up);
  ui.canvas.addEventListener("wheel", (e) => { if (!ready()) return; e.preventDefault(); zoomAt(local(e), e.deltaY < 0 ? 1.1 : 1 / 1.1); }, { passive: false });

  // ---------------- Knöpfe
  ui.choose.addEventListener("click", () => ui.file.click());
  ui.file.addEventListener("change", () => load(ui.file.files && ui.file.files[0]));
  ui.cam.addEventListener("click", async () => {
    if (typeof lwCamera === "undefined") { say("Kamera nicht verfügbar – bitte „Bild wählen“.", "err"); return; }
    const blob = await lwCamera.shoot({ title: opts.title || "Artikelfoto" });
    if (blob) load(new File([blob], "foto.jpg", { type: blob.type || "image/jpeg" }));
  });
  ui.free.addEventListener("click", () => { st.square = false; sync(); draw(); });
  ui.square.addEventListener("click", () => { st.square = true; st.crop = lwClampCrop(st.crop, st.work.width, st.work.height, true); sync(); draw(); });
  ui.left.addEventListener("click", () => { st.rot = (st.rot + 3) % 4; st.crop = null; rebuild(false); });
  ui.right.addEventListener("click", () => { st.rot = (st.rot + 1) % 4; st.crop = null; rebuild(false); });
  ui.reset.addEventListener("click", () => { st.crop = null; rebuild(false); });

  return new Promise((resolve) => {
    let done = false;
    const key = (e) => { if (e.key === "Escape") close(null); };
    const resize = () => { if (st.work) { fitView(); draw(); } };
    const close = (result) => {
      if (done) return;
      done = true;
      document.removeEventListener("keydown", key);
      window.removeEventListener("resize", resize);
      ui.remove();
      resolve(result);
    };
    document.addEventListener("keydown", key);
    window.addEventListener("resize", resize);
    ui.cancel.addEventListener("click", () => close(null));
    ui.save.addEventListener("click", async () => {
      if (!ready() || st.busy) return;
      st.busy = true; sync(); say("Bild wird verkleinert …");
      let blob;
      try { blob = await lwExport(st.work, st.crop); } catch (e) { st.busy = false; sync(); say(e.message, "err"); return; }
      const ext = blob.type === "image/webp" ? "webp" : "jpg";
      const file = new File([blob], "artikelfoto." + ext, { type: blob.type });
      if (!opts.upload) { close({ file }); return; }
      say("Wird gespeichert … (" + Math.round(blob.size / 1024) + " KB)");
      const fd = new FormData();
      fd.append("file", file);
      let r, data = null;
      try {
        r = await fetch(opts.upload, { method: "POST", body: fd, credentials: "same-origin", headers: { Accept: "application/json" } });
      } catch (_) {
        st.busy = false; sync(); say("Keine Verbindung zum Server – Foto nicht gespeichert. Bitte erneut „Speichern“.", "err"); return;
      }
      try { data = await r.json(); } catch (_) { data = null; }
      if (!r.ok || !data || !data.ok) {
        st.busy = false; sync(); say(lwUploadError(r.status, data && data.error), "err"); return;
      }
      close({ file, data });
    });
    if (opts.file) load(opts.file);
    sync();
  });
}

// ------------------------------------------------------------------ Seite: Auslöser und Aktualisierung
// Nach dem Speichern alle Vorschaubilder dieses Artikels ersetzen ([data-item-image="<id>"]).
function lwShowItemImage(id, url) {
  document.querySelectorAll('[data-item-image="' + id + '"]').forEach((box) => {
    let img = box.querySelector("img");
    if (!img) { box.textContent = ""; img = document.createElement("img"); img.alt = ""; box.appendChild(img); }
    img.src = (window.lwUrl ? window.lwUrl(url) : url) + (url.includes("?") ? "&" : "?") + "t=" + Date.now();
  });
  document.querySelectorAll('[data-image-label="' + id + '"]').forEach((l) => { l.textContent = "Foto ändern"; });
  document.querySelectorAll('[data-image-remove="' + id + '"]').forEach((f) => { f.hidden = false; });
  document.querySelectorAll('[data-image-origin="' + id + '"]').forEach((o) => o.remove());  // eigenes Foto ersetzt Shopbild
}

async function lwImageButton(btn) {
  const target = btn.dataset.target ? (btn.closest("form") || document).querySelector(btn.dataset.target) : null;
  const res = await lwImageDialog({ title: btn.dataset.title || "Artikelfoto", upload: btn.dataset.upload || "" });
  if (!res) return;
  if (res.data) {
    lwShowItemImage(btn.dataset.item || "", res.data.url);
    if (typeof toast === "function") toast("Foto gespeichert.");
    return;
  }
  if (target) {  // neuer Artikel: verkleinertes Bild ins Formular, gespeichert wird mit dem Formular
    try {
      const dt = new DataTransfer();
      dt.items.add(res.file);
      target.files = dt.files;
      target.dispatchEvent(new Event("change", { bubbles: true }));
    } catch (_) {
      if (typeof toast === "function") toast("Dieser Browser kann das Bild nicht ins Formular legen.", 6000);
      return;
    }
    if (typeof toast === "function") toast("Bild übernommen – wird mit „Speichern“ gespeichert (" + Math.round(res.file.size / 1024) + " KB).");
  }
}

if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", (e) => {
    const b = e.target && e.target.closest && e.target.closest("[data-image-dialog]");
    if (b) { e.preventDefault(); lwImageButton(b); }
  });
  // Vorschau zu einem Datei-Feld (neuer Artikel; auch nach Wiederherstellen eines Entwurfs)
  document.addEventListener("change", (e) => {
    const t = e.target;
    const prev = t && t.dataset && t.dataset.imagePreview && document.querySelector(t.dataset.imagePreview);
    if (!prev || !t.files || !t.files[0]) return;
    prev.hidden = false;
    let img = prev.querySelector("img");
    if (!img) { prev.textContent = ""; img = document.createElement("img"); img.alt = ""; prev.appendChild(img); }
    img.src = URL.createObjectURL(t.files[0]);
  });
}
if (typeof module !== "undefined") module.exports = { lwFitSize, lwClampCrop, lwInitialCrop, lwResizeCrop, lwUploadError, lwIsHeic };
