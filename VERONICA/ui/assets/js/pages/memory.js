/* VERONICA — Memory Management */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.memory = {
    key: 'memory',
    title: 'Memory',
    subtitle: 'What VERONICA remembers, and full control over it',
    icon: 'memory',

    async render(root) {
      let kind = 'all';
      let query = '';
      let memories = [];
      let stats = { total: 0, by_kind: {} };
      let settings = {};

      try {
        const [memRes, cfgRes] = await Promise.all([
          VN.api.get('/api/memory'),
          VN.api.get('/api/settings'),
        ]);
        memories = memRes.memories || [];
        stats = memRes.stats || stats;
        settings = cfgRes.settings || {};
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Memory is unavailable: ' + esc(err.message) + '</div></div>';
        return;
      }

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-4">
            <div class="panel"><div class="stat">
              <div class="stat-label">${VN.icon('memory')} Total memories</div>
              <div class="stat-value" id="mem-total">${f.num(stats.total)}</div>
              <div class="stat-note">Stored entries</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">Facts & preferences</div>
              <div class="stat-value" id="mem-kinds">${f.num((stats.by_kind.fact || 0) + (stats.by_kind.preference || 0))}</div>
              <div class="stat-note">Used in the system prompt</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">Context window</div>
              <div class="stat-value"><span id="ctx-current">${settings.context_messages}</span> <span class="small dim">messages</span></div>
              <div class="stat-note">Sent with each request</div>
            </div></div>
            <div class="panel"><div class="stat">
              <div class="stat-label">Auto-capture</div>
              <div class="stat-value small">${settings.memory_autosave ? 'On' : 'Off'}</div>
              <div class="stat-note">Only explicit statements are saved</div>
            </div></div>
          </section>

          <section class="panel">
            <div class="panel-head">
              <h3>Add a memory</h3><span class="spacer"></span>
              <span class="tiny dim">Facts are included in every request context</span>
            </div>
            <div class="panel-body" style="display:grid;gap:10px">
              <div class="grid cols-3">
                <div class="field">
                  <label for="mem-kind">Kind</label>
                  <select class="select" id="mem-kind">
                    <option value="fact">Fact</option>
                    <option value="preference">Preference</option>
                    <option value="note">Note</option>
                  </select>
                </div>
                <div class="field">
                  <label for="mem-key">Key (optional)</label>
                  <input class="input" id="mem-key" placeholder="e.g. user_timezone" />
                </div>
                <div class="field">
                  <label>Pin</label>
                  <div class="row"><div class="switch" id="mem-pin" role="switch" tabindex="0"></div>
                    <span class="tiny dim">Pinned memories stay at the top of the context</span></div>
                </div>
              </div>
              <div class="field">
                <label for="mem-value">Memory</label>
                <textarea class="textarea" id="mem-value" placeholder="Something VERONICA should remember about you or your work."></textarea>
              </div>
              <div class="row">
                <button class="btn primary" type="button" id="mem-add">Add memory</button>
                <span class="tiny dim" id="mem-feedback"></span>
              </div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head">
              <h3>Stored memories</h3><span class="spacer"></span>
              <div class="input-row">
                <input class="input" id="mem-search" placeholder="Search memory…" style="width:200px" />
                <button class="btn small danger" type="button" id="mem-clear">Clear all</button>
              </div>
            </div>
            <div class="panel-body tight">
              <div class="tabs" id="mem-tabs" style="margin:8px">
                ${['all', 'fact', 'preference', 'note', 'conversation'].map((k) =>
                  '<button class="tab ' + (k === kind ? 'active' : '') + '" type="button" data-kind="' + k + '">'
                  + k.charAt(0).toUpperCase() + k.slice(1) + '</button>').join('')}
              </div>
              <div id="mem-list"></div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Context management</h3></div>
            <div class="panel-body grid cols-3">
              <div class="field">
                <label for="ctx-input">Messages kept in context</label>
                <input class="input" type="number" id="ctx-input" min="1" max="100" value="${settings.context_messages}" />
              </div>
              <div class="field">
                <label>Auto-capture from chat</label>
                <div class="row"><div class="switch ${settings.memory_autosave ? 'on' : ''}" id="autosave-switch" role="switch" tabindex="0"></div>
                  <span class="tiny dim">Saves explicit facts like “my name is …”</span></div>
              </div>
              <div class="field">
                <label>&nbsp;</label>
                <button class="btn primary" type="button" id="ctx-save">Save context settings</button>
              </div>
            </div>
          </section>
        </div>`;

      const listEl = root.querySelector('#mem-list');
      const searchEl = root.querySelector('#mem-search');
      const feedback = root.querySelector('#mem-feedback');
      const pinSwitch = root.querySelector('#mem-pin');

      function renderList() {
        if (!memories.length) {
          listEl.innerHTML = '<div class="empty">No memories match this view.</div>';
          return;
        }
        listEl.innerHTML = memories.map((m) => (
          '<div class="list-row" data-mem="' + m.id + '">'
          + '<div class="main-cell">'
          + '<div class="title" style="white-space:normal">' + esc(m.value) + '</div>'
          + '<div class="meta">' + esc(m.kind) + (m.key ? ' · key: ' + esc(m.key) : '')
          + ' · ' + esc(m.source) + ' · ' + f.rel(m.updated_at) + '</div>'
          + '</div>'
          + (m.pinned ? '<span class="pill violet"><span class="dot"></span>pinned</span>' : '')
          + '<button class="btn small ghost" type="button" data-pin="' + m.id + '" title="Toggle pin">' + VN.icon('pin') + '</button>'
          + '<button class="btn small ghost" type="button" data-edit="' + m.id + '" title="Edit">Edit</button>'
          + '<button class="btn small danger" type="button" data-delete="' + m.id + '" title="Delete">' + VN.icon('trash') + '</button>'
          + '</div>'
        )).join('');
      }

      async function reload() {
        try {
          const res = await VN.api.get('/api/memory?kind=' + encodeURIComponent(kind) + '&q=' + encodeURIComponent(query));
          memories = res.memories || [];
          stats = res.stats || stats;
          root.querySelector('#mem-total').textContent = f.num(stats.total);
          root.querySelector('#mem-kinds').textContent = f.num((stats.by_kind.fact || 0) + (stats.by_kind.preference || 0));
          renderList();
        } catch (err) {
          listEl.innerHTML = '<div class="empty">Could not load memories: ' + esc(err.message) + '</div>';
        }
      }

      root.querySelector('#mem-add').addEventListener('click', async () => {
        const value = root.querySelector('#mem-value').value.trim();
        if (!value) { feedback.textContent = 'Write something first.'; return; }
        try {
          await VN.api.post('/api/memory', {
            value: value,
            kind: root.querySelector('#mem-kind').value,
            key: root.querySelector('#mem-key').value.trim() || null,
            pinned: pinSwitch.classList.contains('on'),
          });
          root.querySelector('#mem-value').value = '';
          root.querySelector('#mem-key').value = '';
          feedback.textContent = 'Saved.';
          await reload();
          VN.toast('Memory added', { type: 'ok' });
        } catch (err) {
          feedback.textContent = err.message;
        }
      });

      root.querySelector('#mem-tabs').addEventListener('click', (ev) => {
        const tab = ev.target.closest('[data-kind]');
        if (!tab) return;
        kind = tab.dataset.kind;
        root.querySelectorAll('#mem-tabs .tab').forEach((node) => node.classList.toggle('active', node === tab));
        reload();
      });

      const runSearch = VN.debounce(() => {
        query = searchEl.value.trim();
        reload();
      }, 300);
      searchEl.addEventListener('input', runSearch);

      listEl.addEventListener('click', async (ev) => {
        const pin = ev.target.closest('[data-pin]');
        if (pin) {
          const item = memories.find((m) => String(m.id) === pin.dataset.pin);
          try {
            await VN.api.patch('/api/memory/' + pin.dataset.pin, { pinned: !(item && item.pinned) });
            await reload();
          } catch (err) { VN.toast(err.message, { type: 'err' }); }
          return;
        }

        const edit = ev.target.closest('[data-edit]');
        if (edit) {
          const item = memories.find((m) => String(m.id) === edit.dataset.edit);
          if (!item) return;
          const body = document.createElement('div');
          body.innerHTML = '<div class="field"><label>Memory</label>'
            + '<textarea class="textarea" id="edit-value" style="min-height:120px"></textarea></div>'
            + '<div class="field" style="margin-top:10px"><label>Kind</label>'
            + '<select class="select" id="edit-kind">'
            + ['fact', 'preference', 'note', 'conversation'].map((k) =>
              '<option value="' + k + '"' + (item.kind === k ? ' selected' : '') + '>' + k + '</option>').join('')
            + '</select></div>';
          body.querySelector('#edit-value').value = item.value;
          const result = await VN.modal({
            title: 'Edit memory',
            body: body,
            actions: [
              { label: 'Cancel', value: null, variant: 'ghost' },
              { label: 'Save', value: 'save', variant: 'primary' },
            ],
          });
          if (result !== 'save') return;
          try {
            await VN.api.patch('/api/memory/' + item.id, {
              value: body.querySelector('#edit-value').value.trim(),
              kind: body.querySelector('#edit-kind').value,
            });
            await reload();
            VN.toast('Memory updated', { type: 'ok' });
          } catch (err) { VN.toast(err.message, { type: 'err' }); }
          return;
        }

        const del = ev.target.closest('[data-delete]');
        if (del) {
          try {
            await VN.api.del('/api/memory/' + del.dataset.delete);
            await reload();
            VN.toast('Memory deleted', { type: 'ok' });
          } catch (err) { VN.toast(err.message, { type: 'err' }); }
        }
      });

      root.querySelector('#mem-clear').addEventListener('click', async () => {
        const ok = await VN.confirmDialog('Clear all memories',
          'Every stored fact, preference and note will be permanently deleted. Conversations are not affected.',
          'Delete all');
        if (!ok) return;
        try {
          const res = await VN.api.del('/api/memory');
          await reload();
          VN.toast('Removed ' + (res.removed || 0) + ' memories', { type: 'ok' });
        } catch (err) { VN.toast(err.message, { type: 'err' }); }
      });

      pinSwitch.addEventListener('click', () => pinSwitch.classList.toggle('on'));
      pinSwitch.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pinSwitch.classList.toggle('on'); }
      });

      const autosave = root.querySelector('#autosave-switch');
      const toggleAutosave = async () => {
        const next = !autosave.classList.contains('on');
        autosave.classList.toggle('on', next);
        try { await VN.api.patch('/api/settings', { memory_autosave: next }); }
        catch (err) { VN.toast(err.message, { type: 'err' }); }
      };
      autosave.addEventListener('click', toggleAutosave);
      autosave.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggleAutosave(); }
      });

      root.querySelector('#ctx-save').addEventListener('click', async () => {
        try {
          await VN.api.patch('/api/settings', { context_messages: Number(root.querySelector('#ctx-input').value) });
          root.querySelector('#ctx-current').textContent = root.querySelector('#ctx-input').value;
          VN.toast('Context settings saved', { type: 'ok' });
        } catch (err) { VN.toast(err.message, { type: 'err' }); }
      });

      renderList();
    },
  };
})();
