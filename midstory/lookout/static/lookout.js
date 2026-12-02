/* The Lookout's script. Progressive only: every page works without it. No network calls, no storage, no sound.
   F1 to F9 follow the page keys; PageUp and PageDown move between work orders; keys and buttons get a pressed class while
   a pointer is down; the owl says "Hoo." for a second; holding the [▒] box in the title bar resets its colours. */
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
    var f = /^F([1-9])$/.exec(e.key);
    if (f) {
      var key = document.querySelectorAll(".bank a.key")[Number(f[1]) - 1];
      if (key) {
        e.preventDefault();
        go(key);
      }
    } else if (e.key === "PageUp" || e.key === "PageDown") {
      var order = document.querySelector('.nav a[rel="' + (e.key === "PageUp" ? "prev" : "next") + '"]');
      if (order) {
        e.preventDefault();
        go(order);
      }
    }
  });

  var PRESSABLE = "a.key, .crt button, .crt a.tv";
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

  // The colour box: holding it 0.7 s resets this card's colours (the form posts do=reset); a tap rolls (the form's own post).
  var pal = document.getElementById("pal");
  if (pal && pal.form && pal.form.elements["do"]) {
    var holdTimer = 0;
    var held = false;
    var stop = function () {
      window.clearTimeout(holdTimer);
    };
    pal.addEventListener("pointerdown", function () {
      held = false;
      stop();
      holdTimer = window.setTimeout(function () {
        held = true;
        pal.form.elements["do"].value = "reset";
        pal.form.submit();
      }, 700);
    });
    ["pointerup", "pointercancel", "pointerleave"].forEach(function (name) {
      pal.addEventListener(name, stop);
    });
    pal.addEventListener("click", function (e) {
      if (held) {
        e.preventDefault();
        held = false;
      }
    });
    pal.addEventListener("contextmenu", function (e) {
      e.preventDefault();
    });
  }

  // After a colour change the title bar names it for a moment, then shows the page again.
  var where = document.querySelector(".where[data-label]");
  if (where) {
    window.setTimeout(function () {
      where.textContent = where.getAttribute("data-label");
    }, 1600);
  }

  var owl = document.getElementById("owl");
  var say = document.getElementById("say");
  if (owl && say) {
    var before = say.textContent;
    var timer = 0;
    owl.addEventListener("click", function () {
      window.clearTimeout(timer);
      say.textContent = "Hoo.";
      timer = window.setTimeout(function () {
        say.textContent = before;
      }, 1000);
    });
  }
})();
