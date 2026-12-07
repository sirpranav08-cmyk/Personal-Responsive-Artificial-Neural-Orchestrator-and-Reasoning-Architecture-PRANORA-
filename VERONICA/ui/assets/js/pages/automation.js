/* VERONICA — Automation & Tasks */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.automation = {
    key: 'automation',
    title: 'Automation & Tasks',
    subtitle: 'Scheduled tasks, reminders and real execution history',
    icon: 'automation',

    async render(root) {
      let data = null;
      try {
        data = await VN.api.get('/api/automations');
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Automation is unavailable: ' + esc(err.message) + '</div></div>';
        return;
      }

      root.innerHTML = `
        <div class="stack">
          <section class="grid cols-4" id="auto-stats"></section>

          <section class="panel">
            <div class="panel-head"><h3>Create a task</h3><span class="spacer"></span>
              <span class="tiny dim">Executions are logged with their real outcome</span></div>
            <div class="panel-body" style="display:grid;gap:12px">
              <div class="grid cols-2">
                <div class="field">
                  <label for="a-title">Task title</label>
                  <input class="input" id="a-title" placeholder="e.g. Morning briefing" />
                </div>
                <div class="field">
                  <label for="a-type">Action</label>
                  <select class="select" id="a-type">
                    <option value="notify">Desktop notification</option>
                    <option value="prompt">Ask the model and log the answer</option>
                  </select>
                </div>
              </div>
              <div class="field" id="notify-fields">
                <label for="a-message">Notification message</label>
                <input class="input" id="a-message" placeholder="Remind me to review the pull request" />
              </div>
              <div class="field" id="prompt-fields" hidden>
                <label for="a-prompt">Prompt</label>
                <textarea class="textarea" id="a-prompt" placeholder="Summarise today's priorities from my notes."></textarea>
                <div class="row" style="margin-top:6px">
                  <div class="switch" id="a-save-memory" role="switch" tabindex="0"></div>
                  <span class="tiny dim">Also store the answer as a memory note</span>
                </div>
              </div>
              <div class="grid cols-3">
                <div class="field">
                  <label for="a-schedule">Schedule</label>
                  <select class="select" id="a-schedule">
                    <option value="once">Once</option>
                    <option value="daily">Every day</option>
                    <option value="interval">Repeating interval</option>
                  </select>
                </div>
                <div class="field" id="once-field">
                  <label for="a-at">Date and time</label>
                  <input class="input" type="datetime-local" id="a-at" />
                </div>
                <div class="field" id="daily-field" hidden>
                  <label for="a-time">Time of day</label>
                  <input class="input" type="time" id="a-time" value="09:00" />
                </div>
                <div class="field" id="interval-field" hidden>
                  <label for="a-minutes">Every N minutes</label>
                  <input class="input" type="number" id="a-minutes" min="1" value="60" />
                </div>
              </div>
              <div class="row">
                <button class="btn primary" type="button" id="a-create">Create task</button>
                <span class="tiny dim" id="a-feedback"></span>
              </div>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Scheduled tasks</h3><span class="spacer"></span>
              <button class="btn small" type="button" id="a-refresh">${VN.icon('refresh')} Refresh</button></div>
            <div class="panel-body tight" id="a-list"></div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Execution history</h3><span class="spacer"></span>
              <span class="tiny dim">newest first · last 40</span></div>
            <div class="panel-body tight" id="a-runs"></div>
          </section>
        </div>`;

      const listEl = root.querySelector('#a-list');
      const runsEl = root.querySelector('#a-runs');
      const statsEl = root.querySelector('#auto-stats');
      const feedback = root.querySelector('#a-feedback');
      let payload = data;

      function renderStats() {
        const s = payload.status || {};
        statsEl.innerHTML = [
          stat('Scheduler', s.running ? 'Running' : 'Idle', '@' + s.tick_seconds + 's · ' + (s.ticks || 0) + ' ticks', 'automation', s.running ? 'green' : 'amber'),
          stat('Active tasks', f.num(s.enabled), (s.total || 0) + ' total configured', 'clock', ''),
          stat('Executed runs', f.num(s.runs), (s.failed_runs || 0) + ' failed', 'check', ''),
          stat('Notifications', s.notifications_supported ? 'Supported' : 'Unavailable', s.notifications_supported ? 'Windows notifications' : 'Will log only', 'info', ''),
        ].join('');
      }

      function renderList() {
        const items = payload.automations || [];
        if (!items.length) {
          listEl.innerHTML = '<div class="empty">No tasks yet. Create one above.</div>';
          return;
        }
        listEl.innerHTML = items.map((a) => {
          const schedule = a.schedule || {};
          let scheduleText = 'unknown';
          if (schedule.type === 'once') scheduleText = 'once at ' + f.date(schedule.at);
          else if (schedule.type === 'daily') scheduleText = 'daily at ' + esc(schedule.time || '?');
          else if (schedule.type === 'interval') scheduleText = 'every ' + esc(String(schedule.minutes || '?')) + ' min';
          const actionType = (a.action || {}).type;
          const statusPill = a.last_status
            ? '<span class="pill ' + (a.last_status === 'success' ? 'ok' : 'err') + '"><span class="dot"></span>' + esc(a.last_status) + '</span>'
            : '<span class="pill"><span class="dot"></span>never run</span>';
          return '<div class="list-row" data-auto="' + esc(a.id) + '">'
            + '<div class="switch ' + (a.enabled ? 'on' : '') + '" data-toggle="' + esc(a.id) + '" role="switch" tabindex="0"></div>'
            + '<div class="main-cell">'
            + '<div class="title">' + esc(a.title) + '</div>'
            + '<div class="meta">' + scheduleText + ' · ' + esc(actionType)
            + ' · next: ' + (a.enabled ? (a.next_run ? f.date(a.next_run) : 'not scheduled') : 'paused')
            + '</div>'
            + '</div>'
            + statusPill
            + '<button class="btn small" type="button" data-run="' + esc(a.id) + '">' + VN.icon('play') + ' Run now</button>'
            + '<button class="btn small danger" type="button" data-del="' + esc(a.id) + '">' + VN.icon('trash') + '</button>'
            + '</div>';
        }).join('');
      }

      function renderRuns() {
        const runs = payload.runs || [];
        if (!runs.length) {
          runsEl.innerHTML = '<div class="empty">No executions logged yet.</div>';
          return;
        }
        runsEl.innerHTML = '<table class="table"><thead><tr>'
          + '<th>When</th><th>Task</th><th>Status</th><th>Output</th></tr></thead><tbody>'
          + runs.map((r) => (
            '<tr><td class="nowrap">' + f.date(r.started_at) + '</td>'
            + '<td>' + esc(r.title || '(deleted task)') + '</td>'
            + '<td><span class="pill ' + (r.status === 'success' ? 'ok' : 'err') + '"><span class="dot"></span>' + esc(r.status) + '</span></td>'
            + '<td class="small" style="max-width:420px">'
            + esc((r.error || r.output || '—').slice(0, 240))
            + '</td></tr>'
          )).join('')
          + '</tbody></table>';
      }

      function paint() {
        renderStats();
        renderList();
        renderRuns();
      }

      async function reload() {
        try {
          payload = await VN.api.get('/api/automations');
          paint();
        } catch (err) {
          VN.toast('Could not refresh automation data: ' + err.message, { type: 'err' });
        }
      }

      const typeSel = root.querySelector('#a-type');
      const scheduleSel = root.querySelector('#a-schedule');
      typeSel.addEventListener('change', () => {
        root.querySelector('#notify-fields').hidden = typeSel.value !== 'notify';
        root.querySelector('#prompt-fields').hidden = typeSel.value !== 'prompt';
      });
      scheduleSel.addEventListener('change', () => {
        root.querySelector('#once-field').hidden = scheduleSel.value !== 'once';
        root.querySelector('#daily-field').hidden = scheduleSel.value !== 'daily';
        root.querySelector('#interval-field').hidden = scheduleSel.value !== 'interval';
      });
      const memSwitch = root.querySelector('#a-save-memory');
      memSwitch.addEventListener('click', () => memSwitch.classList.toggle('on'));

      const now = new Date();
      now.setMinutes(now.getMinutes() + 5);
      const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
      root.querySelector('#a-at').value = local;

      root.querySelector('#a-create').addEventListener('click', async () => {
        const title = root.querySelector('#a-title').value.trim();
        if (!title) { feedback.textContent = 'A title is required.'; return; }
        const action = typeSel.value === 'notify'
          ? { type: 'notify', title: 'VERONICA', message: root.querySelector('#a-message').value.trim() }
          : {
            type: 'prompt',
            prompt: root.querySelector('#a-prompt').value.trim(),
            save_to_memory: memSwitch.classList.contains('on'),
          };
        let schedule;
        if (scheduleSel.value === 'once') schedule = { type: 'once', at: root.querySelector('#a-at').value };
        else if (scheduleSel.value === 'daily') schedule = { type: 'daily', time: root.querySelector('#a-time').value };
        else schedule = { type: 'interval', minutes: Number(root.querySelector('#a-minutes').value) };

        try {
          await VN.api.post('/api/automations', { title: title, action: action, schedule: schedule });
          feedback.textContent = 'Task created.';
          root.querySelector('#a-title').value = '';
          root.querySelector('#a-message').value = '';
          root.querySelector('#a-prompt').value = '';
          await reload();
          VN.toast('Task created', { type: 'ok' });
        } catch (err) {
          feedback.textContent = err.message;
        }
      });

      listEl.addEventListener('click', async (ev) => {
        const toggle = ev.target.closest('[data-toggle]');
        if (toggle) {
          const id = toggle.dataset.toggle;
          const item = (payload.automations || []).find((a) => a.id === id);
          try {
            await VN.api.patch('/api/automations/' + id, { enabled: !(item && item.enabled) });
            await reload();
          } catch (err) { VN.toast(err.message, { type: 'err' }); }
          return;
        }

        const run = ev.target.closest('[data-run]');
        if (run) {
          run.disabled = true;
          run.innerHTML = '<span class="spinner"></span> Running';
          try {
            const res = await VN.api.post('/api/automations/' + run.dataset.run + '/run', {});
            VN.toast(res.status === 'success' ? 'Task executed successfully' : 'Task failed: ' + (res.error || ''),
              { type: res.status === 'success' ? 'ok' : 'err' });
            await reload();
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
            run.disabled = false;
            run.innerHTML = VN.icon('play') + ' Run now';
          }
          return;
        }

        const del = ev.target.closest('[data-del]');
        if (del) {
          const ok = await VN.confirmDialog('Delete task', 'The task and its execution history will be removed.', 'Delete');
          if (!ok) return;
          try {
            await VN.api.del('/api/automations/' + del.dataset.del);
            await reload();
            VN.toast('Task deleted', { type: 'ok' });
          } catch (err) { VN.toast(err.message, { type: 'err' }); }
        }
      });

      root.querySelector('#a-refresh').addEventListener('click', reload);

      paint();
      const timer = setInterval(reload, 20000);
      return () => clearInterval(timer);
    },
  };

  function stat(label, value, note, iconName, cls) {
    return '<div class="panel"><div class="stat">'
      + '<div class="stat-label">' + VN.icon(iconName) + esc(label) + '</div>'
      + '<div class="stat-value small ' + (cls || '') + '">' + esc(value) + '</div>'
      + '<div class="stat-note">' + esc(note) + '</div></div></div>';
  }
})();
