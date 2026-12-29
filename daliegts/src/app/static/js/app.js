// Lagerwerk – kleine Helfer für die Weboberfläche (ohne Build-Schritt)
"use strict";

// Home-Assistant-App (Ingress): die Oberfläche läuft unter /api/hassio_ingress/<token>/ – Pfade dort voranstellen
function lwUrl(u) {
  const p = window.LW_PREFIX || "";
  if (!p || typeof u !== "string" || !u.startsWith("/") || u.startsWith("//") || u.startsWith(p + "/") || u === p) return u;
  return p + u;
}
function lwGo(u) { window.location.href = lwUrl(u); }

function toast(msg, ms = 2600) {
  const t = document.getElementById("toast");
  if (!t) return;
  t.textContent = msg;
  window.lwToastText = msg; window.lwToastSeq = (window.lwToastSeq || 0) + 1;  // v0.38.23: letzte Meldung für den Scanner der HA-App
  t.classList.remove("hide");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.add("hide"), ms);
}

// v0.38.5: Text kopieren (Bestellnummer, Bestellliste) – mit Rückfallweg, weil die Zwischenablage-API ohne HTTPS fehlt
function lwCopy(text, msg) {
  const done = () => toast(msg || "Kopiert");
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(done, () => lwCopyFallback(text, done));
  } else lwCopyFallback(text, done);
}
function lwCopyFallback(text, done) {
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  try { document.execCommand("copy"); done(); } catch (_) { toast("Kopieren nicht möglich – bitte markieren und kopieren"); }
  ta.remove();
}
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-copy]");
  if (!b) return;
  ev.preventDefault();
  const src = b.getAttribute("data-copy-from");
  lwCopy(src ? (document.getElementById(src) || {}).value || "" : b.getAttribute("data-copy"), b.getAttribute("data-copy-msg"));
});

async function api(path, body, method = "POST") {
  const opts = { method, headers: { "Accept": "application/json", "X-Lagerwerk": "1" }, credentials: "same-origin" };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch (_) { /* leer */ }
  if (!r.ok) {  // status/data dazu (v0.35: 409 „duplicate“ mit dem vorhandenen Medium)
    const err = new Error((data && data.detail) || r.statusText);
    err.status = r.status; err.data = data;
    throw err;
  }
  return data;
}

// v0.38.18: WLED-Status – nur abfragen, solange die Seite sichtbar ist; Restzeiten zählen zwischen den Abfragen weiter
function lwVisible() { return document.visibilityState === "visible"; }
setInterval(() => {
  document.querySelectorAll("[data-left]").forEach((el) => {
    const n = Math.max(0, +el.dataset.left - 1), p = (x) => String(x).padStart(2, "0");
    el.dataset.left = n;
    el.textContent = el.dataset.leftFmt !== "mmss" ? n
      : n >= 3600 ? Math.floor(n / 3600) + ":" + p(Math.floor(n % 3600 / 60)) + ":" + p(n % 60) : p(Math.floor(n / 60)) + ":" + p(n % 60);
  });
}, 1000);
async function lwWledDot() {
  const dot = document.querySelector("[data-wled-dot]");
  if (!dot || !lwVisible()) return;
  try {
    const s = await api("/api/v1/wled/status", undefined, "GET");
    dot.className = "ws-dot " + ({ on: "on", busy: "busy", error: "err" }[s.light] || "");
    dot.title = s.title; dot.hidden = false;
    dot.closest(".nav-wled").querySelector("a").title = "WLED – " + s.title;
  } catch (_) { dot.hidden = true; }
}
document.addEventListener("DOMContentLoaded", () => {
  if (!document.querySelector("[data-wled-dot]")) return;
  lwWledDot(); setInterval(lwWledDot, 5000);
  document.addEventListener("visibilitychange", lwWledDot);
});

// LED-Anzeige: data-locate='{"location_id": 5}' an Buttons
// v0.38.0: ohne Anlass gilt „Suchen / Anzeigen“ (Farbe unter WLED › Farben je Anlass)
async function locate(payload) {
  try {
    const r = await api("/api/v1/locate", { purpose: "suche", ...payload });
    if (!r.ok && r.message) toast(r.message);
    else if (r.errors && Object.keys(r.errors).length) toast("WLED nicht erreichbar: " + Object.keys(r.errors).join(", "));
    else toast("💡 " + (r.notes && r.notes.length ? r.notes.join(" · ") : "Leuchtet"));
    return r;
  } catch (e) { toast("Fehler: " + e.message); }
}

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-locate]");
  if (b) { ev.preventDefault(); locate(JSON.parse(b.dataset.locate)); }
  const c = ev.target.closest("[data-confirm]");
  if (c && !confirm(c.dataset.confirm)) { ev.preventDefault(); ev.stopImmediatePropagation(); }
}, true);

// ---------------------------------------------------------------- Handscanner (v0.7)
// USB-/Funk-Scanner wie der EY-034 „tippen“ den Code sehr schnell und drücken Enter. Steht der Cursor in keinem
// Eingabefeld, fängt Lagerwerk das ab und springt zum Fach, Artikel oder Bestand. Seiten können das Ereignis
// „lw:scan“ selbst übernehmen (preventDefault), z. B. die Lageransicht oder der Scanner.
// v0.38.24: abschaltbar je Gerät (Verwaltung › Einstellungen › Dieses Gerät).
const SCAN_GAP_MS = 60;
const LW_HAND_GLOBAL = "lw-hand-global";
function lwHandGlobal() { try { return localStorage.getItem(LW_HAND_GLOBAL) !== "0"; } catch (_) { return true; } }
let scanBuf = "", scanLast = 0;
document.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (/INPUT|TEXTAREA|SELECT/.test(t.tagName) || t.isContentEditable)) { scanBuf = ""; return; }
  if (e.ctrlKey || e.altKey || e.metaKey || !lwHandGlobal()) return;
  const now = performance.now(), burst = now - scanLast < SCAN_GAP_MS;
  if (!burst) scanBuf = "";
  scanLast = now;
  if (e.key === "Enter" || e.key === "Tab") {
    if (burst && scanBuf.length >= 3) { e.preventDefault(); e.stopImmediatePropagation(); const code = scanBuf; scanBuf = ""; handleScan(code); }
    scanBuf = "";
    return;
  }
  if (e.key.length === 1) {
    scanBuf += e.key;
    if (burst && scanBuf.length > 1) { e.preventDefault(); e.stopImmediatePropagation(); } // z. B. „/“ nicht als Tastenkürzel
  }
}, true);

function handleScan(code) {
  const ev = new CustomEvent("lw:scan", { detail: { code }, cancelable: true });
  if (window.dispatchEvent(ev)) scanNavigate(code);
}

// Scanner auf US-Tastatur an deutschem PC: ß statt -, y/z vertauscht – zweiter Versuch mit korrigiertem Code
function scanVariants(code) {
  const out = [code];
  const fixed = code.replace(/ß/g, "-").replace(/[yzYZ]/g, (c) => ({ y: "z", z: "y", Y: "Z", Z: "Y" })[c]);
  if (fixed !== code) out.push(fixed);
  return out;
}

async function scanResolve(code) {
  let r = null;
  for (const c of scanVariants(code)) {
    r = await api("/api/v1/resolve?code=" + encodeURIComponent(c), undefined, "GET").catch(() => null);
    if (r && r.kind !== "unknown") return r;
  }
  return r;
}

// EAN-8, UPC-A, EAN-13 (auch mit Zusatzcode) mit richtiger Prüfziffer oder ISBN-10
function lwMediaCode(code) {
  const s = String(code || "").toUpperCase().replace(/^ISBN[: -]*/, "");
  if (!/^[0-9][0-9 \-]{6,21}[0-9X]$/.test(s)) return false;
  let d = s.replace(/[ -]/g, "");
  if (d.length === 10) return [...d].reduce((a, c, i) => a + (10 - i) * (c === "X" ? 10 : +c), 0) % 11 === 0;
  d = d.length === 17 ? d.slice(0, 12) : [15, 18].includes(d.length) ? d.slice(0, 13) : d;
  if (!/^\d+$/.test(d) || ![8, 12, 13].includes(d.length)) return false;
  return [...d].reverse().reduce((a, c, i) => a + +c * (i % 2 ? 3 : 1), 0) % 10 === 0;
}

async function scanNavigate(code) {
  const r = await scanResolve(code);
  if (!r) { toast("Code nicht lesbar: " + code); return; }
  if (r.hint) { toast(r.hint, 8000); return; }
  if (await lwPlace.scanned(r, code)) return;  // v0.38.31: „Hier einbuchen“ aktiv
  if (r.kind === "location") {
    let l = r.location;
    if (l.children) {  // v0.38.25: erst den Unterort wählen
      const p = await lwPick.resolve(l, { want: "look" });
      if (!p) return;
      if (p.id !== l.id) l = await api(`/api/v1/locations/${p.id}`, undefined, "GET").catch(() => null) || { url: `/orte/${p.id}` };
    }
    lwGo(l.wall ? `/orte/${l.wall}/wand?orte=${l.id}` : l.url);
  } else if (r.kind === "item") lwGo(r.item.url);
  else if (r.kind === "lot") lwGo(`/artikel/${r.item.id}#lot-${r.lot.id}`);
  else if (r.kind === "order") lwGo(r.order.url);
  else if (r.label && Object.keys(r.label).length) lwGo("/artikel/erkennen?code=" + encodeURIComponent(code));
  else if (lwMediaCode(code)) lwGo("/scan?kamera=0&unbekannt=" + encodeURIComponent(code));  // v0.38.28: dort wird die Art erkannt
  else toast("Unbekannter Code: " + code + " – im Scanner (📷) kannst du ihn zuordnen.");
}

// Einstellungen je Gerät (v0.38.24): <select data-device-pref="schlüssel" data-default="…"> – liegt nur in diesem Browser
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-device-pref]").forEach((el) => {
    const key = el.dataset.devicePref;
    try { el.value = localStorage.getItem(key) || el.dataset.default; } catch (_) { /* privat */ }
    el.addEventListener("change", () => {
      try {
        if (el.value === el.dataset.default) localStorage.removeItem(key); else localStorage.setItem(key, el.value);
        toast("Für dieses Gerät gemerkt.");
      } catch (_) { toast("Der Browser kann das hier nicht speichern (privater Modus?)."); }
    });
  });
});

// Tastenkürzel: "/" fokussiert die Suche
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
    const q = document.getElementById("topq");
    if (q) { e.preventDefault(); q.focus(); q.select(); }
  }
});

// v0.38.25: gescannter Ortscode im Feld (L-00012, auch mit falscher Tastaturbelegung, Etikett-Link, InvenTree-Etikett)
const LW_ORT_CODE = /^L[-ß]?\d{1,9}$|\/s\/L-?\d+$|stocklocation/i;
async function lwOrtCode(code) {
  for (const c of scanVariants(code)) {
    const l = await api("/api/v1/ort-code?code=" + encodeURIComponent(c), undefined, "GET").catch(() => null);
    if (l) return l;
  }
  return null;
}
// Formular so abschicken, wie es Enter im Feld getan hätte (Standardknopf). Felder der Schnell-Neuanlage springen selbst weiter.
function lwEnterSubmit(inp) {
  const f = inp.form;
  if (!f || inp.hasAttribute("data-qc")) return;
  const b = [...f.elements].find((x) => (x.tagName === "BUTTON" || x.tagName === "INPUT") && x.type === "submit");
  if (b) { if (!b.disabled) b.click(); } else f.requestSubmit();
}

// Lagerort-Auswahl mit Vorschlägen: <input data-locpicker name="location">
// v0.38.10: eigene Vorschlagsliste statt <datalist> (die filtert selbst nach Teiltext und blendet Treffer wie
// „Regal2 Fach7/3“ aus). Zeigt immer den vollen Pfad; ↑/↓ wählen, Enter übernimmt – bei genau einem Treffer direkt.
function initLocPickers(root = document) {
  root.querySelectorAll("input[data-locpicker]").forEach((inp) => {
    if (inp._lp) return;
    inp._lp = true;
    inp.setAttribute("autocomplete", "off");
    const ul = document.createElement("ul");
    ul.className = "lp-sugg";
    ul.setAttribute("role", "listbox");
    ul.hidden = true;
    document.body.appendChild(ul);
    const st = { q: "", rows: [], idx: -1, timer: null, pending: null };
    inp._lpState = st;
    const close = () => { ul.hidden = true; st.idx = -1; };
    const place = () => {
      const r = inp.getBoundingClientRect();
      ul.style.left = r.left + "px"; ul.style.top = r.bottom + 2 + "px"; ul.style.width = Math.max(r.width, 260) + "px";
    };
    const render = () => {
      ul.innerHTML = "";
      st.rows.forEach((row, i) => {
        const li = document.createElement("li");
        li.setAttribute("role", "option");
        li.className = i === st.idx ? "on" : "";
        li.innerHTML = '<span class="lp-p"></span> <span class="lp-c small muted"></span>';
        li.querySelector(".lp-p").textContent = row.path;
        li.querySelector(".lp-c").textContent = row.code;
        li.addEventListener("mousedown", (e) => { e.preventDefault(); choose(row); });
        ul.appendChild(li);
      });
      if (st.rows.length && document.activeElement === inp) { place(); ul.hidden = false; } else close();
    };
    const put = (loc) => {
      inp.value = loc.code;
      inp.dispatchEvent(new Event("input", { bubbles: true }));  // x-model
      st.q = loc.code; st.rows = [loc];
      inp._lpDone = loc.code;  // gewählt: Enter danach schickt ab, statt noch einmal zu fragen
      if (typeof lwLocScan !== "undefined") lwLocScan.showPath(inp, loc.path);
    };
    const choose = async (row) => {
      put(row);
      close();
      if (row.children && inp.dataset.pick !== "look") {  // v0.38.25: Ort mit Unterorten – Abbrechen lässt den gewählten Ort stehen
        const sub = await lwPickField(inp, row);
        if (sub && sub.id !== row.id) put(sub);
      }
      inp.dispatchEvent(new Event("change", { bubbles: true }));
    };
    // Handscanner tippt den Ortscode und Enter ins Feld: erst den Unterort wählen, dann weiter wie mit Enter
    const enterCode = async (q) => {
      const loc = await lwOrtCode(q);
      if (inp.value.trim() !== q) return;
      if (loc && loc.children) {
        const sub = await lwPickField(inp, loc);
        if (!sub) return;
        put(sub);
        inp.dispatchEvent(new Event("change", { bubbles: true }));
      }
      lwEnterSubmit(inp);
    };
    const load = (q) => {
      const p = st.pending = fetch(lwUrl("/orte/suche?q=" + encodeURIComponent(q)), { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : []))
        .then((rows) => { if (inp.value.trim() === q) { st.q = q; st.rows = rows; st.idx = -1; render(); } return rows; })
        .catch(() => [])
        .finally(() => { if (st.pending === p) st.pending = null; });
      st.pendingQ = q;
      return p;
    };
    inp.addEventListener("input", (e) => {
      if (e.isTrusted) inp._lpDone = "";  // neu getippt oder gescannt
      clearTimeout(st.timer);
      const q = inp.value.trim();
      if (q.length < 2 || /^L-\d{5}$/i.test(q)) { st.q = ""; st.rows = []; close(); return; }
      st.timer = setTimeout(() => load(q), 180);
    });
    inp.addEventListener("keydown", async (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!st.rows.length) return;
        e.preventDefault();
        if (ul.hidden) { render(); return; }
        st.idx = e.key === "ArrowDown" ? Math.min(st.rows.length - 1, st.idx + 1) : Math.max(0, st.idx - 1);
        render();
      } else if (e.key === "Escape" && !ul.hidden) {
        e.preventDefault(); close();
      } else if (e.key === "Enter") {
        const q = inp.value.trim();
        if (!ul.hidden && st.idx >= 0) { e.preventDefault(); choose(st.rows[st.idx]); return; }
        if (LW_ORT_CODE.test(q) && inp.dataset.pick !== "look" && q !== inp._lpDone && q !== inp.defaultValue) {
          e.preventDefault(); clearTimeout(st.timer); close(); enterCode(q); return;
        }
        if (q.length < 2 || /^L-\d{5}$/i.test(q)) return;
        if (st.q === q && !st.pending) {  // Vorschläge zu genau dieser Eingabe liegen vor
          if (st.rows.length === 1 && st.rows[0].code !== q) { e.preventDefault(); choose(st.rows[0]); }
          return;
        }
        e.preventDefault();  // noch nicht gesucht: jetzt suchen, bei genau einem Treffer übernehmen
        clearTimeout(st.timer);
        const rows = await (st.pending && st.pendingQ === q ? st.pending : load(q));  // nicht auf die Suche nach einer älteren Eingabe warten
        if (inp.value.trim() === q && rows.length === 1) choose(rows[0]);
      }
    });
    // v0.38.27: nur schließen, wenn der Cursor wirklich weg ist (nach der Unterort-Auswahl ist er gleich wieder im Feld)
    inp.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== inp) close(); }, 120));
    window.addEventListener("scroll", () => { if (!ul.hidden) place(); }, true);
    window.addEventListener("resize", () => { if (!ul.hidden) place(); });
  });
}

// Drag & Drop in Bäumen: <ul data-sortable-tree data-move-url="/orte/{id}/verschieben">
function initTrees(root = document) {
  if (!window.Sortable) return;
  root.querySelectorAll("ul[data-sortable]").forEach((ul) => {
    if (ul._st) return;
    ul._st = true;
    new Sortable(ul, {
      group: ul.dataset.sortable, handle: ".handle", animation: 150, fallbackOnBody: true, swapThreshold: 0.6, emptyInsertThreshold: 14,
      onStart: () => document.body.classList.add("tree-dragging"),
      onMove: (evt) => {
        // über einem zugeklappten Ort kurz verweilen = aufklappen, damit man hineinziehen kann
        const d = evt.related && evt.related.closest("details:not([open])");
        clearTimeout(window._treeOpenT);
        if (d) window._treeOpenT = setTimeout(() => { d.open = true; }, 600);
      },
      onEnd: async (evt) => {
        document.body.classList.remove("tree-dragging");
        clearTimeout(window._treeOpenT);
        if (evt.from === evt.to && evt.oldIndex === evt.newIndex) return;
        const li = evt.item;
        const parentUl = li.parentElement;
        const fd = new FormData();
        fd.append("parent_id", parentUl.dataset.parent || "");
        fd.append("index", Array.from(parentUl.children).indexOf(li));
        const r = await fetch(li.dataset.moveUrl, { method: "POST", body: fd, credentials: "same-origin" });
        const j = await r.json().catch(() => ({}));
        if (!r.ok || j.ok === false) { toast("Verschieben nicht möglich: " + (j.error || j.detail || r.statusText)); setTimeout(() => location.reload(), 900); }
        else toast("Verschoben");
      },
    });
  });
}

// Inline-Umbenennen: <span data-rename-url="/orte/5/umbenennen">Name</span> (Doppelklick)
document.addEventListener("dblclick", (e) => {
  const el = e.target.closest("[data-rename-url]");
  if (!el) return;
  const old = el.textContent.trim();
  const name = prompt("Neuer Name:", old);
  if (!name || name === old) return;
  const fd = new FormData();
  fd.append("name", name);
  fetch(el.dataset.renameUrl, { method: "POST", body: fd, credentials: "same-origin", headers: { "HX-Request": "true" } })
    .then((r) => { if (r.ok) { el.textContent = name; toast("Umbenannt"); } else r.json().then((j) => toast(j.detail || "Fehler")); });
});

// Parameter-Zeilen im Artikelformular
function addParamRow(btn) {
  const tpl = document.getElementById("param-row-tpl");
  const tbody = document.getElementById("param-rows");
  tbody.appendChild(tpl.content.cloneNode(true));
}

document.addEventListener("DOMContentLoaded", () => {
  initLocPickers();
  initTrees();
  // /orte#ort-12: Ort im Baum aufklappen und hervorheben
  const m = location.hash.match(/^#ort-(\d+)$/);
  const el = m && document.getElementById("ort-" + m[1]);
  if (el) {
    for (let p = el.parentElement; p; p = p.parentElement) if (p.tagName === "DETAILS") p.open = true;
    el.classList.add("flash-node");
    el.scrollIntoView({ block: "center" });
  }
  if ("serviceWorker" in navigator && location.protocol === "https:" && !window.LW_PREFIX) navigator.serviceWorker.register("/sw.js").catch(() => {});
});
document.addEventListener("htmx:afterSwap", (e) => { initLocPickers(e.target); initTrees(e.target); });
document.addEventListener("htmx:responseError", (e) => {
  try { toast(JSON.parse(e.detail.xhr.responseText).detail); } catch (_) { toast("Fehler " + e.detail.xhr.status); }
});

// Artikelauswahl mit Vorschlägen (Aufträge, Projekte): x-data="itemPick()" mit name=item / item_id
function itemPick() {
  return {
    q: "", id: "", sugg: [], idx: -1, timer: null,
    find() {
      clearTimeout(this.timer); this.id = "";
      if (this.q.trim().length < 2) { this.sugg = []; return; }
      this.timer = setTimeout(async () => {
        const r = await api("/api/v1/search?limit=12&q=" + encodeURIComponent(this.q.trim()), undefined, "GET").catch(() => null);
        this.sugg = r ? r.items : []; this.idx = -1;
      }, 200);
    },
    choose(it) { this.q = it.name; this.id = it.id; this.sugg = []; setTimeout(() => { const q = document.getElementById("pos-qty"); if (q) { q.focus(); q.select(); } }, 0); },
    key(e) {
      if (!this.sugg.length) return;
      if (e.key === "ArrowDown") { this.idx = Math.min(this.sugg.length - 1, this.idx + 1); e.preventDefault(); }
      else if (e.key === "ArrowUp") { this.idx = Math.max(0, this.idx - 1); e.preventDefault(); }
      else if (e.key === "Enter" && this.idx >= 0) { this.choose(this.sugg[this.idx]); e.preventDefault(); }
    },
  };
}

// ---------------------------------------------------------------- Menü (v0.18): Seitenleiste ein-/ausklappen, am Handy als Schublade
function lwNav(open) {
  document.documentElement.classList.toggle("nav-open", open);
}
function lwNavCollapse() {
  const c = document.documentElement.classList.toggle("nav-collapsed");
  try { localStorage.setItem("lw-nav-collapsed", c ? "1" : "0"); } catch (_) { /* privat */ }
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") lwNav(false); });
document.addEventListener("click", (e) => {  // „Neu“-Menü schließen beim Klick daneben
  document.querySelectorAll("details.dropdown[open]").forEach((d) => { if (!d.contains(e.target)) d.open = false; });
});

// v0.38.5: Höhe der unteren Leiste messen (inkl. safe-area) -> CSS-Variable --tabbar-h für den Innenabstand von <main>
function lwTabbarHeight() {
  const t = document.querySelector(".tabbar");
  const root = document.documentElement;
  if (!t || getComputedStyle(t).display === "none") { root.style.removeProperty("--tabbar-h"); return; }
  root.style.setProperty("--tabbar-h", Math.ceil(t.getBoundingClientRect().height) + "px");
}
window.addEventListener("load", lwTabbarHeight);
window.addEventListener("resize", lwTabbarHeight);
document.addEventListener("DOMContentLoaded", lwTabbarHeight);

// v0.38.6: Bauteil erkennen – im Hintergrund starten, Fortschritt anzeigen, danach Ergebnis laden.
// Ohne JavaScript (oder wenn der Start scheitert) wird das Formular normal abgeschickt.
document.addEventListener("submit", async (ev) => {
  const form = ev.target.closest && ev.target.closest("form.js-recognize");
  if (!form || form.dataset.plain === "1") return;
  ev.preventDefault();
  const btn = form.querySelector("button:not([type=button])");
  const busy = form.querySelector(".busy");
  const label = btn ? btn.textContent : "";
  if (btn) btn.disabled = true;
  const show = (t) => {  // Stand im Knopf (sichtbar, wo getippt wurde) und darunter ausführlich
    if (btn) btn.textContent = t.length > 48 ? t.slice(0, 46) + " …" : t;
    if (busy) { busy.textContent = t; busy.classList.remove("hide"); }
  };
  show("⏳ Foto wird hochgeladen …");
  let start;
  try {
    start = await api("/artikel/erkennen/start", new FormData(form));
  } catch (e) {
    if (e.status === 400 && e.data && e.data.error) { show("⚠️ " + e.data.error); if (btn) { btn.disabled = false; btn.textContent = label; } return; }
    if (e.status === 401) { if (btn) { btn.disabled = false; btn.textContent = label; } if (busy) busy.classList.add("hide"); return; }  // v0.38.8: Meldung kam schon
    form.dataset.plain = "1"; form.submit(); return;  // Rückfallweg: klassisch abschicken
  }
  const t0 = Date.now();
  for (;;) {
    await new Promise((r) => setTimeout(r, 1000));
    let st = null;
    try { st = await api("/artikel/erkennen/stand/" + start.job, undefined, "GET"); } catch (_) { /* Netz kurz weg – weiter warten */ }
    const s = Math.round((Date.now() - t0) / 1000);
    if (st && st.done) break;
    show("⏳ " + ((st && st.step) || "Erkennung läuft …") + " (" + s + " s)" + (s > 45 ? " – die KI braucht heute etwas länger" : ""));
    if (s > 300) break;
  }
  lwGo(start.result);
});

// v0.38.30: Wert eines Mediums (Tonträger, Buch, Video) – schätzen, Vorschlag beantworten, von Hand eintragen
function mediaValue(itemId) {
  return {
    busy: false, note: "", edit: false,
    async estimate() {
      this.busy = true; this.note = "Preise werden nachgeschlagen …";
      try {
        const r = await api(`/artikel/${itemId}/wert-schaetzen`);
        if (r.ok) { location.reload(); return; }
        this.note = r.message;
      } catch (e) { this.note = "Fehler: " + e.message; }
      this.busy = false;
    },
    async send(what, body) {
      this.busy = true;
      try {
        const r = await fetch(lwUrl(`/artikel/${itemId}/${what}`), { method: "POST", credentials: "same-origin", headers: { "X-Lagerwerk": "1" }, body });
        if (!r.ok) throw new Error(r.statusText || "Fehler " + r.status);
        location.reload();
      } catch (e) { this.note = "Fehler: " + e.message; this.busy = false; }
    },
    answer(what) { return this.send(what); },
    manual(v) { return this.send("wert", new URLSearchParams({ wert: v })); },
  };
}
