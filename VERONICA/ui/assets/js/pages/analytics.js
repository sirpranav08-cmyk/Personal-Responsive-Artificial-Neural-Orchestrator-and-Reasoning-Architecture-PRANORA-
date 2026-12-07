/* VERONICA — System Analytics */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.analytics = {
    key: 'analytics',
    title: 'System Analytics',
    subtitle: 'Live resource usage and measured inference statistics',
    icon: 'analytics',

    async render(root) {
      let analytics = null;
      let history = [];
      try {
        const results = await Promise.all([
          VN.api.get('/api/analytics'),
          VN.api.get('/api/system/history'),
        ]);
        analytics = results[0];
        history = results[1].history || [];
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Analytics unavailable: ' + esc(err.message) + '</div></div>';
        return;
      }

      const latency = analytics.latency || {};
      const chat = analytics.conversations || {};
      const latest = history[history.length - 1] || {};

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-4" id="ana-cards"></section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>CPU & RAM</h3><span class="spacer"></span>
                <span class="badge live">live</span><span class="tiny dim">every 3 s</span></div>
              <div class="panel-body">
                <canvas class="chart-canvas" id="ana-chart" style="height:150px"></canvas>
                <div class="chart-legend" style="margin-top:8px">
                  <span><i style="background:#3ee7ff"></i>CPU %</span>
                  <span><i style="background:#a06bff"></i>RAM %</span>
                  <span><i style="background:#3ddc97"></i>Process CPU %</span>
                </div>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Response latency</h3><span class="spacer"></span>
                <span class="tiny dim">${latency.count || 0} measured replies</span></div>
              <div class="panel-body">
                ${latency.count
                  ? '<div style="display:grid;gap:12px">'
                    + latencyRow('Median (p50)', latency.p50, latency.max)
                    + latencyRow('95th percentile', latency.p95, latency.max)
                    + latencyRow('Fastest', latency.min, latency.max)
                    + latencyRow('Slowest', latency.max, latency.max)
                    + '</div>'
                  : '<div class="empty">No responses have been measured yet. Send a message in AI Chat.</div>'}
                <div class="divider"></div>
                <div class="row" style="justify-content:space-between">
                  <span class="small dim">Tokens generated</span>
                  <span class="small mono">${chat.total_tokens ? f.num(chat.total_tokens) : 'Not reported by the provider'}</span>
                </div>
              </div>
            </div>
          </section>

          <section class="grid cols-3">
            <div class="panel">
              <div class="panel-head"><h3>Inference</h3></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Provider</dt><dd>${esc(analytics.active.provider)}</dd>
                  <dt>Model</dt><dd>${esc(analytics.active.model)}</dd>
                  <dt>Messages</dt><dd>${f.num(chat.messages)}</dd>
                  <dt>Conversations</dt><dd>${f.num(chat.conversations)}</dd>
                  <dt>Today</dt><dd>${f.num(chat.messages_today)} messages</dd>
                </dl>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>PRANAV-LLM</h3><span class="spacer"></span>
                <span class="badge">experimental</span></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Status</dt><dd>${esc(analytics.pranav.load_status)}</dd>
                  <dt>Parameters</dt><dd>${analytics.pranav.parameters ? f.num(analytics.pranav.parameters) : 'Not available'}</dd>
                  <dt>Load time</dt><dd>${analytics.pranav.load_seconds !== null && analytics.pranav.load_seconds !== undefined ? analytics.pranav.load_seconds + ' s' : 'Not loaded'}</dd>
                  <dt>Generations</dt><dd>${f.num(analytics.pranav.generations)}</dd>
                  <dt>Last generation</dt><dd>${analytics.pranav.last_generation_seconds !== null && analytics.pranav.last_generation_seconds !== undefined ? analytics.pranav.last_generation_seconds + ' s' : 'Not available'}</dd>
                </dl>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Workspace</h3></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Uptime</dt><dd>${f.duration(analytics.uptime_seconds)}</dd>
                  <dt>Memories</dt><dd>${f.num((analytics.memory || {}).total)}</dd>
                  <dt>Documents</dt><dd>${f.num((analytics.documents || {}).count)}</dd>
                  <dt>Automations</dt><dd>${f.num((analytics.automation || {}).total)} (${f.num((analytics.automation || {}).enabled)} active)</dd>
                  <dt>Sampler</dt><dd>${(analytics.metrics || {}).sampler_running ? 'running' : 'stopped'}</dd>
                </dl>
              </div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Host resources</h3><span class="spacer"></span>
              <span class="tiny dim">read from psutil</span></div>
            <div class="panel-body">
              <div class="grid cols-4" id="ana-host"></div>
              <p class="tiny dim" style="margin:14px 0 0">
                Values come from the machine running the VERONICA backend. Missing sensors (for example battery on a desktop)
                are shown as "Not available" rather than estimated.
              </p>
            </div>
          </section>
        </div>`;

      const chart = root.querySelector('#ana-chart');
      const draw = (rows) => {
        VN.charts.line(chart, [
          { values: rows.map((r) => r.cpu_percent), color: '#3ee7ff' },
          { values: rows.map((r) => r.ram_percent), color: '#a06bff' },
          { values: rows.map((r) => r.process_cpu_percent), color: '#3ddc97', fill: false },
        ], { min: 0, max: 100 });
      };
      draw(history);

      function paintCards(rows) {
        const sample = rows[rows.length - 1] || latest;
        const cards = [
          card('CPU', sample.cpu_percent === undefined || sample.cpu_percent === null ? 'Not available' : f.pct(sample.cpu_percent), sample.cpu_count ? sample.cpu_count + ' logical cores' : '', 'cpu'),
          card('RAM', sample.ram_percent === undefined ? 'Not available' : f.pct(sample.ram_percent), sample.ram_total_bytes ? f.bytes(sample.ram_used_bytes) + ' of ' + f.bytes(sample.ram_total_bytes) : '', 'memory'),
          card('Process memory', sample.process_rss_bytes ? f.bytes(sample.process_rss_bytes) : 'Not available', sample.process_threads ? sample.process_threads + ' threads' : '', 'analytics'),
          card('Disk', sample.disk_percent === undefined || sample.disk_percent === null ? 'Not available' : f.pct(sample.disk_percent), sample.disk_total_bytes ? f.bytes(sample.disk_free_bytes) + ' free' : '', 'files'),
        ];
        root.querySelector('#ana-cards').innerHTML = cards.join('');

        const host = [
          card('Battery', sample.battery ? sample.battery.percent + '%' : 'Not available', sample.battery ? (sample.battery.plugged ? 'plugged in' : 'on battery') : 'no battery sensor', 'spark'),
          card('App uptime', f.duration(sample.app_uptime_seconds || analytics.uptime_seconds), 'since backend start', 'clock'),
          card('Median reply', latency.p50 === null ? 'Not available' : f.ms(latency.p50), latency.count + ' samples', 'analytics'),
          card('Failed runs', f.num((analytics.automation || {}).failed_runs), 'automation history', 'alert'),
        ];
        root.querySelector('#ana-host').innerHTML = host.join('');
      }

      paintCards(history);

      const timer = setInterval(async () => {
        try {
          const res = await VN.api.get('/api/system/history');
          const rows = res.history || [];
          draw(rows);
          paintCards(rows);
        } catch { /* transient */ }
      }, 5000);

      return () => clearInterval(timer);
    },
  };

  function card(label, value, note, iconName) {
    return '<div class="panel"><div class="stat">'
      + '<div class="stat-label">' + VN.icon(iconName) + esc(label) + '</div>'
      + '<div class="stat-value small">' + esc(value) + '</div>'
      + '<div class="stat-note">' + esc(note) + '</div></div></div>';
  }

  function latencyRow(label, value, max) {
    const pct = max ? Math.max(4, Math.round((value / max) * 100)) : 0;
    return '<div>'
      + '<div class="row" style="justify-content:space-between"><span class="small dim">' + esc(label) + '</span>'
      + '<span class="small mono">' + VN.fmt.ms(value) + '</span></div>'
      + '<div class="bar" style="margin-top:4px"><span style="width:' + pct + '%"></span></div>'
      + '</div>';
  }
})();
