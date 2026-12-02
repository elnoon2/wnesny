// Asks before a form is sent when the form has data-confirm. The question is an HTML attribute rendered with
// Jinja's normal escaping, so names with quotes or <script> stay plain text; no JavaScript is built from user data.
(function () {
  "use strict";
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement)) { return; }
    var question = form.getAttribute("data-confirm");
    if (question && !window.confirm(question)) { event.preventDefault(); }
  });
})();
