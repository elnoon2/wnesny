// Small form helpers, used by the auth and profile pages. No framework, never innerHTML.
// 1. Password "Show" / "Hide" buttons.
// 2. Inline checks on forms marked data-check: the rules the inputs already declare (required, type="email",
//    minlength). Each message is tied to its field with aria-describedby and listed in the form summary.
//    The server still checks everything; its messages appear in the same summary.
// 3. "N selected" counts for groups of checkboxes (data-selected-count).
// 4. "N characters left" under textareas with data-count-from (shown only near the limit).
// Required radio groups (fieldset[data-required-group]) get their message linked to the fieldset.
(function () {
  "use strict";

  // ---- 1. Show / Hide password ----------------------------------------------------------------------
  document.querySelectorAll("[data-password-toggle]").forEach(function (button) {
    const input = document.getElementById(button.getAttribute("aria-controls"));
    const label = button.querySelector("[data-label]");
    if (!input || !label) return;
    function set(visible) {
      input.type = visible ? "text" : "password";
      button.setAttribute("aria-pressed", visible ? "true" : "false");
      label.textContent = visible ? "Hide" : "Show";
    }
    button.hidden = false;
    button.addEventListener("click", function () { set(input.type === "password"); });
    if (input.form) input.form.addEventListener("submit", function () { set(false); });  // never leave it visible
  });

  // ---- 2. Inline checks -------------------------------------------------------------------------------
  const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  function labelText(el) {
    const label = el.id ? document.querySelector('label[for="' + el.id + '"]') : null;
    if (!label) return "This field";
    const copy = label.cloneNode(true);
    copy.querySelectorAll(".text-muted, .visually-hidden").forEach(function (n) { n.remove(); });
    return copy.textContent.trim();
  }

  function problemFor(el) {
    if (el.disabled || el.type === "hidden" || el.type === "submit" || el.type === "button") return null;
    if (el.type === "checkbox") return el.required && !el.checked ? (el.dataset.required || "Tick this box to continue.") : null;
    if (el.type === "radio") return null;
    const value = el.value.trim();
    if (el.required && !value) return el.dataset.required || "Fill in " + labelText(el).toLowerCase() + ".";
    if (el.type === "email" && value && !EMAIL.test(value)) return "Enter an email address like name@example.com.";
    if (el.minLength > 0 && value && el.value.length < el.minLength) {
      return labelText(el) + " must be at least " + el.minLength + " characters.";
    }
    return null;
  }

  function anchorFor(el) {
    // Put the message after the whole control: the password wrapper or the checkbox row.
    return el.closest(".wn-password, .form-check") || el;
  }

  function describedBy(el, id, add) {
    const ids = (el.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean)
      .filter(function (x) { return x !== id; });
    if (add) ids.push(id);
    if (ids.length) el.setAttribute("aria-describedby", ids.join(" ")); else el.removeAttribute("aria-describedby");
  }

  function clearError(el) {
    if (!el || !el.id) return;
    const id = el.id + "-error";
    const old = document.getElementById(id);
    if (old && old.dataset.clientError) old.remove();
    describedBy(el, id, false);
    el.removeAttribute("aria-invalid");
    el.classList.remove("is-invalid");
  }

  function showError(el, message) {
    const id = el.id + "-error";
    const box = document.createElement("div");
    box.className = "invalid-feedback d-block";
    box.id = id;
    box.dataset.clientError = "true";
    box.textContent = message;
    anchorFor(el).after(box);
    describedBy(el, id, true);
    el.setAttribute("aria-invalid", "true");
    el.classList.add("is-invalid");
  }

  function spriteUrl() {
    const use = document.querySelector("svg use");
    return use ? (use.getAttribute("href") || "").split("#")[0] : "";
  }

  function summarize(form, problems) {
    const summary = form.querySelector("[data-form-summary]");
    if (!summary) { problems[0].el.focus(); return; }
    const notice = document.createElement("div");
    notice.className = "alert alert-danger wn-notice wn-notice--error";
    notice.setAttribute("role", "alert");
    const iconBox = document.createElement("span");
    iconBox.className = "wn-notice__icon";
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "wn-icon");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(svgNS, "use");
    use.setAttribute("href", spriteUrl() + "#alert-circle");
    svg.appendChild(use);
    iconBox.appendChild(svg);
    const body = document.createElement("div");
    const lead = document.createElement("p");
    lead.className = "mb-1";
    lead.textContent = problems.length === 1 ? "Fix this before you continue:" : "Fix these " + problems.length + " things before you continue:";
    const list = document.createElement("ul");
    list.className = "mb-0 ps-3";
    problems.forEach(function (p) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = "#" + p.el.id;
      link.textContent = p.message;
      link.addEventListener("click", function (event) { event.preventDefault(); p.el.focus(); });
      item.appendChild(link);
      list.appendChild(item);
    });
    body.append(lead, list);
    notice.append(iconBox, body);
    summary.replaceChildren(notice);
    summary.focus();
  }

  // A required radio group: the message goes after the legend and is tied to the fieldset; focus goes to the first radio.
  function groupProblem(group) {
    const id = group.id + "-client-error";
    const old = document.getElementById(id);
    if (old) old.remove();
    describedBy(group, id, false);
    if (group.querySelector("input:checked")) return null;
    const box = document.createElement("p");
    box.className = "invalid-feedback d-block";
    box.id = id;
    box.textContent = group.dataset.requiredGroup;
    group.querySelector("legend").after(box);
    describedBy(group, id, true);
    return { el: group.querySelector("input"), message: group.dataset.requiredGroup };
  }

  document.querySelectorAll("form[data-check]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const problems = [];
      form.querySelectorAll("input, textarea, select").forEach(function (el) {
        clearError(el);
        const message = problemFor(el);
        if (message) { showError(el, message); problems.push({ el: el, message: message }); }
      });
      form.querySelectorAll("fieldset[data-required-group]").forEach(function (group) {
        const problem = groupProblem(group);
        if (problem) problems.push(problem);
      });
      if (problems.length) {
        event.preventDefault();
        event.stopImmediatePropagation();
        summarize(form, problems);
      }
    });
    form.addEventListener("input", function (event) { if (event.target.getAttribute("aria-invalid")) clearError(event.target); });
    form.addEventListener("change", function (event) {
      if (event.target.getAttribute("aria-invalid")) clearError(event.target);
      const group = event.target.closest("fieldset[data-required-group]");
      if (group && document.getElementById(group.id + "-client-error")) groupProblem(group);
    });
  });

  // A server error after a submit: move focus to the summary so it is read first.
  const serverError = document.querySelector("[data-form-summary] .alert-danger");
  if (serverError) serverError.closest("[data-form-summary]").focus();

  // ---- 3. "N selected" --------------------------------------------------------------------------------
  document.querySelectorAll("[data-selected-count]").forEach(function (out) {
    const group = document.getElementById(out.dataset.selectedCount);
    if (!group) return;
    function update() { out.textContent = group.querySelectorAll("input:checked").length + " selected"; }
    group.addEventListener("change", update);
    update();
  });

  // ---- 4. Characters left ------------------------------------------------------------------------------
  document.querySelectorAll("textarea[data-count-from]").forEach(function (area) {
    const out = document.getElementById(area.id + "-count");
    const from = Number(area.dataset.countFrom);
    const max = Number(area.getAttribute("maxlength"));
    if (!out || !from || !max) return;
    function update() {
      const left = max - area.value.length;
      out.hidden = area.value.length < from;
      out.textContent = left === 1 ? "1 character left" : left + " characters left";
    }
    area.addEventListener("input", update);
    update();
  });
})();
