// Live pickup tracking for the ACCEPTED passenger (server: tracking_service.tracking_view).
// Shared by the "Ride now" screen (instant_passenger.js passes status.tracking) and the scheduled ride page (this
// file also polls /api/rides/<id>/tracking there). Draws:
// - the car at the driver's latest position, gliding to new positions, with a wedge showing the direction of travel
//   (the server keeps the last direction when the car stands still), greyed when the position is stale;
// - a separate pin at the agreed pickup;
// - the road route from the car to the pickup (OSRM) and a card such as "Driver arriving in about 3 min, 1.2 km
//   away." The ETA is driver -> pickup only, never the passenger's own trip.
// The server refreshes the route at a bounded interval; this file only renders. Text goes in with textContent.
(function () {
  "use strict";

  const M = window.WnesnyMap;

  function create(map, opts) {
    let car = null, pickup = null, route = null, routeKey = null, fitted = false;
    let ageBase = null, ageTimer = null;

    function glide(marker, latlng) {
      if (window.WnInstant && window.WnInstant.glide) window.WnInstant.glide(marker, latlng, 900);
      else marker.setLatLng(latlng);
    }

    function ageText(seconds) {
      if (seconds < 5) return "Location updated just now.";
      if (seconds < 60) return "Location updated " + seconds + " seconds ago.";
      return "Location updated " + Math.round(seconds / 60) + " min ago.";
    }
    function tickAge() {
      if (!opts.updated) return;
      if (!ageBase) { opts.updated.textContent = ""; return; }
      opts.updated.textContent = ageText(ageBase.seconds + Math.round((performance.now() - ageBase.at) / 1000));
    }

    function drawPickup(p) {
      if (!p || typeof p.lat !== "number") return;
      if (!pickup) {
        pickup = M.markers.pickup([p.lat, p.lng], { title: "Your pickup" }).addTo(map);
        pickup.bindTooltip(M.label("Pickup" + (p.label ? ": " + p.label : "")));
      } else {
        pickup.setLatLng([p.lat, p.lng]);
      }
    }

    function drawCar(d, stale) {
      if (!d || typeof d.lat !== "number") {
        if (car) { car.remove(); car = null; }
        return;
      }
      if (!car) {
        car = M.markers.driver([d.lat, d.lng], { title: "Your driver", zIndexOffset: 1000 }).addTo(map);
        if (opts.driverName) car.bindTooltip(M.label(opts.driverName));
      } else {
        glide(car, [d.lat, d.lng]);
      }
      M.setHeading(car, d.heading);
      const el = car.getElement();
      if (el) el.classList.toggle("wn-marker--stale", Boolean(stale));
    }

    function drawRoute(points) {
      const key = points ? JSON.stringify(points) : null;
      if (key === routeKey) return;
      routeKey = key;
      if (route) { route.remove(); route = null; }
      if (points && points.length > 1) {
        route = L.polyline(points, { className: "wn-route--pickup", interactive: false }).addTo(map);
      }
    }

    function fit() {
      const pts = [];
      if (car) pts.push(car.getLatLng());
      if (pickup) pts.push(pickup.getLatLng());
      if (route) route.getLatLngs().forEach(function (p) { pts.push(p); });
      const padding = opts.padding ? opts.padding() : { padding: [32, 32] };
      if (pts.length > 1) map.fitBounds(pts, Object.assign({ maxZoom: 16 }, padding));
      else if (pts.length === 1) map.setView(pts[0], 15);
    }

    function headline(t) {
      if (t.arrived) return "Your driver has arrived at the pickup.";
      if (t.picked_up) return t.message || "";
      if (t.location_status !== "live") return t.message;        // unavailable, or stale with the last time
      if (t.eta && t.eta.text) return t.eta.text;                // arriving in about N min, X km away / unavailable
      return "Calculating the arrival time…";
    }

    return {
      update: function (t) {
        if (!t) return;
        drawPickup(t.pickup);
        drawCar(t.driver, t.location_status === "stale");
        drawRoute(t.location_status === "live" && !t.arrived && t.eta ? t.eta.route : null);
        if (opts.etaText) opts.etaText.textContent = headline(t);
        if (opts.etaBox) opts.etaBox.dataset.state = t.arrived ? "arrived" : (t.location_status || "none");
        ageBase = t.driver && typeof t.driver.age_s === "number" ? { seconds: t.driver.age_s, at: performance.now() } : null;
        tickAge();
        if (!ageTimer && opts.updated) ageTimer = window.setInterval(tickAge, 1000);
        if (!fitted && (car || pickup)) { fit(); fitted = Boolean(car && pickup); }
      },
      fit: fit,
      stop: function () { window.clearInterval(ageTimer); ageTimer = null; },
      clear: function () {
        [car, pickup, route].forEach(function (l) { if (l) l.remove(); });
        car = pickup = route = null; routeKey = null; fitted = false; ageBase = null;
      },
    };
  }

  window.WnTracking = { create: create };

  // ---- Scheduled ride page --------------------------------------------------------------------------------

  function readJson(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (err) { return null; }
  }

  function csrfToken() {
    const input = document.querySelector("input[name=csrf_token]");
    return input ? input.value : "";
  }

  async function getJson(url, init) {
    const response = await fetch(url, Object.assign({ credentials: "same-origin",
                                                      headers: { "Accept": "application/json" } }, init || {}));
    const data = await response.json().catch(function () { return null; });
    if (!response.ok) { const err = new Error((data && data.error) || "Request failed"); err.status = response.status; throw err; }
    return data;
  }

  // Passenger: poll the tracking view every 4 s while the tab is visible; stop when the server stops sending it.
  function startPassenger(cfg) {
    const box = document.getElementById("ride-tracking");
    const mapEl = document.getElementById("tracking-map");
    if (!box || !mapEl || !M) return;
    const map = M.baseMap(mapEl);
    const view = create(map, { etaText: document.getElementById("tracking-eta"), etaBox: box,
                               updated: document.getElementById("tracking-updated"), driverName: cfg.driverName });
    let timer = null, stopped = false;
    async function poll() {
      if (stopped) return;
      try {
        const data = await getJson(cfg.trackingUrl);
        view.update(data.tracking);
        if (data.tracking && data.tracking.picked_up) { stopped = true; return; }
      } catch (err) {
        if (err.status === 404 || err.status === 401) { stopped = true; box.hidden = true; return; }
        document.getElementById("tracking-eta").textContent = "Reconnecting…";
      }
      if (!document.hidden) timer = window.setTimeout(poll, 4000);
    }
    document.addEventListener("visibilitychange", function () {
      window.clearTimeout(timer);
      if (!document.hidden && !stopped) poll();
    });
    window.addEventListener("pagehide", function () { stopped = true; window.clearTimeout(timer); view.stop(); });
    poll();
  }

  // Driver: share the position from acceptance until pickup. Real GPS (watchPosition, with its heading and speed)
  // or, without GPS, the draggable point on the small map (for demos and when location is blocked).
  function startDriver(cfg) {
    const statusEl = document.getElementById("share-status");
    const startBtn = document.getElementById("share-start");
    const stopBtn = document.getElementById("share-stop");
    const lat = document.getElementById("me_lat"), lng = document.getElementById("me_lng");
    if (!statusEl || !startBtn) return;
    let watchId = null, lastSent = 0, pending = null;
    const MIN_GAP_MS = 3200;

    async function send(position, heading, speed) {
      const wait = lastSent + MIN_GAP_MS - Date.now();
      if (wait > 0) {                                         // the server allows one update per 3 s
        window.clearTimeout(pending);
        pending = window.setTimeout(function () { send(position, heading, speed); }, wait);
        return;
      }
      lastSent = Date.now();
      try {
        await getJson(cfg.locationUrl, { method: "POST", body: JSON.stringify({
          lat: position[0], lng: position[1], heading: heading, speed: speed }),
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken(), "Accept": "application/json" } });
        statusEl.textContent = "Your passenger can see where you are. Updated " + new Date().toLocaleTimeString() + ".";
      } catch (err) {
        statusEl.textContent = err.message;
      }
    }

    startBtn.addEventListener("click", function () {
      if (!("geolocation" in navigator) || !window.isSecureContext) {
        statusEl.textContent = "Location sharing needs HTTPS or localhost. Set your position on the map instead.";
        return;
      }
      statusEl.textContent = "Finding your location…";
      watchId = navigator.geolocation.watchPosition(function (pos) {
        send([pos.coords.latitude, pos.coords.longitude], pos.coords.heading, pos.coords.speed);
      }, function () {
        statusEl.textContent = "Your location is not available. Set your position on the map instead.";
      }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
      startBtn.hidden = true; if (stopBtn) stopBtn.hidden = false;
    });
    if (stopBtn) stopBtn.addEventListener("click", function () {
      if (watchId !== null) navigator.geolocation.clearWatch(watchId);
      watchId = null; stopBtn.hidden = true; startBtn.hidden = false;
      statusEl.textContent = "Location sharing paused.";
    });
    if (lat) lat.addEventListener("wn:pointchange", function () {   // the manual point (no GPS heading: from movement)
      const a = parseFloat(lat.value), b = parseFloat(lng.value);
      if (!isNaN(a) && !isNaN(b)) send([a, b], null, null);
    });
    window.addEventListener("pagehide", function () {
      if (watchId !== null) navigator.geolocation.clearWatch(watchId);
      window.clearTimeout(pending);
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    const cfg = readJson("tracking-config");
    if (!cfg) return;
    if (cfg.role === "passenger") startPassenger(cfg);
    else if (cfg.role === "driver") startDriver(cfg);
  });
})();
