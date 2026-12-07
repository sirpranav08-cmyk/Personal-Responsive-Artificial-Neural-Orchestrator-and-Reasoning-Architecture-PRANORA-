/* VERONICA — Dashboard */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.dashboard = {
    key: 'dashboard',
    title: 'Dashboard',
    subtitle: 'Assistant overview and live system state',
    icon: 'dashboard',

    async render(root) {
      let data = null;
      let history = [];
      try {
        const results = await Promise.all([
          VN.api.get('/api/dashboard'),
          VN.api.get('/api/system/history').catch(() => ({ history: [] })),
        ]);
        data = results[0];
        history = results[1].history || [];
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">'
          + '<h3>Dashboard unavailable</h3><p class="muted small">' + esc(err.message) + '</p></div></div>';
        return;
      }

      const m = data.metrics || {};
      const voice = data.voice || {};
      const latency = data.latency || {};
      const chat = data.chat || {};
      const providerReady = data.active.status === 'available';
      const standbyHint = data.active.detail || ('Waiting for ' + data.active.provider);
      const sttReady = voice.stt_available;
      const ttsReady = voice.tts_available;

      const recent = (data.recent_conversations || []).map((c) => (
        '<button class="list-row" type="button" data-open-conv="' + esc(c.id) + '" style="background:none;border:none;border-bottom:1px solid var(--stroke-soft);text-align:left;color:inherit;cursor:pointer;width:100%">'
        + '<div class="main-cell"><div class="title">' + esc(c.title) + '</div>'
        + '<div class="meta">' + c.message_count + ' message(s) · ' + f.rel(c.updated_at) + '</div></div>'
        + '<span class="pill small">' + esc((c.provider || '—') + ' · ' + (c.model || '—')) + '</span>'
        + '</button>'
      )).join('') || '<div class="empty">No conversations yet. Start one from AI Chat.</div>';

      root.innerHTML = `
        <div class="stack">
          <section class="panel hero">
            <div class="hero-left">
              <div class="hero-eyebrow">PRANORA · Personal Reasoning & Adaptive Neural Orchestration</div>
              <div class="hero-title">VERONICA</div>
              <div class="hero-tag">${esc(data.app.tagline)}</div>
              <p class="hero-desc">A bilingual personal AI assistant with voice, memory, automation and document intelligence — running against your real local and configured model backends.</p>
              <div class="row wrap" style="gap:8px">
                <span class="pill ${providerReady ? 'ok' : 'warn'}"><span class="dot"></span>${providerReady ? 'Active provider available' : 'Active provider unavailable'}</span>
                <span class="pill mono">${esc(data.active.provider)} · ${esc(data.active.model)}</span>
                <span class="pill">v${esc(data.app.version)}</span>
                <span class="pill mono">uptime ${f.duration(data.uptime_seconds)}</span>
              </div>
              <div class="hero-stats">
                <div class="hero-stat"><div class="v">${f.num(chat.conversations)}</div><div class="l">Conversations</div></div>
                <div class="hero-stat"><div class="v">${f.num(chat.messages)}</div><div class="l">Messages</div></div>
                <div class="hero-stat"><div class="v">${latency.p50 === null ? '—' : f.ms(latency.p50)}</div><div class="l">Median reply</div></div>
                <div class="hero-stat"><div class="v">${f.num(data.memory.total)}</div><div class="l">Memories</div></div>
              </div>
            </div>
            <div class="hero-right">
              <div class="hero-status">
                <div class="status-orb ${providerReady ? '' : 'idle'}"><strong>${providerReady ? 'ONLINE' : 'STANDBY'}</strong></div>
                <div class="small muted">${providerReady ? 'VERONICA is ready' : 'Waiting for a model backend'}</div>
                <div class="tiny dim">${providerReady ? esc(data.active.model) : esc(standbyHint)}</div>
              </div>
            </div>
          </section>

          <section class="grid cols-4">
            ${statCard('Active model', esc(data.active.model), esc(data.active.provider) + ' provider', 'models', '')}
            ${statCard('Response time (median)', latency.p50 === null ? 'Not available' : f.ms(latency.p50), latency.count ? latency.count + ' samples · p95 ' + f.ms(latency.p95) : 'No measurements yet', 'clock', latency.p50 === null ? 'none' : '')}
            ${statCard('Voice services', (sttReady || ttsReady) ? (sttReady && ttsReady ? 'Ready' : 'Partial') : 'Not available', sttReady ? 'STT ready' : 'STT unavailable', 'mic', (sttReady || ttsReady) ? '' : 'none')}
            ${statCard('Automations', f.num((data.automation || {}).enabled) + ' active', ((data.automation || {}).runs || 0) + ' logged runs · ' + ((data.automation || {}).failed_runs || 0) + ' failed', 'automation', '')}
          </section>

          <section class="grid cols-3">
            <div class="panel">
              <div class="panel-head">
                <h3>Neural activity</h3><span class="spacer"></span>
                <span class="badge illustrative">illustrative</span>
              </div>
              <div class="panel-body tight">
                <canvas class="mini-stage" id="dash-neural"></canvas>
                <div class="row" style="margin-top:8px;justify-content:space-between">
                  <span class="tiny dim">Animated pipeline illustration</span>
                  <button class="btn small ghost" type="button" data-goto="neural">Open visualisation</button>
                </div>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Model overview</h3><span class="spacer"></span>
                <button class="btn small ghost" type="button" data-goto="models">Manage</button></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Ollama</dt><dd>${pillForModel(data.models.ollama.status)} <span class="dim small">${esc(data.models.ollama.detail || '')}</span></dd>
                  <dt>PRANAV-LLM</dt><dd>${pillForModel(data.models.pranav.available ? 'available' : 'unavailable')} <span class="dim small">experimental · ${esc(data.models.pranav.load_status)}</span></dd>
                  <dt>Ollama models</dt><dd>${data.models.ollama.models.length ? data.models.ollama.models.length + ' installed' : 'Not available'}</dd>
                </dl>
                ${data.models.ollama.models.length ? '<div class="divider"></div><div class="small dim">' + esc(data.models.ollama.models.join(', ')) + '</div>' : ''}
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Memory overview</h3><span class="spacer"></span>
                <button class="btn small ghost" type="button" data-goto="memory">Manage</button></div>
              <div class="panel-body">
                ${Object.keys(data.memory.by_kind || {}).length
                  ? '<dl class="kv">' + Object.entries(data.memory.by_kind).map(([kind, count]) =>
                      '<dt>' + esc(kind) + '</dt><dd>' + count + '</dd>').join('') + '</dl>'
                  : '<div class="empty" style="padding:14px">No stored memories yet.</div>'}
                <div class="divider"></div>
                <div class="row" style="justify-content:space-between">
                  <span class="small dim">Total stored</span><span class="small">${f.num(data.memory.total)}</span>
                </div>
                <div class="row" style="justify-content:space-between">
                  <span class="small dim">Documents</span><span class="small">${f.num((data.documents || {}).count)}</span>
                </div>
              </div>
            </div>
          </section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>Recent conversations</h3><span class="spacer"></span>
                <button class="btn small primary" type="button" data-new-chat>New chat</button></div>
              <div class="panel-body tight" id="dash-recent">${recent}</div>
            </div>

            <div class="stack">
              <div class="panel">
                <div class="panel-head"><h3>System resources</h3><span class="spacer"></span>
                  <span class="tiny dim">live · every 3s</span></div>
                <div class="panel-body">
                  <div class="row" style="justify-content:space-between"><span class="small dim">CPU</span><span class="small mono" id="dash-cpu">—</span></div>
                  <div class="bar" id="dash-cpu-bar" style="margin:5px 0 12px"><span style="width:0%"></span></div>
                  <div class="row" style="justify-content:space-between"><span class="small dim">RAM</span><span class="small mono" id="dash-ram">—</span></div>
                  <div class="bar" id="dash-ram-bar" style="margin:5px 0 12px"><span style="width:0%"></span></div>
                  <canvas class="chart-canvas" id="dash-chart" style="height:96px"></canvas>
                  <div class="chart-legend" style="margin-top:6px">
                    <span><i style="background:#3ee7ff"></i>CPU %</span>
                    <span><i style="background:#a06bff"></i>RAM %</span>
                  </div>
                </div>
              </div>

              <div class="panel">
                <div class="panel-head"><h3>Quick tools</h3></div>
                <div class="panel-body">
                  <div class="quick-grid">
                    ${quick('chat', 'New conversation')}
                    ${quick('files', 'Upload document')}
                    ${quick('automation', 'New automation')}
                    ${quick('memory', 'Search memory')}
                    ${quick('analytics', 'System analytics')}
                    ${quick('status', 'System status')}
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>Voice controls</h3><span class="spacer"></span>
                <span class="pill ${sttReady ? 'ok' : 'err'}"><span class="dot"></span>${sttReady ? 'STT ready' : 'STT unavailable'}</span>
                <span class="pill ${ttsReady ? 'ok' : 'err'}"><span class="dot"></span>${ttsReady ? 'TTS ready' : 'TTS unavailable'}</span>
              </div>
              <div class="panel-body" style="display:grid;gap:10px">
                <div class="row">
                  <button class="btn ${sttReady ? 'primary' : ''}" type="button" id="dash-mic" ${sttReady ? '' : 'disabled'}>
                    ${VN.icon('mic')} <span>Hold to talk</span>
                  </button>
                  <button class="btn" type="button" id="dash-speak" disabled>${VN.icon('speaker')} Speak transcript</button>
                </div>
                <div class="level-meter" id="dash-meter"><span></span></div>
                <div class="voice-transcript small" id="dash-transcript">Press and hold the microphone, speak, then release to transcribe.</div>
                <div class="row">
                  <button class="btn small ghost" type="button" id="dash-send-chat" disabled>Send to chat</button>
                  <span class="tiny dim" id="dash-voice-note">${sttReady ? '' : esc(voice.stt_error || '')}</span>
                </div>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Automation status</h3><span class="spacer"></span>
                <span class="pill ${(data.automation || {}).running ? 'ok' : 'warn'}"><span class="dot"></span>${(data.automation || {}).running ? 'scheduler running' : 'scheduler idle'}</span></div>
              <div class="panel-body">
                <dl class="kv">
                  <dt>Total tasks</dt><dd>${f.num((data.automation || {}).total)}</dd>
                  <dt>Enabled</dt><dd>${f.num((data.automation || {}).enabled)}</dd>
                  <dt>Executed runs</dt><dd>${f.num((data.automation || {}).runs)}</dd>
                  <dt>Failed runs</dt><dd>${f.num((data.automation || {}).failed_runs)}</dd>
                  <dt>Last tick</dt><dd>${(data.automation || {}).last_tick ? f.date((data.automation || {}).last_tick) : 'Not yet'}</dd>
                  <dt>Notifications</dt><dd>${(data.automation || {}).notifications_supported ? 'Windows notifications available' : 'Not available on this platform'}</dd>
                </dl>
              </div>
            </div>
          </section>
        </div>`;

      // ── live wiring ────────────────────────────────────────────────
      const stage = new VN.NeuralStage(root.querySelector('#dash-neural'), {
        layers: [4, 7, 7, 5],
      });
      stage.setActivity(providerReady ? 0.8 : 0.2);

      const chart = root.querySelector('#dash-chart');
      const drawChart = (rows) => {
        VN.charts.line(chart, [
          { values: rows.map((r) => r.cpu_percent), color: '#3ee7ff' },
          { values: rows.map((r) => r.ram_percent), color: '#a06bff' },
        ], { min: 0, max: 100 });
      };
      const paintMetrics = (sample) => {
        if (!sample || sample.available === false) {
          root.querySelector('#dash-cpu').textContent = 'Not available';
          root.querySelector('#dash-ram').textContent = 'Not available';
          return;
        }
        const cpu = sample.cpu_percent;
        const ram = sample.ram_percent;
        root.querySelector('#dash-cpu').textContent = cpu + '%';
        root.querySelector('#dash-ram').textContent = ram + '%';
        const cpuBar = root.querySelector('#dash-cpu-bar');
        const ramBar = root.querySelector('#dash-ram-bar');
        cpuBar.className = 'bar' + (cpu >= 85 ? ' crit' : cpu >= 65 ? ' warn' : '');
        cpuBar.firstElementChild.style.width = Math.min(100, cpu) + '%';
        ramBar.className = 'bar' + (ram >= 85 ? ' crit' : ram >= 65 ? ' warn' : '');
        ramBar.firstElementChild.style.width = Math.min(100, ram) + '%';
      };
      paintMetrics(data.metrics);
      drawChart(history);

      let pollTimer = setInterval(async () => {
        try {
          const res = await VN.api.get('/api/system/history');
          const rows = res.history || [];
          paintMetrics(rows[rows.length - 1]);
          drawChart(rows);
        } catch { /* backend transient */ }
      }, 5000);

      root.addEventListener('click', (ev) => {
        const goto = ev.target.closest('[data-goto]');
        if (goto) { VN.app.go(goto.dataset.goto); return; }
        const conv = ev.target.closest('[data-open-conv]');
        if (conv) {
          VN.state.openConversation = conv.dataset.openConv;
          VN.app.go('chat');
          return;
        }
        if (ev.target.closest('[data-new-chat]')) {
          VN.state.openConversation = null;
          VN.state.newConversation = true;
          VN.app.go('chat');
        }
      });

      // voice quick controls
      const micBtn = root.querySelector('#dash-mic');
      const transcript = root.querySelector('#dash-transcript');
      const meter = root.querySelector('#dash-meter').firstElementChild;
      const speakBtn = root.querySelector('#dash-speak');
      const sendBtn = root.querySelector('#dash-send-chat');
      let recorder = null;
      let lastText = '';

      const startRecording = async () => {
        if (recorder) return;
        try {
          recorder = await VN.recorder.start((level) => { meter.style.width = Math.round(level * 100) + '%'; });
          micBtn.querySelector('span').textContent = 'Release to stop';
          micBtn.classList.add('primary');
          transcript.textContent = 'Listening…';
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
          recorder = null;
        }
      };

      const stopRecording = async () => {
        if (!recorder) return;
        micBtn.querySelector('span').textContent = 'Transcribing…';
        meter.style.width = '0%';
        const blob = await recorder.stop();
        recorder = null;
        try {
          const form = new FormData();
          form.append('audio', blob, 'clip.webm');
          const res = await fetch(VN.api.base + '/api/voice/transcribe?language=auto', { method: 'POST', body: form });
          const body = await res.json();
          if (!res.ok) throw new Error(body.detail || 'Transcription failed');
          lastText = body.text || '';
          transcript.textContent = lastText || 'No speech detected.';
          speakBtn.disabled = !lastText;
          sendBtn.disabled = !lastText;
        } catch (err) {
          transcript.textContent = 'Transcription failed: ' + err.message;
        }
        micBtn.querySelector('span').textContent = 'Hold to talk';
      };

      if (micBtn) {
        micBtn.addEventListener('mousedown', startRecording);
        micBtn.addEventListener('touchstart', (ev) => { ev.preventDefault(); startRecording(); }, { passive: false });
        ['mouseup', 'mouseleave', 'touchend', 'touchcancel'].forEach((evName) => {
          micBtn.addEventListener(evName, stopRecording);
        });
      }
      if (speakBtn) {
        speakBtn.addEventListener('click', async () => {
          if (!lastText) return;
          try {
            await VN.speech.speak(lastText, {});
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          }
        });
      }
      if (sendBtn) {
        sendBtn.addEventListener('click', () => {
          if (!lastText) return;
          VN.state.pendingChat = lastText;
          VN.app.go('chat');
        });
      }

      return () => {
        clearInterval(pollTimer);
        stage.stop();
        VN.speech.stop();
        if (recorder) { recorder.cancel(); recorder = null; }
      };
    },
  };

  function statCard(label, value, note, iconName, extraClass) {
    return '<div class="panel"><div class="stat">'
      + '<div class="stat-label">' + VN.icon(iconName) + esc(label) + '</div>'
      + '<div class="stat-value ' + (extraClass || '') + '">' + value + '</div>'
      + '<div class="stat-note">' + note + '</div>'
      + '</div></div>';
  }

  function pillForModel(status) {
    const map = {
      available: ['ok', 'available'],
      error: ['err', 'error'],
      unavailable: ['warn', 'unavailable'],
      offline: ['err', 'offline'],
    };
    const [kind, label] = map[status] || ['warn', status || 'unknown'];
    return '<span class="pill ' + kind + '"><span class="dot"></span>' + esc(label) + '</span>';
  }

  function quick(page, label) {
    const iconName = (VN.pages[page] || {}).icon || 'spark';
    return '<button class="quick" type="button" data-goto="' + page + '">'
      + VN.icon(iconName) + '<span>' + esc(label) + '</span></button>';
  }
})();
