// The ride page's trip section updates itself: when the trip moves to another stage (the driver set off, arrived,
// started or completed the ride), the page reloads at #trip so both people always see the current step and action.
// Polls /rides/<id>/trip every 5 s while the page is visible; stops on its own when the trip is over.
(function () {
  "use strict";

  const section = document.getElementById("trip");
  if (!section || !section.dataset.tripUrl) return;
  const POLL_MS = 5000;
  const shown = section.dataset.stage || "";
  let timer = null;

  function busy() {
    // Never reload under someone typing the PIN.
    const active = document.activeElement;
    return Boolean(active && active.id === "pin" && active.value);
  }

  async function check() {
    if (document.hidden) return;
    try {
      const response = await fetch(section.dataset.tripUrl, { headers: { Accept: "application/json" }, credentials: "same-origin" });
      if (!response.ok) return;
      const data = await response.json();
      const trip = data && data.trip;
      const now = trip ? (trip.stage || "") : "gone";
      if (now !== shown && !busy()) {
        window.clearInterval(timer);
        window.location.hash = "trip";
        window.location.reload();
      }
    } catch (err) { /* offline for a moment: try again on the next tick */ }
  }

  timer = window.setInterval(check, POLL_MS);
  window.addEventListener("pagehide", function () { window.clearInterval(timer); });
})();
