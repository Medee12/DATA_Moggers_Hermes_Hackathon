/* Custom warm-brown themed date picker replacing native Chrome blue date popups. */
(function () {
  var MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
  ];
  var MONTHS_SHORT = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
  ];
  var WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];

  function pad2(n) { return n < 10 ? "0" + n : String(n); }
  function toIso(y, m, d) { return y + "-" + pad2(m + 1) + "-" + pad2(d); }
  function parseIso(val) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(val || "").trim());
    if (!m) return null;
    var y = Number(m[1]), mo = Number(m[2]) - 1, d = Number(m[3]);
    var dt = new Date(y, mo, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== mo || dt.getDate() !== d) return null;
    return { year: y, month: mo, day: d, iso: toIso(y, mo, d) };
  }
  function formatDisplay(iso) {
    var p = parseIso(iso);
    if (!p) return "Select date";
    return pad2(p.day) + "/" + pad2(p.month + 1) + "/" + p.year;
  }

  var openControllers = [];
  function closeAll(except) {
    openControllers.forEach(function (ctrl) {
      if (ctrl !== except) ctrl.close();
    });
  }

  function enhanceDateInput(input) {
    if (!input || input.dataset.ghEnhanced === "1") return;
    input.dataset.ghEnhanced = "1";

    var wrap = document.createElement("span");
    wrap.className = "gh-dp-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var origId = input.id;
    var ariaLabel = input.getAttribute("aria-label") || "Calendar date";
    input.hidden = true;
    input.tabIndex = -1;
    input.setAttribute("aria-hidden", "true");
    if (origId) input.removeAttribute("id");

    var trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "gh-dp-trigger";
    if (origId) trigger.id = origId;
    trigger.setAttribute("aria-label", ariaLabel);
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.setAttribute("aria-expanded", "false");

    var textSpan = document.createElement("span");
    textSpan.className = "gh-dp-value";
    textSpan.textContent = formatDisplay(input.value);

    var iconSpan = document.createElement("span");
    iconSpan.className = "gh-dp-icon";
    iconSpan.setAttribute("aria-hidden", "true");
    iconSpan.innerHTML =
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
      '<rect x="3" y="4" width="18" height="18" rx="3"></rect>' +
      '<line x1="16" y1="2" x2="16" y2="6"></line>' +
      '<line x1="8" y1="2" x2="8" y2="6"></line>' +
      '<line x1="3" y1="10" x2="21" y2="10"></line>' +
      "</svg>";

    trigger.appendChild(textSpan);
    trigger.appendChild(iconSpan);
    wrap.appendChild(trigger);

    var popover = document.createElement("div");
    popover.className = "gh-dp-popover";
    popover.setAttribute("role", "dialog");
    popover.setAttribute("aria-label", "Choose date");
    popover.hidden = true;
    document.body.appendChild(popover);

    var parsedInit = parseIso(input.value) || { year: 2026, month: 11, day: 9, iso: "2026-12-09" };
    var viewYear = parsedInit.year;
    var viewMonth = parsedInit.month;
    var pickingMonth = false;

    function getTodayIso() {
      var now = new Date();
      return toIso(now.getFullYear(), now.getMonth(), now.getDate());
    }

    function setValue(iso) {
      input.value = iso;
      textSpan.textContent = formatDisplay(iso);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function render() {
      popover.innerHTML = "";
      var selectedIso = input.value;
      var todayIso = getTodayIso();

      var head = document.createElement("div");
      head.className = "gh-dp-head";

      var titleBtn = document.createElement("button");
      titleBtn.type = "button";
      titleBtn.className = "gh-dp-month-btn";
      titleBtn.textContent = pickingMonth ? String(viewYear) : MONTHS[viewMonth] + " " + viewYear;
      titleBtn.setAttribute("aria-label", pickingMonth ? "Back to days" : "Choose month");
      titleBtn.addEventListener("click", function () {
        pickingMonth = !pickingMonth;
        render();
      });

      var nav = document.createElement("div");
      nav.className = "gh-dp-nav";

      var prevBtn = document.createElement("button");
      prevBtn.type = "button";
      prevBtn.className = "gh-dp-arrow";
      prevBtn.setAttribute("aria-label", pickingMonth ? "Previous year" : "Previous month");
      prevBtn.innerHTML = "&#8593;";
      prevBtn.addEventListener("click", function () {
        if (pickingMonth) {
          viewYear -= 1;
        } else {
          viewMonth -= 1;
          if (viewMonth < 0) { viewMonth = 11; viewYear -= 1; }
        }
        render();
      });

      var nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "gh-dp-arrow";
      nextBtn.setAttribute("aria-label", pickingMonth ? "Next year" : "Next month");
      nextBtn.innerHTML = "&#8595;";
      nextBtn.addEventListener("click", function () {
        if (pickingMonth) {
          viewYear += 1;
        } else {
          viewMonth += 1;
          if (viewMonth > 11) { viewMonth = 0; viewYear += 1; }
        }
        render();
      });

      nav.appendChild(prevBtn);
      nav.appendChild(nextBtn);
      head.appendChild(titleBtn);
      head.appendChild(nav);
      popover.appendChild(head);

      if (pickingMonth) {
        var mGrid = document.createElement("div");
        mGrid.className = "gh-dp-months";
        MONTHS_SHORT.forEach(function (label, mIdx) {
          var mBtn = document.createElement("button");
          mBtn.type = "button";
          mBtn.className = "gh-dp-month-cell" + (mIdx === viewMonth ? " is-selected" : "");
          mBtn.textContent = label;
          mBtn.addEventListener("click", function () {
            viewMonth = mIdx;
            pickingMonth = false;
            render();
          });
          mGrid.appendChild(mBtn);
        });
        popover.appendChild(mGrid);
      } else {
        var wdRow = document.createElement("div");
        wdRow.className = "gh-dp-weekdays";
        WEEKDAYS.forEach(function (wd) {
          var s = document.createElement("span");
          s.textContent = wd;
          wdRow.appendChild(s);
        });
        popover.appendChild(wdRow);

        var grid = document.createElement("div");
        grid.className = "gh-dp-grid";

        var firstDay = new Date(viewYear, viewMonth, 1);
        var startOffset = (firstDay.getDay() + 6) % 7;
        var daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
        var prevMonthDays = new Date(viewYear, viewMonth, 0).getDate();
        var totalCells = Math.ceil((startOffset + daysInMonth) / 7) * 7;

        for (var i = 0; i < totalCells; i++) {
          var cYear = viewYear;
          var cMonth = viewMonth;
          var cDay;
          var outside = false;

          if (i < startOffset) {
            outside = true;
            cDay = prevMonthDays - startOffset + i + 1;
            cMonth = viewMonth - 1;
            if (cMonth < 0) { cMonth = 11; cYear -= 1; }
          } else if (i >= startOffset + daysInMonth) {
            outside = true;
            cDay = i - (startOffset + daysInMonth) + 1;
            cMonth = viewMonth + 1;
            if (cMonth > 11) { cMonth = 0; cYear += 1; }
          } else {
            cDay = i - startOffset + 1;
          }

          var iso = toIso(cYear, cMonth, cDay);
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "gh-dp-day" +
            (outside ? " is-outside" : "") +
            (iso === selectedIso ? " is-selected" : "") +
            (iso === todayIso ? " is-today" : "");
          btn.textContent = String(cDay);
          btn.setAttribute("aria-label", formatDisplay(iso));
          (function (targetIso) {
            btn.addEventListener("click", function () {
              setValue(targetIso);
              close();
            });
          })(iso);
          grid.appendChild(btn);
        }
        popover.appendChild(grid);
      }

      var foot = document.createElement("div");
      foot.className = "gh-dp-foot";

      var demoBtn = document.createElement("button");
      demoBtn.type = "button";
      demoBtn.className = "gh-dp-foot-btn";
      demoBtn.textContent = "9 Dec";
      demoBtn.addEventListener("click", function () {
        setValue("2026-12-09");
        close();
      });

      var todayBtn = document.createElement("button");
      todayBtn.type = "button";
      todayBtn.className = "gh-dp-foot-btn";
      todayBtn.textContent = "Today";
      todayBtn.addEventListener("click", function () {
        setValue(getTodayIso());
        close();
      });

      foot.appendChild(demoBtn);
      foot.appendChild(todayBtn);
      popover.appendChild(foot);
      if (!popover.hidden) position();
    }

    function position() {
      var tRect = trigger.getBoundingClientRect();
      var pWidth = popover.offsetWidth || 268;
      var pHeight = popover.offsetHeight || 310;
      var gap = 6;

      var left = tRect.left;
      if (left + pWidth > window.innerWidth - 12) {
        left = Math.max(12, tRect.right - pWidth);
      }
      if (left < 12) left = 12;

      var top = tRect.bottom + gap;
      if (top + pHeight > window.innerHeight - 12 && tRect.top > pHeight + gap + 12) {
        top = tRect.top - pHeight - gap;
      }

      popover.style.left = Math.round(left) + "px";
      popover.style.top = Math.round(top) + "px";
    }

    function open() {
      closeAll(controller);
      var current = parseIso(input.value);
      if (current) {
        viewYear = current.year;
        viewMonth = current.month;
      }
      pickingMonth = false;
      render();
      popover.hidden = false;
      trigger.classList.add("is-open");
      trigger.setAttribute("aria-expanded", "true");
      position();
    }

    function close() {
      if (popover.hidden) return;
      popover.hidden = true;
      trigger.classList.remove("is-open");
      trigger.setAttribute("aria-expanded", "false");
    }

    var controller = { open: open, close: close, wrap: wrap };
    openControllers.push(controller);

    trigger.addEventListener("click", function () {
      if (popover.hidden) open();
      else close();
    });

    document.addEventListener("click", function (ev) {
      if (!popover.hidden && !wrap.contains(ev.target) && !popover.contains(ev.target)) close();
    });
    window.addEventListener("scroll", function () {
      if (!popover.hidden) position();
    }, true);
    window.addEventListener("resize", function () {
      if (!popover.hidden) position();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !popover.hidden) {
        close();
        trigger.focus();
      }
    });
  }

  function init() {
    var inputs = document.querySelectorAll('input[type="date"]');
    for (var i = 0; i < inputs.length; i++) {
      enhanceDateInput(inputs[i]);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
