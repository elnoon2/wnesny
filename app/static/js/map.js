// Maps with Leaflet + OpenStreetMap.
// - Server data comes only from JSON script tags (never string-built JavaScript).
// - Every label shown on the map is set with textContent, never innerHTML.
// - Searches run only on button click or Enter (no search-as-you-type: the geocoder's policy forbids it).
// - If Leaflet or the map services fail, the plain text fields keep working.
(function () {
  "use strict";

  const NAMES = { origin: "Start", destination: "Destination", pickup: "Pickup", dropoff: "Drop-off" };
  // Marker shapes (styled in css/map-theme.css): stops are rings on the route, pickup is a hollow ring,
  // drop-off a bullseye, the live driver an amber disc with an Ink outline. Never Leaflet's default pin.
  const MARKER_KIND = { origin: "stop", destination: "stop", pickup: "pickup", dropoff: "dropoff" };
  const ROUTE_TEAL = "#0A6E69";

  function readJson(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (err) { return null; }
  }

  const config = readJson("map-config");

  function markUnavailable() {
    document.querySelectorAll("[data-picker], [data-route-map]").forEach(function (el) {
      const box = el.closest(".map-only") ? el.closest(".map-only").parentElement : el;
      box.classList.add("map-unavailable");
    });
  }

  if (typeof window.L === "undefined" || !config) {
    document.addEventListener("DOMContentLoaded", markUnavailable);
    if (document.readyState !== "loading") markUnavailable();
    return;
  }

  // ---- helpers -------------------------------------------------------------

  function baseMap(element) {
    element.classList.add("wn-map");
    const map = L.map(element, { scrollWheelZoom: false }).setView(config.center, config.zoom);
    L.tileLayer(config.tileUrl, { maxZoom: 19, attribution: config.attribution }).addTo(map);
    return map;
  }

  // ---- Covered area (the places matching supports: within radiusKm of a stored point) ----------------

  const OUTSIDE_MESSAGE = "This place is outside the area Wnesny covers (the shaded circles). Choose a point inside it.";

  function distanceKm(lat1, lng1, lat2, lng2) {
    const rad = Math.PI / 180;
    const h = Math.pow(Math.sin((lat2 - lat1) * rad / 2), 2) +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.pow(Math.sin((lng2 - lng1) * rad / 2), 2);
    return 2 * 6371.0088 * Math.asin(Math.sqrt(h));
  }

  function isCovered(lat, lng) {
    const area = config.coverage;
    if (!area || !area.points || !area.points.length) return true;   // nothing to check against: never block
    return area.points.some(function (p) { return distanceKm(lat, lng, p[0], p[1]) <= area.radiusKm; });
  }

  function drawCoverage(map) {
    const area = config.coverage;
    if (!area || !area.points) return;
    const layer = L.layerGroup();
    area.points.forEach(function (p) {
      L.circle(p, { radius: area.radiusKm * 1000, stroke: false, fillColor: ROUTE_TEAL, fillOpacity: 0.07,
                    interactive: false }).addTo(layer);
    });
    layer.addTo(map);
  }

  // ---- Marker factories (DOM built with createElement: no HTML strings, no user text) --------------

  function markerIcon(kind, size) {
    const shape = document.createElement("span");
    if (kind === "driver") {
      const svgNS = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(svgNS, "svg");
      svg.setAttribute("aria-hidden", "true");
      const use = document.createElementNS(svgNS, "use");
      use.setAttribute("href", (config.iconSprite || "") + "#car");
      svg.appendChild(use);
      shape.appendChild(svg);
      // Direction of travel: a small wedge on a ring around the car, rotated by setHeading(). Hidden until known.
      const heading = document.createElement("span");
      heading.className = "wn-heading";
      heading.hidden = true;
      const wedge = document.createElementNS(svgNS, "svg");
      wedge.setAttribute("viewBox", "0 0 20 20");
      wedge.setAttribute("aria-hidden", "true");
      const path = document.createElementNS(svgNS, "path");
      path.setAttribute("d", "M10 0 L16 9 L10 7 L4 9 Z");
      wedge.appendChild(path);
      heading.appendChild(wedge);
      shape.appendChild(heading);
    }
    return L.divIcon({ className: "wn-marker wn-marker--" + kind, html: shape,
                       iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
  }

  const markers = {
    stop: function (latlng, options) { return L.marker(latlng, Object.assign({ icon: markerIcon("stop", 22) }, options)); },
    pickup: function (latlng, options) { return L.marker(latlng, Object.assign({ icon: markerIcon("pickup", 22) }, options)); },
    dropoff: function (latlng, options) { return L.marker(latlng, Object.assign({ icon: markerIcon("dropoff", 22) }, options)); },
    driver: function (latlng, options) { return L.marker(latlng, Object.assign({ icon: markerIcon("driver", 34) }, options)); },
    picker: function (latlng, options) { return L.marker(latlng, Object.assign({ icon: markerIcon("picker", 24) }, options)); },
  };
  // Shared with the instant pages (instant_driver.js, instant_passenger.js).
  // Rotate a driver marker's direction wedge (degrees from north, clockwise). null hides it (direction unknown).
  function setHeading(marker, degrees) {
    const el = marker && marker.getElement && marker.getElement();
    const wedge = el && el.querySelector(".wn-heading");
    if (!wedge) return;
    const known = typeof degrees === "number" && isFinite(degrees);
    wedge.hidden = !known;
    if (known) wedge.style.transform = "rotate(" + degrees + "deg)";
  }

  window.WnesnyMap = { markers: markers, setHeading: setHeading, baseMap: function (el) { return baseMap(el); },
                       drawRoute: function (map, pts) { return drawRoute(map, pts); },
                       label: function (text) { return textElement("span", text); }, config: config,
                       isCovered: function (lat, lng) { return isCovered(lat, lng); } };

  function drawRoute(map, points) {
    // White casing under the teal line keeps it readable on any tile.
    L.polyline(points, { color: "#FFFFFF", weight: 9, opacity: 1, interactive: false }).addTo(map);
    return L.polyline(points, { color: ROUTE_TEAL, weight: 6, opacity: 1, interactive: false }).addTo(map);
  }

  function textElement(tag, text, className) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.textContent = text; // never innerHTML
    return el;
  }

  function popupContent(kind, label) {
    const box = document.createElement("div");
    box.append(textElement("strong", NAMES[kind] || "Point"));
    if (label) box.append(document.createElement("br"), textElement("span", label));
    return box;
  }

  async function getJson(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
    const isJson = (response.headers.get("Content-Type") || "").includes("application/json");
    const data = isJson ? await response.json() : null;
    if (!response.ok || !data) {
      throw new Error((data && data.error) || "The map service is unavailable. You can still type the address manually.");
    }
    return data;
  }

  // Initialise now, or the first time a surrounding Bootstrap collapse or <details> opens
  // (Leaflet needs a visible container to measure). Maps that are never opened never load tiles.
  function whenVisible(element, init) {
    const collapse = element.closest(".collapse");
    if (collapse && !collapse.classList.contains("show")) {
      collapse.addEventListener("shown.bs.collapse", function handler() {
        collapse.removeEventListener("shown.bs.collapse", handler);
        whenVisible(element, init);
      });
      return;
    }
    const details = element.closest("details");
    if (details && !details.open) {
      details.addEventListener("toggle", function handler() {
        if (!details.open) return;
        details.removeEventListener("toggle", handler);
        whenVisible(element, init);
      });
      return;
    }
    init();
  }

  // ---- picker -------------------------------------------------------------

  function initPicker(root) {
    const textInput = document.getElementById(root.dataset.textInput);
    const latInput = document.getElementById(root.dataset.latInput);
    const lngInput = document.getElementById(root.dataset.lngInput);
    const search = root.querySelector("[data-search]");
    const searchButton = root.querySelector("[data-search-button]");
    const results = root.querySelector("[data-results]");
    const errorBox = root.querySelector("[data-error]");
    const clearButton = root.querySelector("[data-clear]");
    const map = baseMap(root.querySelector("[data-map]"));
    drawCoverage(map);
    let marker = null;

    function showError(message) { errorBox.textContent = message || ""; }

    // Other scripts (js/fare.js: the price before booking) listen for "wn:pointchange" on the hidden inputs.
    function announce() {
      latInput.dispatchEvent(new CustomEvent("wn:pointchange", { bubbles: true }));
    }

    function setPoint(lat, lng, label, recenter) {
      latInput.value = lat.toFixed(5);
      lngInput.value = lng.toFixed(5);
      announce();
      if (!marker) {
        marker = markers.picker([lat, lng], { draggable: true, keyboard: true,
                                              title: root.dataset.label || "Chosen point" }).addTo(map);
        marker.on("dragend", function () {
          const pos = marker.getLatLng();
          setPoint(pos.lat, pos.lng, null, false);
          fillTextFromMap(pos.lat, pos.lng);
        });
      } else {
        marker.setLatLng([lat, lng]);
      }
      if (label && textInput && !textInput.value.trim()) textInput.value = label;
      if (recenter) map.setView([lat, lng], Math.max(map.getZoom(), 15));
      showError(isCovered(lat, lng) ? "" : OUTSIDE_MESSAGE);
    }

    function clearPoint() {
      latInput.value = "";
      lngInput.value = "";
      announce();
      if (marker) { map.removeLayer(marker); marker = null; }
      showError("");
    }

    async function fillTextFromMap(lat, lng) {
      // Only fill the text when it is empty, so a description the user typed is never overwritten.
      if (!textInput || textInput.value.trim()) return;
      try {
        const data = await getJson(config.reverseUrl + "?lat=" + encodeURIComponent(lat) + "&lng=" + encodeURIComponent(lng));
        if (data.label && !textInput.value.trim()) textInput.value = data.label;
      } catch (err) {
        showError(err.message);
      }
    }

    async function runSearch() {
      const query = search.value.trim();
      results.replaceChildren();
      showError("");
      if (query.length < 3) { showError("Please type at least 3 characters to search."); return; }
      searchButton.disabled = true;
      try {
        const data = await getJson(config.geocodeUrl + "?q=" + encodeURIComponent(query));
        if (!data.results.length) { showError("No places found. Try another search, or click the map."); return; }
        data.results.forEach(function (place) {
          const item = textElement("button", place.label, "list-group-item list-group-item-action py-1");
          item.type = "button";
          item.setAttribute("role", "option");
          item.addEventListener("click", function () {
            setPoint(place.lat, place.lng, place.label, true);
            results.replaceChildren();
          });
          results.append(item);
        });
      } catch (err) {
        showError(err.message);
      } finally {
        searchButton.disabled = false;
      }
    }

    // Other scripts can set the point (for example "Use my location"): dispatch "wn:setpoint" on the picker.
    root.addEventListener("wn:setpoint", function (event) {
      const d = event.detail || {};
      if (typeof d.lat !== "number" || typeof d.lng !== "number") return;
      setPoint(d.lat, d.lng, d.label || null, true);
      fillTextFromMap(d.lat, d.lng);
    });
    root.addEventListener("wn:resize", function () { map.invalidateSize(); });  // after a hidden section is shown
    root.dataset.pickerReady = "true";

    searchButton.addEventListener("click", runSearch);
    search.addEventListener("keydown", function (event) {
      if (event.key === "Enter") { event.preventDefault(); runSearch(); } // don't submit the outer form
    });
    clearButton.addEventListener("click", clearPoint);
    map.on("click", function (event) {
      setPoint(event.latlng.lat, event.latlng.lng, null, false);
      fillTextFromMap(event.latlng.lat, event.latlng.lng);
    });

    // Restore a point after a form error re-render.
    const lat = parseFloat(latInput.value), lng = parseFloat(lngInput.value);
    if (!isNaN(lat) && !isNaN(lng)) setPoint(lat, lng, null, true);
  }

  // ---- read-only route map -------------------------------------------------

  function initRouteMap(element) {
    const data = readJson(element.dataset.routeMap);
    if (!data) return;
    const map = baseMap(element);
    const bounds = [];

    if (Array.isArray(data.route) && data.route.length > 1) {
      drawRoute(map, data.route);
      data.route.forEach(function (p) { bounds.push(p); });
    }
    (data.points || []).forEach(function (point) {
      if (typeof point.lat !== "number" || typeof point.lng !== "number") return;
      const factory = markers[MARKER_KIND[point.kind]] || markers.stop;
      factory([point.lat, point.lng], { title: NAMES[point.kind] || "Point" })
        .bindPopup(popupContent(point.kind, point.label))
        .bindTooltip(textElement("span", NAMES[point.kind] || "Point"))
        .addTo(map);
      bounds.push([point.lat, point.lng]);
    });

    if (bounds.length > 1) map.fitBounds(bounds, { padding: [24, 24] });
    else if (bounds.length === 1) map.setView(bounds[0], 15);
  }

  function start() {
    document.querySelectorAll("[data-picker]").forEach(function (root) {
      whenVisible(root, function () {
        try { initPicker(root); } catch (err) { root.classList.add("map-unavailable"); }
      });
    });
    document.querySelectorAll("[data-route-map]").forEach(function (element) {
      whenVisible(element, function () {
        try { initRouteMap(element); } catch (err) { element.parentElement.parentElement.classList.add("map-unavailable"); }
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
