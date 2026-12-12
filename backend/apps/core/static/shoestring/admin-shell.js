'use strict';

(function () {
  var THEME_KEY = 'shoestring-theme';

  function applyTheme(theme) {
    var meta = document.querySelector('meta[name="color-scheme"]');
    var dark = theme === 'dark';
    if (dark) document.documentElement.dataset.theme = 'dark';
    else delete document.documentElement.dataset.theme;
    if (meta) meta.content = dark ? 'dark' : 'light';
    try {
      localStorage.setItem(THEME_KEY, dark ? 'dark' : 'light');
    } catch (error) {}
    var btn = document.getElementById('ss-theme-toggle');
    if (btn) btn.textContent = dark ? 'Light theme' : 'Dark theme';
    if (btn) btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
  }

  function readTheme() {
    try {
      var stored = localStorage.getItem(THEME_KEY);
      if (stored === 'dark' || stored === 'light') return stored;
    } catch (error) {}
    return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
  }

  function bootTheme() {
    applyTheme(readTheme());
    var btn = document.getElementById('ss-theme-toggle');
    if (btn) {
      btn.addEventListener('click', function () {
        applyTheme(readTheme() === 'dark' ? 'light' : 'dark');
        window.dispatchEvent(new Event('shoestring-theme'));
      });
    }
    window.addEventListener('storage', function (event) {
      if (event.key === THEME_KEY) applyTheme(event.newValue === 'dark' ? 'dark' : 'light');
    });
    window.addEventListener('shoestring-theme', function () {
      applyTheme(readTheme());
    });
  }

  var NAV_SCROLL_KEY = 'shoestring-admin-nav-scroll';

  function saveNavScroll(sidebar) {
    try { sessionStorage.setItem(NAV_SCROLL_KEY, String(sidebar.scrollTop)); } catch (error) {}
  }

  function restoreNavScroll(sidebar) {
    try {
      var saved = sessionStorage.getItem(NAV_SCROLL_KEY);
      if (saved !== null) sidebar.scrollTop = Number(saved) || 0;
    } catch (error) {}
    var active = sidebar.querySelector('.ss-side-link[aria-current="page"]');
    if (!active) return;
    var top = active.getBoundingClientRect().top;
    var bottom = active.getBoundingClientRect().bottom;
    var viewTop = sidebar.getBoundingClientRect().top;
    var viewBottom = sidebar.getBoundingClientRect().bottom;
    if (top < viewTop || bottom > viewBottom) {
      active.scrollIntoView({ block: 'center', behavior: 'instant' });
    }
  }

  function filterSidebar(query) {
    var sidebar = document.getElementById('nav-sidebar');
    if (!sidebar) return;
    var needle = (query || '').trim().toLowerCase();
    sidebar.querySelectorAll('.ss-side-group').forEach(function (group) {
      var label = group.querySelector('.ss-side-label');
      var groupText = label ? label.textContent.toLowerCase() : '';
      var groupMatch = needle && groupText.indexOf(needle) !== -1;
      var anyVisible = false;
      group.querySelectorAll('.ss-side-link').forEach(function (link) {
        var text = link.textContent.toLowerCase();
        var show = !needle || groupMatch || text.indexOf(needle) !== -1;
        link.hidden = !show;
        if (show) anyVisible = true;
      });
      group.hidden = needle ? !anyVisible : false;
    });
  }

  function wireNavSearch() {
    var headerSearch = document.getElementById('admin-nav-search');
    var hiddenFilter = document.getElementById('nav-filter');
    if (!headerSearch || !hiddenFilter) return;

    function sync(event) {
      hiddenFilter.value = headerSearch.value;
      filterSidebar(headerSearch.value);
      try {
        sessionStorage.setItem('django.admin.navSidebarFilterValue', headerSearch.value);
      } catch (error) {}
      if (event && event.key === 'Escape') {
        headerSearch.value = '';
        sync();
      }
    }

    headerSearch.addEventListener('input', sync);
    headerSearch.addEventListener('keyup', sync);
    try {
      var stored = sessionStorage.getItem('django.admin.navSidebarFilterValue');
      if (stored) {
        headerSearch.value = stored;
        sync();
      }
    } catch (error) {}
  }

  function wireSidebarToggle() {
    var toggle = document.getElementById('toggle-nav-sidebar');
    var sidebar = document.getElementById('nav-sidebar');
    var main = document.getElementById('main');
    if (!toggle || !sidebar || !main) return;
    var open = localStorage.getItem('django.admin.navSidebarIsOpen');
    if (open === null) open = 'true';
    main.classList.toggle('shifted', open === 'true');
    sidebar.setAttribute('aria-expanded', open);
    toggle.setAttribute('aria-expanded', open);
    toggle.addEventListener('click', function () {
      open = open === 'true' ? 'false' : 'true';
      localStorage.setItem('django.admin.navSidebarIsOpen', open);
      main.classList.toggle('shifted');
      sidebar.setAttribute('aria-expanded', open);
      toggle.setAttribute('aria-expanded', open);
    });
  }

  window.addEventListener('load', function () {
    bootTheme();
    wireNavSearch();
    wireSidebarToggle();
    var sidebar = document.getElementById('nav-sidebar');
    if (sidebar) {
      restoreNavScroll(sidebar);
      sidebar.addEventListener('scroll', function () { saveNavScroll(sidebar); }, { passive: true });
      sidebar.addEventListener('click', function (event) {
        if (event.target.closest('a')) saveNavScroll(sidebar);
      });
    }

    window.addEventListener('keydown', function (event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        var input = document.getElementById('admin-nav-search');
        if (input) {
          event.preventDefault();
          input.focus();
        }
      }
    });
  });
})();