// "Ride now": choose pickup and drop-off, request, wait for a driver, follow the driver live.
// The screen is rendered ONLY from the server's state (/api/instant/requests/<id>/status); a reload restores
// it from /api/instant/passenger/state. Server text always goes in with textContent. Polling pauses while the
// tab is hidden, stops on a final state, and every timer stops on beforeunload/pagehide.
(function () {
  "use strict";

  const W = window.WnInstant;
  const M = window.WnesnyMap;
  const cfg = W.readJson("instant-config");
  const root = document.getElementById("ride");
  if (!cfg || !root) return;

  const POLL_MS = 3000;
  const api = W.createApi({ csrfToken: root.dataset.csrfToken, loginUrl: cfg.loginUrl });
  const $ = function (id) { return document.getElementById(id); };
  const sections = ["loading", "state-form", "state-waiting", "state-live", "end-no-driver", "end-cancelled", "end-completed"]
    .map($);

  let requestId = null;           // the current step of the search (changes when the server tries another driver)
  let points = null;              // {pickup: {label, lat, lng}, dropoff: {...}}: the passenger's own points
  let lastState = null;
  let liveMap = null, driverMarker = null, pointMarkers = [], tracker = null;
  // The instant-ride fare shown BEFORE requesting: {id, key, total} for the current points, or null.
  let fare = null, fareSequence = 0, fareTimer = null, fareExpiry = null, secondPress = false;
  let ageBase = null, ageTimer = null;
  let anotherDriverTimer = null;
  let paySignature = null;        // simulated payments: re-render the section only when its state changes

  const waitCountdown = W.countdown(cfg.offerTtl, function () {
    $("wait-title").textContent = "Trying another driver…";
    poller.runNow();
  });
  $("wait-countdown").append(waitCountdown.element);

  // ---- helpers ---------------------------------------------------------------------------------------

  // Simulated payments in the live sheet (status.payment). No payment key, no section (older servers still work).
  function renderPayment(payment, slotId) {
    const slot = $(slotId || "live-pay");
    const signature = W.paymentSignature(payment);
    if (signature === paySignature) return;
    paySignature = signature;
    slot.replaceChildren(...(payment ? [W.paymentBox(payment, {
      role: "passenger", api: api,
      onChange: function (next) { paySignature = null; renderPayment(next, slotId); },
      onSync: function (next) { paySignature = W.paymentSignature(next); },
      onError: handleError,
    })] : []));
  }

  // ---- the trip, Uber style: what is happening now, and the PIN until the ride starts -----------------

  const TRIP_TEXT = {
    none: ["{name} accepted your ride", "They will set off to your pickup in a moment. Keep this page open."],
    en_route: ["{name} is on the way to your pickup", "Follow the car on the map. Be at the pickup point when it arrives."],
    arrived: ["{name} has arrived at your pickup", "Get in, then tell {name} your PIN to start the ride."],
    started: ["On your way to {dropoff}", "Enjoy the ride. You can pay and rate your driver when you arrive."],
  };

  function renderTrip(trip, status) {
    W.show($("live-trip"), Boolean(trip));
    if (!trip) return;
    $("live-steps").replaceChildren(...trip.steps.map(function (step) {
      const li = document.createElement("li");
      li.className = "wn-step" + (step.done ? " wn-step--done" : "");
      li.textContent = step.label;
      return li;
    }));
    const name = status.driver_name || "Your driver";
    const dropoff = (points && points.dropoff && points.dropoff.label) || "your drop-off";
    const text = TRIP_TEXT[trip.stage || "none"] || ["", ""];
    const fill = function (s) { return s.replace(/\{name\}/g, name).replace(/\{dropoff\}/g, dropoff); };
    $("live-stage").textContent = fill(text[0]);
    $("live-stage-hint").textContent = fill(text[1]);
    W.show($("live-pin"), Boolean(trip.pin));
    $("live-pin-code").textContent = trip.pin || "";
    if (trip.pin) $("live-pin-code").setAttribute("aria-label", "PIN " + trip.pin.split("").join(" "));
    // Once the ride has started it can't be cancelled any more (trip_service.check_can_withdraw).
    W.show($("cancel-ride"), trip.stage !== "started");
  }

  function setNotice(wrapper, text) {
    wrapper.querySelector(".wn-notice > div").textContent = text || "";
    W.show(wrapper, Boolean(text));
  }
  function showSection(id) {
    sections.forEach(function (el) { W.show(el, el.id === id); });
    if (id === "state-form") W.refreshPickers();
  }
  function connection(ok) { W.show($("conn"), !ok); }
  function stopTimers() {
    poller.stop();
    waitCountdown.stop();
    window.clearInterval(ageTimer); ageTimer = null;
    window.clearTimeout(anotherDriverTimer); anotherDriverTimer = null;
    if (tracker) tracker.stop();
  }
  W.onCleanup(stopTimers);

  function signedOut() {
    W.stopAll();
    sections.forEach(function (el) { W.show(el, false); });
    W.show($("signed-out"), true);
  }
  function handleError(err) {
    if (!(err instanceof W.ApiError)) return "Something went wrong. Try again.";
    if (err.kind === "auth") { signedOut(); return null; }
    if (err.kind === "network") { connection(false); return null; }
    connection(true);
    return err.message;
  }

  // ---- live map ----------------------------------------------------------------------------------------

  function sheetPadding() {
    // Keep the markers clear of the sheet: it floats bottom-left on desktop and overlaps the map's foot on phones.
    const sheet = $("live-sheet").getBoundingClientRect();
    const wide = window.matchMedia("(min-width: 992px)").matches;
    return wide ? { paddingTopLeft: [sheet.width + 48, 40], paddingBottomRight: [40, 40] }
                : { paddingTopLeft: [32, 32], paddingBottomRight: [32, 48] };
  }

  function ensureLiveMap() {
    if (liveMap || !M) return;
    liveMap = M.baseMap($("live-map"));
    liveMap.zoomControl.setPosition("topright");   // the sheet sits on the left on desktop
    if (window.WnTracking) {
      tracker = window.WnTracking.create(liveMap, { etaText: $("live-eta-text"), etaBox: $("live-eta"),
                                                    updated: $("live-updated"), padding: sheetPadding });
    }
  }

  // withPickup=false when the tracker draws the agreed pickup itself.
  function drawPoints(withPickup) {
    pointMarkers.forEach(function (m) { m.remove(); });
    pointMarkers = [];
    if (!liveMap || !points) return;
    [["pickup", "Pickup"], ["dropoff", "Drop-off"]].filter(function (pair) {
      return withPickup || pair[0] !== "pickup";
    }).forEach(function (pair) {
      const p = points[pair[0]];
      if (!p || typeof p.lat !== "number") return;
      const marker = M.markers[pair[0]]([p.lat, p.lng], { title: pair[1] }).addTo(liveMap);
      marker.bindTooltip(M.label(pair[1] + (p.label ? ": " + p.label : "")));
      pointMarkers.push(marker);
    });
  }

  function fitLive() {
    const pts = pointMarkers.map(function (m) { return m.getLatLng(); });
    if (driverMarker) pts.push(driverMarker.getLatLng());
    const padding = sheetPadding();
    if (pts.length > 1) liveMap.fitBounds(pts, Object.assign({ maxZoom: 16 }, padding));
    else if (pts.length === 1) liveMap.setView(pts[0], 15);
  }

  function updateAge() {
    if (ageBase === null) return;
    const seconds = ageBase.seconds + Math.round((performance.now() - ageBase.at) / 1000);
    $("live-updated").textContent = W.agoText(seconds);
  }

  function routeFor(p) {
    return W.routeStrip(p && p.pickup && p.pickup.label, p && p.dropoff && p.dropoff.label);
  }

  // ---- render from the server's state only ---------------------------------------------------------------

  function render(status) {
    const previous = lastState;
    lastState = status;
    const changedRequest = requestId !== null && status.request_id !== requestId;
    requestId = status.request_id;

    W.show($("match-note-box"), status.state === "waiting" || status.state === "accepted");

    if (status.state === "waiting") {
      showSection("state-waiting");
      if (changedRequest || !$("wait-person").firstChild) {   // a new driver: show their card and the match
        const badge = W.matchBadge(status.match, cfg.matchLowScore);
        $("wait-badge").replaceChildren(...(badge ? [badge] : []));
        $("wait-person").replaceChildren(...(status.driver || status.match
          ? [W.personSummary(status.driver, status.match)] : []));
        W.show($("wait-about"), Boolean(status.driver || status.match));
      }
      if (changedRequest) {                       // the server moved on to the next driver
        $("wait-title").textContent = "Trying another driver…";
        window.clearTimeout(anotherDriverTimer);
        anotherDriverTimer = window.setTimeout(function () {
          anotherDriverTimer = null;
          $("wait-title").textContent = "Asking " + status.driver_name + "…";
        }, 1500);
      } else if (!anotherDriverTimer) {
        $("wait-title").textContent = "Asking " + status.driver_name + "…";
      }
      if (!$("wait-route").firstChild || changedRequest) $("wait-route").replaceChildren(routeFor(points));
      $("wait-price").textContent = W.priceText(status.price, false);   // the amount every driver is shown
      waitCountdown.sync(status.seconds_left);
      poller.start();
      return;
    }
    waitCountdown.stop();

    if (status.state === "accepted") {
      const first = !previous || previous.state !== "accepted";
      showSection("state-live");
      if (first || !$("live-name").firstChild) {
        $("live-name").replaceChildren(W.personName(status.driver, status.driver_name, true));
        const badge = W.matchBadge(status.match, cfg.matchLowScore);
        $("live-badge").replaceChildren(...(badge ? [badge] : []));
        $("live-person").replaceChildren(...(status.driver || status.match
          ? [W.personSummary(status.driver, status.match)] : []));
      }
      $("live-chat").href = W.urlFor(cfg.chatUrl, status.request_id);
      renderTrip(status.trip || null, status);
      renderPayment(status.payment || null);
      $("live-price").textContent = W.priceText(status.price, false);
      if (first) $("live-route").replaceChildren(routeFor(points));
      ensureLiveMap();
      if (liveMap && tracker && status.tracking) {
        // Car with direction, the road to the pickup and the arrival card (live_tracking.js; driver -> pickup).
        liveMap.invalidateSize();
        if (first) drawPoints(false);
        tracker.update(status.tracking);
        poller.start();
        return;
      }
      if (liveMap) {                              // an older server without "tracking": the plain car marker
        liveMap.invalidateSize();
        if (first) drawPoints(true);
        const loc = status.driver_location;
        if (loc && typeof loc.lat === "number") {
          if (!driverMarker) {
            driverMarker = M.markers.driver([loc.lat, loc.lng], { title: "Your driver", zIndexOffset: 1000 }).addTo(liveMap);
            driverMarker.bindTooltip(M.label(status.driver_name));
          } else {
            W.glide(driverMarker, [loc.lat, loc.lng], 900);   // jumps instead when reduced motion is preferred
          }
        }
        if (first) fitLive();
      }
      ageBase = status.location_age_s === null || status.location_age_s === undefined
        ? null : { seconds: status.location_age_s, at: performance.now() };
      updateAge();
      if (!ageTimer) ageTimer = window.setInterval(updateAge, 1000);
      poller.start();
      return;
    }

    // Final states: stop everything.
    stopTimers();
    if (status.state === "completed") {
      $("review-link").href = W.urlFor(cfg.reviewUrl, status.ride_id);
      paySignature = null;
      renderPayment(status.payment || null, "done-pay");
      showSection("end-completed");
    } else if (status.state === "no_driver") {
      showSection("end-no-driver");
    } else {
      showSection("end-cancelled");
    }
  }

  async function pollStatus() {
    if (requestId === null) return;
    try {
      const status = await api(W.urlFor(cfg.statusUrl, requestId));
      connection(true);
      render(status);
    } catch (err) {
      const message = handleError(err);
      if (message) { stopTimers(); showForm(message, "error"); }
    }
  }
  const poller = W.loop(pollStatus, POLL_MS, { pauseWhenHidden: true, delayFirst: true });

  function showForm(message, kind) {
    stopTimers();
    requestId = null; lastState = null;
    if (driverMarker) { driverMarker.remove(); driverMarker = null; }
    if (tracker) tracker.clear();
    showSection("state-form");
    secondPress = false;
    refreshFareSoon(0);
    W.show($("match-note-box"), false);
    setNotice($("form-info"), kind === "info" ? message : "");
    setNotice($("request-error"), kind === "error" ? message : "");
  }

  // ---- requesting -----------------------------------------------------------------------------------------

  function readPoints() {
    const pick = { label: $("pickup_text").value.trim(), lat: parseFloat($("pickup_lat").value), lng: parseFloat($("pickup_lng").value) };
    const drop = { label: $("dropoff_text").value.trim(), lat: parseFloat($("dropoff_lat").value), lng: parseFloat($("dropoff_lng").value) };
    if (isNaN(pick.lat) || isNaN(pick.lng)) return "Choose your pickup point: use your location, search for it, or click the map.";
    if (isNaN(drop.lat) || isNaN(drop.lng)) return "Choose your drop-off point: search for it or click the map.";
    return { pickup: pick, dropoff: drop };
  }

  // ---- the fare before requesting (server: POST /api/quotes, mode "instant") -----------------------------------

  function pointsKey() {
    return JSON.stringify(["pickup_lat", "pickup_lng", "dropoff_lat", "dropoff_lng"].map(function (id) { return $(id).value; }));
  }
  function fareStatus(text) { $("instant-fare-status").textContent = text || ""; W.show($("instant-fare-status"), Boolean(text)); }
  function setRequestLabel(text, disabled) { $("request-btn-text").textContent = text; $("request-btn").disabled = Boolean(disabled); }
  function clearFare() {
    fare = null;
    window.clearTimeout(fareExpiry);
    W.show($("instant-fare-ready"), false);
    W.show($("instant-fare-basis"), false);
  }
  function refreshFareSoon(ms) {
    window.clearTimeout(fareTimer);
    fareTimer = window.setTimeout(refreshFare, ms);
  }

  async function refreshFare() {
    const p = readPoints();
    clearFare();
    W.show($("instant-without"), false);
    W.show($("instant-fare-retry"), false);
    if (typeof p === "string") { fareStatus("Choose your pickup and drop-off to see the fare."); setRequestLabel("Request ride", false); return; }
    const mine = ++fareSequence;
    const key = pointsKey();
    fareStatus("Calculating the fare…");
    setRequestLabel("Calculating the fare…", true);
    try {
      const data = await api(cfg.quoteUrl, { method: "POST", body: { mode: "instant",
        pickup_text: p.pickup.label, pickup_lat: p.pickup.lat, pickup_lng: p.pickup.lng,
        dropoff_text: p.dropoff.label, dropoff_lat: p.dropoff.lat, dropoff_lng: p.dropoff.lng } });
      if (mine !== fareSequence) return;
      if (pointsKey() !== key) { refreshFareSoon(0); return; }
      const q = data.quote;
      fare = { id: q.id, key: key, total: q.total_label };
      $("instant-fare-total").textContent = q.total_label;
      $("instant-fare-valid").textContent = "valid for " + Math.max(1, Math.round(q.seconds_left / 60)) + " min";
      $("instant-fare-basis").textContent = q.basis + (q.peak ? " Peak-hour price." : "");
      W.show($("instant-fare-ready"), true);
      W.show($("instant-fare-basis"), true);
      fareStatus(secondPress ? "Check the fare, then press the button again to request your ride." : "");
      setRequestLabel("Request ride for " + q.total_label, false);
      fareExpiry = window.setTimeout(function () { fareStatus("The fare expired. Updating it…"); refreshFare(); },
                                     Math.max(1, q.seconds_left) * 1000);
    } catch (err) {
      if (mine !== fareSequence) return;
      const message = handleError(err);
      fareStatus(message || "The fare could not be calculated right now.");
      W.show($("instant-fare-retry"), true);
      W.show($("instant-without"), true);       // an explicit choice, never automatic
      setRequestLabel("Request ride", false);
    }
  }

  $("request-form").addEventListener("wn:pointchange", function () {
    if (fare && fare.key === pointsKey()) return;
    clearFare();
    fareStatus("Updating the fare for your new points…");
    setRequestLabel("Calculating the fare…", true);
    refreshFareSoon(500);
  });
  $("instant-fare-retry").addEventListener("click", function () { refreshFare(); });
  $("instant-without").addEventListener("click", function () {
    const p = readPoints();
    if (typeof p === "string") { setNotice($("request-error"), p); return; }
    sendRequest(p, true);
  });
  W.onCleanup(function () { window.clearTimeout(fareTimer); window.clearTimeout(fareExpiry); });

  async function sendRequest(p, withoutPrice) {
    const button = $("request-btn");
    button.disabled = true;
    setNotice($("request-error"), "");
    try {
      const body = {
        pickup_text: p.pickup.label, pickup_lat: p.pickup.lat, pickup_lng: p.pickup.lng,
        dropoff_text: p.dropoff.label, dropoff_lat: p.dropoff.lat, dropoff_lng: p.dropoff.lng };
      if (withoutPrice) body.without_price = "1"; else body.quote_id = fare.id;
      const status = await api(cfg.requestUrl, { method: "POST", body: body });
      clearFare();
      points = p;
      requestId = null; lastState = null;
      connection(true);
      $("wait-route").replaceChildren();
      $("wait-person").replaceChildren();
      $("live-name").replaceChildren();
      render(status);
    } catch (err) {
      const message = handleError(err);
      showForm(message || (err.kind === "network" ? "You seem to be offline. Check your connection and try again." : ""), "error");
    } finally {
      button.disabled = false;
    }
  }

  $("request-form").addEventListener("submit", function (event) {
    event.preventDefault();
    const p = readPoints();
    if (typeof p === "string") { setNotice($("request-error"), p); return; }
    if (!fare || fare.key !== pointsKey()) {      // never request at a fare the passenger has not seen
      secondPress = true;
      refreshFare();
      return;
    }
    sendRequest(p, false);
  });

  $("try-again").addEventListener("click", function () { showForm("", "info"); });   // shows the fare again first
  $("again-cancelled").addEventListener("click", function () { showForm("", "info"); });
  $("again-completed").addEventListener("click", function () { showForm("", "info"); });

  async function cancel(question, message) {
    if (requestId === null || !window.confirm(question)) return;
    try {
      await api(W.urlFor(cfg.cancelUrl, requestId), { method: "POST" });
      showForm(message, "info");
    } catch (err) {
      const text = handleError(err);
      if (text) window.alert(text);
    }
  }
  $("cancel-request").addEventListener("click", function () {
    cancel("Cancel your ride request?", "Your request was cancelled.");
  });
  $("cancel-ride").addEventListener("click", function () {
    cancel("Cancel this ride? Your driver will be told.", "You cancelled the ride.");
  });

  $("use-location").addEventListener("click", function () {
    const status = $("loc-status");
    const instead = "choose your pickup on the map";
    if (!("geolocation" in navigator) || !window.isSecureContext) { status.textContent = W.geolocationProblem(null, instead); return; }
    status.textContent = "Finding your location…";
    navigator.geolocation.getCurrentPosition(function (pos) {
      status.textContent = "Pickup set to your location. Move the marker to a public meeting point nearby.";
      W.setPickerPoint("pickup_text", pos.coords.latitude, pos.coords.longitude);
    }, function (err) {
      status.textContent = W.geolocationProblem(err, instead);
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
  });

  // ---- start: restore the screen after a reload -------------------------------------------------------------

  async function restore() {
    try {
      const data = await api(cfg.stateUrl);
      connection(true);
      if (!data.request) { showForm("", "info"); return; }
      points = data.request.points;
      render(data.request.status);
    } catch (err) {
      const message = handleError(err);
      if (err instanceof W.ApiError && err.kind === "network") window.setTimeout(restore, POLL_MS);
      else if (message) showForm(message, "error");
    }
  }
  restore();
})();
