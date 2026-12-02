// Shared helpers for the instant "Ride now" / "Drive now" pages.
// - fetch with the CSRF header and one error shape (network, auth, rate, rule)
// - loops that never overlap, can pause while the tab is hidden, and all stop on unload
// - the offer countdown (a bar that empties, plus the seconds as text)
// - DOM helpers: every piece of server or user text goes in with textContent, never innerHTML
(function () {
  "use strict";

  const loops = new Set();
  const cleanups = new Set();

  function readJson(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (err) { return null; }
  }

  function reducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  // ---- fetch -----------------------------------------------------------------------------------

  class ApiError extends Error {
    constructor(kind, message, status) {
      super(message);
      this.kind = kind;      // "network" | "auth" | "rate" | "rule"
      this.status = status || 0;
    }
  }

  function createApi(options) {
    const csrfToken = options.csrfToken;
    const loginPath = options.loginUrl;

    function isLogin(url) {
      try { return new URL(url, window.location.href).pathname === loginPath; } catch (err) { return false; }
    }

    return async function api(url, opts) {
      opts = opts || {};
      const method = opts.method || "GET";
      const init = { method: method, credentials: "same-origin", headers: { Accept: "application/json" } };
      if (method !== "GET") {
        init.headers["X-CSRFToken"] = csrfToken;
        if (opts.form) {
          init.body = new URLSearchParams(opts.form);
        } else {
          init.headers["Content-Type"] = "application/json";
          init.body = JSON.stringify(opts.body || {});
        }
      }
      let response;
      try {
        response = await fetch(url, init);
      } catch (err) {
        throw new ApiError("network", "Reconnecting…");
      }
      if (response.status === 401 || (response.redirected && isLogin(response.url))) {
        throw new ApiError("auth", "You were signed out.", 401);
      }
      const isJson = (response.headers.get("Content-Type") || "").includes("application/json");
      const data = isJson ? await response.json().catch(function () { return null; }) : null;
      if (response.status === 429) {
        throw new ApiError("rate", (data && data.error) || "Too many requests. Wait a moment and try again.", 429);
      }
      if (response.status >= 500) throw new ApiError("network", "Reconnecting…", response.status);
      if (!response.ok) {
        const message = (data && data.error) ||
          "This page has expired. Refresh the page and try again.";  // e.g. the CSRF check answered with HTML
        throw new ApiError("rule", message, response.status);
      }
      return opts.raw ? response : data;
    };
  }

  // ---- loops and cleanup -----------------------------------------------------------------------

  // Run `task` now and then every `ms`, one run at a time (a slow request never overlaps the next).
  // With pauseWhenHidden, the loop stops while the tab is hidden and runs at once when it is visible again.
  function loop(task, ms, options) {
    options = options || {};
    let timer = null, running = false, stopped = true;

    async function run() {
      timer = null;
      if (stopped || running) return;
      running = true;
      try { await task(); } catch (err) { /* the task reports its own errors */ }
      running = false;
      if (!stopped && !(options.pauseWhenHidden && document.hidden)) timer = window.setTimeout(run, ms);
    }

    function onVisibility() {
      if (stopped) return;
      if (document.hidden) { window.clearTimeout(timer); timer = null; }
      else if (!timer && !running) run();
    }

    const handle = {
      start: function () {
        if (!stopped) return handle;
        stopped = false;
        loops.add(handle);
        if (options.pauseWhenHidden) document.addEventListener("visibilitychange", onVisibility);
        if (options.delayFirst) timer = window.setTimeout(run, ms); else run();
        return handle;
      },
      stop: function () {
        stopped = true;
        window.clearTimeout(timer);
        timer = null;
        loops.delete(handle);
        document.removeEventListener("visibilitychange", onVisibility);
        return handle;
      },
      runNow: function () { if (!stopped) { window.clearTimeout(timer); run(); } },
      get active() { return !stopped; },
    };
    return handle;
  }

  function onCleanup(fn) { cleanups.add(fn); return function () { cleanups.delete(fn); }; }

  function stopAll() {
    Array.from(loops).forEach(function (l) { l.stop(); });
    Array.from(cleanups).forEach(function (fn) { try { fn(); } catch (err) { /* ignore */ } });
  }

  window.addEventListener("beforeunload", stopAll);
  window.addEventListener("pagehide", stopAll);

  // ---- countdown ---------------------------------------------------------------------------------

  // A bar that empties over `ttl` seconds, with "N s left" as text. sync(seconds) re-aligns it with the server.
  function countdown(ttl, onZero) {
    const root = document.createElement("div");
    root.className = "wn-countdown";
    const track = document.createElement("div");
    track.className = "wn-countdown__track";
    track.setAttribute("role", "progressbar");
    track.setAttribute("aria-label", "Time left to answer");
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", String(ttl));
    const fill = document.createElement("span");
    fill.className = "wn-countdown__fill";
    track.appendChild(fill);
    const text = document.createElement("span");
    text.className = "wn-countdown__text";
    root.append(track, text);

    let deadline = 0, timer = null, done = false;

    function paint() {
      const left = Math.max(0, (deadline - performance.now()) / 1000);
      const shown = Math.ceil(left);
      fill.style.width = Math.min(100, (left / ttl) * 100) + "%";
      text.textContent = shown + " s left";
      track.setAttribute("aria-valuenow", String(shown));
      track.setAttribute("aria-valuetext", shown + " seconds left");
      if (left <= 0 && !done) {
        done = true;
        stop();
        if (onZero) onZero();
      }
    }

    function stop() { window.clearInterval(timer); timer = null; }
    onCleanup(stop);  // one registration; it always clears the current timer

    return {
      element: root,
      sync: function (seconds) {
        deadline = performance.now() + Math.max(0, seconds) * 1000;
        done = false;
        if (!timer) timer = window.setInterval(paint, 250);
        paint();
      },
      stop: stop,
    };
  }

  // ---- DOM helpers -------------------------------------------------------------------------------

  function clone(templateId) {
    return document.getElementById(templateId).content.firstElementChild.cloneNode(true);
  }

  // Shared status badge (rendered by the Jinja component into <template id="tpl-badge-STATUS">).
  function setBadge(slot, status) {
    slot.replaceChildren(clone("tpl-badge-" + status));
  }

  // Shared route strip (Jinja component in <template id="tpl-route">), filled with textContent.
  function routeStrip(from, to) {
    const strip = clone("tpl-route");
    const places = strip.querySelectorAll(".wn-route__place");
    places[0].append(document.createTextNode(from || "Pickup point"));
    places[1].append(document.createTextNode(to || "Drop-off point"));
    return strip;
  }

  function show(el, visible) { if (el) el.hidden = !visible; }

  function urlFor(template, id) { return template.replace("/0/", "/" + encodeURIComponent(id) + "/"); }

  function agoText(seconds) {
    if (seconds === null || seconds === undefined) return "";
    if (seconds < 5) return "Updated just now";
    if (seconds < 60) return "Updated " + seconds + " seconds ago";
    const minutes = Math.floor(seconds / 60);
    return "Updated " + minutes + (minutes === 1 ? " minute ago" : " minutes ago");
  }

  // Move a Leaflet marker smoothly to a new position, or jump when the user prefers reduced motion.
  function glide(marker, latlng, ms) {
    if (marker._wnGlide) window.cancelAnimationFrame(marker._wnGlide);
    const from = marker.getLatLng();
    if (reducedMotion() || !from || (from.lat === latlng[0] && from.lng === latlng[1])) {
      marker.setLatLng(latlng);
      return;
    }
    const start = performance.now(), duration = ms || 900;
    function step(now) {
      const t = Math.min(1, (now - start) / duration);
      const e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;  // ease in-out
      marker.setLatLng([from.lat + (latlng[0] - from.lat) * e, from.lng + (latlng[1] - from.lng) * e]);
      marker._wnGlide = t < 1 ? window.requestAnimationFrame(step) : null;
    }
    marker._wnGlide = window.requestAnimationFrame(step);
  }

  // Ask a map picker (map.js) to set its point, or to re-measure after its section became visible.
  function pickerFor(textInputId) {
    return document.querySelector('[data-picker][data-text-input="' + textInputId + '"]');
  }
  function setPickerPoint(textInputId, lat, lng) {
    const root = pickerFor(textInputId);
    if (root) root.dispatchEvent(new CustomEvent("wn:setpoint", { detail: { lat: lat, lng: lng } }));
  }
  function refreshPickers() {
    document.querySelectorAll("[data-picker]").forEach(function (root) {
      root.dispatchEvent(new CustomEvent("wn:resize"));
    });
  }

  // `instead` says what to do without location, e.g. "set your position on the map".
  function geolocationProblem(err, instead) {
    instead = instead || "set your position on the map";
    if (!("geolocation" in navigator) || !window.isSecureContext) {
      return "Your browser can't share your location here (it works only on localhost or HTTPS), so " + instead + ".";
    }
    if (err && err.code === 1) return "Location access is blocked. Allow it in your browser, or " + instead + ".";
    if (err && err.code === 3) return "Finding your location took too long. Try again, or " + instead + ".";
    return "Your location isn't available right now, so " + instead + ".";
  }

  // ---- People cards and the match (data from fetch; textContent only) --------------------------------

  // "Match 82%", quieter below the low-score threshold, nothing when there is no score.
  function matchBadge(match, lowScore) {
    if (!match || typeof match.score !== "number") return null;
    const badge = document.createElement("span");
    badge.className = "wn-match" + (match.score < lowScore ? " wn-match--low" : "");
    badge.setAttribute("aria-describedby", "match-note");
    badge.textContent = "Match " + match.score + "%";
    return badge;
  }

  // The person's name, linked to their public profile in a new tab when there is a card.
  function personName(card, fallbackName, link) {
    const name = (card && card.name) || fallbackName || "";
    if (!card || !link || !card.profile_url) return document.createTextNode(name);
    const a = document.createElement("a");
    a.href = card.profile_url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = name;
    const hint = document.createElement("span");
    hint.className = "visually-hidden";
    hint.textContent = " (opens their profile in a new tab)";
    a.appendChild(hint);
    return a;
  }

  function ratingText(rating) {
    if (!rating || typeof rating.average !== "number") return null;
    const count = rating.count + (rating.count === 1 ? " review" : " reviews");
    return { average: rating.average.toFixed(1), count: count };
  }

  // Rating, shared interests first, short bio, education, the match reasons and (only when the server sent it)
  // the driver's car. Missing pieces are simply left out, so an older or partial card still works.
  function personSummary(card, match) {
    const box = clone("tpl-person");
    const ratingBox = box.querySelector("[data-rating]");
    const rating = card ? ratingText(card.rating) : null;
    if (rating) {
      const stars = document.createElement("span");
      stars.className = "wn-rating__stars";
      stars.setAttribute("aria-hidden", "true");
      const full = Math.round(card.rating.average);
      for (let n = 0; n < 5; n++) stars.appendChild(clone(n < full ? "tpl-star-on" : "tpl-star-off"));
      const strong = document.createElement("strong");
      strong.textContent = rating.average;
      const hidden = document.createElement("span");
      hidden.className = "visually-hidden";
      hidden.textContent = " out of 5,";
      const count = document.createElement("span");
      count.className = "text-muted";
      count.textContent = " from " + rating.count;
      const wrap = document.createElement("span");
      wrap.className = "wn-rating";
      const numbers = document.createElement("span");
      numbers.append(strong, hidden, count);
      wrap.append(stars, numbers);
      ratingBox.appendChild(wrap);
    } else {
      ratingBox.className += " text-muted";
      ratingBox.textContent = "No reviews yet";
    }

    if (card) {
      // Shared interests only: they are what helps a quick decision (the card still carries the other count).
      const shared = Array.isArray(card.shared_interests) ? card.shared_interests : [];
      if (shared.length) {
        const list = box.querySelector("[data-tags]");
        shared.forEach(function (name) {
          const li = document.createElement("li");
          const t = clone("tpl-tag-shared");
          t.appendChild(document.createTextNode(name));
          li.appendChild(t);
          list.appendChild(li);
        });
        box.querySelector("[data-interests]").hidden = false;
      }
      if (card.bio) { const bio = box.querySelector("[data-bio]"); bio.textContent = card.bio; bio.hidden = false; }
      const edu = card.education;
      if (edu) {
        const parts = [edu.level, edu.field_of_study, edu.institution].filter(Boolean);
        if (parts.length) { const e = box.querySelector("[data-education]"); e.textContent = parts.join(", "); e.hidden = false; }
      }
      if (card.vehicle) {
        const car = box.querySelector("[data-vehicle]");
        const facts = box.querySelector("[data-vehicle-facts]");
        [["Model", card.vehicle.model], ["Color", card.vehicle.color], ["Plate", card.vehicle.plate]].forEach(function (pair) {
          if (!pair[1]) return;
          const dt = document.createElement("dt"); dt.textContent = pair[0];
          const dd = document.createElement("dd"); dd.textContent = pair[1];
          facts.append(dt, dd);
        });
        if (!facts.children.length) { facts.hidden = true; box.querySelector("[data-vehicle-empty]").hidden = false; }
        car.hidden = false;
      }
    }

    if (match && Array.isArray(match.reasons) && match.reasons.length) {
      const reasons = box.querySelector("[data-reasons]");
      match.reasons.forEach(function (text) {
        const li = document.createElement("li");
        li.textContent = text;
        reasons.appendChild(li);
      });
      box.querySelector("[data-match]").hidden = false;
    }
    return box;
  }

  // ---- Simulated payments (the "payment" key of the instant status/state) ----------------------------
  // Built from <template>s rendered by components/payment.html and filled with textContent only. Card fields are
  // read once by FormData for the POST and then cleared; nothing keeps them.
  function paymentFailureHelp(payment) {
    if (payment.failure_reason === "Card declined") return "Card declined. Try another card or choose cash.";
    return (payment.failure_reason || "The payment did not go through.") + " Try again or choose cash.";
  }

  // opts: { role: "passenger"|"driver", api, onChange(payment), onSync(payment), onError(err) -> message|null }
  function paymentBox(payment, opts) {
    const box = clone("tpl-pay-box");
    const q = function (sel) { return box.querySelector(sel); };
    const errorBox = q("[data-error]");
    function setError(text) {
      errorBox.querySelector(".wn-notice > div").textContent = text || "";
      show(errorBox, Boolean(text));
    }
    function waiting(text) { q("[data-waiting]").textContent = text; show(q("[data-waiting]"), true); }

    if (payment.amount === null || payment.amount === undefined) {
      show(q("[data-none]"), true);
    } else {
      q("[data-amount]").textContent = (payment.status && payment.status !== "failed" ? "" : "About ") + payment.amount_label;
      show(q("[data-amount]"), true);
      q("[data-explain]").textContent = "Based on the distance, shared between you and " +
        (opts.role === "passenger" ? "the driver." : "your passenger.");
      show(q("[data-explain]"), true);
    }
    if (payment.status && payment.status !== "failed") {
      q("[data-badge]").replaceChildren(clone("tpl-pay-badge-" + payment.badge));
      q("[data-method]").textContent = payment.method_label || "";
      if (payment.receipt_url) { q("[data-receipt]").href = payment.receipt_url; show(q("[data-receipt]"), true); }
      show(q("[data-status]"), true);
    }
    if (opts.role === "passenger") {
      if (payment.status === "failed") setError(paymentFailureHelp(payment));
      if (payment.status === "pending") waiting("Pay the driver in cash. They confirm it here when they receive it.");
    } else if (!payment.status) {
      waiting(payment.amount === null || payment.amount === undefined ? "No payment yet." : "Not paid yet.");
    } else if (payment.status === "failed") {
      waiting("The last payment attempt did not go through.");
    }

    if (payment.pay_url) {
      const form = clone("tpl-pay-form");
      form.setAttribute("action", payment.pay_url);
      const button = form.querySelector("[data-pay-button]");
      button.dataset.labelPay = "Pay " + payment.amount_label;
      button.textContent = button.dataset.labelPay;
      form.addEventListener("submit", async function (event) {
        event.preventDefault();
        button.disabled = true;
        setError("");
        const data = new FormData(form);
        ["card_number", "card_cvv"].forEach(function (name) {   // never kept on screen after the attempt
          const input = form.querySelector('[name="' + name + '"]');
          if (input) input.value = "";
        });
        try {
          const result = await opts.api(payment.pay_url, { method: "POST", form: data });
          if (result && result.error) {          // a declined card: same row, try again
            setError(result.error);
            if (result.payment && opts.onSync) opts.onSync(result.payment);
          } else if (result && result.payment) {
            opts.onChange(result.payment);
          }
        } catch (err) {
          const message = opts.onError ? opts.onError(err) : err.message;
          if (message) setError(message);
        } finally {
          button.disabled = false;
        }
      });
      q("[data-form-slot]").appendChild(form);
      if (window.WnPayment) window.WnPayment.sync(form);
    }

    if (payment.confirm_url) {
      const confirmButton = clone("tpl-pay-confirm");
      confirmButton.addEventListener("click", async function () {
        if (!window.confirm("Confirm that you received " + payment.amount_label + " in cash?")) return;
        confirmButton.disabled = true;
        try {
          const result = await opts.api(payment.confirm_url, { method: "POST", form: {} });
          if (result && result.payment) opts.onChange(result.payment);
        } catch (err) {
          const message = opts.onError ? opts.onError(err) : err.message;
          if (message) setError(message);
          confirmButton.disabled = false;
        }
      });
      q("[data-confirm-slot]").appendChild(confirmButton);
    }
    return box;
  }

  // The same payment state twice renders nothing new (polling must not wipe a half-typed form).
  // The amount agreed before anyone committed (fare_service.price_view), as the driver reads it.
  function priceText(price, forDriver) {
    if (!price) return "";
    if (price.status === "quoted") return (forDriver ? "Passenger's " + price.kind.toLowerCase() : price.kind) + ": " +
      price.amount_label;
    return price.text || "";
  }

  function paymentSignature(payment) {
    return payment ? [payment.status, payment.amount, payment.method, payment.pay_url, payment.confirm_url].join("|") : "";
  }

  window.WnInstant = {
    paymentBox: paymentBox, paymentSignature: paymentSignature,
    matchBadge: matchBadge, personName: personName, personSummary: personSummary,
    readJson: readJson, createApi: createApi, ApiError: ApiError, loop: loop, onCleanup: onCleanup, stopAll: stopAll,
    countdown: countdown, clone: clone, setBadge: setBadge, routeStrip: routeStrip, show: show, urlFor: urlFor,
    agoText: agoText, glide: glide, priceText: priceText, reducedMotion: reducedMotion, setPickerPoint: setPickerPoint,
    refreshPickers: refreshPickers, geolocationProblem: geolocationProblem,
  };
})();
