/* Dovix Idea Bank - shared front-end behaviour. Vanilla JavaScript only. */
(function () {
  "use strict";

  // ----- Mobile navigation -------------------------------------------------
  var toggle = document.querySelector("[data-nav-toggle]");
  var nav = document.getElementById("primary-nav");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // ----- Sidebar drawer on small screens ------------------------------------
  var sidebar = document.getElementById("app-sidebar");
  var sidebarToggle = document.querySelector("[data-sidebar-toggle]");
  var sidebarBackdrop = document.querySelector(".sidebar-backdrop");
  if (sidebar && sidebarToggle && sidebarBackdrop) {
    var setSidebar = function (open) {
      sidebar.classList.toggle("is-open", open);
      sidebarBackdrop.hidden = !open;
      sidebarToggle.setAttribute("aria-expanded", open ? "true" : "false");
      document.body.classList.toggle("sidebar-open", open);
    };
    sidebarToggle.addEventListener("click", function () {
      setSidebar(!sidebar.classList.contains("is-open"));
    });
    document.querySelectorAll("[data-sidebar-close]").forEach(function (el) {
      el.addEventListener("click", function () { setSidebar(false); });
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") setSidebar(false);
    });
  }

  // ----- Flash messages ----------------------------------------------------
  document.querySelectorAll("[data-flash-close]").forEach(function (button) {
    button.addEventListener("click", function () {
      var flash = button.closest("[data-flash]");
      if (flash) flash.remove();
    });
  });
  document.querySelectorAll("[data-flash].flash-success, [data-flash].flash-info").forEach(function (flash) {
    setTimeout(function () {
      flash.style.transition = "opacity 0.4s";
      flash.style.opacity = "0";
      setTimeout(function () { flash.remove(); }, 400);
    }, 6000);
  });

  // ----- Shared helpers for AJAX features (used from Development Step 3) ---
  window.DIB = window.DIB || {};

  window.DIB.getCookie = function (name) {
    var match = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
    return match ? decodeURIComponent(match[2]) : null;
  };

  // Sends JSON with CSRF protection. Resolves with parsed JSON or rejects with an Error.
  window.DIB.postJSON = function (url, payload) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": window.DIB.getCookie("csrftoken") || "",
        "Accept": "application/json"
      },
      body: JSON.stringify(payload || {})
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) {
          throw new Error(data.error || "Something went wrong. Please try again.");
        }
        return data;
      });
    });
  };

  // Disables a button and swaps its label while an async action is running.
  window.DIB.setBusy = function (button, busy, busyLabel) {
    if (!button) return;
    if (busy) {
      button.dataset.originalLabel = button.innerHTML;
      button.disabled = true;
      button.innerHTML = '<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> ' + (busyLabel || "Working...");
    } else {
      button.disabled = false;
      if (button.dataset.originalLabel) button.innerHTML = button.dataset.originalLabel;
    }
  };
})();


// ----- Page loader: the idea bulb while a page loads or AI work runs -----
(function () {
  "use strict";
  var loader = document.getElementById("idea-loader");
  if (!loader) return;
  var timer = null;

  var show = function () {
    loader.hidden = false;
    document.body.classList.add("is-loading");
    // Safety net: never leave the overlay stuck if a request is lost.
    clearTimeout(timer);
    timer = setTimeout(hide, 120000);
  };
  var hide = function () {
    clearTimeout(timer);
    loader.hidden = true;
    document.body.classList.remove("is-loading");
  };
  window.DIB = window.DIB || {};
  window.DIB.showLoader = show;
  window.DIB.hideLoader = hide;

  // Links to other pages. Runs after the page's own click handlers, so a cancelled confirm() does not show it.
  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest ? event.target.closest("a[href]") : null;
    if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
    if (link.hasAttribute("data-no-loader")) return;
    var url = new URL(link.href, window.location.href);
    if (url.origin !== window.location.origin) return;
    var samePage = url.pathname === window.location.pathname && url.search === window.location.search;
    if (samePage && url.hash) return; // in-page anchor, no navigation
    show();
  });

  // Forms, including AI generation buttons. Also after the page's own submit handlers.
  document.addEventListener("submit", function (event) {
    if (event.defaultPrevented) return;
    if (event.target.hasAttribute && event.target.hasAttribute("data-no-loader")) return;
    show();
  });

  // Back and forward cache: the page comes back with the overlay still on; clear it.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) hide();
  });
})();


// ----- Show or hide password: an eye button on every password field -----
(function () {
  "use strict";
  var fields = document.querySelectorAll('input[type="password"]');
  fields.forEach(function (input) {
    if (input.closest(".password-field")) return;
    var wrap = document.createElement("span");
    wrap.className = "password-field";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var button = document.createElement("button");
    button.type = "button";
    button.className = "password-toggle";
    button.setAttribute("aria-label", "Show password");
    button.setAttribute("aria-pressed", "false");
    button.innerHTML = '<i class="fa-regular fa-eye" aria-hidden="true"></i>';
    button.addEventListener("click", function () {
      var showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.setAttribute("aria-pressed", showing ? "false" : "true");
      button.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      button.innerHTML = '<i class="fa-regular ' + (showing ? "fa-eye" : "fa-eye-slash") + '" aria-hidden="true"></i>';
    });
    wrap.appendChild(button);
  });
})();

// ----- Multi-select dropdown: open/close the menu, show the ticked options on the button -----
(function () {
  var PLACEHOLDER = "Choose one or more sectors";
  function menuOf(root) { return root.querySelector(".multi-select-menu"); }
  function setOpen(root, open) {
    var menu = menuOf(root);
    var button = root.querySelector("[data-multi-select-summary]");
    if (!menu || !button) return;
    menu.hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    root.classList.toggle("is-open", open);
  }
  function refresh(root) {
    var button = root.querySelector("[data-multi-select-summary]");
    if (!button) return;
    var names = Array.prototype.map.call(root.querySelectorAll("input[type=checkbox]:checked"), function (box) {
      var label = box.closest("label");
      return label ? label.textContent.trim() : box.value;
    });
    var text = button.querySelector(".multi-select-text");
    if (!text) {
      text = document.createElement("span");
      text.className = "multi-select-text";
      button.textContent = "";
      button.appendChild(text);
    }
    // Show only the first ticked option; the count shows how many more are ticked.
    text.textContent = names.length
      ? names[0] + (names.length > 1 ? " +" + (names.length - 1) : "")
      : PLACEHOLDER;
    button.classList.toggle("has-value", names.length > 0);
    root.querySelectorAll(".multi-select-option").forEach(function (option) {
      var box = option.querySelector("input[type=checkbox]");
      option.classList.toggle("is-checked", !!(box && box.checked));
    });
  }
  document.querySelectorAll("[data-multi-select]").forEach(function (root) {
    refresh(root);
    setOpen(root, false);
    root.querySelector("[data-multi-select-summary]").addEventListener("click", function () {
      setOpen(root, menuOf(root).hidden);
    });
    root.addEventListener("change", function () { refresh(root); });
  });
  document.addEventListener("click", function (event) {
    document.querySelectorAll("[data-multi-select].is-open").forEach(function (root) {
      if (!root.contains(event.target)) setOpen(root, false);
    });
  });
})();
