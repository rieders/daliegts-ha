// v0.38.8: In der Home-Assistant-App geöffnet bleiben.
// 1) Letzte Seite + Scrollposition merken (Wiederherstellen macht das kleine Skript im <head> von base.html).
// 2) „Schließen“/„Abmelden“ vergessen die letzte Seite.
// 3) Ingress (HA): Läuft die Sitzung ab, antwortet Home Assistant mit „401: Unauthorized“. Dann die Sitzung über die
//    HA-Seite (Elternfenster) erneuern – GET wird wiederholt, bei POST kommt eine Meldung, der Inhalt bleibt.
// 4) Lebenszeichen alle 5 min, nur solange die Seite sichtbar ist (jede Ingress-Anfrage verlängert die HA-Sitzung).
"use strict";

const LW_LAST = "lw-last-page";
const LW_SKIP = /^\/(login|logout|setup|einrichtung)(\/|$)|\/ergebnis\//;

const lwSession = {
  P: window.LW_PREFIX || "",
  lastOk: Date.now(),  // die Seite selbst kam gerade an -> Sitzung gültig
  pingMs: window.LW_PING_MS || 5 * 60 * 1000,
  staleMs: window.LW_STALE_MS || 4 * 60 * 1000,
  renewals: 0,
  pings: 0,

  path() { return (location.pathname.slice(this.P.length) || "/") + location.search; },
  remember(extra) {
    if (this.frozen || (document.body && document.body.dataset.remember !== "1")) return;
    const p = this.path();
    if (LW_SKIP.test(p)) return;
    try { localStorage.setItem(LW_LAST, JSON.stringify({ path: p, scroll: Math.round(window.scrollY), t: Date.now(), ...extra })); } catch (_) { /* voll/privat */ }
  },
  forget() { try { localStorage.removeItem(LW_LAST); } catch (_) { /* egal */ } },

  // ---------------------------------------------------------------- Ingress-Sitzung
  isHaDenied(r) {  // 401 von Home Assistant (Text), nicht von DaLiegt’s selbst (JSON)
    return this.P && r && r.status === 401 && !(r.headers.get("content-type") || "").includes("json");
  },
  async renew() {
    // wie das HA-Frontend: neue Ingress-Sitzung über die Websocket-Verbindung der HA-Seite, Cookie für /api/hassio_ingress/
    try {
      const root = window.parent !== window && window.parent.document.querySelector("home-assistant");
      const hass = root && root.hass;
      if (!hass || typeof hass.callWS !== "function") return false;
      const res = await hass.callWS({ type: "supervisor/api", endpoint: "/ingress/session", method: "post" });
      const s = res && (res.session || (res.data && res.data.session));
      if (!s) return false;
      document.cookie = `ingress_session=${s};path=/api/hassio_ingress/;SameSite=Strict${location.protocol === "https:" ? ";Secure" : ""}`;
      this.renewals++;
      this.lastOk = Date.now();
      return true;
    } catch (_) { return false; }
  },
  // Notlösung, wenn die HA-Seite nicht erreichbar ist: die ganze HA-Seite neu laden. HA legt dabei eine neue Sitzung an und
  // öffnet die App – das Skript in base.html springt dann zur gemerkten Seite (target) zurück.
  hardRenew(target) {
    this.remember(target ? { path: target, scroll: 0 } : {});
    this.frozen = true;  // beim Entladen nicht mehr überschreiben
    try { if (window.top !== window && window.top.location.origin === location.origin) { window.top.location.reload(); return; } } catch (_) { /* fremd */ }
    location.reload();
  },
  async ensure() {  // true = Sitzung gültig (ggf. erneuert)
    try { const r = await fetch("/ping", { cache: "no-store", credentials: "same-origin" }); return r.ok; } catch (_) { return false; }
  },
  dialogOpen() { return !!document.querySelector('[aria-modal="true"]:not([hidden]), dialog[open], .lw-dialog-open'); },
};
window.lwSession = lwSession;

// ------------------------------------------------------------------ letzte Seite merken
document.addEventListener("DOMContentLoaded", () => {
  lwSession.remember();
  const y = sessionStorage.getItem("lw-restore-scroll");
  if (y !== null) {
    sessionStorage.removeItem("lw-restore-scroll");
    const go = () => window.scrollTo(0, Number(y) || 0);
    go(); setTimeout(go, 150); setTimeout(go, 600);  // nach Alpine/Bildern noch einmal
  }
});
let lwScrollT = 0;
window.addEventListener("scroll", () => { clearTimeout(lwScrollT); lwScrollT = setTimeout(() => lwSession.remember(), 400); }, { passive: true });
window.addEventListener("pagehide", () => lwSession.remember());

// „Schließen“ (Menü) und „Abmelden“: beim nächsten Öffnen wieder auf der Startseite beginnen
document.addEventListener("click", (ev) => {
  const c = ev.target.closest && ev.target.closest("[data-lw-close]");
  if (!c) return;
  ev.preventDefault();
  lwSession.forget();
  lwSession.frozen = true;
  try { if (window.top !== window && window.top.location.origin === location.origin) { window.top.location.href = "/"; return; } } catch (_) { /* fremd */ }
  location.href = lwUrl("/");
}, true);
document.addEventListener("submit", (ev) => {
  const f = ev.target;
  if (f && /\/logout$/.test(f.getAttribute("action") || "")) { lwSession.forget(); document.body.dataset.remember = "0"; }
}, true);

// ------------------------------------------------------------------ Ingress: 401 abfangen
if (lwSession.P) {
  const f0 = window.fetch;
  window.fetch = async function (input, init) {
    const r = await f0.call(this, input, init);
    if (!lwSession.isHaDenied(r) || (init && init.lwQuiet)) { if (r.ok) lwSession.lastOk = Date.now(); return r; }
    const method = String((init && init.method) || (input instanceof Request && input.method) || "GET").toUpperCase();
    const ok = await lwSession.renew();
    if (method === "GET" || method === "HEAD") {
      if (ok) return f0.call(this, input, init);  // sicher: einfach wiederholen
      lwSession.lastOk = 0;
      return r;
    }
    toast(ok ? "Verbindung erneuert – bitte noch einmal speichern." : "Verbindung zu Home Assistant abgelaufen – bitte die Seite neu laden (Eingaben bleiben als Entwurf).", 6000);
    return r;
  };

  // htmx (XMLHttpRequest)
  document.addEventListener("htmx:responseError", async (ev) => {
    const xhr = ev.detail && ev.detail.xhr;
    if (!xhr || xhr.status !== 401 || (xhr.getResponseHeader("content-type") || "").includes("json")) return;
    const ok = await lwSession.renew();
    const verb = String((ev.detail.requestConfig && ev.detail.requestConfig.verb) || "get").toUpperCase();
    if (verb === "GET") { if (ok) location.reload(); else lwSession.hardRenew(); }
    else toast(ok ? "Verbindung erneuert – bitte noch einmal speichern." : "Verbindung abgelaufen – bitte die Seite neu laden.", 6000);
  });

  // Formulare und Links: war die Seite lange untätig, vorher kurz prüfen (sonst landet man auf der HA-Fehlerseite)
  const stale = () => Date.now() - lwSession.lastOk > lwSession.staleMs;
  document.addEventListener("submit", (ev) => {
    const form = ev.target;
    if (ev.defaultPrevented || !form || form.dataset.lwChecked === "1") { if (form) delete form.dataset.lwChecked; return; }
    if (!stale()) return;
    ev.preventDefault(); ev.stopImmediatePropagation();
    const submitter = ev.submitter;
    lwSession.ensure().then((ok) => {
      if (ok) { form.dataset.lwChecked = "1"; form.requestSubmit(submitter && submitter.form === form ? submitter : undefined); return; }
      toast("Verbindung zu Home Assistant abgelaufen – nichts gespeichert. Bitte die Seite neu laden (Eingaben bleiben als Entwurf).", 7000);
    });
  }, true);
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest && ev.target.closest("a[href]");
    if (!a || ev.defaultPrevented || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || a.target === "_blank" || a.hasAttribute("download")) return;
    let u;
    try { u = new URL(a.href, location.href); } catch (_) { return; }
    if (u.origin !== location.origin || !u.pathname.startsWith(lwSession.P + "/") || (u.pathname === location.pathname && u.hash)) return;
    if (!stale()) return;
    ev.preventDefault();
    lwSession.ensure().then((ok) => {
      if (ok) location.href = u.href;
      else lwSession.hardRenew(u.pathname.slice(lwSession.P.length) + u.search);
    });
  });

  // Lebenszeichen nur bei sichtbarer Seite; bei Rückkehr sofort prüfen (ohne Neuladen – Dialoge, Kamera-/Galerie-Auswahl bleiben)
  setInterval(() => {
    if (document.visibilityState !== "visible") return;
    lwSession.pings++;
    lwSession.ensure();
  }, lwSession.pingMs);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") { lwSession.remember(); return; }
    if (stale()) lwSession.ensure().then((ok) => { if (!ok) lwSession.lastOk = 0; });
  });
}
