// v0.38.36: die gemeinsame Ort-Auswahl. Jedes Lagerort-Feld kommt aus dem Baustein locpicker() (partials/macros.html):
// Feld mit Vorschlägen, „📍 Ort wählen“ (Dialog aus place.js), „📷“ (locscan.js), darunter Pfad oder Fehlermeldung.
// Alles hängt am Dokument, deshalb funktionieren auch Felder, die erst später erscheinen (Dialoge, x-if, htmx).
//   lwLoc.put(feld, ort)      Ort eintragen: im Feld steht der eindeutige Ortscode (L-…), darunter der Pfad
//   await lwLoc.check(feld)   Getipptes in einen eindeutigen Ort umwandeln; false = ungültig, Meldung steht unter dem Feld
//   await lwLoc.ok(bereich)   alle sichtbaren Felder prüfen (Formulare prüfen beim Absenden von selbst)
//   lwLoc.note(ort)           Ortscode wurde vom Programm eingetragen (Scan, aktiver Ort): Pfad anzeigen
// Am Feld feuert „lwort“ mit dem gewählten Ort oder null, sobald wieder getippt wird.
"use strict";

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

const lwLoc = {
  SEL: "input[data-locpicker]",
  ul: null, inp: null, rows: [], idx: -1,  // offene Vorschlagsliste (eine für alle Felder)
  known: {},  // Ortscode -> Pfad

  is(el) { return !!(el && el.matches && el.matches(this.SEL)); },
  st(inp) { return inp._lp || (inp._lp = { code: "", dirty: false, q: "", rows: [], timer: 0, pending: null, pendingQ: "", check: null, checkQ: "" }); },
  all(root) { return [...(root || document).querySelectorAll(this.SEL)]; },
  shown(inp) { return inp.getClientRects().length > 0; },
  open(inp) { return this.st(inp).dirty && !!inp.value.trim() && !(inp.value.trim() === "/" && "root" in inp.dataset); },  // getippt, noch kein Ort

  // ---------------------------------------------------------------- Ergebnis
  line(inp, text, err) {
    const p = (inp.closest(".lp-wrap") || inp).nextElementSibling;
    if (!p || !p.classList.contains("lp-path")) return;
    p.textContent = text;
    p.hidden = !text;
    p.classList.toggle("err", !!err);
    if (err) inp.setAttribute("aria-invalid", "true"); else inp.removeAttribute("aria-invalid");
  },
  put(inp, loc) {
    const st = this.st(inp);
    clearTimeout(st.timer);
    inp.value = st.code = loc.code;
    st.dirty = false;
    this.known[loc.code] = loc.path;
    this.line(inp, loc.path ? "📍 " + loc.path : "");
    lwPlace.remember(loc.id);
    inp.dispatchEvent(new Event("input", { bubbles: true }));  // x-model
    inp.dispatchEvent(new CustomEvent("lwort", { bubbles: true, detail: loc }));
  },
  async choose(inp, row) {
    this.put(inp, row);
    this.close();
    if (row.children && inp.dataset.pick !== "look") {  // v0.38.25: Ort mit Unterorten – Abbrechen lässt den gewählten Ort stehen
      const sub = await lwPickField(inp, row);
      if (sub && sub.id !== row.id) this.put(inp, sub);
    }
    inp.dispatchEvent(new Event("change", { bubbles: true }));
  },
  async dialog(inp) {
    this.close();
    const l = await lwPlace.pick(lwPickOpts(inp));
    if (!l) return;
    this.put(inp, l);
    inp.dispatchEvent(new Event("change", { bubbles: true }));
  },
  note(loc) {
    if (loc && loc.code) this.known[loc.code] = loc.path;
    setTimeout(() => this.all().forEach((inp) => {
      const st = this.st(inp), v = inp.value.trim();
      if (st.dirty && loc && v !== loc.code) return;
      if (v && this.known[v]) { st.dirty = false; st.code = v; this.line(inp, "📍 " + this.known[v]); } else if (v !== st.code) this.line(inp, "");
    }), 50);
  },

  check(inp) {
    const st = this.st(inp), q = inp.value.trim();
    if (!this.open(inp)) return Promise.resolve(true);
    if (st.check && st.checkQ === q) return st.check;
    const run = async () => {
      let l = null, msg = "";
      try { l = await api("/orte/aufloesen?q=" + encodeURIComponent(q), undefined, "GET"); } catch (e) {
        if (e.status !== 404) return true;  // darf keine Orte sehen oder offline: dann prüft der Server beim Buchen
        msg = e.message;
        if (LW_ORT_CODE.test(q)) l = await lwOrtCode(q);
      }
      if (inp.value.trim() !== q || !st.dirty) return !this.open(inp);  // inzwischen gewählt oder weitergetippt
      if (l) { this.put(inp, l); return true; }
      this.line(inp, "⚠ " + msg + " Bitte einen Vorschlag wählen oder „📍 Ort wählen“ antippen.", true);
      return false;
    };
    st.checkQ = q;
    st.check = run().finally(() => { st.check = null; });
    return st.check;
  },
  async ok(root) {
    const open = (root && root.tagName === "FORM" ? [...root.elements].filter((x) => this.is(x)) : this.all(root)).filter((i) => this.shown(i) && this.open(i));
    const res = await Promise.all(open.map((i) => this.check(i)));
    const bad = open[res.indexOf(false)];
    if (bad) bad.focus();
    return !bad;
  },

  // ---------------------------------------------------------------- Vorschlagsliste
  close() { if (this.ul) this.ul.hidden = true; this.idx = -1; },
  isOpen(inp) { return !!this.ul && !this.ul.hidden && this.inp === inp; },
  place() {
    const ul = this.ul, r = this.inp.getBoundingClientRect(), vv = window.visualViewport, page = document.documentElement.clientHeight;
    const top = vv ? vv.offsetTop : 0, bottom = Math.min(page, vv ? vv.offsetTop + vv.height : page);  // ohne Bildschirmtastatur
    const below = bottom - r.bottom - 8, above = r.top - top - 8, up = below < Math.min(ul.scrollHeight, 220) && above > below;
    ul.style.maxHeight = Math.max(90, Math.min(up ? above : below, page / 2)) + "px";
    ul.style.top = up ? "auto" : r.bottom + 2 + "px";
    ul.style.bottom = up ? page - r.top + 2 + "px" : "auto";
    ul.style.width = Math.max(r.width, 260) + "px";
    ul.style.left = Math.max(8, Math.min(r.left, document.documentElement.clientWidth - 8 - ul.offsetWidth)) + "px";
  },
  render(inp, rows, idx) {
    if (!this.ul) {
      this.ul = document.createElement("ul");
      this.ul.className = "lp-sugg";
      this.ul.setAttribute("role", "listbox");
      this.ul.hidden = true;
    }
    const ul = this.ul, act = lwPlace.on() ? lwPlace.st.id : 0;
    this.inp = inp; this.idx = idx === undefined ? -1 : idx;
    // aktiver Ort aus „Hier einbuchen“ zuerst
    this.rows = rows = act && rows.some((r) => r.id === act) ? [...rows.filter((r) => r.id === act), ...rows.filter((r) => r.id !== act)] : rows;
    ul.textContent = "";
    rows.forEach((row, i) => {
      const li = document.createElement("li"), p = document.createElement("span"), c = document.createElement("span");
      li.setAttribute("role", "option");
      li.className = i === this.idx ? "on" : "";
      p.className = "lp-p"; p.textContent = row.path;
      c.className = "lp-c small muted"; c.textContent = [row.code, row.alias, row.id === act ? "📥 aktiver Ort" : row.tag].filter(Boolean).join(" · ");
      li.append(p, " ", c);
      li.addEventListener("mousedown", (e) => { e.preventDefault(); this.choose(inp, row); });
      ul.append(li);
    });
    if (!rows.length || document.activeElement !== inp) { this.close(); return; }
    const host = inp.closest("dialog[open]") || document.body;  // über einem offenen Dialog liegt nur, was in ihm steht
    if (ul.parentNode !== host) host.append(ul);
    ul.hidden = false;
    this.place();
    const on = ul.children[this.idx];
    if (on) on.scrollIntoView({ block: "nearest" });
  },
  load(inp, q) {
    const st = this.st(inp);
    const p = st.pending = api("/orte/suche?q=" + encodeURIComponent(q), undefined, "GET").catch(() => [])
      .then((rows) => { if (inp.value.trim() === q && st.dirty) { st.q = q; st.rows = rows; this.render(inp, rows); } return rows; })
      .finally(() => { if (st.pending === p) st.pending = null; });
    st.pendingQ = q;
    return p;
  },
  async empty(inp) {  // leeres Feld: aktiver Ort und zuletzt benutzte
    if (!lwPlace.on() && !lwPlace.recent().length) return;
    let r;
    try { r = await lwPlace.choices(); } catch (_) { return; }
    if (inp.value || document.activeElement !== inp) return;
    const rows = r.recent.map((x) => ({ ...x, tag: "🕘 zuletzt" })), a = lwPlace.on() && lwPlace.st;
    if (a && !rows.some((x) => x.id === a.id)) rows.unshift(a);
    this.st(inp).rows = rows;
    this.render(inp, rows);
  },

  // ---------------------------------------------------------------- Eingaben
  input(e) {
    const inp = e.target, st = this.st(inp), q = inp.value.trim();
    if (!e.isTrusted) return;  // vom Programm gesetzt
    st.dirty = !!q; st.code = "";
    this.line(inp, "");
    inp.dispatchEvent(new CustomEvent("lwort", { bubbles: true, detail: null }));
    clearTimeout(st.timer);
    if (!st.q) { st.rows = []; this.close(); }  // „zuletzt benutzt“ gehört nicht zum Getippten
    if (q.length < 2 || /^L-\d{5}$/i.test(q)) { st.q = ""; st.rows = []; this.close(); if (!q) this.empty(inp); return; }
    st.timer = setTimeout(() => this.load(inp, q), 180);
  },
  // Handscanner tippt den Ortscode und Enter ins Feld: erst den Unterort wählen, dann weiter wie mit Enter
  async enterCode(inp, q) {
    let loc = await lwOrtCode(q);
    if (inp.value.trim() !== q) return;
    if (loc && loc.children) { loc = await lwPickField(inp, loc); if (!loc) return; }
    if (loc) { this.put(inp, loc); inp.dispatchEvent(new Event("change", { bubbles: true })); }
    lwEnterSubmit(inp);
  },
  async key(e) {
    const inp = e.target, st = this.st(inp), open = this.isOpen(inp);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!st.rows.length) return;
      e.preventDefault();
      if (!open) { this.render(inp, st.rows); return; }
      this.render(inp, this.rows, e.key === "ArrowDown" ? Math.min(this.rows.length - 1, this.idx + 1) : Math.max(0, this.idx - 1));
    } else if (e.key === "Escape" && open) {
      e.preventDefault(); this.close();
    } else if (e.key === "Enter") {
      const q = inp.value.trim();
      if (open && this.idx >= 0) { e.preventDefault(); this.choose(inp, this.rows[this.idx]); return; }
      if (!this.open(inp)) return;  // schon ein Ort: Enter schickt ab
      clearTimeout(st.timer);
      if (LW_ORT_CODE.test(q) && inp.dataset.pick !== "look") { e.preventDefault(); this.close(); this.enterCode(inp, q); return; }
      if (q.length < 2 || /^L-\d{5}$/i.test(q)) { this.check(inp); return; }
      if (st.q === q && !st.pending) {  // Vorschläge zu genau dieser Eingabe liegen vor
        if (st.rows.length === 1) { e.preventDefault(); this.choose(inp, st.rows[0]); } else this.check(inp);
        return;
      }
      e.preventDefault();  // noch nicht gesucht: jetzt suchen, bei genau einem Treffer übernehmen
      const rows = await (st.pending && st.pendingQ === q ? st.pending : this.load(inp, q));  // nicht auf die Suche nach einer älteren Eingabe warten
      if (inp.value.trim() !== q || !st.dirty) return;
      if (rows.length === 1) this.choose(inp, rows[0]); else if (!rows.length) this.check(inp);
    }
  },
};
window.lwLoc = lwLoc;

document.addEventListener("input", (e) => { if (lwLoc.is(e.target)) lwLoc.input(e); });
document.addEventListener("keydown", (e) => { if (lwLoc.is(e.target)) lwLoc.key(e); });
document.addEventListener("focusin", (e) => { if (lwLoc.is(e.target) && !e.target.value) lwLoc.empty(e.target); });
document.addEventListener("focusout", (e) => {
  const inp = e.target;
  if (!lwLoc.is(inp)) return;
  // v0.38.27: nur schließen, wenn der Cursor wirklich weg ist (nach der Unterort-Auswahl ist er gleich wieder im Feld)
  setTimeout(() => { if (document.activeElement === inp) return; if (lwLoc.inp === inp) lwLoc.close(); lwLoc.check(inp); }, 120);
});
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest(".lp-choose, .lp-scan"), wrap = b && b.closest(".lp-wrap");
  if (!wrap) return;
  e.preventDefault();
  const inp = wrap.querySelector(lwLoc.SEL);
  if (b.classList.contains("lp-scan")) lwLocScan.open(inp); else lwLoc.dialog(inp);
});
const lwLocMoved = () => { if (lwLoc.ul && !lwLoc.ul.hidden) lwLoc.place(); };
window.addEventListener("scroll", (e) => { if (e.target !== lwLoc.ul) lwLocMoved(); }, true);
window.addEventListener("resize", lwLocMoved);
new ResizeObserver(lwLocMoved).observe(document.documentElement);  // Seite schiebt sich, z. B. weil oben die Kamera aufgeht
if (window.visualViewport) window.visualViewport.addEventListener("resize", lwLocMoved);
window.addEventListener("lw:place", (e) => { if (e.detail) lwLoc.note(e.detail); });

// Absenden: vor allen anderen (Fenster, Erfassungsphase). Noch nicht aufgelöster Text wird erst zum Ort, Ungültiges sperrt.
window.addEventListener("submit", (e) => {
  const f = e.target;
  if (!f.elements || ![...f.elements].some((x) => lwLoc.is(x) && lwLoc.shown(x) && lwLoc.open(x))) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const by = e.submitter;
  lwLoc.ok(f).then((ok) => {
    if (!ok) return;
    lwLoc.all(f).forEach((i) => { lwLoc.st(i).dirty = false; });
    f.requestSubmit(by && by.form === f ? by : undefined);
  });
}, true);
