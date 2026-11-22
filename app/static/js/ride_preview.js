// "Offer a ride": a live route strip preview of From and To with the departure time.
// It clones the shared route strip component from a <template> and fills it with textContent only.
(function () {
  "use strict";

  const origin = document.getElementById("origin");
  const destination = document.getElementById("destination");
  const when = document.getElementById("departure_time");
  const box = document.getElementById("route-preview");
  const slot = document.getElementById("route-preview-strip");
  const dateLine = document.getElementById("route-preview-date");
  const template = document.getElementById("tpl-route-preview");
  if (!origin || !destination || !when || !box || !slot || !dateLine || !template) return;

  function render() {
    const from = origin.value.trim();
    const to = destination.value.trim();
    if (!from || !to) { box.hidden = true; return; }

    const strip = template.content.firstElementChild.cloneNode(true);
    const places = strip.querySelectorAll(".wn-route__place");
    places[0].append(document.createTextNode(from));
    places[1].append(document.createTextNode(to));

    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(when.value);
    if (m) {
      const time = document.createElement("time");
      time.dateTime = when.value;
      time.textContent = m[4] + ":" + m[5];
      strip.querySelector(".wn-route__time").append(time);
      const day = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      dateLine.textContent = day.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
    } else {
      dateLine.textContent = "Choose the date and time to see them here.";
    }
    slot.replaceChildren(strip);
    box.hidden = false;
  }

  [origin, destination, when].forEach(function (el) {
    el.addEventListener("input", render);
    el.addEventListener("change", render);
  });
  render();
})();
