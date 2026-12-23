/* VERONICA — Voice Assistant (real microphone capture, STT, Hybrid TTS & ULTRON profile) */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;

  VN.pages.voice = {
    key: 'voice',
    title: 'Voice Assistant',
    subtitle: 'Microphone input, speech recognition, hybrid TTS and ULTRON voice profile',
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
      const providers = status.providers || tts.providers || {};
      const profiles = status.profiles || tts.profiles || [];
      let voiceCfg = status.config || tts.config || {
        active_profile: 'VERONICA',
        tts_mode: 'hybrid',
        preferred_provider: 'offline',
        audio_processing: {
          enabled: true,
          pitch: -3.5,
          speed: 0.89,
          bass: 1.25,
          metallic_resonance: 0.16,
          distortion: 0.03,
          compression: true,
          noise_reduction: true,
        },
      };
      let settings = {};
      try { settings = (await VN.api.get('/api/settings')).settings || {}; } catch { /* optional */ }

      const voiceOptions = (tts.voices || []).map((v) => (
        '<option value="' + esc(v.id) + '"' + (settings.tts_voice === v.id ? ' selected' : '') + '>'
        + esc(v.name) + ' — ' + esc((v.languages || []).join(', ') || 'unknown language') + '</option>'
      )).join('');

      const profileMap = {};
      profiles.forEach((p) => { profileMap[p.name] = p; });
      const activeProfile = voiceCfg.active_profile || 'VERONICA';
      const dsp = voiceCfg.audio_processing || {};
      const offlineSt = providers.offline || {};
      const cloudSt = providers.cloud || {};
      const veronicaSt = providers.veronica || {};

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
              <div class="stat-value small ${tts.available ? 'green' : 'rose'}" id="stat-tts-state">${tts.available ? 'Available' : 'Unavailable'}</div>
              <div class="stat-note" id="stat-tts-engine">${esc(tts.engine || '')} · ${esc(activeProfile)}</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">${VN.icon('spark')} Active Voice Profile</div>
              <div class="stat-value small" id="stat-profile-name">${esc(activeProfile)}</div>
              <div class="stat-note" id="stat-provider-pills">
                Offline: ${offlineSt.available ? 'ready' : 'unavailable'} ·
                Cloud: ${cloudSt.available ? 'ready' : 'no key'} ·
                SAPI5: ${veronicaSt.available ? 'ready' : 'unavailable'}
              </div>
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
              <div class="panel-head"><h3>Voice Profile & Hybrid TTS</h3><span class="spacer"></span>
                <span class="pill ${tts.available ? 'ok' : 'err'}" id="vp-status-pill"><span class="dot"></span><span id="vp-status-text">${esc(activeProfile)}</span></span></div>
              <div class="panel-body" style="display:grid;gap:12px">
                <div class="grid cols-3">
                  <div class="field">
                    <label for="vp-profile">Voice profile</label>
                    <select class="select" id="vp-profile">
                      ${['VERONICA', 'ULTRON', 'NATURAL', 'CUSTOM'].map((p) =>
                        '<option value="' + p + '"' + (activeProfile === p ? ' selected' : '') + '>' + p + '</option>'
                      ).join('')}
                    </select>
                  </div>
                  <div class="field">
                    <label for="vp-mode">TTS mode</label>
                    <select class="select" id="vp-mode">
                      <option value="hybrid" ${(voiceCfg.tts_mode || 'hybrid') === 'hybrid' ? 'selected' : ''}>Hybrid (auto-fallback)</option>
                      <option value="offline" ${voiceCfg.tts_mode === 'offline' ? 'selected' : ''}>Offline only</option>
                      <option value="cloud" ${voiceCfg.tts_mode === 'cloud' ? 'selected' : ''}>Cloud preferred</option>
                      <option value="veronica" ${voiceCfg.tts_mode === 'veronica' ? 'selected' : ''}>VERONICA legacy</option>
                    </select>
                  </div>
                  <div class="field">
                    <label for="vp-provider">Preferred provider</label>
                    <select class="select" id="vp-provider">
                      <option value="offline" ${(voiceCfg.preferred_provider || 'offline') === 'offline' ? 'selected' : ''}>Offline (Piper Neural)</option>
                      <option value="cloud" ${voiceCfg.preferred_provider === 'cloud' ? 'selected' : ''}>Cloud (ElevenLabs)</option>
                      <option value="veronica" ${voiceCfg.preferred_provider === 'veronica' ? 'selected' : ''}>VERONICA (SAPI5)</option>
                    </select>
                  </div>
                </div>
                <div class="tiny dim" id="vp-desc">${esc((profileMap[activeProfile] && profileMap[activeProfile].description) || '')}</div>

                <div class="divider"></div>
                <div class="row" style="justify-content:space-between">
                  <div>
                    <div class="small">Audio effects pipeline</div>
                    <div class="tiny dim">Pitch, WSOLA speed, chest EQ, metallic resonance & limiter</div>
                  </div>
                  <div class="switch ${dsp.enabled ? 'on' : ''}" id="vp-dsp-enabled" role="switch" tabindex="0"></div>
                </div>

                <div class="grid cols-2">
                  <div class="field">
                    <label for="vp-pitch">Pitch: <span id="vp-pitch-val">${Number(dsp.pitch ?? -3.5).toFixed(1)}</span> st</label>
                    <input class="input" type="range" id="vp-pitch" min="-10" max="8" step="0.5" value="${dsp.pitch ?? -3.5}" />
                  </div>
                  <div class="field">
                    <label for="vp-speed">Speaking speed: <span id="vp-speed-val">${Number(dsp.speed ?? 0.89).toFixed(2)}</span>x</label>
                    <input class="input" type="range" id="vp-speed" min="0.65" max="1.40" step="0.01" value="${dsp.speed ?? 0.89}" />
                  </div>
                  <div class="field">
                    <label for="vp-metallic">Metallic intensity: <span id="vp-metallic-val">${Math.round((dsp.metallic_resonance ?? 0.16) * 100)}</span>%</label>
                    <input class="input" type="range" id="vp-metallic" min="0" max="0.50" step="0.02" value="${dsp.metallic_resonance ?? 0.16}" />
                  </div>
                  <div class="field">
                    <label for="vp-bass">Bass resonance: <span id="vp-bass-val">${Number(dsp.bass ?? 1.25).toFixed(2)}</span>x</label>
                    <input class="input" type="range" id="vp-bass" min="0.70" max="1.70" step="0.05" value="${dsp.bass ?? 1.25}" />
                  </div>
                </div>

                <div class="row wrap" style="justify-content:space-between">
                  <div class="row" style="gap:10px">
                    <span class="tiny">Compression</span>
                    <div class="switch ${dsp.compression ? 'on' : ''}" id="vp-compression" role="switch" tabindex="0"></div>
                  </div>
                  <div class="row wrap">
                    <button class="btn primary" type="button" id="vp-test" ${tts.available ? '' : 'disabled'}>${VN.icon('speaker')} Test voice</button>
                    <button class="btn" type="button" id="vp-save">Save voice config</button>
                  </div>
                </div>
                <div class="tiny dim" id="vp-runtime-info">
                  Offline: ${esc(offlineSt.available ? ((offlineSt.models || []).map((m) => m.id).join(', ') || 'ready') : (offlineSt.error || 'unavailable'))}
                  · Cloud: ${esc(cloudSt.available ? cloudSt.engine : (cloudSt.error || 'not configured'))}
                </div>
              </div>
            </div>

            <div class="stack">
              <div class="panel">
                <div class="panel-head"><h3>Speak mode</h3><span class="spacer"></span>
                  <span class="badge">live synthesis</span></div>
                <div class="panel-body" style="display:grid;gap:12px">
                  <div class="field">
                    <label for="tts-text">Text to speak</label>
                    <textarea class="textarea" id="tts-text" placeholder="Type or paste text, then press Speak."></textarea>
                  </div>
                  <div class="grid cols-2">
                    <div class="field">
                      <label for="tts-voice">System voice (VERONICA / fallback)</label>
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
                    <span class="tiny dim" id="tts-last-meta">${esc(tts.error || '')}</span>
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
      const ttsLastMeta = root.querySelector('#tts-last-meta');

      const vpProfile = root.querySelector('#vp-profile');
      const vpMode = root.querySelector('#vp-mode');
      const vpProvider = root.querySelector('#vp-provider');
      const vpDesc = root.querySelector('#vp-desc');
      const vpDspEnabled = root.querySelector('#vp-dsp-enabled');
      const vpCompression = root.querySelector('#vp-compression');
      const vpPitch = root.querySelector('#vp-pitch');
      const vpSpeed = root.querySelector('#vp-speed');
      const vpMetallic = root.querySelector('#vp-metallic');
      const vpBass = root.querySelector('#vp-bass');
      const vpStatusText = root.querySelector('#vp-status-text');
      const statProfileName = root.querySelector('#stat-profile-name');
      const statTtsEngine = root.querySelector('#stat-tts-engine');
      const logs = [];

      let recorder = null;
      let lastText = '';

      function applyDspToInputs(nextDsp) {
        if (!nextDsp) return;
        vpDspEnabled.classList.toggle('on', !!nextDsp.enabled);
        vpCompression.classList.toggle('on', !!nextDsp.compression);
        if (nextDsp.pitch !== undefined) {
          vpPitch.value = nextDsp.pitch;
          root.querySelector('#vp-pitch-val').textContent = Number(nextDsp.pitch).toFixed(1);
        }
        if (nextDsp.speed !== undefined) {
          vpSpeed.value = nextDsp.speed;
          root.querySelector('#vp-speed-val').textContent = Number(nextDsp.speed).toFixed(2);
        }
        if (nextDsp.metallic_resonance !== undefined) {
          vpMetallic.value = nextDsp.metallic_resonance;
          root.querySelector('#vp-metallic-val').textContent = Math.round(Number(nextDsp.metallic_resonance) * 100);
        }
        if (nextDsp.bass !== undefined) {
          vpBass.value = nextDsp.bass;
          root.querySelector('#vp-bass-val').textContent = Number(nextDsp.bass).toFixed(2);
        }
      }

      function collectAudioProcessing() {
        return {
          enabled: vpDspEnabled.classList.contains('on'),
          pitch: Number(vpPitch.value),
          speed: Number(vpSpeed.value),
          metallic_resonance: Number(vpMetallic.value),
          bass: Number(vpBass.value),
          compression: vpCompression.classList.contains('on'),
        };
      }

      function updateStatusLabels(cfg, st) {
        const prof = cfg.active_profile || 'VERONICA';
        vpStatusText.textContent = prof;
        statProfileName.textContent = prof;
        if (st && st.engine) statTtsEngine.textContent = st.engine + ' · ' + prof;
        if (profileMap[prof]) vpDesc.textContent = profileMap[prof].description || '';
      }

      async function saveVoiceConfig(patch, silent) {
        try {
          const res = await VN.api.patch('/api/voice/config', patch);
          voiceCfg = res.config || voiceCfg;
          updateStatusLabels(voiceCfg, res.status);
          if (!silent) VN.toast('Voice configuration saved (' + voiceCfg.active_profile + ')', { type: 'ok' });
          return res;
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
          return null;
        }
      }

      vpProfile.addEventListener('change', async () => {
        const nextProfile = vpProfile.value;
        const preset = profileMap[nextProfile];
        if (preset && preset.audio_processing) applyDspToInputs(preset.audio_processing);
        await saveVoiceConfig({ active_profile: nextProfile }, false);
      });

      [vpMode, vpProvider].forEach((sel) => {
        sel.addEventListener('change', async () => {
          await saveVoiceConfig({
            tts_mode: vpMode.value,
            preferred_provider: vpProvider.value,
          }, false);
        });
      });

      const wireSwitch = (node, onChange) => {
        const act = () => { node.classList.toggle('on'); if (onChange) onChange(); };
        node.addEventListener('click', act);
        node.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); act(); }
        });
      };
      wireSwitch(vpDspEnabled);
      wireSwitch(vpCompression);

      vpPitch.addEventListener('input', () => {
        root.querySelector('#vp-pitch-val').textContent = Number(vpPitch.value).toFixed(1);
      });
      vpSpeed.addEventListener('input', () => {
        root.querySelector('#vp-speed-val').textContent = Number(vpSpeed.value).toFixed(2);
      });
      vpMetallic.addEventListener('input', () => {
        root.querySelector('#vp-metallic-val').textContent = Math.round(Number(vpMetallic.value) * 100);
      });
      vpBass.addEventListener('input', () => {
        root.querySelector('#vp-bass-val').textContent = Number(vpBass.value).toFixed(2);
      });

      root.querySelector('#vp-save').addEventListener('click', async () => {
        await saveVoiceConfig({
          active_profile: vpProfile.value,
          tts_mode: vpMode.value,
          preferred_provider: vpProvider.value,
          audio_processing: collectAudioProcessing(),
        }, false);
      });

      root.querySelector('#vp-test').addEventListener('click', async () => {
        const prof = vpProfile.value;
        const customText = ttsText.value.trim();
        try {
          ttsLastMeta.textContent = 'Synthesizing ' + prof + '…';
          await VN.speech.speak(customText || ((profileMap[prof] && profileMap[prof].sample_text) || 'Voice test active.'), {
            endpoint: '/api/voice/test',
            profile: prof,
            ttsMode: vpMode.value,
            voiceId: ttsVoice.value,
            rate: Number(ttsRate.value),
            audioProcessing: collectAudioProcessing(),
          });
          if (VN.speech.lastMeta) {
            const m = VN.speech.lastMeta;
            ttsLastMeta.textContent = 'Played ' + (m.profile || prof) + ' via ' + (m.provider || 'auto')
              + (m.fallbackUsed ? ' (fallback)' : '');
          }
        } catch (err) {
          ttsLastMeta.textContent = err.message;
          VN.toast(err.message, { type: 'err' });
        }
      });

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
          await VN.speech.speak(lastText, {
            voiceId: ttsVoice.value,
            rate: Number(ttsRate.value),
            profile: vpProfile.value,
            ttsMode: vpMode.value,
            audioProcessing: collectAudioProcessing(),
          });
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
          ttsLastMeta.textContent = 'Synthesizing…';
          await VN.speech.speak(text, {
            voiceId: ttsVoice.value,
            rate: Number(ttsRate.value),
            profile: vpProfile.value,
            ttsMode: vpMode.value,
            audioProcessing: collectAudioProcessing(),
          });
          if (VN.speech.lastMeta) {
            const m = VN.speech.lastMeta;
            ttsLastMeta.textContent = 'Played ' + (m.profile || vpProfile.value) + ' via ' + (m.provider || 'auto')
              + (m.fallbackUsed ? ' (fallback)' : '');
          }
        } catch (err) {
          ttsLastMeta.textContent = err.message;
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
