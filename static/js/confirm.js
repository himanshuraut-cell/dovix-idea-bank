/*
 * Confirmation dialog that replaces the browser's confirm() popup.
 *
 * Usage in templates:
 *   <form data-confirm="Message" data-confirm-title="Title" data-confirm-ok="Remove" data-confirm-danger>
 *   <button data-confirm="Message" data-confirm-title="Title">
 *
 * The action runs only after the user presses the confirm button. Cancel, Escape or a click
 * outside the card leaves everything unchanged.
 */
(function () {
  var dialog = null;
  var titleEl = null;
  var bodyEl = null;
  var okBtn = null;
  var cancelBtn = null;
  var pending = null;
  var bypass = false; // set while re-firing an action the user already confirmed

  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "confirm-dialog";
    dialog.setAttribute("aria-labelledby", "confirm-dialog-title");
    dialog.setAttribute("aria-describedby", "confirm-dialog-body");
    dialog.innerHTML =
      '<div class="confirm-card">' +
        '<div class="confirm-head">' +
          '<span class="confirm-icon" aria-hidden="true"><i class="fa-solid fa-check"></i></span>' +
          '<div>' +
            '<h3 id="confirm-dialog-title"></h3>' +
            '<p id="confirm-dialog-body"></p>' +
          '</div>' +
        '</div>' +
        '<div class="confirm-actions">' +
          '<button type="button" class="confirm-btn confirm-btn-cancel">Cancel</button>' +
          '<button type="button" class="confirm-btn confirm-btn-ok">Confirm</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(dialog);
    titleEl = dialog.querySelector("#confirm-dialog-title");
    bodyEl = dialog.querySelector("#confirm-dialog-body");
    okBtn = dialog.querySelector(".confirm-btn-ok");
    cancelBtn = dialog.querySelector(".confirm-btn-cancel");

    cancelBtn.addEventListener("click", function () { close(); });
    okBtn.addEventListener("click", function () {
      var run = pending;
      pending = null;
      dialog.close();
      if (run) run();
    });
    dialog.addEventListener("cancel", function () { pending = null; });
    // A click on the dimmed backdrop (outside the card) cancels.
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) close();
    });
  }

  function close() {
    pending = null;
    if (dialog && dialog.open) dialog.close();
  }

  function ask(source, run) {
    if (!dialog) build();
    titleEl.textContent = source.getAttribute("data-confirm-title") || "Are you sure?";
    bodyEl.textContent = source.getAttribute("data-confirm") || "";
    okBtn.textContent = source.getAttribute("data-confirm-ok") || "Confirm";
    dialog.classList.toggle("is-danger", source.hasAttribute("data-confirm-danger"));
    pending = run;
    dialog.showModal();
    cancelBtn.focus();
  }

  // Buttons and links: stop the click, ask, then repeat it when confirmed.
  document.addEventListener("click", function (event) {
    if (bypass || event.button !== 0) return;
    var el = event.target.closest ? event.target.closest("[data-confirm]") : null;
    if (!el || el.tagName === "FORM") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    ask(el, function () {
      bypass = true;
      try { el.click(); } finally { bypass = false; }
    });
  }, true);

  // Forms: stop the submit, ask, then submit when confirmed.
  document.addEventListener("submit", function (event) {
    if (bypass) return;
    var form = event.target;
    if (!form.hasAttribute || !form.hasAttribute("data-confirm")) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    ask(form, function () {
      bypass = true;
      try { form.requestSubmit(); } finally { bypass = false; }
    });
  }, true);
})();
