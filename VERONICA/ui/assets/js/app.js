/* VERONICA — application shell: boot probe, navigation, hash router, live status. */
(function () {
  'use strict';

  const VN = window.VN;
  const NAV = [
    { group: 'Assistant', keys: ['dashboard', 'chat', 'voice', 'meetings', 'neural'] },
    { group: 'Intelligence', keys: ['models', 'memory'] },
    { group: 'Operations', keys: ['automation', 'files', 'analytics'] },
    { group: 'System', keys: ['settings', 'status'] },
  ];

  const view = document.getElementById('view');
  const navEl = document.getElementById('nav');
  const app = document.getElementById('app');
  const bootScreen = document.getElementById('boot');
  const bootState = document.getElementById('boot-state');
  const bootHint = document.getElementById('boot-hint');

  let currentKey = null;
  let currentCleanup = null;
  let statusTimer = null;
  let clockTimer = null;

  // ── boot ───────────────────────────────────────────────────────────
  async function waitForBackend(attempts) {
    for (let i = 0; i < attempts; i += 1) {
      try {
        const health = await VN.api.get('/api/health');
        return health;
      } catch (err) {
        bootState.textContent = 'Waiting for the backend… (attempt ' + (i + 1) + ' of ' + attempts + ')';
        await new Promise((r) => setTimeout(r, 1200));
      }
    }
    return null;
  }

  function showBootError() {
    bootState.className = 'state err';
    bootState.textContent = 'The VERONICA backend is not reachable at ' + (VN.api.base || location.origin) + '.';
    bootHint.hidden = false;
    bootHint.textContent =
      'Start it from PRANORA/VERONICA:\n\n'
      + '  python -m veronica.server\n\n'
      + 'Then reload this page. If Python is in a conda environment, activate it first.';
    const retry = document.createElement('button');
    retry.className = 'btn primary';
    retry.textContent = 'Retry connection';
    retry.style.marginTop = '14px';
    retry.addEventListener('click', () => { retry.remove(); bootHint.hidden = true; boot(); });
    bootScreen.appendChild(retry);
  }

  // ── navigation ─────────────────────────────────────────────────────
  function buildNav() {
    const groups = NAV.map((group) => {
      const items = group.keys
        .map((key) => VN.pages[key])
        .filter(Boolean)
        .map((page) => (
          '<button class="nav-item" type="button" data-route="' + page.key + '">'
          + VN.icon(page.icon) + '<span>' + VN.escapeHtml(page.title) + '</span></button>'
        ))
        .join('');
      if (!items) return '';
      return '<div class="nav-group">' + VN.escapeHtml(group.group) + '</div>' + items;
    });
    navEl.innerHTML = groups.join('');
  }

  function closeNav() { app.classList.remove('nav-open'); }

  function setActive(key) {
    navEl.querySelectorAll('[data-route]').forEach((node) => {
      node.classList.toggle('active', node.dataset.route === key);
    });
  }

  function go(key) {
    if (!VN.pages[key]) key = 'dashboard';
    if (location.hash !== '#/' + key) {
      location.hash = '#/' + key;
      return;
    }
    renderRoute(key);
  }

  async function renderRoute(key) {
    const page = VN.pages[key] || VN.pages.dashboard;
    if (!page) return;

    if (typeof currentCleanup === 'function') {
      try { currentCleanup(); } catch (err) { console.error(err); }
    }
    currentCleanup = null;
    currentKey = page.key;
    setActive(page.key);
    closeNav();

    document.getElementById('page-title').textContent = page.title;
    document.getElementById('page-subtitle').textContent = page.subtitle || '';
    document.title = page.title + ' — VERONICA';
    view.scrollTop = 0;
    view.innerHTML = '';

    const container = document.createElement('div');
    container.className = 'page';
    view.appendChild(container);

    try {
      const cleanup = await page.render(container);
      if (typeof cleanup === 'function') currentCleanup = cleanup;
      else if (typeof page.destroy === 'function') currentCleanup = page.destroy.bind(page);
    } catch (err) {
      console.error(err);
      container.innerHTML =
        '<div class="panel"><div class="panel-body">'
        + '<h3 style="margin-bottom:6px">This page could not load</h3>'
        + '<p class="muted small">' + VN.escapeHtml(err.message || String(err)) + '</p>'
        + '<button class="btn" type="button" data-retry>Retry</button>'
        + '</div></div>';
      const retry = container.querySelector('[data-retry]');
      if (retry) retry.addEventListener('click', () => renderRoute(key));
    }
  }

  // ── live status ────────────────────────────────────────────────────
  function setPill(node, text, kind) {
    if (!node) return;
    node.className = 'pill' + (kind ? ' ' + kind : '');
    const label = node.querySelector('[data-role="text"]');
    if (label) label.textContent = text;
  }

  function applyPersonaChrome(persona) {
    const isUltron = persona === 'ULTRON';
    document.body.classList.toggle('persona-ultron', isUltron);
    const orb = document.querySelector('.brand-orb');
    const nameEl = document.querySelector('.brand-name');
    if (orb) orb.textContent = isUltron ? 'U' : 'V';
    if (nameEl) nameEl.textContent = isUltron ? 'ULTRON' : 'VERONICA';
    const pNode = document.getElementById('top-persona');
    if (pNode) setPill(pNode, isUltron ? 'ULTRON mode' : 'VERONICA mode', isUltron ? 'err' : 'ok');
  }

  async function refreshStatus() {
    try {
      const health = await VN.api.get('/api/health');
      VN.state.health = health;
      applyPersonaChrome((health.persona || health.app || 'ULTRON').toUpperCase());
      setPill(document.getElementById('top-status'), 'online · ' + VN.fmt.duration(health.uptime_seconds), 'ok');
      setPill(document.getElementById('side-status'), 'online', 'ok');
      const modelNode = document.getElementById('top-model');
      if (modelNode) {
        modelNode.className = 'pill mono model-pill';
        const text = modelNode.querySelector('[data-role="text"]');
        if (text) text.textContent = health.provider + ' · ' + health.model;
      }
      setPill(document.getElementById('side-model'), health.model || '—');
      try {
        const wake = await VN.api.get('/api/wake/status');
        const wakeNode = document.getElementById('top-wake');
        if (wake.running) setPill(wakeNode, 'active · listening', 'ok');
        else if (wake.enabled) setPill(wakeNode, 'wake paused', 'warn');
        else setPill(wakeNode, 'wake off', '');
      } catch {
        setPill(document.getElementById('top-wake'), 'wake inactive', 'err');
      }
      VN.state.emit();
    } catch (err) {
      VN.state.health = null;
      setPill(document.getElementById('top-status'), 'offline', 'err');
      setPill(document.getElementById('top-wake'), 'inactive', 'err');
      setPill(document.getElementById('side-status'), 'offline', 'err');
      VN.state.emit();
    }
  }

  function startClock() {
    const node = document.getElementById('top-clock');
    const tick = () => {
      if (node) node.textContent = new Date().toLocaleTimeString(undefined, { hour12: false });
    };
    tick();
    clockTimer = setInterval(tick, 1000);
  }

  function wireShell() {
    const personaBtn = document.getElementById('top-persona');
    if (personaBtn) {
      personaBtn.addEventListener('click', async () => {
        const cur = ((VN.state.health && VN.state.health.persona) || 'ULTRON').toUpperCase();
        const next = cur === 'ULTRON' ? 'VERONICA' : 'ULTRON';
        try {
          await VN.api.post('/api/persona', { persona: next });
          VN.toast('Switched to ' + next + ' persona & voice', { type: 'ok' });
          await refreshStatus();
          renderRoute(currentKey || 'dashboard');
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });
    }

    navEl.addEventListener('click', (ev) => {
      const item = ev.target.closest('[data-route]');
      if (item) go(item.dataset.route);
    });

    document.getElementById('nav-toggle').addEventListener('click', () => {
      app.classList.toggle('nav-open');
    });

    document.addEventListener('click', (ev) => {
      if (app.classList.contains('nav-open')
        && !ev.target.closest('.sidebar')
        && !ev.target.closest('#nav-toggle')) {
        closeNav();
      }
    });

    window.addEventListener('hashchange', () => {
      const key = (location.hash || '').replace(/^#\//, '') || 'dashboard';
      if (key !== currentKey) renderRoute(key);
    });

    window.addEventListener('resize', VN.debounce(() => {
      if (currentKey && VN.pages[currentKey] && VN.pages[currentKey].resize) {
        try { VN.pages[currentKey].resize(); } catch (err) { console.error(err); }
      }
    }, 240));
  }

  async function boot() {
    bootState.textContent = 'Connecting to the local backend…';
    const health = await waitForBackend(16);
    if (!health) { showBootError(); return; }

    bootScreen.hidden = true;
    app.hidden = false;
    buildNav();
    wireShell();
    startClock();

    const initial = (location.hash || '').replace(/^#\//, '') || 'dashboard';
    await renderRoute(initial);

    refreshStatus();
    statusTimer = setInterval(refreshStatus, 12000);
  }

  VN.app = { go, render: renderRoute, refreshStatus };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
