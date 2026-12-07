/* VERONICA — Voice Assistant (real microphone capture, STT and TTS) */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;

  VN.pages.voice = {
    key: 'voice',
    title: 'Voice Assistant',
    subtitle: 'Microphone input, speech recognition and speech synthesis',
    icon: 'mic',

    async render(root) {
      let status = null;
      try {
        status = await VN.api.get('/api/voice/status');
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Voice services are unavailable: '
          + esc(err.message) + '</div></div>';
        return;
      }

      const stt = status.stt || {};
      const tts = status.tts || {};
      let settings = {};
      try { settings = (await VN.api.get('/api/settings')).settings || {}; } catch { /* optional */ }

      const voiceOptions = (tts.voices || []).map((v) => (
        '<option value="' + esc(v.id) + '"' + (settings.tts_voice === v.id ? ' selected' : '') + '>'
        + esc(v.name) + ' — ' + esc((v.languages || []).join(', ') || 'unknown language') + '</option>'
      )).join('');

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-3">
            <div class="panel"><div class="stat">
              <div class="stat-label">${VN.icon('mic')} Speech recognition</div>
              <div class="stat-value small ${stt.available ? 'green' : 'rose'}">${stt.available ? 'Available' : 'Unavailable'}</div>
              <div class="stat-note">${esc(stt.engine || '')} · ${esc(stt.status || 'unknown')}</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">${VN.icon('speaker')} Speech synthesis</div>
              <div class="stat-value small ${tts.available ? 'green' : 'rose'}">${tts.available ? 'Available' : 'Unavailable'}</div>
              <div class="stat-note">${esc(tts.engine || '')} · ${(tts.voices || []).length} voice(s)</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">${VN.icon('link')} Tamil voice</div>
              <div class="stat-value small ${tts.tamil_voice_available ? 'green' : 'amber'}">${tts.tamil_voice_available ? 'Installed' : 'Not installed'}</div>
              <div class="stat-note">${tts.tamil_voice_available ? 'Tamil speech available' : 'Falls back to the default system voice'}</div>
            </div></div>
          </section>

          ${(!stt.available) ? '<div class="panel"><div class="panel-body"><div class="chat-error">Speech recognition is not available: '
            + esc(stt.error || 'unknown reason') + '</div></div></div>' : ''}

          <section class="panel">
            <div class="panel-head">
              <h3>Listen mode</h3><span class="spacer"></span>
              <span class="badge live">live microphone</span>
            </div>
            <div class="voice-stage">
              <button class="mic-btn" type="button" id="voice-mic" ${stt.available ? '' : 'disabled'} aria-label="Start recording">
                ${VN.icon('mic')}
              </button>
              <div class="small muted" id="voice-hint">Click the microphone to start, click again to transcribe.</div>
              <div class="level-meter" id="voice-meter"><span></span></div>
              <div class="row wrap" style="justify-content:center">
                <select class="select" id="voice-lang" style="width:auto">
                  <option value="auto">Detect language</option>
                  <option value="en">English</option>
                  <option value="ta">Tamil</option>
                </select>
                <select class="select" id="voice-model" style="width:auto">
                  ${['tiny', 'base', 'small', 'medium'].map((size) =>
                    '<option value="' + size + '"' + ((settings.stt_model || 'tiny') === size ? ' selected' : '') + '>Whisper ' + size + '</option>'
                  ).join('')}
                </select>
                <button class="btn small" type="button" id="voice-clear">Clear</button>
              </div>
            </div>
            <div class="panel-body" style="padding-top:0">
              <div class="voice-transcript" id="voice-transcript">Your transcription will appear here.</div>
              <div class="row wrap" style="margin-top:10px">
                <button class="btn primary" type="button" id="voice-chat" disabled>${VN.icon('chat')} Send to chat</button>
                <button class="btn" type="button" id="voice-speak" disabled>${VN.icon('speaker')} Speak it</button>
                <button class="btn danger" type="button" id="voice-stop-speak">${VN.icon('stop')} Stop speaking</button>
                <span class="tiny dim" id="voice-meta"></span>
              </div>
            </div>
          </section>

          <section class="grid cols-2">
            <div class="panel">
              <div class="panel-head"><h3>Speak mode</h3><span class="spacer"></span>
                <span class="badge">system voice</span></div>
              <div class="panel-body" style="display:grid;gap:12px">
                <div class="field">
                  <label for="tts-text">Text to speak</label>
                  <textarea class="textarea" id="tts-text" placeholder="Type or paste text, then press Speak."></textarea>
                </div>
                <div class="grid cols-2">
                  <div class="field">
                    <label for="tts-voice">Voice</label>
                    <select class="select" id="tts-voice">
                      <option value="">System default</option>
                      ${voiceOptions}
                    </select>
                  </div>
                  <div class="field">
                    <label for="tts-rate">Rate: <span id="tts-rate-value">${settings.tts_rate || 175}</span> wpm</label>
                    <input class="input" type="range" id="tts-rate" min="100" max="300" step="5" value="${settings.tts_rate || 175}" />
                  </div>
                </div>
                <div class="row wrap">
                  <button class="btn primary" type="button" id="tts-play" ${tts.available ? '' : 'disabled'}>${VN.icon('play')} Speak</button>
                  <button class="btn" type="button" id="tts-stop">${VN.icon('stop')} Stop</button>
                  <span class="tiny dim">${esc(tts.error || '')}</span>
                </div>
                <div class="divider"></div>
                <div class="row" style="justify-content:space-between">
                  <div>
                    <div class="small">Auto-speak replies</div>
                    <div class="tiny dim">Read assistant answers aloud in the chat</div>
                  </div>
                  <div class="switch ${settings.tts_auto_speak ? 'on' : ''}" id="tts-auto" role="switch" tabindex="0"></div>
                </div>
              </div>
            </div>

            <div class="panel">
              <div class="panel-head"><h3>Session log</h3><span class="spacer"></span><span class="tiny dim">this session only</span></div>
              <div class="panel-body tight" id="voice-log">
                <div class="empty" style="padding:18px">No transcriptions yet in this session.</div>
              </div>
            </div>
          </section>
        </div>`;

      const micBtn = root.querySelector('#voice-mic');
      const hint = root.querySelector('#voice-hint');
      const meter = root.querySelector('#voice-meter').firstElementChild;
      const transcriptEl = root.querySelector('#voice-transcript');
      const metaEl = root.querySelector('#voice-meta');
      const langSel = root.querySelector('#voice-lang');
      const modelSel = root.querySelector('#voice-model');
      const chatBtn = root.querySelector('#voice-chat');
      const speakBtn = root.querySelector('#voice-speak');
      const logEl = root.querySelector('#voice-log');
      const ttsText = root.querySelector('#tts-text');
      const ttsVoice = root.querySelector('#tts-voice');
      const ttsRate = root.querySelector('#tts-rate');
      const ttsRateValue = root.querySelector('#tts-rate-value');
      const logs = [];

      let recorder = null;
      let lastText = '';

      function renderLog() {
        if (!logs.length) {
          logEl.innerHTML = '<div class="empty" style="padding:18px">No transcriptions yet in this session.</div>';
          return;
        }
        logEl.innerHTML = logs.map((entry, index) => (
          '<div class="list-row" data-log="' + index + '" style="cursor:pointer">'
          + '<div class="main-cell"><div class="title">' + esc(entry.text || '(empty)') + '</div>'
          + '<div class="meta">' + esc(entry.language || '?') + ' · ' + entry.seconds + 's · ' + VN.fmt.time(entry.at) + '</div></div>'
          + '</div>'
        )).join('');
      }

      async function toggleRecording() {
        if (recorder) {
          micBtn.classList.remove('recording');
          hint.textContent = 'Transcribing…';
          const blob = await recorder.stop();
          recorder = null;
          try {
            const form = new FormData();
            form.append('audio', blob, 'clip.webm');
            const query = '/api/voice/transcribe?language=' + encodeURIComponent(langSel.value)
              + '&model=' + encodeURIComponent(modelSel.value);
            const res = await fetch(VN.api.base + query, { method: 'POST', body: form });
            const body = await res.json();
            if (!res.ok) throw new Error(body.detail || 'Transcription failed');
            lastText = body.text || '';
            transcriptEl.textContent = lastText || 'No speech was detected in that clip.';
            chatBtn.disabled = !lastText;
            speakBtn.disabled = !lastText;
            metaEl.textContent = body.language
              ? 'Detected ' + body.language + ' (' + Math.round((body.language_probability || 0) * 100) + '%) · '
                + body.duration_seconds + 's audio · ' + body.transcribe_seconds + 's to transcribe'
              : '';
            if (lastText) {
              logs.unshift({
                text: lastText, language: body.language,
                seconds: body.duration_seconds || 0,
                at: new Date().toISOString(),
              });
              renderLog();
            }
            hint.textContent = 'Click the microphone to start, click again to transcribe.';
          } catch (err) {
            transcriptEl.textContent = 'Transcription failed: ' + err.message;
            hint.textContent = 'Click the microphone to try again.';
          }
          return;
        }

        try {
          recorder = await VN.recorder.start((level) => { meter.style.width = Math.round(level * 100) + '%'; });
          micBtn.classList.add('recording');
          hint.textContent = 'Recording… click again to stop and transcribe.';
        } catch (err) {
          hint.textContent = err.message;
          VN.toast(err.message, { type: 'err' });
          recorder = null;
        }
      }

      micBtn.addEventListener('click', toggleRecording);

      langSel.addEventListener('change', () => {
        VN.api.patch('/api/settings', { stt_model: modelSel.value }).catch(() => {});
      });
      modelSel.addEventListener('change', () => {
        VN.api.patch('/api/settings', { stt_model: modelSel.value }).catch(() => {});
      });

      root.querySelector('#voice-clear').addEventListener('click', () => {
        lastText = '';
        transcriptEl.textContent = 'Your transcription will appear here.';
        chatBtn.disabled = true;
        speakBtn.disabled = true;
        metaEl.textContent = '';
      });

      chatBtn.addEventListener('click', () => {
        if (!lastText) return;
        VN.state.pendingChat = lastText;
        VN.app.go('chat');
      });

      speakBtn.addEventListener('click', async () => {
        if (!lastText) return;
        try {
          await VN.speech.speak(lastText, { voiceId: ttsVoice.value, rate: Number(ttsRate.value) });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      root.querySelector('#voice-stop-speak').addEventListener('click', () => {
        VN.speech.stop();
        VN.toast('Speech stopped', { type: 'ok', ms: 1600 });
      });

      root.querySelector('#tts-play').addEventListener('click', async () => {
        const text = ttsText.value.trim();
        if (!text) { VN.toast('Type something to speak first.', { type: 'err' }); return; }
        try {
          await VN.speech.speak(text, { voiceId: ttsVoice.value, rate: Number(ttsRate.value) });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });
      root.querySelector('#tts-stop').addEventListener('click', () => VN.speech.stop());

      ttsRate.addEventListener('input', () => { ttsRateValue.textContent = ttsRate.value; });
      ttsRate.addEventListener('change', () => {
        VN.api.patch('/api/settings', { tts_rate: Number(ttsRate.value) }).catch(() => {});
      });
      ttsVoice.addEventListener('change', () => {
        VN.api.patch('/api/settings', { tts_voice: ttsVoice.value }).catch(() => {});
      });

      const autoSwitch = root.querySelector('#tts-auto');
      const toggleAuto = async () => {
        const next = !autoSwitch.classList.contains('on');
        autoSwitch.classList.toggle('on', next);
        try { await VN.api.patch('/api/settings', { tts_auto_speak: next }); }
        catch (err) { VN.toast(err.message, { type: 'err' }); }
      };
      autoSwitch.addEventListener('click', toggleAuto);
      autoSwitch.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggleAuto(); } });

      logEl.addEventListener('click', (ev) => {
        const row = ev.target.closest('[data-log]');
        if (!row) return;
        const entry = logs[Number(row.dataset.log)];
        if (entry) {
          transcriptEl.textContent = entry.text;
          lastText = entry.text;
          chatBtn.disabled = false;
          speakBtn.disabled = false;
        }
      });

      renderLog();

      return () => {
        if (recorder) { recorder.cancel(); recorder = null; }
        VN.speech.stop();
      };
    },
  };
})();
