/**
 * TaarYa — Modern Color-Scheme Controller & Sidebar Collapse Persistence
 * Syncs <meta name="color-scheme"> ("light dark" | "light" | "dark"),
 * localStorage("color-scheme"), cross-tab storage events, and sidebar toggle.
 */
(function () {
  'use strict';

  const SCHEME_KEY = 'color-scheme';
  const LEGACY_KEY = 'taarya-theme';
  const SIDEBAR_KEY = 'taarya-sidebar';

  function metaEl() {
    let meta = document.querySelector('meta[name="color-scheme"]');
    if (!meta) {
      meta = document.createElement('meta');
      meta.name = 'color-scheme';
      meta.content = 'light dark';
      document.head.appendChild(meta);
    }
    return meta;
  }

  function getStoredScheme() {
    try {
      const value = localStorage.getItem(SCHEME_KEY);
      if (value === 'light' || value === 'dark') return value;
    } catch {}
    return null;
  }

  function getSystemScheme() {
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }

  function getRenderedScheme() {
    return getStoredScheme() || getSystemScheme();
  }

  function applyScheme(value) {
    metaEl().content = value === 'light' || value === 'dark' ? value : 'light dark';
    document.documentElement.removeAttribute('data-theme');
    updateToggleLabel();
    updateSettingsButtons();
  }

  function setScheme(choice) {
    try {
      localStorage.removeItem(LEGACY_KEY);
      if (choice === 'light' || choice === 'dark') {
        localStorage.setItem(SCHEME_KEY, choice);
      } else {
        localStorage.removeItem(SCHEME_KEY);
      }
    } catch {}
    applyScheme(choice);
  }

  function toggleTheme() {
    const target = getRenderedScheme() === 'dark' ? 'light' : 'dark';
    if (target === getSystemScheme()) {
      setScheme(null);
    } else {
      setScheme(target);
    }
  }

  function updateToggleLabel() {
    const btn = document.getElementById('theme-toggle');
    if (!btn) return;
    const next = getRenderedScheme() === 'dark' ? 'light' : 'dark';
    btn.setAttribute('aria-label', `Switch to ${next} theme`);
    btn.title = `Switch to ${next} theme`;
  }

  function updateSettingsButtons() {
    const active = getStoredScheme() || 'system';
    document.querySelectorAll('[data-theme-choice]').forEach((btn) => {
      btn.setAttribute('aria-pressed', String(btn.dataset.themeChoice === active));
    });
  }

  /* ── Sidebar Collapse ── */
  function updateSidebarIcon() {
    const btn = document.getElementById('sidebar-toggle');
    const sidebar = document.querySelector('.sidebar');
    if (!btn || !sidebar) return;
    const collapsed = sidebar.classList.contains('collapsed');
    const icon = btn.querySelector('.material-icons');
    if (icon) icon.textContent = collapsed ? 'chevron_right' : 'chevron_left';
    btn.setAttribute('aria-label', collapsed ? 'Expand navigation' : 'Collapse navigation');
    btn.title = collapsed ? 'Expand navigation' : 'Collapse navigation';
  }

  function bindSidebarToggle() {
    const sidebar = document.querySelector('.sidebar');
    const btn = document.getElementById('sidebar-toggle');
    if (!sidebar || !btn) return;
    if (localStorage.getItem(SIDEBAR_KEY) === 'collapsed') {
      sidebar.classList.add('collapsed');
    }
    updateSidebarIcon();
    if (!btn.dataset.bound) {
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        sidebar.classList.toggle('collapsed');
        const collapsed = sidebar.classList.contains('collapsed');
        try { localStorage.setItem(SIDEBAR_KEY, collapsed ? 'collapsed' : 'expanded'); } catch {}
        updateSidebarIcon();
      });
    }
  }

  applyScheme(getStoredScheme());

  window.addEventListener('storage', (event) => {
    if (event.key === SCHEME_KEY) {
      applyScheme(getStoredScheme());
    }
  });

  document.addEventListener('sidebar-ready', bindSidebarToggle);
  document.addEventListener('DOMContentLoaded', () => {
    updateToggleLabel();
    updateSettingsButtons();
    bindSidebarToggle();
    document.getElementById('theme-toggle')?.addEventListener('click', toggleTheme);
    document.querySelectorAll('[data-theme-choice]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const choice = btn.dataset.themeChoice;
        setScheme(choice === 'system' ? null : choice);
      });
    });
  });

  window.TaarYaTheme = {
    getStored: getStoredScheme,
    getSystem: getSystemScheme,
    setScheme,
    toggle: toggleTheme,
  };
})();
