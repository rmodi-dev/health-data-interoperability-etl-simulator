/* Theme toggle: system preference by default, explicit choice persisted.
   The inline head script applies the stored theme before first paint;
   this deferred script wires the button and reveals it (progressive
   enhancement: without JS the system theme still applies). */
(function () {
  "use strict";
  var root = document.documentElement;
  var btn = document.getElementById("theme-toggle");
  if (!btn) return;
  var mq = window.matchMedia("(prefers-color-scheme: dark)");

  function effective() {
    var t = root.dataset.theme;
    if (t === "light" || t === "dark") return t;
    return mq.matches ? "dark" : "light";
  }

  function paint() {
    var dark = effective() === "dark";
    btn.setAttribute("aria-pressed", String(dark));
    btn.textContent = dark ? "Light mode" : "Dark mode";
    btn.title = dark ? "Switch to the light theme" : "Switch to the dark theme";
  }

  btn.addEventListener("click", function () {
    var next = effective() === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try {
      localStorage.setItem("hios-theme", next);
    } catch (e) {
      /* storage unavailable: choice lasts for this page view only */
    }
    paint();
  });

  if (mq.addEventListener) mq.addEventListener("change", paint);
  paint();
  btn.hidden = false;
})();
