/* VERONICA — Neural Network Visualisation (illustration + real telemetry) */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.neural = {
    key: 'neural',
    title: 'Neural Network',
    subtitle: 'Processing pipeline visualisation with live model telemetry',
    icon: 'neural',

    async render(root) {
      let telemetry = null;
      try {
        telemetry = await VN.api.get('/api/neural/telemetry');
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Telemetry unavailable: '
          + esc(err.message) + '</div></div>';
        return;
      }

      const live = telemetry.live || {};
      const steps = live.steps || [];

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-4">
            ${stat('Active model', esc(telemetry.model || 'Not available'), esc(telemetry.provider || ''), 'models')}
            ${stat('Layers', live.layer_count === null || live.layer_count === undefined ? 'Not available' : live.layer_count,
              telemetry.provider === 'pranav' ? 'read from the checkpoint' : 'not exposed by this provider', 'neural')}
            ${stat('Last inference', live.last_latency_ms === null || live.last_latency_ms === undefined ? 'Not available' : f.ms(live.last_latency_ms),
              (live.recent_inferences || 0) + ' recent measurement(s)', 'clock')}
            ${stat('Token rate', live.tokens_per_second === null || live.tokens_per_second === undefined ? 'Not available' : live.tokens_per_second + ' tok/s',
              telemetry.provider === 'pranav' ? 'buffered output — no live token stream' : 'reported by the provider', 'analytics')}
          </section>

          <section class="panel">
            <div class="panel-head">
              <h3>Processing visualisation</h3>
              <span class="spacer"></span>
              <span class="badge illustrative">illustrative animation</span>
              <span class="badge live">telemetry: live</span>
            </div>
            <div class="panel-body" style="padding:0">
              <div class="neural-stage" id="neural-stage" style="height:min(52vh, 430px)">
                <canvas id="neural-canvas"></canvas>
                <div class="neural-label">
                  <span class="pill mono" id="neural-activity">activity —</span>
                </div>
              </div>
            </div>
            <div class="panel-body" style="padding-top:0">
              <p class="tiny dim" style="margin:10px 0 0">
                ${esc(telemetry.illustrative_note || '')}
              </p>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Pipeline stages</h3><span class="spacer"></span>
              <span class="tiny dim">step descriptions are general; values below are real</span></div>
            <div class="panel-body">
              <div class="pipeline" id="pipeline">
                ${steps.map((step, index) => (
                  '<div class="pipe-step" data-step="' + index + '">'
                  + '<div class="n">' + (index + 1) + '</div>'
                  + '<div class="t">' + esc(step.label) + '</div>'
                  + '<div class="d">' + esc(step.detail) + '</div>'
                  + '</div>'
                )).join('')}
              </div>
            </div>
          </section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>Real model telemetry</h3><span class="spacer"></span>
                <span class="badge live">live</span></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Provider</dt><dd>${esc(telemetry.provider)}</dd>
                  <dt>Model</dt><dd>${esc(telemetry.model)}</dd>
                  <dt>Loaded</dt><dd>${live.model_loaded === null || live.model_loaded === undefined ? 'Not applicable' : (live.model_loaded ? 'Yes' : 'No')}</dd>
                  <dt>Parameters</dt><dd>${live.parameters ? f.num(live.parameters) : 'Not available'}</dd>
                  <dt>Vocabulary</dt><dd>${live.vocab_size ? f.num(live.vocab_size) : 'Not available'}</dd>
                  <dt>Device</dt><dd>${esc(live.device || 'Not available')}</dd>
                  <dt>Recent inferences</dt><dd>${f.num(live.recent_inferences)}</dd>
                </dl>
              </div>
            </div>
            <div class="panel">
              <div class="panel-head"><h3>What is real here?</h3></div>
              <div class="panel-body small muted" style="display:grid;gap:10px">
                <p><span class="badge live">live</span> &nbsp;Model name, provider, layer count, parameter count, vocabulary size, device, last inference latency and token rate are read from the running backend or the model checkpoint.</p>
                <p><span class="badge illustrative">illustrative</span> &nbsp;The animated graph, moving pulses and stage highlighting are a visual metaphor for tokenisation → attention → feed-forward → decoding. They do not represent the internal state of the model.</p>
                <p class="tiny dim">When a value cannot be measured, this page shows "Not available" instead of an estimate.</p>
              </div>
            </div>
          </section>
        </div>`;

      const canvas = root.querySelector('#neural-canvas');
      const stage = new VN.NeuralStage(canvas, {
        layers: [5, 8, 9, 8, 5],
        labels: ['Input', 'Tokenise', 'Attention', 'Feed-forward', 'Output'],
      });
      const activityLabel = root.querySelector('#neural-activity');
      const activityFromTelemetry = () => {
        let activity = 0.25;
        if (live.recent_inferences) activity += Math.min(0.5, live.recent_inferences * 0.05);
        if (live.last_latency_ms) activity += Math.min(0.2, live.last_latency_ms / 8000);
        return Math.min(0.98, activity);
      };
      stage.setActivity(activityFromTelemetry());
      activityLabel.textContent = 'activity ' + Math.round(activityFromTelemetry() * 100) + '%';

      const stepNodes = Array.from(root.querySelectorAll('[data-step]'));
      let stepIndex = 0;
      const stepTimer = setInterval(() => {
        stepNodes.forEach((node, index) => node.classList.toggle('active', index === stepIndex));
        stage.setActivity(Math.max(activityFromTelemetry(), 0.45 + Math.random() * 0.3));
        stepIndex = (stepIndex + 1) % Math.max(1, stepNodes.length);
      }, 1500);

      const resize = () => stage.resize();
      window.addEventListener('resize', resize);

      return () => {
        clearInterval(stepTimer);
        window.removeEventListener('resize', resize);
        stage.stop();
      };
    },

    resize() {
      /* the shell debounces resize; the page manages its own canvas */
    },
  };

  function stat(label, value, note, iconName) {
    return '<div class="panel"><div class="stat">'
      + '<div class="stat-label">' + VN.icon(iconName) + esc(label) + '</div>'
      + '<div class="stat-value small">' + value + '</div>'
      + '<div class="stat-note">' + note + '</div></div></div>';
  }
})();
