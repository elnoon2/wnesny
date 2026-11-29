// Simulated payments: show the card fields only when "Demo card" is chosen, and say exactly what the button does
// ("Pay 45 EGP" or "Choose cash"). Delegated, so it also works for forms the instant pages clone later.
// It never reads, copies or stores the card values, and never touches innerHTML.
(function () {
  "use strict";

  function sync(form) {
    const chosen = form.querySelector('input[name="method"]:checked');
    const method = chosen ? chosen.value : "";
    const card = form.querySelector("[data-card-fields]");
    const button = form.querySelector("[data-pay-button]");
    if (card) card.hidden = method !== "demo_card";   // the card form only for Demo card
    if (button) button.textContent = method === "cash" ? button.dataset.labelCash : button.dataset.labelPay;
  }

  document.addEventListener("change", function (event) {
    const form = event.target.closest ? event.target.closest("[data-pay-form]") : null;
    if (form && event.target.name === "method") sync(form);
  });

  document.querySelectorAll("[data-pay-form]").forEach(sync);
  window.WnPayment = { sync: sync };
})();
