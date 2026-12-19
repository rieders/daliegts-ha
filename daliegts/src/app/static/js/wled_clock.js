// v0.38.0: Binäruhr – Kodierung wie app/services/wled_clock.py (Vorschau im Menü „WLED“ und in der Wandansicht)

const CLOCK_LAYOUT = {
  "bin,true": [["h", 5], null, ["m", 6], null, ["s", 6]],
  "bin,false": [["h", 5], null, ["m", 6]],
  "bcd,true": [["h10", 2], null, ["h1", 4], null, ["m10", 3], null, ["m1", 4], null, ["s10", 3], null, ["s1", 4]],
  "bcd,false": [["h10", 2], null, ["h1", 4], null, ["m10", 3], null, ["m1", 4]],
};

function clockSlots(fmt, seconds, msb) {
  const out = [];
  (CLOCK_LAYOUT[(fmt === "bcd" ? "bcd" : "bin") + "," + !!seconds] || []).forEach((p) => {
    if (!p) { out.push({ key: "", w: 0, g: "" }); return; }
    for (let b = p[1] - 1; b >= 0; b--) out.push({ key: p[0], w: 1 << b, g: p[0][0] });
  });
  return msb === "right" ? out.reverse() : out;
}

function clockValues(h, m, s) {
  return { h, m, s, h10: Math.floor(h / 10), h1: h % 10, m10: Math.floor(m / 10), m1: m % 10, s10: Math.floor(s / 10), s1: s % 10 };
}

// Ortszeit in der Zeitzone der Einstellungen (Sommerzeit über Intl)
function clockNow(tz) {
  const parts = new Intl.DateTimeFormat("de-DE", { timeZone: tz || "Europe/Berlin", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date());
  const get = (t) => +(parts.find((p) => p.type === t) || { value: 0 }).value;
  return { h: get("hour") % 24, m: get("minute"), s: get("second") };
}

function clockInWindow(from, to, t) {
  const hm = String(t.h).padStart(2, "0") + ":" + String(t.m).padStart(2, "0");
  if (from === to) return true;
  return from < to ? (from <= hm && hm < to) : (hm >= from || hm < to);
}

// Formular je Controller im Menü „WLED“
// v0.38.12: Vorschau einer Farbe in x % Helligkeit (Bildschirm: sRGB, Gamma ~2,2 – wirkt etwa wie die LED)
function lwDimPreview(hex, pct) {
  const p = Math.max(1, Math.min(100, Number(pct) || 100)) / 100, f = Math.pow(p, 1 / 2.2);
  const c = String(hex || "000000").replace("#", "");
  return "#" + [0, 2, 4].map((i) => {
    const v = parseInt(c.slice(i, i + 2), 16) || 0;
    return (v ? Math.max(1, Math.round(v * f)) : 0).toString(16).padStart(2, "0");
  }).join("");
}

function wledClock(cid, cfg, hint, tz) {
  return {
    cid, cfg: { ...cfg }, hint, tz, error: "", saved: "", now: clockNow(tz), timer: null,
    init() { this.timer = setInterval(() => { this.now = clockNow(this.tz); }, 1000); },
    destroy() { clearInterval(this.timer); },
    get slots() { return clockSlots(this.cfg.format, this.cfg.seconds, this.cfg.msb); },
    get needed() { return this.slots.length; },
    labelOf(x) {
      if (!x.key) return "";
      return ({ h: "Std", m: "Min", s: "Sek" })[x.g] + (x.key.endsWith("10") ? "×10" : "");
    },
    lit(x) {
      if (!x.key) return false;
      const t = this.now, v = clockValues(t.h, t.m, this.cfg.seconds ? t.s : 0);
      return (v[x.key] & x.w) !== 0;
    },
    colorOf(x) { return lwDimPreview(this.cfg["color_" + x.g] || "000000", this.cfg["bri_" + x.g] || 100); },
    useHint() { this.cfg.start = this.hint.start; this.cfg.count = Math.max(this.needed, this.hint.end ? this.hint.end - this.hint.start : this.needed); },
    async save() {
      this.error = ""; this.saved = "";
      const r = await api(`/wled/${this.cid}/uhr`, { ...this.cfg, tz: this.tz });
      if (!r.ok) { this.error = r.error; return; }
      this.cfg = { ...r.cfg }; this.saved = "Gespeichert" + (r.cfg.enabled ? " – die Uhr läuft." : " (Uhr aus).");
    },
  };
}
