/* VERONICA — Settings */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.settings = {
    key: 'settings',
    title: 'Settings',
    subtitle: 'Behaviour, voice, providers and local data',
    icon: 'settings',

    async render(root) {
      let data = null;
      let voice = null;
      try {
        const results = await Promise.all([
          VN.api.get('/api/settings'),
          VN.api.get('/api/voice/status').catch(() => null),
        ]);
        data = results[0];
        voice = results[1];
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Settings unavailable: ' + esc(err.message) + '</div></div>';
        return;
      }

      const settings = data.settings || {};
      const tts = (voice && voice.tts) || {};
      const stt = (voice && voice.stt) || {};
      const voiceOptions = (tts.voices || []).map((v) => (
        '<option value="' + esc(v.id) + '"' + (settings.tts_voice === v.id ? ' selected' : '') + '>'
        + esc(v.name) + ' — ' + esc((v.languages || []).join(', ') || 'unknown') + '</option>'
      )).join('');

      root.innerHTML = `
        <div class="stack">
          <section class="panel">
            <div class="panel-head"><h3>Assistant behaviour</h3><span class="spacer"></span>
              <button class="btn small primary" type="button" id="save-behaviour">Save</button></div>
            <div class="panel-body grid cols-2">
              <div class="field">
                <label for="s-lang">Default chat language</label>
                <select class="select" id="s-lang">
                  <option value="auto" ${settings.chat_language === 'auto' ? 'selected' : ''}>Auto-detect (English / Tamil)</option>
                  <option value="en" ${settings.chat_language === 'en' ? 'selected' : ''}>Always English</option>
                  <option value="ta" ${settings.chat_language === 'ta' ? 'selected' : ''}>Always Tamil</option>
                </select>
              </div>
              <div class="field">
                <label for="s-ctx">Context messages</label>
                <input class="input" type="number" id="s-ctx" min="1" max="100" value="${settings.context_messages}" />
              </div>
              <div class="field">
                <label for="s-temp">Temperature · <span id="s-temp-value">${settings.temperature}</span></label>
                <input class="input" type="range" id="s-temp" min="0" max="1.5" step="0.05" value="${settings.temperature}" />
              </div>
              <div class="field">
                <label>Options</label>
                <div style="display:grid;gap:8px">
                  <div class="row" style="justify-content:space-between">
                    <span class="small">Auto-capture facts from chat</span>
                    <div class="switch ${settings.memory_autosave ? 'on' : ''}" id="s-autosave" role="switch" tabindex="0"></div>
                  </div>
                  <div class="row" style="justify-content:space-between">
                    <span class="small">Show illustrative telemetry labels</span>
                    <div class="switch ${settings.show_illustrative_telemetry ? 'on' : ''}" id="s-illus" role="switch" tabindex="0"></div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>Voice output</h3><span class="spacer"></span>
                <span class="pill ${tts.available ? 'ok' : 'err'}"><span class="dot"></span>${tts.available ? 'available' : 'unavailable'}</span></div>
              <div class="panel-body" style="display:grid;gap:12px">
                <div class="field">
                  <label for="s-voice">System voice</label>
                  <select class="select" id="s-voice">
                    <option value="">System default</option>
                    ${voiceOptions}
                  </select>
                  <div class="tiny dim">${tts.tamil_voice_available ? 'A Tamil voice is installed.' : 'No Tamil voice is installed on this system.'}</div>
                </div>
                <div class="field">
                  <label for="s-rate">Speech rate · <span id="s-rate-value">${settings.tts_rate}</span> wpm</label>
                  <input class="input" type="range" id="s-rate" min="100" max="300" step="5" value="${settings.tts_rate}" />
                </div>
                <div class="row" style="justify-content:space-between">
                  <span class="small">Speak replies automatically</span>
                  <div class="switch ${settings.tts_auto_speak ? 'on' : ''}" id="s-autospeak" role="switch" tabindex="0"></div>
                </div>
                <button class="btn" type="button" id="s-test-voice" ${tts.available ? '' : 'disabled'}>${VN.icon('speaker')} Test voice</button>
                ${tts.error ? '<div class="tiny rose">' + esc(tts.error) + '</div>' : ''}
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Voice input</h3><span class="spacer"></span>
                <span class="pill ${stt.available ? 'ok' : 'err'}"><span class="dot"></span>${stt.available ? 'available' : 'unavailable'}</span></div>
              <div class="panel-body" style="display:grid;gap:12px">
                <div class="field">
                  <label for="s-stt">Whisper model size</label>
                  <select class="select" id="s-stt">
                    ${['tiny', 'base', 'small', 'medium'].map((size) =>
                      '<option value="' + size + '"' + (settings.stt_model === size ? ' selected' : '') + '>' + size + '</option>'
                    ).join('')}
                  </select>
                  <div class="tiny dim">Larger models are more accurate but slower on CPU.</div>
                </div>
                <dl class="kv">
                  <dt>Engine</dt><dd>${esc(stt.engine || 'unknown')}</dd>
                  <dt>Status</dt><dd>${esc(stt.status || 'unknown')}</dd>
                  <dt>Loaded size</dt><dd>${esc(stt.size || 'not loaded yet')}</dd>
                  <dt>Languages</dt><dd>${esc((stt.languages || []).join(', '))}</dd>
                </dl>
                ${stt.error ? '<div class="tiny rose">' + esc(stt.error) + '</div>' : ''}
              </div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Model providers</h3><span class="spacer"></span>
              <button class="btn small ghost" type="button" data-goto="models">Open Model Manager</button></div>
            <div class="panel-body tight">
              <table class="table">
                <thead><tr><th>Provider</th><th>Environment variable</th><th>Status</th><th></th></tr></thead>
                <tbody>
                  ${(data.provider_keys || []).map((key) => (
                    '<tr><td>' + esc(key.label) + '</td>'
                    + '<td class="mono tiny">' + esc(key.env_var || '—') + '</td>'
                    + '<td><span class="pill ' + (key.configured ? 'ok' : 'warn') + '"><span class="dot"></span>'
                    + (key.configured ? 'configured' : (key.requires_key ? 'key missing' : 'not configured')) + '</span></td>'
                    + '<td>' + (key.docs ? '<a class="btn small ghost" href="' + esc(key.docs) + '" target="_blank" rel="noopener noreferrer">'
                      + VN.icon('external') + ' Keys</a>' : '') + '</td></tr>'
                  )).join('')}
                </tbody>
              </table>
              <div class="panel-body tiny dim">
                Keys are read from environment variables or <span class="mono">${esc(data.env_file)}</span>.
                They are never returned to the browser or stored in the database.
              </div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Local data</h3></div>
            <div class="panel-body" style="display:grid;gap:12px">
              <div class="row wrap">
                <button class="btn" type="button" id="export-data">${VN.icon('download')} Export everything (JSON)</button>
                <button class="btn danger" type="button" data-clear="conversations">Delete all conversations</button>
                <button class="btn danger" type="button" data-clear="memories">Delete all memories</button>
                <button class="btn danger" type="button" data-clear="automation_logs">Clear automation history</button>
              </div>
              <dl class="kv">
                <dt>Data directory</dt><dd class="mono tiny">${esc(data.data_dir)}</dd>
                <dt>Environment file</dt><dd class="mono tiny">${esc(data.env_file)}</dd>
              </dl>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>About</h3></div>
            <div class="panel-body">
              <div class="small muted" style="display:grid;gap:6px">
                <div><strong style="color:var(--text)">VERONICA</strong> — Powered by PRANORA</div>
                <div class="tiny">${esc('Dream • Learn • Assist • Evolve')}</div>
                <div class="tiny dim">Unified desktop and web application. The same interface runs in the Electron desktop shell and in a browser against the local backend.</div>
              </div>
            </div>
          </section>
        </div>`;

      const switchFor = (id) => root.querySelector(id);
      const toggle = (node) => node.classList.toggle('on');

      [['#s-autosave'], ['#s-illus'], ['#s-autospeak']].forEach(([selector]) => {
        const node = switchFor(selector);
        if (!node) return;
        node.addEventListener('click', () => toggle(node));
        node.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggle(node); }
        });
      });

      const temp = root.querySelector('#s-temp');
      temp.addEventListener('input', () => { root.querySelector('#s-temp-value').textContent = temp.value; });
      const rate = root.querySelector('#s-rate');
      rate.addEventListener('input', () => { root.querySelector('#s-rate-value').textContent = rate.value; });

      root.querySelector('#save-behaviour').addEventListener('click', async () => {
        try {
          await VN.api.patch('/api/settings', {
            chat_language: root.querySelector('#s-lang').value,
            context_messages: Number(root.querySelector('#s-ctx').value),
            temperature: Number(temp.value),
            memory_autosave: root.querySelector('#s-autosave').classList.contains('on'),
            show_illustrative_telemetry: root.querySelector('#s-illus').classList.contains('on'),
            tts_voice: root.querySelector('#s-voice').value,
            tts_rate: Number(rate.value),
            tts_auto_speak: root.querySelector('#s-autospeak').classList.contains('on'),
            stt_model: root.querySelector('#s-stt').value,
          });
          VN.toast('Settings saved', { type: 'ok' });
          VN.app.refreshStatus();
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      root.querySelector('#s-test-voice').addEventListener('click', async () => {
        try {
          await VN.speech.speak('VERONICA online. All systems ready, Sir.', {
            voiceId: root.querySelector('#s-voice').value,
            rate: Number(rate.value),
          });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      root.querySelector('#export-data').addEventListener('click', async () => {
        try {
          const res = await fetch(VN.api.base + '/api/settings/export');
          if (!res.ok) throw new Error('Export failed (' + res.status + ')');
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const link = document.createElement('a');
          link.href = url;
          link.download = 'veronica-export.json';
          document.body.appendChild(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 4000);
          VN.toast('Export downloaded', { type: 'ok' });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      root.addEventListener('click', async (ev) => {
        const goto = ev.target.closest('[data-goto]');
        if (goto) { VN.app.go(goto.dataset.goto); return; }

        const clear = ev.target.closest('[data-clear]');
        if (!clear) return;
        const scope = clear.dataset.clear;
        const labels = {
          conversations: 'Every conversation and message will be deleted.',
          memories: 'Every stored memory will be deleted.',
          automation_logs: 'The automation execution log will be cleared. Tasks stay configured.',
        };
        const ok = await VN.confirmDialog('Confirm deletion', labels[scope] + ' This cannot be undone.', 'Delete');
        if (!ok) return;
        try {
          const res = await VN.api.post('/api/settings/clear', { scope: scope, confirm: true });
          VN.toast('Deleted: ' + JSON.stringify(res.removed), { type: 'ok' });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      return () => VN.speech.stop();
    },
  };
})();
