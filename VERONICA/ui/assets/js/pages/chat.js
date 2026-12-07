/* VERONICA — AI Chat (streaming, bilingual, conversation history) */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.chat = {
    key: 'chat',
    title: 'AI Chat',
    subtitle: 'English and Tamil conversations with your configured model',
    icon: 'chat',

    async render(root) {
      root.innerHTML = `
        <div class="chat-layout">
          <aside class="panel chat-side">
            <div class="panel-head">
              <h3>Conversations</h3><span class="spacer"></span>
              <button class="btn small primary" type="button" id="new-conv" title="New conversation">
                ${VN.icon('plus')} New
              </button>
            </div>
            <div class="panel-body" id="conv-list">
              <div class="loading-inline"><span class="spinner"></span> Loading…</div>
            </div>
          </aside>

          <section class="panel chat-main">
            <div class="chat-head">
              <div class="main-cell" style="flex:1;min-width:0">
                <div class="truncate" id="conv-title" style="font-size:13.5px">New conversation</div>
                <div class="tiny dim" id="conv-meta">Nothing sent yet</div>
              </div>
              <select class="select" id="lang-select" style="width:auto;padding:5px 26px 5px 10px;font-size:11.5px">
                <option value="auto">Auto language</option>
                <option value="en">English</option>
                <option value="ta">Tamil</option>
              </select>
              <span class="pill mono" id="chat-model">—</span>
              <button class="btn small" type="button" id="speak-toggle" title="Speak replies aloud">${VN.icon('speaker')} Auto-speak</button>
            </div>

            <div class="chat-scroll" id="chat-scroll"></div>

            <div class="composer">
              <div class="chat-error" id="chat-error" hidden></div>
              <div class="composer-box">
                <textarea id="chat-input" rows="1" placeholder="Message VERONICA… (English or தமிழ்) · Enter to send, Shift+Enter for a new line"></textarea>
                <button class="btn icon" type="button" id="mic-btn" title="Record a voice message">${VN.icon('mic')}</button>
                <button class="btn primary icon" type="button" id="send-btn" title="Send">${VN.icon('send')}</button>
              </div>
              <div class="composer-meta">
                <span id="composer-state">Ready</span>
                <span class="spacer" style="flex:1"></span>
                <button class="btn small ghost" type="button" id="stop-btn" hidden>${VN.icon('stop')} Stop</button>
                <button class="btn small ghost" type="button" id="regen-btn" hidden>${VN.icon('refresh')} Regenerate</button>
              </div>
            </div>
          </section>
        </div>`;

      const chatScroll = root.querySelector('#chat-scroll');
      const listEl = root.querySelector('#conv-list');
      const input = root.querySelector('#chat-input');
      const sendBtn = root.querySelector('#send-btn');
      const micBtn = root.querySelector('#mic-btn');
      const stopBtn = root.querySelector('#stop-btn');
      const regenBtn = root.querySelector('#regen-btn');
      const errorBox = root.querySelector('#chat-error');
      const titleEl = root.querySelector('#conv-title');
      const metaEl = root.querySelector('#conv-meta');
      const stateEl = root.querySelector('#composer-state');
      const langSelect = root.querySelector('#lang-select');
      const speakToggle = root.querySelector('#speak-toggle');
      const modelPill = root.querySelector('#chat-model');

      let conversations = [];
      let activeId = null;
      let activeMessages = [];
      let streaming = false;
      let controller = null;
      let recorder = null;
      let autoSpeak = false;
      let lastUserText = '';

      // settings
      try {
        const cfg = await VN.api.get('/api/settings');
        autoSpeak = !!cfg.settings.tts_auto_speak;
        langSelect.value = cfg.settings.chat_language || 'auto';
        if (autoSpeak) speakToggle.classList.add('primary');
        const health = VN.state.health || await VN.api.get('/api/health');
        modelPill.textContent = health.provider + ' · ' + health.model;
      } catch { /* settings are optional */ }

      function setError(message) {
        if (!message) { errorBox.hidden = true; errorBox.textContent = ''; return; }
        errorBox.hidden = false;
        errorBox.textContent = message;
      }

      function setState(text) { stateEl.textContent = text; }

      function nearBottom() {
        return chatScroll.scrollHeight - chatScroll.scrollTop - chatScroll.clientHeight < 120;
      }

      function scrollDown(force) {
        if (force || nearBottom()) chatScroll.scrollTop = chatScroll.scrollHeight;
      }

      function messageNode(role, content, meta) {
        const wrapper = document.createElement('div');
        wrapper.className = 'msg ' + role;
        const label = role === 'user' ? 'You' : 'VERONICA';
        wrapper.innerHTML =
          '<div class="msg-role">' + label
          + (meta && meta.model ? '<span class="pill mono tiny" style="padding:0 6px">' + esc(meta.model) + '</span>' : '')
          + (meta && meta.latency_ms ? '<span class="tiny dim">' + f.ms(meta.latency_ms) + '</span>' : '')
          + '</div>'
          + '<div class="bubble"></div>'
          + '<div class="msg-actions"></div>';
        const bubble = wrapper.querySelector('.bubble');
        if (role === 'assistant') {
          bubble.innerHTML = VN.markdown(content || '');
          attachActions(wrapper, content, meta);
        } else {
          bubble.textContent = content;
        }
        return wrapper;
      }

      function attachActions(wrapper, content, meta) {
        const actions = wrapper.querySelector('.msg-actions');
        if (!actions) return;
        actions.innerHTML = '';
        const copy = document.createElement('button');
        copy.type = 'button';
        copy.innerHTML = VN.icon('copy') + ' Copy';
        copy.addEventListener('click', () => VN.copyText(content));
        actions.appendChild(copy);

        const speak = document.createElement('button');
        speak.type = 'button';
        speak.innerHTML = VN.icon('speaker') + ' Speak';
        speak.addEventListener('click', async () => {
          try { await VN.speech.speak(content, {}); }
          catch (err) { VN.toast(err.message, { type: 'err' }); }
        });
        actions.appendChild(speak);

        if (meta && meta.isLast) {
          const regen = document.createElement('button');
          regen.type = 'button';
          regen.innerHTML = VN.icon('refresh') + ' Regenerate';
          regen.addEventListener('click', () => regenerate());
          actions.appendChild(regen);
        }
      }

      function renderAll() {
        chatScroll.innerHTML = '';
        if (!activeMessages.length) {
          chatScroll.innerHTML = `
            <div class="empty" style="margin:auto;max-width:420px">
              ${VN.icon('spark')}
              <div style="margin-bottom:6px;color:var(--text)">Ask anything, in English or Tamil.</div>
              <div class="tiny dim">Replies stream from your configured model. Voice input uses the local speech engine.</div>
            </div>`;
          return;
        }
        activeMessages.forEach((msg, index) => {
          const isLast = index === activeMessages.length - 1;
          chatScroll.appendChild(messageNode(msg.role, msg.content, {
            model: msg.model, latency_ms: msg.latency_ms, isLast: isLast && msg.role === 'assistant',
          }));
        });
        scrollDown(true);
      }

      async function loadConversations() {
        try {
          const res = await VN.api.get('/api/conversations');
          conversations = res.conversations || [];
          renderList();
        } catch (err) {
          listEl.innerHTML = '<div class="empty">Could not load conversations.<br><span class="tiny">' + esc(err.message) + '</span></div>';
        }
      }

      function renderList() {
        if (!conversations.length) {
          listEl.innerHTML = '<div class="empty" style="padding:18px 8px">No conversations yet.</div>';
          return;
        }
        listEl.innerHTML = conversations.map((c) => (
          '<div class="conv-item ' + (c.id === activeId ? 'active' : '') + '" data-conv="' + esc(c.id) + '">'
          + '<div class="t">' + esc(c.title) + '</div>'
          + '<div class="m"><span>' + (c.message_count || 0) + ' msg</span><span>·</span><span>' + f.rel(c.updated_at) + '</span></div>'
          + '<button class="del" type="button" data-del="' + esc(c.id) + '" title="Delete conversation">' + VN.icon('trash') + '</button>'
          + '</div>'
        )).join('');
      }

      async function openConversation(id) {
        if (streaming) stopStream('Switched conversation');
        try {
          const res = await VN.api.get('/api/conversations/' + id + '/messages');
          activeId = id;
          activeMessages = res.messages || [];
          titleEl.textContent = res.conversation.title;
          langSelect.value = res.conversation.language || 'auto';
          metaEl.textContent = activeMessages.length + ' message(s) · created ' + f.rel(res.conversation.created_at);
          lastUserText = '';
          for (let i = activeMessages.length - 1; i >= 0; i -= 1) {
            if (activeMessages[i].role === 'user') { lastUserText = activeMessages[i].content; break; }
          }
          regenBtn.hidden = !lastUserText;
          renderAll();
          renderList();
        } catch (err) {
          VN.toast('Could not open the conversation: ' + err.message, { type: 'err' });
        }
      }

      function startNew() {
        if (streaming) stopStream('Started a new conversation');
        activeId = null;
        activeMessages = [];
        lastUserText = '';
        titleEl.textContent = 'New conversation';
        metaEl.textContent = 'Nothing sent yet';
        regenBtn.hidden = true;
        chatScroll.innerHTML = '';
        renderAll();
        renderList();
        input.focus();
      }

      function stopStream(reason) {
        if (controller) {
          try { controller.abort(); } catch { /* noop */ }
          controller = null;
        }
        streaming = false;
        sendBtn.disabled = false;
        stopBtn.hidden = true;
        setState(reason || 'Stopped');
      }

      async function send(text, options) {
        const opts = options || {};
        const message = (text || '').trim();
        if (!message || streaming) return;

        setError('');
        streaming = true;
        sendBtn.disabled = true;
        stopBtn.hidden = false;
        errorBox.hidden = true;

        if (!opts.regenerate) {
          const userNode = messageNode('user', message, {});
          chatScroll.appendChild(userNode);
          activeMessages.push({ role: 'user', content: message });
          lastUserText = message;
          regenBtn.hidden = false;
          scrollDown(true);
        } else {
          while (activeMessages.length && activeMessages[activeMessages.length - 1].role === 'assistant') {
            activeMessages.pop();
            const last = chatScroll.lastElementChild;
            if (last) last.remove();
          }
        }

        const assistantNode = document.createElement('div');
        assistantNode.className = 'msg assistant';
        assistantNode.innerHTML = '<div class="msg-role">VERONICA<span class="tiny dim" id="live-latency">streaming…</span></div>'
          + '<div class="bubble"><span class="typing"><i></i><i></i><i></i></span></div>';
        chatScroll.appendChild(assistantNode);
        scrollDown(true);

        const bubble = assistantNode.querySelector('.bubble');
        const latencyTag = assistantNode.querySelector('#live-latency');
        let raw = '';
        let lastPaint = 0;

        setState('Waiting for the model…');

        try {
          await VN.api.stream('/api/chat/stream', {
            message: message,
            conversation_id: activeId,
            language: langSelect.value,
            regenerate: !!opts.regenerate,
          }, {
            onController: (c) => { controller = c; },
            onEvent: (event) => {
              if (event.type === 'meta') {
                setState(event.provider + ' · ' + event.model);
                modelPill.textContent = event.provider + ' · ' + event.model;
                if (!activeId && event.conversation_id) activeId = event.conversation_id;
              } else if (event.type === 'token') {
                raw += event.content;
                const now = performance.now();
                if (now - lastPaint > 40) {
                  lastPaint = now;
                  bubble.innerHTML = esc(raw).replace(/\n/g, '<br>');
                  scrollDown();
                }
              } else if (event.type === 'done') {
                const msg = event.message || {};
                bubble.innerHTML = VN.markdown(raw);
                const metaBits = [];
                if (event.latency_ms) metaBits.push(f.ms(event.latency_ms));
                if (event.tokens_per_second) metaBits.push(event.tokens_per_second + ' tok/s');
                if (!event.streaming) metaBits.push('buffered output');
                latencyTag.textContent = metaBits.join(' · ');
                attachActions(assistantNode, raw, { isLast: true });
                activeMessages.push({ role: 'assistant', content: raw, model: msg.model, latency_ms: event.latency_ms });
                if (event.conversation) {
                  titleEl.textContent = event.conversation.title;
                  metaEl.textContent = activeMessages.length + ' message(s)';
                }
                if (autoSpeak && raw) {
                  VN.speech.speak(raw, {}).catch((err) => VN.toast(err.message, { type: 'err' }));
                }
                loadConversations();
                scrollDown();
              } else if (event.type === 'error') {
                setError(event.error || 'The model request failed.');
                bubble.innerHTML = '<span class="rose">No response was produced.</span>';
                latencyTag.textContent = 'failed';
              }
            },
          });
          setState('Ready');
        } catch (err) {
          if (err.name === 'AbortError') {
            if (!raw) assistantNode.remove();
            else { bubble.innerHTML = VN.markdown(raw); latencyTag.textContent = 'stopped'; }
          } else {
            setError(err.message);
            if (!raw) assistantNode.remove();
            else { bubble.innerHTML = VN.markdown(raw); latencyTag.textContent = 'error'; }
          }
        } finally {
          streaming = false;
          controller = null;
          sendBtn.disabled = false;
          stopBtn.hidden = true;
          renderList();
        }
      }

      function regenerate() {
        if (streaming) return;
        const text = lastUserText;
        if (!text) { VN.toast('There is no earlier message to regenerate.', { type: 'err' }); return; }
        send(text, { regenerate: true });
      }

      // ── events ────────────────────────────────────────────────────
      const autosize = () => {
        input.style.height = 'auto';
        input.style.height = Math.min(180, input.scrollHeight) + 'px';
      };
      input.addEventListener('input', autosize);
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && !ev.shiftKey) {
          ev.preventDefault();
          const text = input.value;
          input.value = '';
          autosize();
          send(text);
        }
      });
      sendBtn.addEventListener('click', () => {
        const text = input.value;
        input.value = '';
        autosize();
        send(text);
      });
      stopBtn.addEventListener('click', () => stopStream('Stopped'));
      regenBtn.addEventListener('click', regenerate);
      root.querySelector('#new-conv').addEventListener('click', startNew);

      speakToggle.addEventListener('click', async () => {
        autoSpeak = !autoSpeak;
        speakToggle.classList.toggle('primary', autoSpeak);
        if (!autoSpeak) VN.speech.stop();
        try { await VN.api.patch('/api/settings', { tts_auto_speak: autoSpeak }); } catch { /* non-fatal */ }
      });

      langSelect.addEventListener('change', () => {
        VN.api.patch('/api/settings', { chat_language: langSelect.value }).catch(() => {});
      });

      listEl.addEventListener('click', async (ev) => {
        const del = ev.target.closest('[data-del]');
        if (del) {
          ev.stopPropagation();
          const id = del.dataset.del;
          const target = conversations.find((c) => c.id === id);
          const ok = await VN.confirmDialog('Delete conversation',
            'This permanently removes “' + (target ? target.title : 'this conversation') + '” and its messages.',
            'Delete');
          if (!ok) return;
          try {
            await VN.api.del('/api/conversations/' + id);
            if (activeId === id) startNew();
            await loadConversations();
            VN.toast('Conversation deleted', { type: 'ok' });
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          }
          return;
        }
        const item = ev.target.closest('[data-conv]');
        if (item) openConversation(item.dataset.conv);
      });

      micBtn.addEventListener('click', async () => {
        if (recorder) {
          micBtn.classList.remove('recording');
          const blob = await recorder.stop();
          recorder = null;
          setState('Transcribing…');
          try {
            const form = new FormData();
            form.append('audio', blob, 'clip.webm');
            const res = await fetch(VN.api.base + '/api/voice/transcribe?language=' + encodeURIComponent(langSelect.value), {
              method: 'POST', body: form,
            });
            const body = await res.json();
            if (!res.ok) throw new Error(body.detail || 'Transcription failed');
            if (body.text) {
              input.value = (input.value ? input.value + ' ' : '') + body.text;
              autosize();
              input.focus();
              setState('Transcribed (' + (body.language || '?') + ')');
            } else {
              setState('No speech detected');
            }
          } catch (err) {
            setError('Voice input: ' + err.message);
            setState('Ready');
          }
          return;
        }
        try {
          recorder = await VN.recorder.start();
          micBtn.classList.add('recording');
          setState('Recording… click the microphone again to stop');
        } catch (err) {
          setError('Microphone: ' + err.message);
        }
      });

      // ── initial load ──────────────────────────────────────────────
      await loadConversations();

      if (VN.state.pendingChat) {
        const pending = VN.state.pendingChat;
        VN.state.pendingChat = null;
        input.value = pending;
        autosize();
        send(pending);
      } else if (VN.state.openConversation) {
        const id = VN.state.openConversation;
        VN.state.openConversation = null;
        await openConversation(id);
      } else if (VN.state.newConversation) {
        VN.state.newConversation = false;
        startNew();
      } else if (conversations.length) {
        await openConversation(conversations[0].id);
      } else {
        startNew();
      }

      input.focus();

      return () => {
        if (controller) { try { controller.abort(); } catch { /* noop */ } }
        if (recorder) { recorder.cancel(); recorder = null; }
        VN.speech.stop();
        streaming = false;
      };
    },
  };
})();
