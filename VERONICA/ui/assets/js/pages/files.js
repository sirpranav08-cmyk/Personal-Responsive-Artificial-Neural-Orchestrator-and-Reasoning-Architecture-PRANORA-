/* VERONICA — Files & Documents */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  const ACCEPT = '.txt,.md,.markdown,.csv,.tsv,.json,.log,.yaml,.yml,.pdf,.docx,.html,.htm,.py,.js,.ts,.css,.sql,.rtf';

  VN.pages.files = {
    key: 'files',
    title: 'Files & Documents',
    subtitle: 'Upload, extract, summarise and question your documents',
    icon: 'files',

    async render(root) {
      let data = null;
      try {
        data = await VN.api.get('/api/documents');
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Documents are unavailable: ' + esc(err.message) + '</div></div>';
        return;
      }

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-3" id="doc-stats"></section>

          <section class="panel">
            <div class="panel-head"><h3>Upload</h3><span class="spacer"></span>
              <span class="tiny dim">max ${data.max_mb} MB per file</span></div>
            <div class="panel-body">
              <div class="dropzone" id="drop">
                ${VN.icon('upload')}
                <div>Drop a file here, or click to browse</div>
                <div class="tiny dim" style="margin-top:6px">PDF, DOCX, TXT, MD, CSV, JSON, HTML and source files</div>
              </div>
              <input type="file" id="file-input" accept="${ACCEPT}" hidden />
              <div class="tiny dim" id="upload-status" style="margin-top:10px"></div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Document library</h3><span class="spacer"></span>
              <button class="btn small" type="button" id="doc-refresh">${VN.icon('refresh')} Refresh</button></div>
            <div class="panel-body tight" id="doc-list"></div>
          </section>
        </div>`;

      const listEl = root.querySelector('#doc-list');
      const statsEl = root.querySelector('#doc-stats');
      const statusEl = root.querySelector('#upload-status');
      const drop = root.querySelector('#drop');
      const input = root.querySelector('#file-input');
      let documents = data.documents || [];

      function renderStats() {
        const stats = data.stats || {};
        statsEl.innerHTML = [
          '<div class="panel"><div class="stat"><div class="stat-label">' + VN.icon('files') + 'Documents</div>'
          + '<div class="stat-value">' + f.num(stats.count) + '</div><div class="stat-note">Stored and indexed for text</div></div></div>',
          '<div class="panel"><div class="stat"><div class="stat-label">' + VN.icon('cpu') + 'Storage used</div>'
          + '<div class="stat-value small">' + f.bytes(stats.bytes) + '</div><div class="stat-note">Extracted text is kept locally</div></div></div>',
          '<div class="panel"><div class="stat"><div class="stat-label">' + VN.icon('search') + 'Question answering</div>'
          + '<div class="stat-value small">Available</div><div class="stat-note">Uses the active model with document context</div></div></div>',
        ].join('');
      }

      function renderList() {
        if (!documents.length) {
          listEl.innerHTML = '<div class="empty">No documents yet. Upload one to get started.</div>';
          return;
        }
        listEl.innerHTML = documents.map((doc) => (
          '<div class="list-row">'
          + '<div class="main-cell">'
          + '<div class="title">' + esc(doc.name) + '</div>'
          + '<div class="meta">' + esc(doc.extension) + ' · ' + f.bytes(doc.size_bytes)
          + ' · ' + f.num(doc.char_count) + ' chars · ' + f.rel(doc.created_at)
          + (doc.summary ? ' · summary saved' : '') + '</div>'
          + '</div>'
          + '<button class="btn small ghost" type="button" data-view="' + esc(doc.id) + '">View</button>'
          + '<button class="btn small" type="button" data-summarize="' + esc(doc.id) + '">Summarise</button>'
          + '<button class="btn small primary" type="button" data-ask="' + esc(doc.id) + '">Ask</button>'
          + '<button class="btn small danger" type="button" data-del="' + esc(doc.id) + '">' + VN.icon('trash') + '</button>'
          + '</div>'
        )).join('');
      }

      async function reload() {
        try {
          data = await VN.api.get('/api/documents');
          documents = data.documents || [];
          renderStats();
          renderList();
        } catch (err) {
          listEl.innerHTML = '<div class="empty">Could not load documents: ' + esc(err.message) + '</div>';
        }
      }

      async function upload(file) {
        if (!file) return;
        statusEl.textContent = 'Uploading and extracting “' + file.name + '”…';
        try {
          const result = await VN.api.upload('/api/documents', file, 'file');
          statusEl.textContent = 'Added “' + result.name + '” · ' + f.num(result.char_count) + ' characters extracted.';
          VN.toast('Document added', { type: 'ok' });
          await reload();
        } catch (err) {
          statusEl.textContent = 'Upload failed: ' + err.message;
          VN.toast(err.message, { type: 'err' });
        }
      }

      drop.addEventListener('click', () => input.click());
      input.addEventListener('change', () => {
        if (input.files && input.files[0]) upload(input.files[0]);
        input.value = '';
      });
      ['dragenter', 'dragover'].forEach((evName) => {
        drop.addEventListener(evName, (ev) => { ev.preventDefault(); drop.classList.add('over'); });
      });
      ['dragleave', 'drop'].forEach((evName) => {
        drop.addEventListener(evName, (ev) => { ev.preventDefault(); drop.classList.remove('over'); });
      });
      drop.addEventListener('drop', (ev) => {
        const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
        if (file) upload(file);
      });

      root.querySelector('#doc-refresh').addEventListener('click', reload);

      listEl.addEventListener('click', async (ev) => {
        const view = ev.target.closest('[data-view]');
        if (view) {
          try {
            const doc = await VN.api.get('/api/documents/' + view.dataset.view);
            const body = document.createElement('div');
            body.innerHTML = '<div class="row" style="justify-content:space-between;margin-bottom:8px">'
              + '<span class="tiny dim">' + esc(doc.extension) + ' · ' + f.num(doc.char_count) + ' characters</span>'
              + '<span class="tiny dim">' + f.date(doc.created_at) + '</span></div>'
              + '<div class="log-box" style="max-height:44vh">' + esc((doc.preview || '').slice(0, 6000)) + '</div>'
              + (doc.summary ? '<div class="divider"></div><div class="small" style="color:var(--text);white-space:pre-wrap">'
                + esc(doc.summary) + '</div>' : '');
            await VN.modal({ title: doc.name, body: body, actions: [{ label: 'Close', value: null }] });
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          }
          return;
        }

        const summarize = ev.target.closest('[data-summarize]');
        if (summarize) {
          summarize.disabled = true;
          const original = summarize.innerHTML;
          summarize.innerHTML = '<span class="spinner"></span> Working';
          try {
            const res = await VN.api.post('/api/documents/' + summarize.dataset.summarize + '/summarize', { style: 'concise bullet points' });
            const body = document.createElement('div');
            body.innerHTML = '<div class="small" style="white-space:pre-wrap;color:var(--text)">'
              + esc(res.text) + '</div><div class="tiny dim" style="margin-top:10px">'
              + esc(res.provider + ' · ' + res.model + ' · ' + f.ms(res.latency_ms)) + '</div>';
            await VN.modal({ title: 'Summary', body: body, actions: [{ label: 'Close', value: null }] });
            await reload();
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          }
          summarize.disabled = false;
          summarize.innerHTML = original;
          return;
        }

        const ask = ev.target.closest('[data-ask]');
        if (ask) {
          const body = document.createElement('div');
          body.innerHTML = '<div class="field"><label for="doc-q">Your question</label>'
            + '<textarea class="textarea" id="doc-q" placeholder="What does this document say about…"></textarea></div>'
            + '<div id="doc-answer" class="small" style="margin-top:12px;white-space:pre-wrap"></div>';
          const answerEl = body.querySelector('#doc-answer');
          const submit = async () => {
            const question = body.querySelector('#doc-q').value.trim();
            if (!question) {
              answerEl.innerHTML = '<span class="rose">Please enter a question.</span>';
              return;
            }
            answerEl.innerHTML = '<span class="loading-inline"><span class="spinner"></span> Asking the model…</span>';
            try {
              const res = await VN.api.post('/api/documents/' + ask.dataset.ask + '/ask', { question: question });
              answerEl.innerHTML = '<div style="color:var(--text)">' + esc(res.text) + '</div>'
                + '<div class="tiny dim" style="margin-top:8px">' + esc(res.provider + ' · ' + res.model + ' · ' + f.ms(res.latency_ms)) + '</div>';
            } catch (err) {
              answerEl.innerHTML = '<span class="rose">' + esc(err.message) + '</span>';
            }
          };
          await VN.modal({
            title: 'Ask this document',
            body: body,
            actions: [
              {
                label: 'Ask',
                variant: 'primary',
                keepOpen: true,
                onClick: async ({ btn }) => {
                  btn.disabled = true;
                  try { await submit(); } finally { btn.disabled = false; }
                },
              },
              { label: 'Close', value: null, variant: 'ghost' },
            ],
          });
          return;
        }

        const del = ev.target.closest('[data-del]');
        if (del) {
          const ok = await VN.confirmDialog('Delete document', 'The file and its extracted text will be removed.', 'Delete');
          if (!ok) return;
          try {
            await VN.api.del('/api/documents/' + del.dataset.del);
            await reload();
            VN.toast('Document deleted', { type: 'ok' });
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          }
        }
      });

      renderStats();
      renderList();
    },
  };
})();
