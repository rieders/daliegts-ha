// v0.38.20: „Etikett drucken“ gleich beim Anlegen/Einlagern, 🖨-Knöpfe in der Inventur, Zähler der Druckwarteschlange.
// Gedruckt wird immer über den Server (oder in die Warteschlange) – nie als Datei, deshalb auch am Handy.
"use strict";

const lwLabel = {
  opt() { return document.querySelector("[data-labelopt]"); },
  target() { const s = document.querySelector("[data-label-mode]"); return s ? s.value : ""; },
  // Für Buchungen per API: "" = kein Etikett, sonst print | queue
  mode() { const o = this.opt(); return o && o.dataset.on === "1" ? this.target() || "print" : ""; },
  // Alle Optionen der Seite gleich halten und je Benutzer merken
  set(on, mode) {
    document.querySelectorAll("[data-labelopt]").forEach((o) => {
      o.dataset.on = on ? "1" : "0";
      o.classList.toggle("on", on);
      const c = o.querySelector("[data-label-on]"), s = o.querySelector("[data-label-mode]");
      if (c) c.checked = on;
      if (s) s.value = mode;
    });
    api("/etiketten/merken", { on, mode }).catch(() => {});
  },
  count(n) {
    const a = document.querySelector('.side-nav a[href$="/etiketten"]');
    if (a) {
      let b = a.querySelector(".badge");
      if (!n) { if (b) b.remove(); } else {
        if (!b) { b = document.createElement("span"); b.className = "badge warn"; a.append(b); }
        b.textContent = "🖨 " + n;
      }
    }
    document.querySelectorAll("[data-lq-count]").forEach((x) => { x.textContent = "🖨 " + n; x.hidden = !n; });
  },
  // Antwortteil „label“ einer Buchung: Zähler nachführen, Text für die Meldung liefern
  text(res) { if (!res) return ""; this.count(res.count); return " · 🖨 " + res.message; },
  toast(msg, res) { toast(msg + this.text(res), res ? (res.ok ? 3500 : 6000) : 2600); },
  async print(art, ids, vorlage) {  // vorlage "kasten": ein Etikett fürs ganze Möbel mit Rasterbild (v0.38.25)
    try {
      const r = await api("/etiketten/drucken", { art, ids, ziel: this.target(), vorlage: vorlage || "" });
      this.count(r.count);
      toast("🖨 " + r.message, r.ok ? 3500 : 6000);
      return r;
    } catch (e) { toast("Etikett nicht gedruckt: " + e.message, 5000); return null; }
  },
  // Geänderte, noch nicht gespeicherte Menge? Gedruckt würde sonst die alte.
  dirty(scope) {
    return [...scope.querySelectorAll('input[type="number"], select')].some((f) => !f.closest("[data-labelopt]") &&
      (f.tagName === "SELECT" ? [...f.options].some((o) => o.selected !== o.defaultSelected && [...f.options].some((x) => x.defaultSelected)) : f.value !== f.defaultValue));
  },
};
window.lwLabel = lwLabel;

document.addEventListener("change", (ev) => {
  const o = ev.target.closest && ev.target.closest("[data-labelopt]");
  if (!o) return;
  const c = o.querySelector("[data-label-on]");
  lwLabel.set(c ? c.checked : o.dataset.on === "1", o.querySelector("[data-label-mode]").value);
});

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest && ev.target.closest("[data-print-label]");
  if (!b || b.disabled) return;
  ev.preventDefault();
  const scope = b.closest("[data-label-scope]");
  if (scope && lwLabel.dirty(scope)) { toast("Menge geändert – bitte erst speichern, dann das Etikett drucken.", 4500); return; }
  const d = JSON.parse(b.dataset.printLabel);
  b.disabled = true;
  await lwLabel.print(d.art, d.ids, d.vorlage);
  b.disabled = false;
});
