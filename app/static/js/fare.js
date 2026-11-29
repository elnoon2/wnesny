// The price BEFORE booking on a ride page ("Join this ride"). The server calculates it (POST /api/quotes, the same
// fare_service the request uses), and this script only shows it and keeps it current:
// - on load, when no valid price is shown yet;
// - when the pickup or drop-off changes (the map pickers fire "wn:pointchange"), after a short pause;
// - when the price expires (counted from the server's seconds_left, never the browser's clock).
// The request is never sent with a price the passenger has not seen: without a current quote the button fetches one
// first and asks to press again. If no price can be calculated, the message says why, with Retry and an explicit
// "Send without a price". Server text goes in with textContent only. Works without this script too (server flow).
(function () {
  "use strict";

  const form = document.querySelector("[data-fare-form]");
  if (!form) return;
  const q = function (sel) { return form.querySelector(sel); };
  const els = {
    quoteId: q("[data-quote-id]"), ready: q("[data-fare-ready]"), total: q("[data-fare-total]"),
    valid: q("[data-fare-valid]"), basis: q("[data-fare-basis]"), lines: q("[data-fare-lines]"),
    compare: q("[data-fare-compare]"), note: q("[data-fare-note]"), status: q("[data-fare-status]"),
    retry: q("[data-fare-retry]"), without: q("[data-fare-without]"), submit: q("[data-fare-submit]"),
  };
  const csrf = (q("input[name=csrf_token]") || {}).value || "";
  const canPriceRide = form.dataset.canPriceRide === "1";
  const DEBOUNCE_MS = 500;

  let quote = els.quoteId.value ? { id: els.quoteId.value, key: currentKey(), expiresAt: null } : null;
  let sequence = 0;            // only the newest answer counts when the points change quickly
  let expiryTimer = null, debounceTimer = null;
  let waitingForSecondPress = false;

  function value(id) { const el = document.getElementById(id); return el ? el.value.trim() : ""; }
  function point(name) {
    const lat = parseFloat(value(name + "_lat")), lng = parseFloat(value(name + "_lng"));
    return isNaN(lat) || isNaN(lng) ? null : [lat, lng];
  }
  function currentPoints() { return { pickup: point("pickup"), dropoff: point("dropoff") }; }
  function currentKey() { return JSON.stringify(currentPoints()); }
  function priceable(p) { return canPriceRide || Boolean(p.pickup && p.dropoff); }

  function setStatus(text) { els.status.textContent = text || ""; els.status.hidden = !text; }
  function setSubmit(text, disabled) { els.submit.textContent = text; els.submit.disabled = Boolean(disabled); }

  function clearQuote() {
    quote = null;
    els.quoteId.value = "";
    els.ready.hidden = true;
    window.clearTimeout(expiryTimer);
  }

  function row(label, amount) {
    const tr = document.createElement("tr");
    const a = document.createElement("td"); a.textContent = label;
    const b = document.createElement("td"); b.className = "text-end"; b.textContent = amount;
    tr.append(a, b);
    return tr;
  }

  function showQuote(data, key) {
    quote = { id: String(data.id), key: key, total: data.total_label };
    els.quoteId.value = data.id;
    els.total.textContent = data.total_label;
    els.valid.textContent = "valid for " + Math.max(1, Math.round(data.seconds_left / 60)) + " min";
    els.basis.textContent = data.basis || "";
    const rows = data.lines.map(function (l) { return row(l.label, l.amount); });
    if (data.peak) rows.push(row("Peak-hour multiplier", "x " + data.peak_multiplier));
    if (data.minimum_applied) rows.push(row("Minimum applies", data.minimum_label));
    els.lines.replaceChildren(...rows);
    els.compare.textContent = data.comparison.total_label;
    els.note.textContent = data.note || "";
    els.ready.hidden = false;
    els.without.hidden = true;
    setStatus(waitingForSecondPress ? "Check the price, then press the button again to send your request." : "");
    setSubmit("Request to join for " + data.total_label, false);
    window.clearTimeout(expiryTimer);
    expiryTimer = window.setTimeout(function () {
      clearQuote();
      setStatus("Your price expired. Updating it…");
      refresh();
    }, Math.max(1, data.seconds_left) * 1000);
  }

  function showProblem(message) {
    clearQuote();
    setStatus(message);
    els.without.hidden = false;           // an explicit choice, never automatic
    setSubmit("Try again to see the price", false);
  }

  async function refresh() {
    window.clearTimeout(debounceTimer);
    const points = currentPoints();
    const key = JSON.stringify(points);
    if (!priceable(points)) {
      clearQuote();
      els.without.hidden = true;
      setStatus("Choose both your pickup and drop-off to see the price.");
      setSubmit("Request to join", false);
      return;
    }
    const mine = ++sequence;
    clearQuote();
    setStatus("Calculating your contribution…");
    setSubmit("Calculating the price…", true);
    const body = { ride_id: form.dataset.rideId,
                   pickup_text: value("pickup_text"), dropoff_text: value("dropoff_text") };
    ["pickup", "dropoff"].forEach(function (name) {
      const p = points[name];
      if (p) { body[name + "_lat"] = p[0]; body[name + "_lng"] = p[1]; }
    });
    let response, data;
    try {
      response = await fetch(form.dataset.quoteUrl, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, "Accept": "application/json" },
        body: JSON.stringify(body),
      });
      data = await response.json().catch(function () { return null; });
    } catch (err) {
      if (mine === sequence) showProblem("You seem to be offline, so the price could not be calculated. Try again.");
      return;
    }
    if (mine !== sequence) return;                         // a newer request is on its way
    if (!response.ok || !data || !data.quote) {
      showProblem((data && data.error) || "The price could not be calculated right now. Try again.");
      return;
    }
    if (currentKey() !== key) { refresh(); return; }      // the points changed while we waited
    showQuote(data.quote, key);
  }

  form.addEventListener("wn:pointchange", function () {
    if (quote && quote.key === currentKey()) return;      // the picker re-announced the same point
    window.clearTimeout(debounceTimer);
    clearQuote();
    setStatus("Updating the price for your new points…");
    setSubmit("Calculating the price…", true);
    debounceTimer = window.setTimeout(refresh, DEBOUNCE_MS);
  });

  els.retry.addEventListener("click", function (event) {
    event.preventDefault();
    refresh();
  });

  form.addEventListener("submit", function (event) {
    if (event.submitter === els.without) return;          // explicit: send without a price
    const points = currentPoints();
    if (!priceable(points)) return;                       // no price possible: the server sends it as "unpriced"
    if (!quote || quote.key !== currentKey()) {           // never send a price the passenger has not seen
      event.preventDefault();
      waitingForSecondPress = true;
      refresh();
    }
  });

  window.addEventListener("pagehide", function () {
    window.clearTimeout(expiryTimer);
    window.clearTimeout(debounceTimer);
  });

  if (!quote && priceable(currentPoints()) && els.without.hidden) refresh();
  else if (quote) {
    // A price rendered by the server: refresh it when it expires (seconds_left comes from the server).
    const left = Math.max(1, parseInt(form.dataset.secondsLeft, 10) || 1);
    expiryTimer = window.setTimeout(function () { clearQuote(); setStatus("Your price expired. Updating it…"); refresh(); },
                                    left * 1000);
  }
})();
