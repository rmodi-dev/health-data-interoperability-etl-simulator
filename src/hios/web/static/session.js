/* Cross-tab sign-out. A page rendered in another tab is a snapshot: it cannot
   know the session ended until it asks the server again. Signing out records a
   marker in localStorage, which fires a storage event in every other tab of the
   same origin; those tabs reload and the server sends them to sign-in.
   Without storage access the marker is skipped and tabs update on next request. */
(function () {
  "use strict";
  var KEY = "hios-session-ended";
  var form = document.querySelector('form[action="/logout"]');
  if (form) {
    form.addEventListener("submit", function () {
      try {
        localStorage.setItem(KEY, String(Date.now()));
      } catch (e) {
        /* storage unavailable: other tabs update on their next request */
      }
    });
  }
  window.addEventListener("storage", function (e) {
    if (e.key === KEY && e.newValue) window.location.reload();
  });
})();
