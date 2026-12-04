/* The Lookout's script. Progressive only: every page works without it. No network calls, no storage, no sound.
   F1 to F4 press the four page buttons (Waiting, Today, Changes, More); PageUp and PageDown move between waiting cards;
   buttons and page buttons get a pressed class while a pointer is down; choosing a theme previews it (Save keeps it), and the
   arrow keys then step through the themes. */
(function () {
  "use strict";

  function typing(el) {
    return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  }

  function go(link) {
    if (link && link.href) {
      window.location.assign(link.href);
    }
  }

  document.addEventListener("keydown", function (e) {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || typing(e.target)) {
      return;
    }
    var f = /^F([1-4])$/.exec(e.key);
    if (f) {
      var button = document.querySelectorAll(".strip a")[Number(f[1]) - 1];
      if (button) {
        e.preventDefault();
        go(button);
      }
    } else if (e.key === "PageUp" || e.key === "PageDown") {
      var card = document.querySelector('.navrow a[rel="' + (e.key === "PageUp" ? "prev" : "next") + '"]');
      if (card) {
        e.preventDefault();
        go(card);
      }
    }
  });

  // The theme picker: choosing a theme only previews it, so the arrow keys can step through the choices; the Save button
  // keeps it (the form works the same without the script). Leaving the page without saving keeps nothing.
  function themeRadio(el) {
    var form = el && el.form;
    return !!el && el.name === "theme" && el.type === "radio" && !!form && form.getAttribute("action") === "/theme";
  }

  document.addEventListener("change", function (e) {
    var radio = e.target;
    if (themeRadio(radio)) {
      document.body.setAttribute("data-theme", radio.value);
      radio.focus(); // Safari on a Mac doesn't focus a radio button that is clicked, so the arrow keys would scroll instead
    }
  });

  // The arrow keys step through the themes from the one chosen, wrapping at the ends, and preview each. The script moves the
  // choice itself rather than leave it to the browser, so it works the same in every browser and the app's web views.
  var THEME_STEP = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 };
  document.addEventListener("keydown", function (e) {
    var step = THEME_STEP[e.key];
    if (!step || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !themeRadio(e.target)) {
      return;
    }
    var radios = e.target.form.querySelectorAll('input[type="radio"][name="theme"]');
    var at = Array.prototype.indexOf.call(radios, e.target);
    if (at < 0 || radios.length < 2) {
      return;
    }
    e.preventDefault();
    var next = radios[(at + step + radios.length) % radios.length];
    next.checked = true;
    next.focus();
    document.body.setAttribute("data-theme", next.value);
  });

  var PRESSABLE = ".strip a, .org button, .org a.btn";
  document.addEventListener("pointerdown", function (e) {
    var el = e.target.closest ? e.target.closest(PRESSABLE) : null;
    if (el) {
      el.classList.add("down");
    }
  });
  function release() {
    var down = document.querySelectorAll(".down");
    for (var i = 0; i < down.length; i++) {
      down[i].classList.remove("down");
    }
  }
  document.addEventListener("pointerup", release);
  document.addEventListener("pointercancel", release);
})();

/* The clock in the title row keeps time. The server writes it when the page is made; a page left open for hours would show an
   old time, so once a minute it is redrawn in the Lookout's own zone (the clock's data-zone), in the server's format: "Thu 3 Dec"
   and "23:12" (24-hour, no leading zero on the hour). A zone the browser doesn't know leaves the clock as served. */
(function () {
  "use strict";

  function clockParts(date, zone) {
    var parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: zone, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hourCycle: "h23"
    }).formatToParts(date);
    var p = {};
    for (var i = 0; i < parts.length; i++) {
      p[parts[i].type] = parts[i].value;
    }
    return { day: p.weekday + " " + p.day + " " + p.month.slice(0, 3), clock: String(Number(p.hour) % 24) + ":" + p.minute };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { clockParts: clockParts }; // for the test that checks the format against the server's
  }
  if (typeof document === "undefined") {
    return;
  }

  function tick() {
    var el = document.querySelector(".clock[data-zone]");
    if (!el) {
      return;
    }
    var now;
    try {
      now = clockParts(new Date(), el.getAttribute("data-zone"));
    } catch (e) {
      return; // the zone is not one this browser knows
    }
    var day = el.querySelector(".day");
    if (day) {
      day.textContent = now.day + " · ";
    }
    var last = el.lastChild;
    if (last && last.nodeType === 3) {
      last.nodeValue = now.clock;
    }
  }

  if (document.querySelector(".clock[data-zone]")) {
    tick();
    window.setInterval(tick, 60000);
  }
})();
