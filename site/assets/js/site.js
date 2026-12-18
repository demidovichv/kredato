/* Kredato — минимальный vanilla JS (без библиотек). Поверх style.css. */
(function () {
  "use strict";

  /* В6: sticky-cta — показать .show после скролла 60% страницы,
     закрытие навсегда через localStorage (уважение пользователя = анти-спам). */
  var cta = document.getElementById("stickyCta");
  if (cta) {
    var dismissed = false;
    try { dismissed = localStorage.getItem("k_ctu") === "1"; } catch (e) {}
    if (!dismissed) {
      var onScroll = function () {
        var h = document.documentElement.scrollHeight - window.innerHeight;
        if (h > 0 && window.scrollY > 0.6 * h) {
          cta.classList.add("show");
        } else {
          cta.classList.remove("show");
        }
      };
      window.addEventListener("scroll", onScroll, { passive: true });
      onScroll();
    }
    var closeBtn = cta.querySelector(".close");
    if (closeBtn) {
      closeBtn.addEventListener("click", function () {
        cta.classList.remove("show");
        try { localStorage.setItem("k_ctu", "1"); } catch (e) {}
      });
    }
  }

  /* В0: переключатель темы тёмный/светлый с сохранением в localStorage */
  var htmlEl = document.documentElement;
  var themeBtn = document.querySelector(".theme-toggle");
  var themeIcon = themeBtn ? themeBtn.querySelector(".theme-icon") : null;
  function applyTheme(theme) {
    if (theme === "light") {
      htmlEl.classList.remove("theme-dark");
      htmlEl.classList.add("theme-light");
      if (themeIcon) themeIcon.textContent = "☀️";
    } else {
      htmlEl.classList.remove("theme-light");
      htmlEl.classList.add("theme-dark");
      if (themeIcon) themeIcon.textContent = "🌙";
    }
  }
  function getSavedTheme() {
    try { return localStorage.getItem("k_theme"); } catch (e) { return null; }
  }
  function saveTheme(theme) {
    try { localStorage.setItem("k_theme", theme); } catch (e) {}
  }
  var saved = getSavedTheme();
  if (saved) {
    applyTheme(saved);
  } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
    applyTheme("light");
  } else {
    applyTheme("dark");
  }
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      var isDark = htmlEl.classList.contains("theme-dark");
      applyTheme(isDark ? "light" : "dark");
      saveTheme(isDark ? "light" : "dark");
    });
  }

  /* В9: бургер — переключение класса open на nav (mobile). */
  var toggle = document.querySelector(".nav-toggle");
  var nav = document.querySelector("header.site nav");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    /* закрываем меню при клике по ссылке (мобайл) */
    nav.querySelectorAll("a").forEach(function (a) {
      a.addEventListener("click", function () {
        nav.classList.remove("open");
        toggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  /* В4: tabs rates-ticker — переключение .hidden панелей + live load from rates.json. */
  var ticker = document.querySelector('.rates-ticker');
  if (ticker) {
    var buttons = ticker.querySelectorAll('.tabs button');
    var panels = ticker.querySelectorAll('.panel');
    buttons.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var period = btn.getAttribute('data-period');
        buttons.forEach(function (b) {
          b.setAttribute('aria-selected', b === btn ? 'true' : 'false');
        });
        panels.forEach(function (p) {
          p.classList.toggle('hidden', p.getAttribute('data-panel') !== period);
        });
      });
    });

    var accentEl = ticker.querySelector('.val');
    var captionEl = ticker.querySelector('.caption');
    var introEl = ticker.querySelector('h3');
    var currentPeriod = '6m';
    function applyPeriod(period, data) {
      var p = data.periods && data.periods[period];
      if (!p) return;
      if (introEl && data.updated_at) {
        var d = new Date(data.updated_at);
        var dateStr = isNaN(d) ? '' : d.toLocaleDateString('ru-RU');
        introEl.textContent = 'Ставки на ' + (dateStr || 'сегодня') + ' (по открытым данным)';
      }
      var map = { 'Вклады': 'deposits', 'Ипотека': 'mortgage', 'Кредиты': 'loans' };
      var panel = ticker.querySelector('.panel[data-panel="' + period + '"]');
      if (!panel) panel = ticker.querySelector('.panel');
      var rows = panel ? panel.querySelectorAll('.row') : [];
      rows.forEach(function (row) {
        var label = row.querySelector('span');
        var val = row.querySelector('.val');
        var key = label ? map[label.textContent.trim()] : '';
        if (!key) return;
        if (val && p[key]) val.textContent = p[key];
      });
      if (captionEl && data.caption) captionEl.textContent = data.caption;
    }
    try {
      fetch('/assets/data/rates.json?' + Date.now(), { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (data) {
        applyPeriod(currentPeriod, data);
        buttons.forEach(function (btn) {
          btn.addEventListener('click', function () {
            var period = btn.getAttribute('data-period');
            currentPeriod = period;
            applyPeriod(period, data);
          });
        });
      }).catch(function () {});
    } catch (e) {}
  }

  /* В5: sequence appearance — карточки появляются по одной при скролле в зону видимости */
  (function () {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.15, rootMargin: '0px 0px -50px 0px' });

    document.querySelectorAll('.seq-item').forEach(function (el) {
      observer.observe(el);
    });
  })();
})();
