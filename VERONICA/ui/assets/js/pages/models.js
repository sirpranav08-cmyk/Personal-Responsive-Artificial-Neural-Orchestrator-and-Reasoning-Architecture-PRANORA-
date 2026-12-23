/* VERONICA — Model Manager (Ollama preserved, PRANAV experimental, cloud providers) */
(function () {
  'use strict';
  const VN = window.VN;
  const esc = VN.escapeHtml;
  const f = VN.fmt;

  VN.pages.models = {
    key: 'models',
    title: 'Model Manager',
    subtitle: 'Configured backends, model selection and PRANAV-LLM integration',
    icon: 'models',

    async render(root) {
      root.innerHTML = `
        <div class="stack">
          <section class="panel"><div class="panel-body row wrap">
            <div class="main-cell">
              <div class="small">Checking every configured backend…</div>
              <div class="tiny dim">Ollama is probed over HTTP; cloud providers are only contacted when a key is set.</div>
            </div>
            <span class="loading-inline"><span class="spinner"></span> probing</span>
          </div></section>
        </div>`;

      let data, settings, pranav, providerKeys;
      try {
        const results = await Promise.all([
          VN.api.get('/api/models?full=true'),
          VN.api.get('/api/settings'),
          VN.api.get('/api/models/pranav'),
        ]);
        data = results[0];
        settings = results[1];
        pranav = results[2];
        providerKeys = (settings.provider_keys || []).concat(settings.voice_provider_keys || []);
      } catch (err) {
        root.innerHTML = '<div class="panel"><div class="panel-body">Unable to read model status: '
          + esc(err.message) + '</div></div>';
        return;
      }

      const keyMap = {};
      providerKeys.forEach((entry) => { keyMap[entry.provider] = entry; });

      root.innerHTML = `
        <div class="stack">
          <section class="panel">
            <div class="panel-head">
              <h3>Active model</h3><span class="spacer"></span>
              <span class="pill ok"><span class="dot"></span><span id="active-label">${esc(data.active.provider)} · ${esc(data.active.model)}</span></span>
              <button class="btn small" type="button" id="refresh-models">${VN.icon('refresh')} Re-probe</button>
            </div>
            <div class="panel-body small muted">
              Ollama stays the default local integration. PRANAV-LLM is experimental: it is only reported as loaded
              after a real load attempt succeeds. Cloud providers require an API key in the environment.
            </div>
          </section>

          <section class="grid cols-2" id="provider-grid">
            ${data.providers.map((p) => providerCard(p, keyMap[p.provider] || {}, data.active)).join('')}
          </section>

          <section class="panel">
            <div class="panel-head">
              <h3>PRANAV-LLM integration</h3><span class="spacer"></span>
              <span class="badge">experimental</span>
              <span class="pill ${pranav.load_status === 'loaded' ? 'ok' : pranav.available ? 'warn' : 'err'}">
                <span class="dot"></span>${esc(pranav.load_status)}
              </span>
            </div>
            <div class="panel-body">
              <div class="grid cols-2">
                <dl class="kv">
                  <dt>Checkpoint</dt><dd class="mono tiny">${esc(pranav.details.checkpoint_path)}</dd>
                  <dt>Checkpoint file</dt><dd>${pranav.details.checkpoint_exists ? 'present · ' + f.bytes(pranav.details.checkpoint_bytes) : 'missing'}</dd>
                  <dt>Tokenizer</dt><dd>${pranav.details.tokenizer_exists ? 'present' : 'missing'}</dd>
                  <dt>PyTorch</dt><dd>${pranav.details.torch_available ? 'available' : 'not importable'}</dd>
                  <dt>Training step</dt><dd>${pranav.details.step === null || pranav.details.step === undefined ? 'Not available' : f.num(pranav.details.step)}</dd>
                  <dt>Parameters</dt><dd>${pranav.details.parameters ? f.num(pranav.details.parameters) : 'Not available'}</dd>
                </dl>
                <dl class="kv">
                  <dt>Layers</dt><dd>${pranav.details.layers || 'Not available'}</dd>
                  <dt>Embedding dim</dt><dd>${pranav.details.embedding_dim || 'Not available'}</dd>
                  <dt>Heads</dt><dd>${pranav.details.heads || 'Not available'}</dd>
                  <dt>Vocabulary</dt><dd>${pranav.details.vocab_size || 'Not available'}</dd>
                  <dt>Device</dt><dd>CPU</dd>
                  <dt>Load time</dt><dd>${pranav.load_seconds !== null && pranav.load_seconds !== undefined ? pranav.load_seconds + ' s' : 'Not loaded'}</dd>
                </dl>
              </div>
              <div class="divider"></div>
              <div class="row wrap">
                <button class="btn ${pranav.load_status === 'loaded' ? '' : 'primary'}" type="button" id="load-pranav" ${!pranav.available ? 'disabled' : ''}>
                  ${VN.icon('cpu')} ${pranav.load_status === 'loaded' ? 'Reload model' : 'Load model into memory'}
                </button>
                <button class="btn small" type="button" id="activate-pranav">Use PRANAV as active model</button>
                <span class="tiny dim" id="pranav-status">${esc(pranav.load_error || pranav.note || '')}</span>
              </div>
              <p class="tiny dim" style="margin:12px 0 0">
                ${esc(pranav.note || '')} Training data for the bundled checkpoint is a small sample corpus,
                so generated text is not reliable. Ollama remains available and untouched.
              </p>
            </div>
          </section>

          <section class="panel">
            <div class="panel-head"><h3>Generation settings</h3><span class="spacer"></span>
              <button class="btn small primary" type="button" id="save-gen">Save</button></div>
            <div class="panel-body">
              <div class="grid cols-3">
                <div class="field">
                  <label for="temp">Temperature · <span id="temp-value">${settings.settings.temperature}</span></label>
                  <input class="input" type="range" id="temp" min="0" max="1.5" step="0.05" value="${settings.settings.temperature}" />
                  <div class="tiny dim">Lower is more deterministic.</div>
                </div>
                <div class="field">
                  <label for="ctx">Context messages</label>
                  <input class="input" type="number" id="ctx" min="1" max="100" value="${settings.settings.context_messages}" />
                  <div class="tiny dim">How many recent messages are sent with each request.</div>
                </div>
                <div class="field">
                  <label>Provider keys (LLM &amp; Cloud Voice)</label>
                  <div class="tiny dim" style="display:grid;gap:6px">
                    ${providerKeys.filter((k) => k.requires_key).map((k) =>
                      '<div class="row" style="justify-content:space-between;gap:6px"><span class="mono tiny">' + esc(k.env_var) + '</span>'
                      + '<span class="pill ' + (k.configured ? 'ok' : 'warn') + '"><span class="dot"></span>' + (k.configured ? 'set' : 'not set') + '</span></div>'
                    ).join('')}
                    <div class="row" style="gap:6px;margin-top:4px">
                      <select class="select" id="quick-key-var" style="width:auto;padding:4px 8px;font-size:11.5px">
                        ${providerKeys.filter((k) => k.requires_key).map((k) =>
                          '<option value="' + esc(k.env_var) + '">' + esc(k.env_var) + '</option>'
                        ).join('')}
                      </select>
                      <input class="input" type="password" id="quick-key-val" placeholder="Paste API key…" style="flex:1;min-width:0;padding:4px 8px;font-size:11.5px" />
                      <button class="btn small primary" type="button" id="quick-key-save">Save</button>
                    </div>
                    <div class="tiny dim">Keys are saved to ${esc(settings.env_file)} — never returned to the browser.</div>
                  </div>
                </div>
              </div>
            </div>
          </section>
        </div>`;

      const grid = root.querySelector('#provider-grid');

      function refreshActiveLabel(provider, model) {
        root.querySelector('#active-label').textContent = provider + ' · ' + model;
      }

      async function activate(provider, model) {
        try {
          await VN.api.post('/api/models/active', { provider: provider, model: model });
          data.active = { provider: provider, model: model };
          refreshActiveLabel(provider, model);
          VN.toast('Active model set to ' + provider + ' · ' + model, { type: 'ok' });
          VN.app.refreshStatus();
          root.querySelectorAll('[data-card]').forEach((card) => {
            card.classList.toggle('active', card.dataset.card === provider);
          });
          root.querySelectorAll('.model-row').forEach((node) => {
            node.classList.toggle('sel', node.dataset.provider === provider && node.dataset.model === model);
          });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      }

      async function probeProviderCard(card) {
        const provider = card.dataset.card;
        const test = card.querySelector('[data-test]');
        if (test) {
          test.disabled = true;
          test.innerHTML = '<span class="spinner"></span> testing';
        }
        try {
          const result = await VN.api.post('/api/models/test', { provider: provider });
          const pill = card.querySelector('[data-status-pill]');
          const detail = card.querySelector('[data-detail]');
          const list = card.querySelector('[data-model-list]');
          pill.className = 'pill ' + statusKind(result.status);
          pill.innerHTML = '<span class="dot"></span>' + esc(result.status);
          detail.textContent = (result.detail || '') + (result.latency_ms ? ' · ' + f.ms(result.latency_ms) : '');
          if (list && result.models && result.models.length) {
            list.innerHTML = result.models.map((m) => modelRow(m, data.active)).join('');
          }
          VN.toast(result.label + ': ' + result.status, { type: result.status === 'available' ? 'ok' : 'err' });
          return result;
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
          return null;
        } finally {
          if (test) {
            test.disabled = false;
            test.innerHTML = VN.icon('refresh') + ' Test';
          }
        }
      }

      grid.addEventListener('click', async (ev) => {
        const toggleKey = ev.target.closest('[data-toggle-key]');
        if (toggleKey) {
          const card = toggleKey.closest('[data-card]');
          const box = card.querySelector('[data-key-box]');
          if (box) {
            box.hidden = !box.hidden;
            if (!box.hidden) {
              const inp = box.querySelector('[data-key-input]');
              if (inp) inp.focus();
            }
          }
          return;
        }

        const saveKeyBtn = ev.target.closest('[data-save-key]');
        if (saveKeyBtn) {
          const card = saveKeyBtn.closest('[data-card]');
          const envVar = saveKeyBtn.dataset.saveKey;
          const inp = card.querySelector('[data-key-input]');
          const apiKey = (inp ? inp.value : '').trim();
          if (!apiKey) {
            VN.toast('Paste your ' + envVar + ' first.', { type: 'err' });
            return;
          }
          saveKeyBtn.disabled = true;
          try {
            await VN.api.post('/api/settings/keys', { env_var: envVar, api_key: apiKey });
            if (inp) inp.value = '';
            const box = card.querySelector('[data-key-box]');
            if (box) box.hidden = true;
            VN.toast(envVar + ' saved to .env', { type: 'ok' });
            const probe = await probeProviderCard(card);
            if (probe && probe.status === 'available' && probe.models && probe.models.length) {
              await activate(card.dataset.card, probe.models[0].id);
            }
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          } finally {
            saveKeyBtn.disabled = false;
          }
          return;
        }

        const test = ev.target.closest('[data-test]');
        if (test) {
          await probeProviderCard(test.closest('[data-card]'));
          return;
        }

        const row = ev.target.closest('[data-model]');
        if (row) {
          await activate(row.dataset.provider, row.dataset.model);
        }
      });

      root.querySelector('#refresh-models').addEventListener('click', () => VN.app.render('models'));

      root.querySelector('#load-pranav').addEventListener('click', async (ev) => {
        const btn = ev.currentTarget;
        const statusEl = root.querySelector('#pranav-status');
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner"></span> Loading checkpoint…';
        statusEl.textContent = 'Loading model into memory (this can take a while on CPU)…';
        try {
          const result = await VN.api.post('/api/models/pranav/load', {});
          const pill = btn.closest('.panel').querySelector('.pill');
          pill.className = 'pill ' + (result.load_status === 'loaded' ? 'ok' : 'err');
          pill.innerHTML = '<span class="dot"></span>' + esc(result.load_status);
          statusEl.textContent = result.load_status === 'loaded'
            ? 'Loaded in ' + result.load_seconds + ' s · ' + f.num(result.details.parameters) + ' parameters'
            : (result.load_error || 'Load failed');
          VN.toast(result.load_status === 'loaded' ? 'PRANAV model loaded' : 'PRANAV load failed',
            { type: result.load_status === 'loaded' ? 'ok' : 'err' });
          btn.innerHTML = VN.icon('cpu') + ' Reload model';
        } catch (err) {
          statusEl.textContent = err.message;
          VN.toast(err.message, { type: 'err' });
          btn.innerHTML = VN.icon('cpu') + ' Load model into memory';
        }
        btn.disabled = false;
      });

      root.querySelector('#activate-pranav').addEventListener('click', () => {
        activate('pranav', 'pranav_best');
      });

      const temp = root.querySelector('#temp');
      const tempValue = root.querySelector('#temp-value');
      temp.addEventListener('input', () => { tempValue.textContent = temp.value; });

      root.querySelector('#save-gen').addEventListener('click', async () => {
        try {
          await VN.api.patch('/api/settings', {
            temperature: Number(temp.value),
            context_messages: Number(root.querySelector('#ctx').value),
          });
          VN.toast('Generation settings saved', { type: 'ok' });
        } catch (err) {
          VN.toast(err.message, { type: 'err' });
        }
      });

      const quickSave = root.querySelector('#quick-key-save');
      if (quickSave) {
        quickSave.addEventListener('click', async () => {
          const envVar = root.querySelector('#quick-key-var').value;
          const inp = root.querySelector('#quick-key-val');
          const apiKey = (inp.value || '').trim();
          if (!apiKey) {
            VN.toast('Paste your ' + envVar + ' first.', { type: 'err' });
            return;
          }
          quickSave.disabled = true;
          try {
            await VN.api.post('/api/settings/keys', { env_var: envVar, api_key: apiKey });
            inp.value = '';
            VN.toast(envVar + ' saved & activated!', { type: 'ok' });
            VN.app.render('models');
          } catch (err) {
            VN.toast(err.message, { type: 'err' });
          } finally {
            quickSave.disabled = false;
          }
        });
      }
    },
  };

  function statusKind(status) {
    if (status === 'available') return 'ok';
    if (status === 'error' || status === 'offline') return 'err';
    return 'warn';
  }

  function modelRow(model, active) {
    const selected = active.provider === model.provider && active.model === model.id;
    const bits = [];
    if (model.parameter_size) bits.push(model.parameter_size);
    if (model.quantization) bits.push(model.quantization);
    if (model.size_bytes) bits.push(VN.fmt.bytes(model.size_bytes));
    return '<button class="model-row ' + (selected ? 'sel' : '') + '" type="button" '
      + 'data-model="' + VN.escapeHtml(model.id) + '" data-provider="' + VN.escapeHtml(model.provider) + '">'
      + '<span class="truncate" style="flex:1;text-align:left">' + VN.escapeHtml(model.id) + '</span>'
      + (bits.length ? '<span class="tiny dim nowrap">' + VN.escapeHtml(bits.join(' · ')) + '</span>' : '')
      + (selected ? '<span class="tiny cyan nowrap">active</span>' : '')
      + '</button>';
  }

  function providerCard(provider, keyMeta, active) {
    const models = provider.models || [];
    const note = provider.experimental
      ? 'Experimental local checkpoint'
      : keyMeta.requires_key
        ? (keyMeta.configured ? 'Key configured as ' + keyMeta.env_var : 'Set ' + keyMeta.env_var + ' to enable')
        : 'Local service at 127.0.0.1:11434';

    return '<div class="panel model-card ' + (provider.active ? 'active' : '') + '" data-card="' + VN.escapeHtml(provider.provider) + '">'
      + '<div class="model-head">'
      + '<div style="flex:1;min-width:0">'
      + '<div class="model-name">' + VN.escapeHtml(provider.label)
      + (provider.experimental ? '<span class="badge">experimental</span>' : '')
      + '</div>'
      + '<div class="model-meta" data-detail>' + VN.escapeHtml(provider.detail || note) + '</div>'
      + '</div>'
      + '<span class="pill ' + statusKind(provider.status) + '" data-status-pill><span class="dot"></span>'
      + VN.escapeHtml(provider.status) + '</span>'
      + '</div>'
      + '<div class="model-list" data-model-list>'
      + (models.length
        ? '<div class="tiny dim" style="margin-bottom:4px">Click a model to activate it:</div>'
          + models.map((m) => modelRow(m, active || { provider: '', model: '' })).join('')
        : '<div class="tiny dim" style="padding:6px 2px">No models reported yet — add key or click Test.</div>')
      + '</div>'
      + (keyMeta.requires_key
        ? '<div class="row" data-key-box hidden style="margin-top:8px;gap:6px">'
          + '<input class="input" type="password" data-key-input placeholder="Paste ' + VN.escapeHtml(keyMeta.env_var) + '…" style="flex:1;min-width:0" />'
          + '<button class="btn small primary" type="button" data-save-key="' + VN.escapeHtml(keyMeta.env_var) + '">Save &amp; Activate</button>'
          + '</div>'
        : '')
      + '<div class="model-actions">'
      + '<button class="btn small" type="button" data-test>' + VN.icon('refresh') + ' Test</button>'
      + (keyMeta.requires_key
        ? '<button class="btn small primary" type="button" data-toggle-key>' + (keyMeta.configured ? 'Update Key' : 'Add Key') + '</button>'
        : '')
      + (keyMeta.docs
        ? '<a class="btn small ghost" href="' + VN.escapeHtml(keyMeta.docs) + '" target="_blank" rel="noopener noreferrer">'
          + VN.icon('external') + ' Get a key</a>'
        : '')
      + (provider.latency_ms ? '<span class="tiny dim">answered in ' + VN.fmt.ms(provider.latency_ms) + '</span>' : '')
      + '</div>'
      + '</div>';
  }
})();
