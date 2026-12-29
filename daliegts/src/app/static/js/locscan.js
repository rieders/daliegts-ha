// v0.38.9: Kamera-Scan direkt im Lagerort-Feld.
// Neben jedem <input data-locpicker> ein Knopf „📷“: öffnet den Scanner in der Seite (BarcodeDetector/ZXing aus scan.js,
// Rückkamera bevorzugt, Kamera-Auswahl bei mehreren – gemerkt). Erkannt werden DaLiegt’s-Ortscodes (L-…),
// InvenTree-Etiketten ({"stocklocation": n}) und Alias-Codes. Gefundener Ort -> ins Feld, voller Pfad darunter.
// Formulare mit data-scan-book="add|move" bieten „Nach dem Scan gleich einlagern“ (gemerkt) – mit Rückgängig.
"use strict";

const LW_SCAN_BOOK = "lw-scan-book";
const LW_SCAN_UNDO = "lw-scan-undo";

function lwLoadScanJs() {
  if (typeof cameraMixin === "function") return Promise.resolve();
  if (window._lwScanJs) return window._lwScanJs;
  window._lwScanJs = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = lwUrl("/static/js/scan.js?v=" + (window.LW_VERSION || ""));
    s.onload = resolve; s.onerror = () => { window._lwScanJs = null; reject(new Error("Scanner konnte nicht geladen werden")); };
    document.head.appendChild(s);
  });
  return window._lwScanJs;
}

function lwScanBookOn() { try { return localStorage.getItem(LW_SCAN_BOOK) === "1"; } catch (_) { return false; } }

// --------------------------------------------------------------- Knopf an jedes Lagerort-Feld
function initLocScan(root = document) {
  root.querySelectorAll("input[data-locpicker]").forEach((inp) => {
    if (inp._ls || inp.hasAttribute("data-noscan")) return;
    inp._ls = true;
    const wrap = document.createElement("span");
    wrap.className = "lp-wrap" + (inp.classList.contains("grow") ? " grow" : "");
    inp.before(wrap);
    wrap.append(inp);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn lp-scan";
    btn.textContent = "📷";
    btn.title = "Lagerort-Etikett mit der Kamera scannen";
    btn.setAttribute("aria-label", "Lagerort per Kamera scannen");
    btn.addEventListener("click", (e) => { e.preventDefault(); lwLocScan.open(inp); });
    wrap.append(btn);
    inp.addEventListener("input", (e) => { if (e.isTrusted) lwLocScan.showPath(inp, ""); });
  });
}

const lwLocScan = {
  ui: null, input: null, scanner: null, busy: false,

  showPath(inp, path) {
    const wrap = inp.closest(".lp-wrap") || inp;
    let p = wrap.nextElementSibling;
    if (!p || !p.classList.contains("lp-path")) {
      if (!path) return;
      p = document.createElement("div");
      p.className = "lp-path small";
      wrap.after(p);
    }
    p.textContent = path ? "📍 " + path : "";
    p.hidden = !path;
  },

  build() {
    const bg = document.createElement("div");
    bg.className = "ls-bg";
    bg.setAttribute("role", "dialog");
    bg.setAttribute("aria-modal", "true");
    bg.setAttribute("aria-label", "Lagerort scannen");
    bg.innerHTML = `
      <div class="ls-box">
        <div class="ls-head"><b>Lagerort scannen</b><button type="button" class="btn ghost sm ls-close" aria-label="Schließen">✕</button></div>
        <div class="ls-video"><video playsinline muted></video><div class="ls-frame"></div></div>
        <div class="ls-msg small muted">Etikett des Fachs/Lagerorts in den Rahmen halten.</div>
        <div class="ls-row">
          <select class="ls-cams" hidden aria-label="Kamera"></select>
          <button type="button" class="btn ghost sm ls-torch" hidden>🔦</button>
          <button type="button" class="btn primary sm ls-again" hidden>📷 Scannen</button>
        </div>
        <label class="inline small ls-book" hidden><input type="checkbox"> Nach dem Scan gleich einlagern</label>
      </div>`;
    document.body.append(bg);
    const q = (s) => bg.querySelector(s);
    this.ui = { bg, video: q("video"), msg: q(".ls-msg"), cams: q(".ls-cams"), torch: q(".ls-torch"), stage: q(".ls-video"), again: q(".ls-again"), book: q(".ls-book"), bookCb: q(".ls-book input") };
    q(".ls-close").addEventListener("click", () => this.close());
    bg.addEventListener("click", (e) => { if (e.target === bg) this.close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.input) this.close(); });
    this.ui.torch.addEventListener("click", () => this.scanner && this.scanner.toggleTorch());
    this.ui.bookCb.addEventListener("change", () => { try { localStorage.setItem(LW_SCAN_BOOK, this.ui.bookCb.checked ? "1" : "0"); } catch (_) { /* egal */ } });
    this.ui.cams.addEventListener("change", async () => {
      lwCamDevice(this.ui.cams.value);
      if (this.scanner) { this.scanner.stopCamera(); await this.start(); }  // lwCam wartet zwischen Stopp und Start
    });
    // v0.38.22: im Hintergrund ist die Kamera aus. Zurück: nach kurzer Pause weiter, bei „Kamera schonend“ erst auf Tippen.
    const again = () => { const sc = this.scanner; if (this.input && sc && !sc.camOn && !sc.camStarting && !sc.camNative && document.visibilityState !== "hidden") this.start(); };
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState !== "hidden" && this.scanner && this.scanner.camResume) setTimeout(again, lwCam.RESUME);
    });
    this.ui.video.addEventListener("click", again);
    this.ui.again.addEventListener("click", again);
  },

  msg(text, cls) { this.ui.msg.textContent = text; this.ui.msg.className = "ls-msg small " + (cls || "muted"); },

  async open(inp) {
    if (!this.ui) this.build();
    this.input = inp;
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();  // Handy: keine Tastatur
    const form = inp.form;
    const canBook = !!(form && form.dataset.scanBook);
    this.ui.book.hidden = !canBook;
    this.ui.bookCb.checked = canBook && lwScanBookOn();
    this.ui.bg.classList.add("open");
    document.body.classList.add("ls-open");
    window.dispatchEvent(new CustomEvent("lw:locscan", { detail: "open" }));
    this.msg("Etikett des Fachs/Lagerorts in den Rahmen halten.");
    try { await lwLoadScanJs(); } catch (e) { this.msg(e.message, "err"); return; }
    if (this.input !== inp) return;  // schon wieder geschlossen
    await this.start();
  },

  async start() {
    const self = this;
    const ui = this.ui;
    if (this.scanner) this.scanner.stopCamera();
    const page = lwScanRoute() === "page";  // sonst Scanner der HA-App: kein Bild in der Seite
    ui.stage.hidden = !page; ui.again.hidden = page;
    const sc = this.scanner = Object.assign(cameraMixin(), {
      $refs: { video: ui.video },
      $nextTick: () => Promise.resolve(),
      handle: (code) => self.handle(code),
      camHint: () => ({ title: "Lagerort scannen", text: "Etikett des Fachs/Lagerorts in den Rahmen halten." }),
      camSeries: () => self.scanner === sc && !!self.input,  // unbekannter Code: gleich noch einmal
      onCamLost: (why) => {
        if (self.scanner !== sc) return;
        if (why === "canceled") {  // Scanner der HA-App abgebrochen: Dialog nur stehen lassen, wenn es dort etwas einzustellen gibt
          if (ui.book.hidden) self.close(); else self.msg("Zum Scannen auf „📷 Scannen“ tippen.");
          return;
        }
        self.msg(sc.camError || "Kamera angehalten – zum Weiterscannen auf das Bild tippen.", sc.camError ? "err" : "");
      },
    });
    const ok = await sc.startCamera();
    if (this.scanner !== sc) { sc.stopCamera(); return; }  // inzwischen geschlossen oder neu gestartet
    if (!ok) { if (sc.camError) this.msg(sc.camError, "err"); return; }
    if (sc.camNative) return;
    this.msg("Etikett des Fachs/Lagerorts in den Rahmen halten.");
    ui.torch.hidden = !sc.torchAvailable;
    const cams = lwCamGentle() ? [] : await lwCameraList();
    if (this.scanner !== sc) return;
    ui.cams.hidden = cams.length < 2;
    if (cams.length > 1) {
      const cur = (sc.stream && sc.stream.getVideoTracks()[0].getSettings().deviceId) || lwCamDevice();
      ui.cams.innerHTML = "";
      cams.forEach((c, i) => {
        const o = document.createElement("option");
        o.value = c.deviceId; o.textContent = c.label || "Kamera " + (i + 1);
        if (c.deviceId === cur) o.selected = true;
        ui.cams.append(o);
      });
    }
  },

  stopScan() {  // Kamera aus, Fenster zu – das Feld wartet noch auf den Ort
    const sc = this.scanner;
    this.scanner = null;
    if (sc) sc.stopCamera();
    if (this.ui) { this.ui.bg.classList.remove("open"); this.ui.video.srcObject = null; }
  },
  close() {
    this.stopScan();
    if (this.input) window.dispatchEvent(new CustomEvent("lw:locscan", { detail: "close" }));
    document.body.classList.remove("ls-open");
    this.input = null;
  },

  // Code -> Lagerort (auch von außen nutzbar, z. B. Tests oder Handscanner)
  async handle(code) {
    if (this.busy || !this.input) return;
    this.busy = true;
    const inp = this.input;
    try {
      const r = await fetch("/api/v1/ort-code?code=" + encodeURIComponent(code), { credentials: "same-origin", headers: { "X-Lagerwerk": "1" } });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {  // unbekannt: Meldung, Feld bleibt, Scanner bleibt offen
        this.msg(j.detail || "Unbekannter Code.", "err");
        toast(j.detail || "Unbekannter Code.", 3500);
        if (this.scanner) { this.scanner.lastCode = ""; }
        return;
      }
      const form = inp.form;
      const book = form && form.dataset.scanBook && this.ui.bookCb.checked;
      let loc = j;
      if (j.children) {  // v0.38.25: Scanner zu, dann den Unterort wählen; die Kamera der Seite bleibt bis danach aus
        this.stopScan();
        loc = await lwPickField(inp, j);
        if (!loc) { this.close(); inp.blur(); return; }
      }
      inp.value = loc.code;
      inp._lpDone = loc.code;
      inp.dispatchEvent(new Event("input", { bubbles: true }));  // x-model; kein „change“ (würde fokussieren -> Tastatur)
      this.showPath(inp, loc.path);
      this.close();
      inp.blur();
      if (book) await this.book(form, loc);
      else toast("📍 " + loc.path, 2500);
    } catch (e) {
      this.msg("Fehler: " + e.message, "err");
    } finally { this.busy = false; }
  },

  // Sofort einlagern: Menge aus dem Mengenfeld; bei „Umlagern“ ohne Menge der ganze Bestand
  async book(form, loc) {
    const d = form.dataset;
    const qf = form.querySelector('[name="quantity"]');
    const raw = qf ? String(qf.value || "").trim().replace(",", ".") : "";
    const qty = raw === "" ? null : Number(raw);
    if (qty !== null && !(qty > 0)) { toast("Menge prüfen.", 3000); return; }
    let res, undo;
    try {
      if (d.scanBook === "add") {
        res = await api("/api/v1/stock/add", { item_id: Number(d.item), location: loc.id, quantity: qty || 1, label: lwLabel.mode() });
        undo = { kind: "add", lot_id: res.lot.id, quantity: qty || 1 };
      } else {
        const moved = qty || Number(d.lotQty || 0);
        res = await api("/api/v1/stock/move", { lot_id: Number(d.lot), location: loc.id, quantity: qty, label: lwLabel.mode() });
        undo = { kind: "move", lot_id: res.lot.id, quantity: moved, location_id: d.lotLoc ? Number(d.lotLoc) : null };
      }
    } catch (e) { toast("Nicht eingelagert: " + e.message, 5000); return; }
    const amount = undo.quantity ? String(+undo.quantity.toFixed(3)).replace(".", ",") + " " : "";
    try { sessionStorage.setItem(LW_SCAN_UNDO, JSON.stringify({ undo, text: `${amount}eingelagert in ${loc.path}${lwLabel.text(res.label)}`, t: Date.now() })); } catch (_) { /* egal */ }
    location.reload();
  },
};
window.lwLocScan = lwLocScan;

// Meldung nach dem Sofort-Einlagern (über das Neuladen hinweg) mit „Rückgängig“
function lwScanUndoSnack() {
  let info = null;
  try { info = JSON.parse(sessionStorage.getItem(LW_SCAN_UNDO) || "null"); sessionStorage.removeItem(LW_SCAN_UNDO); } catch (_) { return; }
  if (!info || Date.now() - (info.t || 0) > 60000) return;
  const bar = document.createElement("div");
  bar.className = "up-snack ls-snack";
  bar.setAttribute("role", "status");
  bar.innerHTML = '<span></span><button type="button" class="btn sm ghost">Rückgängig</button>';
  bar.querySelector("span").textContent = "✔ " + info.text;
  document.body.append(bar);
  const timer = setTimeout(() => bar.remove(), 15000);
  bar.querySelector("button").addEventListener("click", async () => {
    clearTimeout(timer);
    try {
      await api("/api/v1/stock/undo", info.undo);
      toast("Rückgängig gemacht.");
      setTimeout(() => location.reload(), 500);
    } catch (e) { toast("Rückgängig nicht möglich: " + e.message, 5000); }
    bar.remove();
  });
}

document.addEventListener("DOMContentLoaded", () => { initLocScan(); lwScanUndoSnack(); });
document.addEventListener("htmx:afterSwap", (e) => initLocScan(e.target));
