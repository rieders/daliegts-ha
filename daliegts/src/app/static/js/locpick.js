// v0.38.25: Unterort-Auswahl. Wird ein Ort mit Unterorten gescannt oder gewählt (Setzkasten, Magazin, Fach mit Abteilen), fragt
// dieser Dialog, welcher gemeint ist: als Bild des Rasters oder als Liste, Stufe für Stufe (Regal → Setzkasten → Kästchen).
//   const l = await lwPick.resolve(ort, { item, from, want: "in"|"look", furniture });   // ort: { id, children, … }
//   -> ort selbst (keine Unterorte oder „Hier“), der gewählte Unterort { id, code, name, path, children } oder null (abgebrochen)
// Antippen markiert und lässt das Fach kurz leuchten, noch einmal antippen, Enter oder „✓“ bestätigt. Als <dialog> liegt er über
// allem, auch über anderen Dialogen; der Browser gibt den Fokus danach zurück.
"use strict";

const lwPick = {
  LED_S: 6,  // Sekunden Leuchten beim Antippen
  st: null,  // { o, stack: [Stufe], sel, tapped, done(ergebnis) }
  ui: null,

  async resolve(loc, o) { return loc && loc.children ? this.open(loc, o || {}) : loc; },

  open(loc, o) {
    if (this.st) this.finish(null);
    if (!this.ui) this.build();
    return new Promise((done) => {
      this.st = { o, stack: [], sel: null, tapped: 0, done, opened: performance.now(), root: loc };
      this.go(loc.id, true);
    });
  },

  async load(id) {
    const o = this.st.o, q = new URLSearchParams({ zweck: o.want === "look" ? "look" : "in" });
    if (o.item) q.set("artikel", o.item);
    if (o.from) q.set("quelle", o.from);
    return api(`/api/v1/locations/${id}/unterorte?${q}`, undefined, "GET");
  },
  async go(id, first) {
    const st = this.st, ticket = st.ticket = {};
    let lv;
    try { lv = await this.load(id); } catch (e) {
      if (this.st !== st) return;
      if (first && e.status === 403) { this.finish(st.root); return; }  // darf keine Orte sehen: wie bisher ohne Auswahl
      toast("Unterorte nicht geladen: " + e.message, 5000);
      if (first) this.finish(null);
      return;
    }
    if (this.st !== st || st.ticket !== ticket) return;
    st.stack.push(lv);
    this.render();
    if (!this.ui.dlg.open) { this.ui.dlg.showModal(); st.opened = performance.now(); }
    this.preselect();
  },
  back() {
    const st = this.st;
    if (!st || st.stack.length < 2) return;
    const from = st.stack.pop();
    this.render();
    this.select(this.ui.body.querySelector(`[data-id="${from.id}"]`) || this.ui.here);
  },

  build() {
    const dlg = document.createElement("dialog");
    dlg.className = "lpk";
    dlg.setAttribute("aria-label", "Unterort auswählen");
    dlg.innerHTML = `
      <div class="lpk-head"><button type="button" class="btn sm lpk-back" aria-label="Zurück">‹ Zurück</button>
        <b class="lpk-title"></b><button type="button" class="btn sm ghost lpk-close" aria-label="Abbrechen">✕</button></div>
      <div class="lpk-path small muted"></div>
      <button type="button" class="btn lpk-here"></button>
      <div class="lpk-body"></div>
      <div class="lpk-foot"><span class="lpk-info small"></span><button type="button" class="btn primary big lpk-ok"></button></div>`;
    document.body.append(dlg);
    const q = (s) => dlg.querySelector(s);
    this.ui = { dlg, back: q(".lpk-back"), title: q(".lpk-title"), path: q(".lpk-path"), here: q(".lpk-here"), body: q(".lpk-body"), info: q(".lpk-info"), ok: q(".lpk-ok") };
    this.ui.back.addEventListener("click", () => this.back());
    q(".lpk-close").addEventListener("click", () => this.finish(null));
    this.ui.here.addEventListener("click", () => this.confirm(this.ui.here));
    this.ui.ok.addEventListener("click", () => this.confirm(this.st && this.st.sel));
    this.ui.body.addEventListener("click", (e) => { const c = e.target.closest(".lpk-c"); if (c) this.tap(c); });
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); this.finish(null); });  // Esc bzw. Zurück-Geste am Handy
    dlg.addEventListener("click", (e) => { if (e.target === dlg) this.finish(null); });  // neben den Dialog getippt
    dlg.addEventListener("keydown", (e) => this.key(e));
  },

  render() {
    const st = this.st, ui = this.ui, lv = st.stack[st.stack.length - 1];
    ui.here.classList.remove("on");
    st.sel = null;
    ui.back.hidden = st.stack.length < 2;
    ui.title.textContent = lv.name;
    ui.path.textContent = lv.path;
    ui.here.dataset.id = lv.id;
    ui.here.textContent = (st.o.furniture ? "Dieses Möbel: " : "Hier (ganzer ") + lv.name + (st.o.furniture ? "" : ")") + (lv.here.n ? " · " + this.text(lv.here) : "");
    ui.body.textContent = "";
    const inGrid = lv.grid ? lv.cells.filter((c) => c.row && c.col) : [], rest = lv.cells.filter((c) => !inGrid.includes(c));
    if (inGrid.length) {
      const g = document.createElement("div");
      g.className = "lpk-grid";
      const cols = Math.max(lv.grid.cols, ...inGrid.map((c) => c.col + c.cs - 1));
      g.style.gridTemplateColumns = `repeat(${cols}, minmax(${cols > 7 ? 44 : 38}px, 1fr))`;
      inGrid.forEach((c) => { const b = this.cell(c, true); b.style.gridRow = `${c.row} / span ${c.rs}`; b.style.gridColumn = `${c.col} / span ${c.cs}`; g.append(b); });
      ui.body.append(g);
    }
    if (rest.length) {
      const l = document.createElement("div");
      l.className = "lpk-list";
      rest.forEach((c) => l.append(this.cell(c, false)));
      ui.body.append(l);
    }
    ui.body.scrollTop = 0;
  },
  text(c) {
    if (!c.n) return "";
    if (!c.items.length) return c.n + " Artikel";
    return c.items[0] + (c.qty ? " · " + c.qty : "") + (c.n > 1 ? ` +${c.n - 1}` : "");
  },
  cell(c, short) {
    const st = this.st, lv = st.stack[st.stack.length - 1], b = document.createElement("button");
    b.type = "button";
    b.className = "lpk-c" + (c.n ? "" : " empty") + (c.has ? " has" : "") + (lv.suggest === c.id ? " tip" : "") + (c.kids ? " kids" : "");
    b.dataset.id = c.id;
    b._c = c;
    b.disabled = !!st.o.furniture && !c.kids;
    const what = c.kids ? [c.n ? c.n + " Artikel" : "leer", c.n && c.free ? `${c.free} von ${c.leaves} frei` : ""].filter(Boolean).join(" · ") : c.full && !c.n ? "voll" : this.text(c) || "leer";
    const add = (cls, t) => { const s = document.createElement("span"); s.className = cls; s.textContent = t; b.append(s); };
    add("lpk-n", short ? c.short : c.name);
    add("lpk-i", what);
    if (c.kids) add("lpk-more", "›");
    b.title = b.ariaLabel = `${c.name}: ${c.items.length ? c.items.join(", ") + (c.n > c.items.length ? " …" : "") : what}${lv.suggest === c.id ? " – Vorschlag, " + lv.why : ""}${c.kids ? " – öffnen" : ""}`;
    return b;
  },

  // ---------------------------------------------------------------- Auswahl
  preselect() {
    const st = this.st, lv = st.stack[st.stack.length - 1];
    this.select((!st.o.furniture && lv.suggest && this.ui.body.querySelector(`[data-id="${lv.suggest}"]`)) || this.ui.here);
    if (lv.suggest && !st.o.furniture) this.ui.info.textContent = `Vorschlag: ${this.name(st.sel)} (${lv.why})`;
  },
  name(el) { return el === this.ui.here ? this.st.stack[this.st.stack.length - 1].name : el._c.name; },
  select(el) {
    const st = this.st, ui = this.ui;
    if (st.sel) st.sel.classList.remove("on");
    st.sel = el;
    st.tapped = 0;
    el.classList.add("on");
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: "nearest", inline: "nearest" });
    const c = el._c;
    ui.info.textContent = c ? c.name + (c.items.length ? ": " + c.items.join(", ") + (c.n > c.items.length ? " …" : "") : c.n ? "" : " – leer") : "";
    ui.ok.textContent = c && c.kids ? `${c.name} öffnen ›` : c ? `✓ ${c.name}` : "✓ Hier";
  },
  tap(el) {
    if (this.st.tapped === el._c.id) { this.confirm(el); return; }  // zweites Antippen bestätigt
    this.select(el);
    this.lamp(el._c.id, 0);
    if (el._c.kids) this.confirm(el);  // eine Stufe tiefer – dort gibt es wieder „Hier“
    else this.st.tapped = el._c.id;
  },
  confirm(el) {
    const st = this.st;
    if (!st || !el || !st.stack.length) return;
    const lv = st.stack[st.stack.length - 1], c = el._c;
    if (!c) this.finish({ id: lv.id, code: lv.code, name: lv.name, path: lv.path, children: lv.children });
    else if (c.kids) this.go(c.id);
    else this.finish({ id: c.id, code: c.code, name: c.name, path: lv.path + " / " + c.name, children: 0 });
  },
  finish(result) {
    const st = this.st;
    if (!st) return;
    this.st = null;
    clearTimeout(this._lamp);
    if (this.ui.dlg.open) this.ui.dlg.close();
    st.done(result);
  },
  lamp(id, wait) {  // Anlassfarbe „Suchen“; leise, wenn der Platz keine LEDs hat
    clearTimeout(this._lamp);
    const lv = this.st.stack[this.st.stack.length - 1];
    if (!lv.led) return;
    this._lamp = setTimeout(() => api("/api/v1/locate", { location_id: id, purpose: "suche", duration: this.LED_S }).catch(() => {}), wait);
  },

  // ---------------------------------------------------------------- Tastatur und Handscanner
  key(e) {
    const st = this.st;
    if (!st) return;
    const now = performance.now(), burst = now - (st.typed || 0) < 100;
    if (e.key.length === 1) st.typed = now;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); this.finish(null); return; }
    if (e.key === "Backspace") { e.preventDefault(); this.back(); return; }
    if (e.key === "Enter") {
      // Das Enter eines Handscanners (nach dem Code, der die Auswahl geöffnet hat, oder nach einem weiteren) bestätigt nichts
      if (burst || e.repeat || now - st.opened < 250) { e.preventDefault(); return; }
      const c = e.target.closest(".lpk-c, .lpk-here");
      if (c) { e.preventDefault(); this.confirm(c); }
      return;
    }
    const dir = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!dir) return;
    e.preventDefault();
    const next = this.neighbour(st.sel, dir);
    if (next) { this.select(next); if (next._c) this.lamp(next._c.id, 350); }
  },
  // Nächster Platz in Pfeilrichtung nach der Lage am Bildschirm – passt für große und kleine Kästchen und für die Liste
  neighbour(from, [dx, dy]) {
    const a = from.getBoundingClientRect();
    let best = null, score = Infinity;
    [this.ui.here, ...this.ui.body.querySelectorAll(".lpk-c:not(:disabled)")].forEach((el) => {
      if (el === from) return;
      const b = el.getBoundingClientRect();
      const ahead = dx > 0 ? b.left - a.right : dx < 0 ? a.left - b.right : dy > 0 ? b.top - a.bottom : a.top - b.bottom;
      if (ahead < -2) return;
      const side = dx ? Math.max(0, b.top - a.bottom + 1, a.top - b.bottom + 1) : Math.max(0, b.left - a.right + 1, a.left - b.right + 1);
      if (dx && side) return;  // links/rechts nur in derselben Reihe
      const off = dx ? Math.abs(b.top - a.top) : Math.abs(b.left - a.left);
      const s = ahead + side * 4 + off / 100;
      if (s < score) { score = s; best = el; }
    });
    return best;
  },
  // Weiterer Scan bei offener Auswahl: das Etikett eines Unterorts wählt ihn, alles andere ändert nichts
  async scanned(code) {
    const st = this.st, r = await scanResolve(code);
    if (this.st !== st || !st.stack.length) return;
    const l = r && r.kind === "location" && r.location;
    if (l && l.path.startsWith(st.stack[0].path + " / ")) {
      if (l.children) this.go(l.id);
      else if (!st.o.furniture) this.finish({ id: l.id, code: l.code, name: l.name, path: l.path, children: 0 });
    } else if (l && l.id === st.stack[0].id) toast("Unterort antippen oder „Hier“ wählen.");
    else toast("Erst den Unterort wählen – oder Abbrechen (Esc).", 3500);
  },
};
window.lwPick = lwPick;

// zuerst angemeldet (vor den Seiten): solange die Auswahl offen ist, gehören Scans ihr
window.addEventListener("lw:scan", (e) => {
  if (!lwPick.st) return;
  e.preventDefault(); e.stopImmediatePropagation();
  lwPick.scanned(e.detail.code);
}, true);

// Auswahl für ein Lagerort-Feld: Artikel und bisheriger Platz aus dem Formular (data-item, data-lot-loc), data-pick="look" für Such-/Zielfelder
function lwPickOpts(inp) {
  const d = (inp.form && inp.form.dataset) || {};
  return { want: inp.dataset.pick || "in", item: Number(d.item) || 0, from: Number(d.lotLoc) || 0 };
}
function lwPickField(inp, loc) { return lwPick.resolve(loc, lwPickOpts(inp)); }
