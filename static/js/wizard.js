/* Dovix Idea Bank: step-by-step forms.
   A form with data-wizard shows one .wizard-step at a time, checks the current step before Continue,
   and ends on a review screen built from the answers. Values stay in the form between steps. */
(function () {
  "use strict";

  function setHidden(el, hidden) {
    if (el) el.hidden = hidden;
  }

  function labelText(group) {
    var label = group.querySelector(".form-label");
    if (label) return label.textContent.replace("*", "").trim();
    var choice = group.querySelector("[data-label]");
    return choice ? choice.getAttribute("data-label") : "";
  }

  function valueText(group) {
    var choiceGroup = group.querySelector(".choice-group");
    if (choiceGroup) {
      var checked = choiceGroup.querySelector("input:checked");
      if (!checked) return "";
      var card = checked.closest(".choice-card");
      return card ? card.textContent.trim() : checked.value;
    }
    var select = group.querySelector("select");
    if (select) {
      var option = select.options[select.selectedIndex];
      return option && option.value ? option.text.trim() : "";
    }
    var checkboxes = group.querySelectorAll("input[type=checkbox]");
    if (checkboxes.length > 1) {
      // Multi-choice list (for example sectors): show every ticked option.
      var ticked = Array.prototype.filter.call(checkboxes, function (box) { return box.checked; });
      return ticked.map(function (box) {
        var label = box.closest("label");
        return label ? label.textContent.trim() : box.value;
      }).join(", ");
    }
    if (checkboxes.length === 1) return checkboxes[0].checked ? "Yes" : "No";
    var field = group.querySelector("input, textarea");
    return field ? field.value.trim() : "";
  }

  function init(form) {
    var steps = Array.prototype.slice.call(form.querySelectorAll(".wizard-step"));
    var review = form.querySelector("[data-review]");
    var reviewList = form.querySelector("[data-review-list]");
    var back = form.querySelector("[data-back]");
    var next = form.querySelector("[data-next]");
    var submit = form.querySelector("[data-submit]");
    var progress = form.querySelector("[data-progress-steps]");
    var reviewIndex = steps.length;
    var current = 0;
    var dots = [];

    form.classList.add("wizard-ready");

    steps.forEach(function (step, index) {
      var item = document.createElement("li");
      item.className = "wizard-dot";
      item.innerHTML = '<span class="wizard-dot-num">' + (index + 1) + "</span>";
      var text = document.createElement("span");
      text.textContent = step.getAttribute("data-step-title") || "Step " + (index + 1);
      item.appendChild(text);
      progress.appendChild(item);
      dots.push(item);
    });
    var reviewDot = document.createElement("li");
    reviewDot.className = "wizard-dot";
    reviewDot.innerHTML = '<span class="wizard-dot-num">' + (reviewIndex + 1) + "</span><span>Check answers</span>";
    progress.appendChild(reviewDot);
    dots.push(reviewDot);

    function buildReview() {
      reviewList.textContent = "";
      steps.forEach(function (step, index) {
        var section = document.createElement("div");
        section.className = "review-section";
        var head = document.createElement("div");
        head.className = "review-section-head";
        var title = document.createElement("h3");
        title.textContent = step.getAttribute("data-step-title") || "Step " + (index + 1);
        title.className = "h4";
        var change = document.createElement("button");
        change.type = "button";
        change.className = "btn btn-ghost btn-sm";
        change.textContent = "Change";
        change.addEventListener("click", function () { show(index, true); });
        head.appendChild(title);
        head.appendChild(change);
        section.appendChild(head);

        var list = document.createElement("dl");
        list.className = "review-list";
        step.querySelectorAll(".form-group").forEach(function (group) {
          var label = labelText(group);
          if (!label) return;
          var row = document.createElement("div");
          row.className = "review-row";
          var dt = document.createElement("dt");
          dt.textContent = label;
          var dd = document.createElement("dd");
          var value = valueText(group);
          dd.textContent = value || "Not added";
          if (!value) dd.className = "ui-secondary";
          row.appendChild(dt);
          row.appendChild(dd);
          list.appendChild(row);
        });
        section.appendChild(list);
        reviewList.appendChild(section);
      });
    }

    function validateStep(index) {
      var fields = steps[index].querySelectorAll("input, select, textarea");
      var firstBad = null;
      Array.prototype.forEach.call(fields, function (field) {
        if (field.name === "csrfmiddlewaretoken" || field.disabled || field.type === "hidden") return;
        if (!field.checkValidity()) {
          field.setAttribute("aria-invalid", "true");
          if (!firstBad) firstBad = field;
        } else {
          field.removeAttribute("aria-invalid");
        }
      });
      if (firstBad) {
        firstBad.reportValidity();
        firstBad.focus();
        return false;
      }
      return true;
    }

    function show(index, scroll) {
      current = Math.max(0, Math.min(index, reviewIndex));
      steps.forEach(function (step, i) { setHidden(step, i !== current); });
      setHidden(review, current !== reviewIndex);
      setHidden(back, current === 0);
      setHidden(next, current >= reviewIndex);
      setHidden(submit, current < reviewIndex);
      dots.forEach(function (dot, i) {
        dot.classList.toggle("is-done", i < current);
        dot.classList.toggle("is-current", i === current);
        if (i === current) dot.setAttribute("aria-current", "step");
        else dot.removeAttribute("aria-current");
      });
      if (current === reviewIndex) buildReview();
      // Only move the page when the user changes step, and only if the form is out of view.
      // On first load the page stays at the top, so the title and intro are visible.
      if (scroll && form.getBoundingClientRect().top < 0) {
        window.scrollTo({ top: form.getBoundingClientRect().top + window.pageYOffset - 90, behavior: "auto" });
      }
      var firstField = current < reviewIndex ? steps[current].querySelector("input:not([type=hidden]), select, textarea") : null;
      if (firstField && !firstField.matches(":checked")) firstField.focus({ preventScroll: true });
    }

    back.addEventListener("click", function () { show(current - 1, true); });
    next.addEventListener("click", function () {
      if (validateStep(current)) show(current + 1, true);
    });

    // Enter in a text field must not submit before the review step.
    form.addEventListener("submit", function (event) {
      if (current < reviewIndex) {
        event.preventDefault();
        next.click();
        return;
      }
      if (form.dataset.submitted === "1") {
        event.preventDefault();
        return;
      }
      form.dataset.submitted = "1";
    });

    // Choice cards show their selected state, also in browsers without :has().
    form.addEventListener("change", function (event) {
      var input = event.target;
      if (!input.matches || !input.matches(".choice-card input")) return;
      var group = input.closest(".choice-group");
      group.querySelectorAll(".choice-card").forEach(function (card) {
        card.classList.toggle("is-selected", card.querySelector("input").checked);
      });
    });

    // After a failed server check, open the first step that has an error.
    var errorStep = steps.findIndex(function (step) { return step.querySelector(".form-error"); });
    show(errorStep >= 0 ? errorStep : 0);
  }

  document.querySelectorAll("form[data-wizard]").forEach(init);
})();
