/* VERONICA — System Status */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.status = {
    key: 'status',
    title: 'System Status',
    subtitle: 'Backend components, runtime details and server log',
    icon: 'status',

    async render(root) {
      root.innerHTML = `
        <div class="stack">
          <section class="panel" id="overall-panel">
            <div class="panel-body row"><span class="loading-inline"><span class="spinner"></span> Probing components…</span></div>
          </section>
          <section class="grid cols-2" id="status-grid"></section>
          <section class="panel">
            <div class="panel-head"><h3>Server log</h3><span class="spacer"></span>
              <span class="tiny dim" id="log-path"></span>
              <button class="btn small" type="button" id="refresh-logs">${VN.icon('refresh')} Refresh</button></div>
            <div class="panel-body tight"><div class="log-box" id="log-box">Loading…</div></div>
          </section>
        </div>`;

      const overallPanel = root.querySelector('#overall-panel');
      const grid = root.querySelector('#status-grid');
      const logBox = root.querySelector('#log-box');
      const logPath = root.querySelector('#log-path');

      function overallKind(overall) {
        if (overall === 'healthy') return 'ok';
        if (overall === 'partial') return 'warn';
        return 'err';
      }

      async function loadStatus() {
        try {
          const status = await VN.api.get('/api/status');
          overallPanel.innerHTML = `
            <div class="panel-body row wrap">
              <div style="flex:1;min-width:200px">
                <div class="row" style="gap:10px">
                  <span class="status-dot ${overallKind(status.overall)}"></span>
                  <h3 style="font-size:16px">${esc(status.overall.toUpperCase())}</h3>
                </div>
                <div class="tiny dim" id="status-summary">${status.components.filter((c) => c.status === 'ok').length}
                  of ${status.components.length} components healthy · uptime ${f.duration(status.runtime.uptime_seconds)}</div>
              </div>
              <div class="row wrap">
                <span class="pill mono">v${esc(status.runtime.version)}</span>
                <span class="pill mono">python ${esc(status.runtime.python)}</span>
                <span class="pill mono">pid ${status.runtime.pid}</span>
                <span class="pill mono">${esc(status.runtime.host)}:${status.runtime.port}</span>
              </div>
            </div>`;

          const groups = {};
          status.components.forEach((component) => {
            groups[component.group] = groups[component.group] || [];
            groups[component.group].push(component);
          });

          const componentRows = (items) => items.map((c) => (
            '<div class="status-comp">'
            + '<span class="status-dot ' + (c.status === 'ok' ? 'ok' : c.status === 'warn' ? 'warn' : c.status === 'offline' ? 'offline' : 'error') + '"></span>'
            + '<div class="main-cell"><div class="small">' + esc(c.name) + '</div>'
            + '<div class="tiny dim">' + esc(c.detail || '') + '</div></div>'
            + '<span class="pill ' + (c.status === 'ok' ? 'ok' : c.status === 'warn' ? 'warn' : 'err') + '"><span class="dot"></span>'
            + esc(c.status) + '</span></div>'
          )).join('');

          grid.innerHTML = `
            <div class="panel">
              <div class="panel-head"><h3>Components</h3></div>
              <div class="panel-body tight">
                ${Object.entries(groups).map(([group, items]) =>
                  '<div class="nav-group" style="padding:10px 14px 4px">' + esc(group) + '</div>' + componentRows(items)
                ).join('')}
              </div>
            </div>
            <div class="stack">
              <div class="panel">
                <div class="panel-head"><h3>Runtime</h3></div>
                <div class="panel-body">
                  <dl class="kv">
                    <dt>Platform</dt><dd>${esc(status.runtime.platform)}</dd>
                    <dt>Started</dt><dd>${f.date(status.runtime.started_at)}</dd>
                    <dt>Uptime</dt><dd>${f.duration(status.runtime.uptime_seconds)}</dd>
                    <dt>Process ID</dt><dd>${status.runtime.pid}</dd>
                    <dt>Bind</dt><dd>${esc(status.runtime.host)}:${status.runtime.port}</dd>
                  </dl>
                </div>
              </div>
              <div class="panel">
                <div class="panel-head"><h3>Background services</h3></div>
                <div class="panel-body">
                  <dl class="kv">
                    <dt>Scheduler</dt><dd>${status.automation.running ? 'running' : 'stopped'} · ${status.automation.ticks} ticks · last ${status.automation.last_tick ? f.time(status.automation.last_tick) : 'never'}</dd>
                    <dt>Metrics</dt><dd>${status.metrics.sampler_running ? 'sampling every ' + status.metrics.sample_seconds + 's' : 'stopped'} · ${status.metrics.samples} samples</dd>
                    <dt>Errors</dt><dd>${esc(status.automation.last_error || status.metrics.last_error || 'none')}</dd>
                  </dl>
                </div>
              </div>
            </div>`;
        } catch (err) {
          overallPanel.innerHTML = '<div class="panel-body"><span class="pill err"><span class="dot"></span>offline</span> '
            + esc(err.message) + '</div>';
          grid.innerHTML = '';
        }
      }

      async function loadLogs() {
        try {
          const data = await VN.api.get('/api/logs?lines=200');
          logPath.textContent = data.path;
          logBox.textContent = data.exists
            ? (data.lines.length ? data.lines.join('\n') : '(log file is empty)')
            : 'Log file not created yet.';
          logBox.scrollTop = logBox.scrollHeight;
        } catch (err) {
          logBox.textContent = 'Could not read the log: ' + err.message;
        }
      }

      root.querySelector('#refresh-logs').addEventListener('click', loadLogs);

      await Promise.all([loadStatus(), loadLogs()]);

      const timer = setInterval(loadStatus, 10000);
      return () => clearInterval(timer);
    },
  };
})();
