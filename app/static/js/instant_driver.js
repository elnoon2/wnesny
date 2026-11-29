// "Drive now": go online, share the position, answer offers, carry the accepted passenger.
// All state comes from /api/instant/*; a reload restores it from /api/instant/driver/state.
// Text from the server is always set with textContent. Every timer and the geolocation watch stop on
// beforeunload/pagehide (instant_common.js) and when the driver goes offline.
(function () {
  "use strict";

  const W = window.WnInstant;
  const M = window.WnesnyMap;
  const cfg = W.readJson("instant-config");
  const root = document.getElementById("drive");
  if (!cfg || !root) return;

  const SEND_EVERY_MS = 5000;     // location tick (the server allows one update per 3 s)
  const MIN_GAP_MS = 3200;        // never two updates closer than this
  const KEEPALIVE_MS = 20000;     // resend an unchanged position after this long
  const POLL_MS = 3000;           // offers
  const STATE_MS = 5000;          // accepted ride (did the passenger cancel?)

  const api = W.createApi({ csrfToken: root.dataset.csrfToken, loginUrl: cfg.loginUrl });
  const $ = function (id) { return document.getElementById(id); };
  const els = {
    loading: $("loading"), done: $("state-done"), offline: $("state-offline"), online: $("state-online"),
    stale: $("state-stale"), offersBlock: $("offers-block"), offers: $("offers"), noOffers: $("no-offers"),
    accepted: $("accepted-block"), badge: $("drive-badge"), conn: $("conn"), signedOut: $("signed-out"),
    posStatus: $("pos-status"), form: $("online-form"), onlineBtn: $("online-btn"), onlineError: $("online-error"),
    accError: $("acc-error"),
  };

  let map = null, me = null, destMarker = null, routeLine = null;
  let position = null;            // {lat, lng}: what the server will get
  let mode = "none";              // "gps" | "manual" | "none"
  let placeholder = true;         // the starting point at the map centre, until the driver or GPS sets one
  let watchId = null;
  let lastSent = { at: 0, lat: null, lng: null };
  let pendingSend = null;
  let ride = null, accepted = null;
  const offers = new Map();       // request_id -> {el, countdown, layers}
  let acceptedLayers = [];
  let paySignature = null;        // simulated payments: re-render the section only when its state changes
  let tripView = null;            // the last trip (stage) drawn, so the map refits only when the stage changes
  let tripBusy = false;           // one trip action at a time

  // ---- small UI helpers ---------------------------------------------------------------------------

  function setNotice(wrapper, text) {
    wrapper.querySelector(".wn-notice > div").textContent = text || "";
    W.show(wrapper, Boolean(text));
  }
  function connection(ok) { W.show(els.conn, !ok); }
  function signedOut() {
    W.stopAll();
    stopWatch();
    W.show(els.signedOut, true);
    [els.offline, els.online, els.done, els.loading].forEach(function (el) { W.show(el, false); });
  }
  // One place that decides what an API failure means for the page.
  function handleError(err, quietRate) {
    if (!(err instanceof W.ApiError)) return "Something went wrong. Try again.";
    if (err.kind === "auth") { signedOut(); return null; }
    if (err.kind === "network") { connection(false); return null; }
    connection(true);
    if (err.kind === "rate" && quietRate) return null;
    return err.message;
  }
  function showOnly(section) {
    [els.loading, els.offline, els.online].forEach(function (el) { W.show(el, el === section); });
    if (section === els.offline) W.refreshPickers();
  }

  // ---- map and position -----------------------------------------------------------------------------

  function initMap() {
    const el = $("drive-map");
    if (!M || !el) return;
    map = M.baseMap(el);
    map.on("click", function (e) { setManual(e.latlng.lat, e.latlng.lng); });
  }

  function placeMe(lat, lng, recenter) {
    if (!map) return;
    if (!me) {
      me = M.markers.driver([lat, lng], { draggable: true, keyboard: true, title: "Your position (drag to move)",
                                          zIndexOffset: 1000 }).addTo(map);
      me.bindTooltip(M.label("You"));
      me.on("dragend", function () { const p = me.getLatLng(); setManual(p.lat, p.lng); });
    } else {
      W.glide(me, [lat, lng], 600);
    }
    if (recenter) map.setView([lat, lng], Math.max(map.getZoom(), 14));
  }

  function round5(x) { return Math.round(x * 1e5) / 1e5; }

  // heading/speed come from the browser's GPS only; the server decides whether they are reliable
  // (tracking_service.next_heading) and otherwise uses the movement between positions.
  function setPosition(lat, lng, source, recenter, heading, speed) {
    placeholder = false;
    position = { lat: round5(lat), lng: round5(lng),
                 heading: typeof heading === "number" && isFinite(heading) ? heading : null,
                 speed: typeof speed === "number" && isFinite(speed) ? speed : null };
    placeMe(position.lat, position.lng, recenter);
    els.posStatus.textContent = source === "gps"
      ? "Using your browser's location."
      : "Using the position you set on the map.";
  }

  function setManual(lat, lng) {
    stopWatch();
    mode = "manual";
    setPosition(lat, lng, "manual", false);
    if (ride) sendLocation(true);          // dragging while online sends at once (within the server limit)
  }

  function stopWatch() {
    if (watchId !== null && navigator.geolocation) navigator.geolocation.clearWatch(watchId);
    watchId = null;
  }
  W.onCleanup(stopWatch);

  function useGps(recenter) {
    if (!("geolocation" in navigator) || !window.isSecureContext) {
      els.posStatus.textContent = W.geolocationProblem(null);
      return;
    }
    els.posStatus.textContent = "Finding your location…";
    stopWatch();
    let first = true;
    watchId = navigator.geolocation.watchPosition(function (pos) {
      mode = "gps";
      setPosition(pos.coords.latitude, pos.coords.longitude, "gps", recenter && first, pos.coords.heading,
                  pos.coords.speed);
      first = false;
    }, function (err) {
      stopWatch();
      if (mode !== "manual") mode = "none";
      els.posStatus.textContent = W.geolocationProblem(err);
      if (!position && map) {               // offer the manual marker straight away
        const c = map.getCenter();
        setPosition(c.lat, c.lng, "manual", false);
        mode = "manual";
      }
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 });
  }

  // ---- location updates ---------------------------------------------------------------------------

  async function sendLocation(force) {
    if (!ride || !position) return;
    const now = Date.now();
    const moved = position.lat !== lastSent.lat || position.lng !== lastSent.lng;
    if (!force && !moved && now - lastSent.at < KEEPALIVE_MS) return;
    const wait = lastSent.at + MIN_GAP_MS - now;
    if (wait > 0) {                         // too soon for the server: send once the gap has passed
      if (!pendingSend) pendingSend = window.setTimeout(function () { pendingSend = null; sendLocation(true); }, wait);
      return;
    }
    const sent = { lat: position.lat, lng: position.lng, heading: position.heading, speed: position.speed };
    lastSent.at = now;                      // also counts on failure, so a 429 slows us down quietly
    try {
      await api(cfg.locationUrl, { method: "POST", body: sent });
      lastSent.lat = sent.lat; lastSent.lng = sent.lng;
      connection(true);
      W.show(els.stale, false);
    } catch (err) {
      if (err instanceof W.ApiError && err.kind === "rule") { refreshState(); return; }  // e.g. "You are not online."
      handleError(err, true);
    }
  }
  W.onCleanup(function () { window.clearTimeout(pendingSend); });

  const locationLoop = W.loop(function () { return sendLocation(false); }, SEND_EVERY_MS, { delayFirst: true });

  // ---- offers ---------------------------------------------------------------------------------------

  function removeOffer(id) {
    const offer = offers.get(id);
    if (!offer) return;
    offer.countdown.stop();
    offer.layers.forEach(function (l) { if (map) map.removeLayer(l); });
    offer.el.remove();
    offers.delete(id);
    W.show(els.noOffers, offers.size === 0);
  }
  function clearOffers() { Array.from(offers.keys()).forEach(removeOffer); }

  function pointLayers(points, who) {
    const layers = [];
    if (!map || !points) return layers;
    [["pickup", "Pickup"], ["dropoff", "Drop-off"]].forEach(function (pair) {
      const p = points[pair[0]];
      if (!p || typeof p.lat !== "number") return;
      const marker = M.markers[pair[0]]([p.lat, p.lng], { title: pair[1] }).addTo(map);
      marker.bindTooltip(M.label(pair[1] + (who ? " for " + who : "") + (p.label ? ": " + p.label : "")));
      layers.push(marker);
    });
    return layers;
  }

  function fitTo(layers) {
    if (!map) return;
    const pts = layers.map(function (l) { return l.getLatLng(); });
    if (me) pts.push(me.getLatLng());
    if (pts.length > 1) map.fitBounds(pts, { padding: [32, 32], maxZoom: 16 });
  }

  function buildOffer(data) {
    const el = W.clone("tpl-offer");
    // The passenger's card (name linked to their profile, rating, shared interests, bio, match). If an older
    // response has no card, the offer still works with just the name.
    el.querySelector("[data-name]").replaceChildren(W.personName(data.passenger, data.passenger_name, true));
    const badge = W.matchBadge(data.match, cfg.matchLowScore);
    if (badge) el.querySelector("[data-badge]").appendChild(badge);
    if (data.passenger || data.match) {
      el.querySelector("[data-person]").appendChild(W.personSummary(data.passenger, data.match));
      el.querySelector("[data-person-wrap]").hidden = false;
    }
    // The amount the passenger saw before asking: shown BEFORE Accept, and it never changes after.
    el.querySelector("[data-price]").textContent = W.priceText(data.price, true);
    const pts = data.points || {};
    el.querySelector("[data-route]").append(
      W.routeStrip(pts.pickup && pts.pickup.label, pts.dropoff && pts.dropoff.label));
    const countdown = W.countdown(cfg.offerTtl, function () { removeOffer(data.request_id); });
    el.querySelector("[data-countdown]").append(countdown.element);
    const accept = el.querySelector("[data-accept]");
    const decline = el.querySelector("[data-decline]");
    const error = el.querySelector("[data-error]");

    async function answer(url, onDone) {
      accept.disabled = decline.disabled = true;
      error.textContent = "";
      try {
        await api(W.urlFor(url, data.request_id), { method: "POST" });
        onDone();
      } catch (err) {
        const message = handleError(err, false);
        if (message) error.textContent = message;
        accept.disabled = decline.disabled = false;
      }
    }
    accept.addEventListener("click", function () {
      answer(cfg.acceptUrl, function () { clearOffers(); refreshState(); });
    });
    decline.addEventListener("click", function () {
      answer(cfg.rejectUrl, function () { removeOffer(data.request_id); });
    });

    const layers = pointLayers(pts, data.passenger_name);
    offers.set(data.request_id, { el: el, countdown: countdown, layers: layers });
    els.offers.append(el);
    fitTo(layers);
    return offers.get(data.request_id);
  }

  async function pollOffers() {
    if (!ride || accepted) return;
    try {
      const data = await api(cfg.incomingUrl);
      connection(true);
      const seen = new Set();
      (data.requests || []).forEach(function (item) {
        seen.add(item.request_id);
        const offer = offers.get(item.request_id) || buildOffer(item);
        offer.countdown.sync(item.seconds_left);   // re-sync with the server on every poll
      });
      Array.from(offers.keys()).forEach(function (id) { if (!seen.has(id)) removeOffer(id); });
      W.show(els.noOffers, offers.size === 0);
    } catch (err) {
      handleError(err, true);
    }
  }
  const offersLoop = W.loop(pollOffers, POLL_MS);
  const stateLoop = W.loop(function () { return refreshState(true); }, STATE_MS, { delayFirst: true });

  // ---- rendering state -----------------------------------------------------------------------------

  function drawRide(r) {
    if (!map) return;
    if (routeLine) { routeLine.remove(); routeLine = null; }
    if (destMarker) { destMarker.remove(); destMarker = null; }
    if (Array.isArray(r.route) && r.route.length > 1) routeLine = M.drawRoute(map, r.route);
    if (r.destination_point) {
      destMarker = M.markers.stop([r.destination_point.lat, r.destination_point.lng], { title: "Destination" }).addTo(map);
      destMarker.bindTooltip(M.label("Destination: " + r.destination));
    }
  }

  // Simulated payments for the accepted passenger: the amount, the status and, for cash, "Confirm cash received".
  function renderPayment(payment) {
    const signature = W.paymentSignature(payment);
    if (signature === paySignature) return;
    paySignature = signature;
    $("acc-pay").replaceChildren(...(payment ? [W.paymentBox(payment, {
      role: "driver", api: api,
      onChange: function (next) { paySignature = null; renderPayment(next); },
      onError: function (err) { return handleError(err); },
    })] : []));
  }

  function renderAccepted(a) {
    acceptedLayers.forEach(function (l) { if (map) map.removeLayer(l); });
    acceptedLayers = [];
    W.show(els.accepted, Boolean(a));
    W.show(els.offersBlock, !a);
    if (!a) return;
    $("acc-name").replaceChildren(W.personName(a.passenger, a.passenger_name, true));
    const badge = W.matchBadge(a.match, cfg.matchLowScore);
    $("acc-badge").replaceChildren(...(badge ? [badge] : []));
    $("acc-person").replaceChildren(...(a.passenger || a.match ? [W.personSummary(a.passenger, a.match)] : []));
    renderPayment(a.payment || null);
    $("acc-price").textContent = W.priceText(a.price, true);
    const pts = a.points || {};
    $("acc-route").replaceChildren(W.routeStrip(pts.pickup && pts.pickup.label, pts.dropoff && pts.dropoff.label));
    $("acc-chat").href = a.chat_url;
    if (ride) $("acc-trip").href = W.urlFor(cfg.rideUrl, ride.id);
    $("online-hint").textContent = "You have a passenger. Follow the steps below, one at a time.";
    const stageChanged = !tripView || !a.trip || tripView.stage !== a.trip.stage;
    renderTrip(a.trip, a);
    // Before pickup the map shows you and the pickup; once the passenger is in, you and the drop-off.
    const started = a.trip && a.trip.stage === "started";
    acceptedLayers = pointLayers(started ? { dropoff: pts.dropoff } : { pickup: pts.pickup, dropoff: pts.dropoff }, null);
    if (stageChanged) fitTo(started ? acceptedLayers : acceptedLayers.slice(0, 1));
  }

  // ---- the trip, Uber style: one step and one button at a time (rules in trip_service) --------------

  const TRIP_TEXT = {
    none: ["Go and pick up {name}", "Tap the button when you set off. {name} sees you coming on the map."],
    en_route: ["On your way to {name}", "Drive to the pickup point. Tap the button when you are there."],
    arrived: ["Waiting for {name} at the pickup", "When {name} is in the car, ask for their 4-digit PIN and type it here."],
    started: ["On the trip to {dropoff}", "Drive to the drop-off. Tap the button when you have arrived."],
  };

  function renderTrip(trip, a) {
    const panel = $("acc-trip-panel");
    W.show(panel, Boolean(trip));
    tripView = trip;
    if (!trip) return;
    const steps = trip.steps.map(function (step) {
      const li = document.createElement("li");
      li.className = "wn-step" + (step.done ? " wn-step--done" : "");
      li.textContent = step.label;
      if (step.key === trip.next_stage) li.setAttribute("aria-current", "step");
      return li;
    });
    $("acc-steps").replaceChildren(...steps);
    const name = a.passenger_name || "your passenger";
    const dropoff = (a.points && a.points.dropoff && a.points.dropoff.label) || "the drop-off";
    const text = TRIP_TEXT[trip.stage || "none"] || ["", ""];
    const fill = function (s) { return s.replace(/\{name\}/g, name).replace(/\{dropoff\}/g, dropoff); };
    $("acc-stage").textContent = fill(text[0]);
    $("acc-stage-hint").textContent = fill(text[1]);
    const next = $("trip-next"), form = $("trip-start-form");
    W.show(next, Boolean(trip.next_stage) && !trip.needs_pin);
    W.show(form, Boolean(trip.needs_pin) && !trip.pin_locked);
    if (trip.next_stage && !trip.needs_pin) {
      next.textContent = trip.next_label;
      next.dataset.stage = trip.next_stage;
    }
    if (trip.needs_pin) {
      $("trip-pin-help").textContent = trip.pin_attempts_left + " attempt" + (trip.pin_attempts_left === 1 ? "" : "s") + " left.";
    }
    if (trip.pin_locked) {
      $("acc-stage-hint").textContent = "Too many wrong PINs. Ask " + name + " to make a new PIN on their screen.";
    }
  }

  const TRIP_PATHS = { en_route: "/en-route", arrived: "/arrived", started: "/start", completed: "/complete" };

  async function tripAction(stage, body) {
    if (!ride || tripBusy) return;
    const rideId = ride.id;
    tripBusy = true;
    $("trip-next").disabled = true;
    $("trip-start-btn").disabled = true;
    setNotice(els.accError, "");
    try {
      const url = W.urlFor(cfg.tripUrl, rideId).replace(/\/$/, "") + TRIP_PATHS[stage];
      await api(url, { method: "POST", body: body || {} });
      if (stage === "completed") {             // the instant ride ends with the trip: show "done" and the review
        goOfflineUi();
        $("done-review").href = W.urlFor(cfg.reviewUrl, rideId);
        W.show(els.done, true);
        return;
      }
      if (stage === "started") $("trip-pin").value = "";
      await refreshState(true);
    } catch (err) {
      const message = handleError(err, false);
      if (message) setNotice(els.accError, message);
      await refreshState(true);
    } finally {
      tripBusy = false;
      $("trip-next").disabled = false;
      $("trip-start-btn").disabled = false;
    }
  }

  function goOnlineUi(state) {
    const firstTime = !ride || ride.id !== state.ride.id;
    ride = state.ride;
    accepted = state.accepted;
    W.setBadge(els.badge, "online");
    showOnly(els.online);
    W.show(els.done, false);
    $("online-dest").textContent = ride.destination;
    if (!accepted) $("online-hint").textContent = "Keep this page open. New requests appear here.";
    if (firstTime) {
      drawRide(ride);
      if (ride.position && (placeholder || mode !== "gps")) {
        setPosition(ride.position.lat, ride.position.lng, "manual", true);   // where the server last saw us
        lastSent = { at: 0, lat: ride.position.lat, lng: ride.position.lng };
      }
    }
    renderAccepted(accepted);
    if (!ride.fresh && !locationLoop.active) {      // stale position: ask before resuming
      // Riders cannot be matched with a stale position, so do not claim "Online" until the driver resumes.
      W.setBadge(els.badge, "offline");
      W.show(els.stale, true);
      return;
    }
    W.show(els.stale, false);
    startLoops();
  }

  function startLoops() {
    locationLoop.start();
    if (accepted) { offersLoop.stop(); clearOffers(); stateLoop.start(); }
    else { stateLoop.stop(); offersLoop.start(); }
    if (mode === "gps" && watchId === null) useGps(false);
  }

  function stopLoops() {
    locationLoop.stop(); offersLoop.stop(); stateLoop.stop();
    window.clearTimeout(pendingSend); pendingSend = null;
  }

  function goOfflineUi() {
    stopLoops();
    clearOffers();
    renderAccepted(null);
    if (routeLine) { routeLine.remove(); routeLine = null; }
    if (destMarker) { destMarker.remove(); destMarker = null; }
    ride = null; accepted = null;
    W.setBadge(els.badge, "offline");
    showOnly(els.offline);
  }

  async function refreshState(background) {
    try {
      const state = await api(cfg.stateUrl);
      connection(true);
      if (state.ride) {
        const passengerLeft = background && accepted && !state.accepted;
        goOnlineUi(state);
        if (passengerLeft) $("online-hint").textContent = "Your passenger cancelled the ride. You are still online.";
      } else {
        goOfflineUi();
      }
    } catch (err) {
      handleError(err, true);
      if (!background && !ride) {
        // First load failed for a network reason: keep trying quietly.
        if (err instanceof W.ApiError && err.kind === "network") window.setTimeout(refreshState, POLL_MS);
      }
    }
  }

  // ---- actions --------------------------------------------------------------------------------------

  els.form.addEventListener("submit", async function (event) {
    event.preventDefault();
    setNotice(els.onlineError, "");
    const destText = $("dest_text").value.trim();
    const lat = $("dest_lat").value, lng = $("dest_lng").value;
    if (!destText) { setNotice(els.onlineError, "Type your destination, then choose it on the map."); return; }
    if (!lat || !lng) { setNotice(els.onlineError, "Choose your destination on the map: search for it or click the map."); return; }
    // The starting marker sits at the map centre (Cairo by default) only as a placeholder. Going online there would
    // put the driver somewhere they are not, and nearby riders would get "No drivers": ask for a real position.
    if (!position || placeholder) {
      setNotice(els.onlineError, "Set where you are first: use your location, or drag the amber marker (or click the map) to your position.");
      return;
    }
    els.onlineBtn.disabled = true;
    try {
      await api(cfg.onlineUrl, { method: "POST", body: {
        dest_text: destText, dest_lat: lat, dest_lng: lng, current_lat: position.lat, current_lng: position.lng } });
      lastSent = { at: Date.now(), lat: position.lat, lng: position.lng };
      await refreshState();
    } catch (err) {
      const message = handleError(err, false);
      if (message) setNotice(els.onlineError, message);
      else if (err.kind === "network") setNotice(els.onlineError, "You seem to be offline. Check your connection and try again.");
    } finally {
      els.onlineBtn.disabled = false;
    }
  });

  $("offline-btn").addEventListener("click", async function () {
    const question = accepted
      ? "Go offline? Your passenger will be told that the ride is cancelled."
      : "Go offline? You will stop receiving requests.";
    if (!window.confirm(question)) return;
    this.disabled = true;
    try {
      await api(cfg.offlineUrl, { method: "POST" });
      goOfflineUi();
    } catch (err) {
      const message = handleError(err, false);
      if (message === "You are not online.") goOfflineUi();
      else if (message) window.alert(message);
    } finally {
      this.disabled = false;
    }
  });

  $("resume-btn").addEventListener("click", function () {
    W.show(els.stale, false);
    W.setBadge(els.badge, "online");
    startLoops();
    sendLocation(true);
  });

  $("trip-next").addEventListener("click", function () {
    const stage = this.dataset.stage;
    if (stage === "completed" && !window.confirm("Complete this ride? Do this when you have dropped off your passenger.")) return;
    tripAction(stage);
  });

  $("trip-start-form").addEventListener("submit", function (event) {
    event.preventDefault();
    const pin = $("trip-pin").value.replace(/\s+/g, "");
    if (!/^[0-9]{4}$/.test(pin)) { setNotice(els.accError, "Type the passenger's 4-digit PIN."); return; }
    tripAction("started", { pin: pin });
  });

  $("use-gps").addEventListener("click", function () { useGps(true); });

  // ---- start ---------------------------------------------------------------------------------------------

  try { initMap(); } catch (err) { map = null; }
  if (map) {
    // A manual starting point at the map centre, so the page works with no GPS at all.
    const c = map.getCenter();
    setPosition(c.lat, c.lng, "manual", false);
    placeholder = true;
    mode = "manual";
    els.posStatus.textContent = "Drag the amber marker to where you are, or use your location.";
    if ("geolocation" in navigator && window.isSecureContext) useGps(true);
    else els.posStatus.textContent = W.geolocationProblem(null);
  }
  refreshState();
})();
