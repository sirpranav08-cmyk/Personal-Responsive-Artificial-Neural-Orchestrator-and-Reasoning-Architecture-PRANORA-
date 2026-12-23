/* VERONICA / ULTRON — Google Meet & Zoom Meeting Attendant & Summarizer. */
(function () {
  'use strict';

  const VN = window.VN;
  const esc = VN.escapeHtml;

  async function loadMeetings() {
    return VN.api.get('/api/meetings');
  }

  function platformLabel(p) {
    if (p === 'google_meet') return 'Google Meet';
    if (p === 'zoom') return 'Zoom';
    return 'Online Meeting';
  }

  function statusPill(status) {
    if (status === 'active') return '<span class="pill warn"><span class="dot"></span>attending live</span>';
    if (status === 'completed') return '<span class="pill ok"><span class="dot"></span>completed</span>';
    if (status === 'error') return '<span class="pill err"><span class="dot"></span>error</span>';
    return '<span class="pill">' + esc(status || 'idle') + '</span>';
  }

  VN.pages.meetings = {
    key: 'meetings',
    title: 'Meetings',
    subtitle: 'Attend Google Meet & Zoom calls, capture live transcript, and generate summaries',
    icon: 'meetings',

    async render(container) {
      let state = await loadMeetings();
      let selectedId = (state.status && state.status.meeting && state.status.meeting.id)
        || (state.meetings && state.meetings[0] && state.meetings[0].id)
        || null;
      let pollTimer = null;
      let tabCaptureStream = null;
      let tabCaptureActive = false;

      function currentMeeting() {
        return (state.meetings || []).find((m) => m.id === selectedId) || null;
      }

      function renderUI() {
        const st = state.status || {};
        const active = st.active && st.meeting;
        const selected = currentMeeting();

        container.innerHTML = `
          <div class="grid cols-2">
            <div class="panel">
              <div class="panel-head">
                <h3>Join &amp; Attend Meeting</h3>
                <span class="spacer"></span>
                ${active ? '<span class="pill warn"><span class="dot"></span>Live · ' + esc(st.audio_source || 'capturing') + '</span>' : '<span class="pill"><span class="dot"></span>Idle</span>'}
              </div>
              <div class="panel-body">
                <form id="mtg-join-form" class="col" style="gap:10px">
                  <div class="field">
                    <label for="mtg-url">Google Meet or Zoom link / ID</label>
                    <input id="mtg-url" class="input" type="text" placeholder="https://meet.google.com/abc-defg-hij or https://zoom.us/j/123456789" required />
                  </div>
                  <div class="row wrap" style="gap:10px">
                    <div class="field" style="flex:1;min-width:180px">
                      <label for="mtg-title">Meeting title (optional)</label>
                      <input id="mtg-title" class="input" type="text" placeholder="Sprint Sync / Architecture Review" />
                    </div>
                    <div class="field" style="width:190px">
                      <label for="mtg-mode">Capture mode</label>
                      <select id="mtg-mode" class="input">
                        <option value="auto" selected>Real Chrome + Live Audio (Recommended)</option>
                        <option value="bot">Automated Chrome Bot (Auto-Mute + Captions)</option>
                        <option value="audio">Audio Only (Open Link)</option>
                        <option value="manual">Manual / Upload Only</option>
                      </select>
                    </div>
                  </div>
                  <label class="row" style="gap:8px;cursor:pointer;font-size:13px">
                    <input id="mtg-mute" type="checkbox" checked />
                    <span>Auto-mute microphone &amp; camera on join (when browser bot is used)</span>
                  </label>
                  <div class="row wrap" style="gap:8px;margin-top:4px">
                    <button type="submit" class="btn primary" id="mtg-join-btn">Attend Meeting</button>
                    ${active ? '<button type="button" class="btn" id="mtg-leave-btn">Leave &amp; Summarize</button>' : ''}
                  </div>
                </form>
                <p class="tiny dim" style="margin-top:10px">
                  Voice / Chat shortcuts: <code>attend https://meet.google.com/...</code> · <code>leave meeting</code> · <code>summarize the meeting</code>
                </p>
                ${st.last_error ? '<p class="tiny err" style="margin-top:6px">' + esc(st.last_error) + '</p>' : ''}
              </div>
            </div>

            <div class="panel">
              <div class="panel-head">
                <h3>Meeting History</h3>
                <span class="spacer"></span>
                <button type="button" class="btn small" id="mtg-refresh-btn">Refresh</button>
              </div>
              <div class="panel-body">
                ${(state.meetings || []).length ? `
                  <div class="col" style="gap:8px;max-height:260px;overflow:auto">
                    ${(state.meetings || []).map((m) => `
                      <div class="row" style="justify-content:space-between;padding:8px 10px;border-radius:10px;border:1px solid var(--border);background:${m.id === selectedId ? 'var(--bg-elev-2, rgba(255,255,255,0.05))' : 'transparent'};cursor:pointer" data-select-mtg="${esc(m.id)}">
                        <div class="col" style="gap:2px;min-width:0">
                          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(m.title)}</div>
                          <div class="tiny dim">${esc(platformLabel(m.platform))} · ${esc(m.started_at || '')}</div>
                        </div>
                        <div class="row" style="gap:6px">
                          ${statusPill(m.status)}
                          <button type="button" class="btn small" data-del-mtg="${esc(m.id)}" title="Delete meeting">×</button>
                        </div>
                      </div>
                    `).join('')}
                  </div>
                ` : '<p class="dim">No meetings recorded yet. Paste a Google Meet or Zoom URL on the left to attend.</p>'}
              </div>
            </div>
          </div>

          ${selected ? `
            <div class="panel" style="margin-top:16px">
              <div class="panel-head">
                <h3>${esc(selected.title)}</h3>
                <span class="spacer"></span>
                ${statusPill(selected.status)}
                <button type="button" class="btn small ${tabCaptureActive ? 'warn' : ''}" id="mtg-tab-audio-btn">${tabCaptureActive ? 'Stop Tab Audio Capture' : 'Capture Chrome Tab Audio'}</button>
                <button type="button" class="btn primary small" id="mtg-summarize-btn">Generate Summary</button>
                <button type="button" class="btn small" id="mtg-upload-audio-btn">Upload Recording</button>
                <input type="file" id="mtg-audio-file" accept=".wav,.mp3,.webm,.m4a,.ogg" hidden />
              </div>
              <div class="panel-body">
                <div class="grid cols-2">
                  <div>
                    <div class="row" style="justify-content:space-between;margin-bottom:6px">
                      <strong>Live Transcript / Notes</strong>
                      <span class="tiny dim">${esc((selected.transcript || '').length)} chars</span>
                    </div>
                    <textarea id="mtg-transcript-box" class="input" rows="11" placeholder="Live meeting captions and Whisper audio transcript appear here automatically. You can also paste or append meeting notes manually...">${esc(selected.transcript || '')}</textarea>
                    <div class="row" style="gap:8px;margin-top:8px">
                      <button type="button" class="btn small" id="mtg-save-transcript-btn">Save Transcript Edits</button>
                      <button type="button" class="btn small" id="mtg-save-mem-btn">Summarize &amp; Save to Memory</button>
                    </div>
                  </div>
                  <div>
                    <div class="row" style="justify-content:space-between;margin-bottom:6px">
                      <strong>AI Meeting Summary</strong>
                      <div class="row" style="gap:6px">
                        ${selected.summary ? '<button type="button" class="btn small" id="mtg-speak-summary-btn">Speak Summary</button><button type="button" class="btn small" id="mtg-copy-summary-btn">Copy</button>' : ''}
                      </div>
                    </div>
                    <div id="mtg-summary-view" style="min-height:220px;max-height:340px;overflow:auto;padding:12px;border-radius:10px;border:1px solid var(--border);background:var(--bg-elev, rgba(0,0,0,0.2));white-space:pre-wrap;font-size:13.5px;line-height:1.55">
                      ${selected.summary ? esc(selected.summary) : '<span class="dim">No summary generated yet. Click "Generate Summary" once transcript lines appear or audio finishes uploading.</span>'}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ` : ''}
        `;

        wireHandlers();
      }

      async function refreshData(preserveTranscriptFocus = false) {
        const box = document.getElementById('mtg-transcript-box');
        if (preserveTranscriptFocus && box && document.activeElement === box) return;
        try {
          state = await loadMeetings();
          if (!selectedId && state.meetings && state.meetings[0]) selectedId = state.meetings[0].id;
          renderUI();
        } catch (err) {
          console.error(err);
        }
      }

      function wireHandlers() {
        const form = document.getElementById('mtg-join-form');
        if (form) {
          form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const url = document.getElementById('mtg-url').value.trim();
            const title = document.getElementById('mtg-title').value.trim();
            const captureMode = document.getElementById('mtg-mode').value;
            const autoMute = document.getElementById('mtg-mute').checked;
            try {
              const res = await VN.api.post('/api/meetings/join', {
                url, title, capture_mode: captureMode, auto_mute: autoMute,
              });
              selectedId = res.meeting && res.meeting.id;
              VN.toast('Joining meeting… capturing live audio/captions', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
            }
          });
        }

        const leaveBtn = document.getElementById('mtg-leave-btn');
        if (leaveBtn) {
          leaveBtn.addEventListener('click', async () => {
            leaveBtn.disabled = true;
            try {
              stopTabCapture();
              await syncDraftTranscript();
              await VN.api.post('/api/meetings/leave', { summarize: true });
              VN.toast('Left meeting and generated summary (if transcript was captured)', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
              leaveBtn.disabled = false;
            }
          });
        }

        const refreshBtn = document.getElementById('mtg-refresh-btn');
        if (refreshBtn) refreshBtn.addEventListener('click', () => refreshData(false));

        container.querySelectorAll('[data-select-mtg]').forEach((el) => {
          el.addEventListener('click', (e) => {
            if (e.target.closest('[data-del-mtg]')) return;
            selectedId = el.getAttribute('data-select-mtg');
            renderUI();
          });
        });

        container.querySelectorAll('[data-del-mtg]').forEach((btn) => {
          btn.addEventListener('click', async (e) => {
            e.stopPropagation();
            const id = btn.getAttribute('data-del-mtg');
            try {
              await VN.api.del('/api/meetings/' + encodeURIComponent(id));
              if (selectedId === id) selectedId = null;
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
            }
          });
        });

        async function syncDraftTranscript() {
          const box = document.getElementById('mtg-transcript-box');
          const sel = currentMeeting();
          if (box && sel && box.value.trim() && box.value.trim() !== (sel.transcript || '').trim()) {
            await VN.api.post('/api/meetings/' + encodeURIComponent(selectedId) + '/transcript', {
              text: box.value, append: false,
            });
          }
        }

        function stopTabCapture() {
          tabCaptureActive = false;
          if (tabCaptureStream) {
            tabCaptureStream.getTracks().forEach((t) => t.stop());
            tabCaptureStream = null;
          }
        }

        async function startTabCapture(meetingId) {
          try {
            const displayStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
            const audioTracks = displayStream.getAudioTracks();
            if (!audioTracks.length) {
              displayStream.getTracks().forEach((t) => t.stop());
              VN.toast('No tab audio shared. Pick the Chrome Meet/Zoom tab and enable "Share tab audio".', 'err');
              return;
            }
            tabCaptureStream = displayStream;
            tabCaptureActive = true;
            renderUI();
            VN.toast('Capturing Chrome tab audio live every 7s…', 'ok');

            const audioOnly = new MediaStream(audioTracks);
            audioTracks[0].onended = () => {
              stopTabCapture();
              renderUI();
            };

            const recordOneSlice = () => {
              if (!tabCaptureActive || !audioTracks.length || audioTracks[0].readyState !== 'live') return;
              const rec = new MediaRecorder(audioOnly, { mimeType: 'audio/webm' });
              const chunks = [];
              rec.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) chunks.push(ev.data); };
              rec.onstop = async () => {
                if (chunks.length) {
                  const blob = new Blob(chunks, { type: 'audio/webm' });
                  const file = new File([blob], 'tab-chunk.webm', { type: 'audio/webm' });
                  try {
                    await VN.api.upload('/api/meetings/' + encodeURIComponent(meetingId) + '/audio', file, 'audio');
                    await refreshData(true);
                  } catch (err) {
                    console.warn('Tab audio chunk upload error:', err);
                  }
                }
                if (tabCaptureActive && audioTracks[0].readyState === 'live') {
                  recordOneSlice();
                }
              };
              rec.start();
              setTimeout(() => {
                if (rec.state === 'recording') rec.stop();
              }, 7000);
            };
            recordOneSlice();
          } catch (err) {
            VN.toast('Tab capture cancelled: ' + err.message, 'err');
          }
        }

        const tabBtn = document.getElementById('mtg-tab-audio-btn');
        if (tabBtn && selectedId) {
          tabBtn.addEventListener('click', () => {
            if (tabCaptureActive) {
              stopTabCapture();
              renderUI();
              VN.toast('Stopped Chrome tab audio capture', 'ok');
            } else {
              startTabCapture(selectedId);
            }
          });
        }

        const sumBtn = document.getElementById('mtg-summarize-btn');
        if (sumBtn && selectedId) {
          sumBtn.addEventListener('click', async () => {
            sumBtn.disabled = true;
            sumBtn.textContent = 'Summarizing…';
            try {
              await syncDraftTranscript();
              await VN.api.post('/api/meetings/' + encodeURIComponent(selectedId) + '/summarize', {});
              VN.toast('Meeting summary ready', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
              sumBtn.disabled = false;
              sumBtn.textContent = 'Generate Summary';
            }
          });
        }

        const saveMemBtn = document.getElementById('mtg-save-mem-btn');
        if (saveMemBtn && selectedId) {
          saveMemBtn.addEventListener('click', async () => {
            saveMemBtn.disabled = true;
            try {
              await syncDraftTranscript();
              await VN.api.post('/api/meetings/' + encodeURIComponent(selectedId) + '/summarize', { save_to_memory: true });
              VN.toast('Summary saved to persistent memory', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
              saveMemBtn.disabled = false;
            }
          });
        }

        const saveTrBtn = document.getElementById('mtg-save-transcript-btn');
        if (saveTrBtn && selectedId) {
          saveTrBtn.addEventListener('click', async () => {
            const box = document.getElementById('mtg-transcript-box');
            try {
              await VN.api.post('/api/meetings/' + encodeURIComponent(selectedId) + '/transcript', {
                text: box.value, append: false,
              });
              VN.toast('Transcript saved', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
            }
          });
        }

        const upBtn = document.getElementById('mtg-upload-audio-btn');
        const fileInp = document.getElementById('mtg-audio-file');
        if (upBtn && fileInp && selectedId) {
          upBtn.addEventListener('click', () => fileInp.click());
          fileInp.addEventListener('change', async () => {
            const file = fileInp.files && fileInp.files[0];
            if (!file) return;
            upBtn.disabled = true;
            upBtn.textContent = 'Transcribing…';
            try {
              await VN.api.upload('/api/meetings/' + encodeURIComponent(selectedId) + '/audio', file, 'audio');
              VN.toast('Audio transcribed and appended to meeting transcript', 'ok');
              await refreshData();
            } catch (err) {
              VN.toast(err.message, 'err');
              upBtn.disabled = false;
              upBtn.textContent = 'Upload Recording';
            }
          });
        }

        const copyBtn = document.getElementById('mtg-copy-summary-btn');
        if (copyBtn) {
          copyBtn.addEventListener('click', async () => {
            const sel = currentMeeting();
            if (!sel || !sel.summary) return;
            await navigator.clipboard.writeText(sel.summary);
            VN.toast('Summary copied', 'ok');
          });
        }

        const speakBtn = document.getElementById('mtg-speak-summary-btn');
        if (speakBtn) {
          speakBtn.addEventListener('click', async () => {
            const sel = currentMeeting();
            if (!sel || !sel.summary) return;
            try {
              const blob = await VN.api.blob('/api/voice/speak', { text: sel.summary.slice(0, 1200) });
              const url = URL.createObjectURL(blob);
              const audio = new Audio(url);
              audio.onended = () => URL.revokeObjectURL(url);
              await audio.play();
            } catch (err) {
              VN.toast(err.message, 'err');
            }
          });
        }
      }

      renderUI();
      pollTimer = setInterval(() => {
        if (state.status && state.status.active) refreshData(true);
      }, 4000);

      return () => {
        if (pollTimer) clearInterval(pollTimer);
        if (tabCaptureStream) {
          tabCaptureStream.getTracks().forEach((t) => t.stop());
        }
      };
    },
  };
})();
