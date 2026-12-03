// Kleine Helfer ohne externe Bibliotheken (CSP: nur Skripte vom eigenen Server).
(function () {
  "use strict";

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  // Live-Uhr
  var clock = document.getElementById("clock");
  var fmt = null;
  if (clock) {
    try {
      // Immer Firmenzeit anzeigen (z. B. Europe/Berlin), egal wie der PC eingestellt ist
      fmt = new Intl.DateTimeFormat("de-DE", { timeZone: clock.dataset.tz || undefined,
        hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    } catch (e) { fmt = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
  }
  function tick() {
    if (clock && fmt) { clock.textContent = fmt.format(new Date()); }
    // Laufende Arbeitszeit heute (nur Anzeige – gerechnet wird auf dem Server)
    var run = document.getElementById("worked-today");
    if (run && run.dataset.running === "1") {
      var base = parseInt(run.dataset.baseSeconds, 10) || 0;
      var since = parseInt(run.dataset.loadedAt, 10) || Date.now();
      var secs = base + Math.floor((Date.now() - since) / 1000);
      var m = Math.floor(secs / 60);
      run.textContent = Math.floor(m / 60) + ":" + pad(m % 60);
    }
  }
  var run0 = document.getElementById("worked-today");
  if (run0) { run0.dataset.loadedAt = String(Date.now()); }
  tick();
  setInterval(tick, 1000);

  // Sicherheitsabfrage für Formulare mit data-confirm
  document.addEventListener("submit", function (ev) {
    var f = ev.target;
    var msg = f.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { ev.preventDefault(); return; }
    // Doppel-Absenden verhindern
    var btns = f.querySelectorAll("button[type=submit], button:not([type])");
    setTimeout(function () { btns.forEach(function (b) { b.disabled = true; }); }, 0);
  });

  // Storno-Formular ein-/ausklappen
  document.querySelectorAll("[data-toggle]").forEach(function (el) {
    el.addEventListener("click", function () {
      var t = document.getElementById(el.getAttribute("data-toggle"));
      if (t) { t.classList.toggle("hidden"); }
    });
  });

  // Felder nur für bestimmte Abwesenheitsarten anzeigen (z. B. Attest nur bei "Krank")
  document.querySelectorAll("[data-kind-select]").forEach(function (sel) {
    function sync() {
      sel.form.querySelectorAll("[data-only-kind]").forEach(function (el) {
        el.classList.toggle("hidden", el.getAttribute("data-only-kind") !== sel.value);
      });
    }
    sel.addEventListener("change", sync);
    sync();
  });

  // Seite nach 5 Minuten Inaktivität neu laden, damit Status aktuell bleibt
  var dash = document.getElementById("dashboard");
  if (dash) { setTimeout(function () { window.location.reload(); }, 5 * 60 * 1000); }
})();

// Fortschrittsbalken (Breite per data-width, da keine Inline-Styles erlaubt sind)
document.querySelectorAll("[data-width]").forEach(function (el) {
  var w = parseInt(el.getAttribute("data-width"), 10);
  if (!isNaN(w)) { el.style.width = Math.max(0, Math.min(100, w)) + "%"; }
});
