// v0.38.25: Raster im Lagermöbel-Assistenten bearbeiten – in der Vorschau, mit Finger oder Maus.
// Ziehen über mehrere Kästchen (oder zwei Ecken antippen) fasst sie zusammen; ein markiertes Kästchen lässt sich teilen oder als
// Lücke leeren. Das Ergebnis steht in den Feldern „merges“/„gaps“ – die Vorschau selbst zeichnet weiterhin der Server.
"use strict";

const lwGrid = {
  // cells: [{ r, c, rs, cs, gap }] lückenlos über rows×cols. Rechteck so weit vergrößern, dass kein Kästchen angeschnitten wird
  expand(cells, a, b) {
    let r1 = Math.min(a.r, b.r), c1 = Math.min(a.c, b.c), r2 = Math.max(a.r + a.rs, b.r + b.rs) - 1, c2 = Math.max(a.c + a.cs, b.c + b.cs) - 1;
    for (let again = true; again;) {
      again = false;
      for (const x of cells) {
        if (x.r > r2 || x.c > c2 || x.r + x.rs - 1 < r1 || x.c + x.cs - 1 < c1) continue;
        const n = [Math.min(r1, x.r), Math.min(c1, x.c), Math.max(r2, x.r + x.rs - 1), Math.max(c2, x.c + x.cs - 1)];
        if (n[0] !== r1 || n[1] !== c1 || n[2] !== r2 || n[3] !== c2) { [r1, c1, r2, c2] = n; again = true; }
      }
    }
    return { r: r1, c: c1, rs: r2 - r1 + 1, cs: c2 - c1 + 1 };
  },
  inside(x, q) { return x.r >= q.r && x.c >= q.c && x.r < q.r + q.rs && x.c < q.c + q.cs; },
  merge(cells, q) { return [...cells.filter((x) => !this.inside(x, q)), { ...q, gap: false }]; },
  split(cells, q) {
    const out = cells.filter((x) => !this.inside(x, q));
    for (let r = q.r; r < q.r + q.rs; r++) for (let c = q.c; c < q.c + q.cs; c++) out.push({ r, c, rs: 1, cs: 1, gap: false });
    return out;
  },
  setGap(cells, q, gap) { return this.split(cells, q).map((x) => (this.inside(x, q) ? { ...x, gap } : x)); },
  fields(cells) {
    const s = [...cells].sort((a, b) => a.r - b.r || a.c - b.c);
    return { merges: s.filter((x) => !x.gap && (x.rs > 1 || x.cs > 1)).map((x) => `${x.r} ${x.c} ${x.rs} ${x.cs}`).join("\n"),
             gaps: s.filter((x) => x.gap).map((x) => `${x.r} ${x.c}`).join("\n") };
  },
};
if (typeof window !== "undefined") window.lwGrid = lwGrid;

function initGridEdit() {
  const form = document.getElementById("wiz"), box = document.getElementById("preview"), tools = document.getElementById("grid-tools");
  if (!form || !box) return;
  let sel = null, drag = null;  // sel: markiertes Kästchen { r, c }, drag: { from, to, moved }
  const grid = () => box.querySelector(".furniture.edit");
  const data = (el) => ({ r: +el.dataset.r, c: +el.dataset.c, rs: +el.dataset.rs, cs: +el.dataset.cs, gap: el.classList.contains("gap") });
  const cells = () => [...box.querySelectorAll(".cell[data-r]")].map(data);
  const at = (p) => cells().find((x) => p && x.r === p.r && x.c === p.c);
  const under = (e) => { const el = document.elementFromPoint(e.clientX, e.clientY), c = el && el.closest(".furniture.edit .cell"); return c && box.contains(c) ? data(c) : null; };

  const paint = () => {
    const q = drag && drag.to ? lwGrid.expand(cells(), drag.from, drag.to) : at(sel);
    box.querySelectorAll(".cell[data-r]").forEach((el) => el.classList.toggle("pick", !!q && lwGrid.inside(data(el), q)));
    tools.textContent = "";
    const x = at(sel);
    if (!x) { tools.textContent = "Kästchen antippen oder über mehrere ziehen."; return; }
    const btn = (label, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn sm"; b.textContent = label; b.addEventListener("click", fn); tools.append(b); };
    if (x.gap) btn("＋ Kästchen einsetzen", () => write(lwGrid.setGap(cells(), x, false)));
    else {
      if (x.rs * x.cs > 1) btn(`Wieder in ${x.rs * x.cs} Kästchen teilen`, () => write(lwGrid.split(cells(), x)));
      btn("Platz leer lassen", () => write(lwGrid.setGap(cells(), x, true)));
    }
    const s = document.createElement("span");
    s.className = "muted"; s.textContent = "Zweites Kästchen antippen = zusammenfassen";
    tools.append(s);
  };
  const write = (list) => {
    const g = grid(), f = lwGrid.fields(list);
    form.elements.rows.value = g.dataset.rows; form.elements.cols.value = g.dataset.cols;
    form.elements.row_counts.value = "";  // steckt jetzt in Spalten und Lücken
    form.elements.merges.value = f.merges; form.elements.gaps.value = f.gaps;
    sel = null;
    form.elements.merges.dispatchEvent(new Event("change", { bubbles: true }));  // Server zeichnet die Vorschau neu
  };

  box.addEventListener("pointerdown", (e) => {
    const x = !e.button && under(e);
    if (!x) return;
    e.preventDefault();
    drag = { from: x, to: x, moved: false };
    if (sel) paint();
  });
  window.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const x = under(e);
    if (!x || (x.r === drag.to.r && x.c === drag.to.c)) return;
    drag.to = x; drag.moved = true;
    paint();
  });
  window.addEventListener("pointerup", () => {
    if (!drag) return;
    const { from, to, moved } = drag, before = at(sel);
    drag = null;
    const same = (a, b) => a.r === b.r && a.c === b.c;
    if (moved && !same(from, to)) write(lwGrid.merge(cells(), lwGrid.expand(cells(), from, to)));
    else if (!moved && before && !same(before, from)) write(lwGrid.merge(cells(), lwGrid.expand(cells(), before, from)));
    else { sel = !moved && before ? null : from; paint(); }
  });
  window.addEventListener("pointercancel", () => { drag = null; paint(); });
  box.addEventListener("htmx:afterSwap", () => { drag = null; if (!at(sel)) sel = null; paint(); });
}
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("DOMContentLoaded", initGridEdit);
