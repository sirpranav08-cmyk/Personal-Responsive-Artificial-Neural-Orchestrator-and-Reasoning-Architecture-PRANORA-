/* VERONICA — core utilities: API client, UI primitives, charts, markdown, neural stage. */
(function () {
  'use strict';

  const isHttp = location.protocol === 'http:' || location.protocol === 'https:';
  const API_BASE = isHttp ? '' : 'http://127.0.0.1:8765';

  // ── API client ────────────────────────────────────────────────────
  async function parse(res) {
    const text = await res.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch { data = text; }
    }
    if (!res.ok) {
      let message = res.status + ' ' + res.statusText;
      if (data && typeof data === 'object') {
        message = data.detail || data.error || data.message || message;
        if (Array.isArray(message)) message = message.map((m) => m.msg || JSON.stringify(m)).join('; ');
      } else if (typeof data === 'string' && data.trim()) {
        message = data.slice(0, 400);
      }
      const error = new Error(message);
      error.status = res.status;
      throw error;
    }
    return data;
  }

  const api = {
    base: API_BASE,
    async get(path) {
      return parse(await fetch(API_BASE + path, { headers: { Accept: 'application/json' } }));
    },
    async post(path, body) {
      return parse(await fetch(API_BASE + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
      }));
    },
    async patch(path, body) {
      return parse(await fetch(API_BASE + path, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
      }));
    },
    async del(path) {
      return parse(await fetch(API_BASE + path, { method: 'DELETE' }));
    },
    async upload(path, file, fieldName) {
      const form = new FormData();
      form.append(fieldName || 'file', file, file.name || 'upload');
      return parse(await fetch(API_BASE + path, { method: 'POST', body: form }));
    },
    async blob(path, body) {
      const res = await fetch(API_BASE + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
      });
      if (!res.ok) {
        let message = 'Request failed (' + res.status + ')';
        try { const d = await res.json(); message = d.detail || message; } catch { /* noop */ }
        throw new Error(message);
      }
      return res.blob();
    },
    /** POST a JSON body and consume a server-sent-event stream. */
    async stream(path, body, handlers) {
      const controller = new AbortController();
      const res = await fetch(API_BASE + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(body || {}),
        signal: controller.signal,
      });
      if (!res.ok) {
        await parse(res);
        throw new Error('Stream failed (' + res.status + ')');
      }
      if (handlers.onController) handlers.onController(controller);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      try {
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let index;
          while ((index = buffer.indexOf('\n\n')) !== -1) {
            const raw = buffer.slice(0, index).trim();
            buffer = buffer.slice(index + 2);
            if (!raw.startsWith('data:')) continue;
            const payload = raw.slice(5).trim();
            if (!payload) continue;
            let event;
            try { event = JSON.parse(payload); } catch { continue; }
            if (handlers.onEvent) handlers.onEvent(event);
          }
        }
      } finally {
        try { reader.releaseLock(); } catch { /* noop */ }
      }
      return controller;
    },
  };

  // ── formatting ────────────────────────────────────────────────────
  const NA = 'Not available';
  const fmt = {
    na(value, suffix) {
      if (value === null || value === undefined || value === '' || Number.isNaN(value)) return NA;
      return suffix ? value + ' ' + suffix : String(value);
    },
    num(value, digits) {
      if (value === null || value === undefined || Number.isNaN(value)) return NA;
      return Number(value).toLocaleString(undefined, {
        minimumFractionDigits: digits || 0,
        maximumFractionDigits: digits === undefined ? 0 : digits,
      });
    },
    pct(value, digits) {
      if (value === null || value === undefined) return NA;
      return Number(value).toFixed(digits === undefined ? 0 : digits) + '%';
    },
    bytes(value) {
      if (value === null || value === undefined) return NA;
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let n = Number(value);
      let i = 0;
      while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
      return (i === 0 ? n : n.toFixed(n >= 100 ? 0 : 1)) + ' ' + units[i];
    },
    ms(value) {
      if (value === null || value === undefined) return NA;
      const n = Number(value);
      return n >= 1000 ? (n / 1000).toFixed(2) + ' s' : Math.round(n) + ' ms';
    },
    duration(seconds) {
      if (seconds === null || seconds === undefined) return NA;
      const s = Math.max(0, Math.round(Number(seconds)));
      const d = Math.floor(s / 86400);
      const h = Math.floor((s % 86400) / 3600);
      const m = Math.floor((s % 3600) / 60);
      const sec = s % 60;
      if (d) return d + 'd ' + h + 'h';
      if (h) return h + 'h ' + m + 'm';
      if (m) return m + 'm ' + sec + 's';
      return sec + 's';
    },
    date(iso) {
      if (!iso) return NA;
      const date = new Date(iso.length && iso.indexOf('T') === -1 ? iso.replace(' ', 'T') : iso);
      if (Number.isNaN(date.getTime())) return String(iso);
      return date.toLocaleString(undefined, {
        day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
      });
    },
    time(iso) {
      if (!iso) return NA;
      const date = new Date(iso);
      if (Number.isNaN(date.getTime())) return String(iso);
      return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    },
    rel(iso) {
      if (!iso) return NA;
      const date = new Date(iso);
      if (Number.isNaN(date.getTime())) return String(iso);
      const diff = (Date.now() - date.getTime()) / 1000;
      if (diff < 45) return 'just now';
      if (diff < 3600) return Math.round(diff / 60) + 'm ago';
      if (diff < 86400) return Math.round(diff / 3600) + 'h ago';
      if (diff < 604800) return Math.round(diff / 86400) + 'd ago';
      return fmt.date(iso);
    },
  };

  // ── icons ─────────────────────────────────────────────────────────
  const ICONS = {
    dashboard: 'M4 13h6V4H4v9Zm0 7h6v-5H4v5Zm9 0h7v-9h-7v9Zm0-16v5h7V4h-7Z',
    chat: 'M21 12a8 8 0 0 1-8 8H8l-4 3v-4.2A8 8 0 0 1 13 4a8 8 0 0 1 8 8Z',
    meetings: 'M15 10l4.5-2.5A1 1 0 0 1 21 8.4v7.2a1 1 0 0 1-1.5.9L15 14M4 7h9a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Z',
    mic: 'M12 15a3.5 3.5 0 0 0 3.5-3.5V6a3.5 3.5 0 1 0-7 0v5.5A3.5 3.5 0 0 0 12 15Zm7-3.5a7 7 0 0 1-14 0M12 18.5V22m-3 0h6',
    neural: 'M9 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm6 0a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM6 15a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm6 0a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm6 0a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM9 8v7m6-7v7M8 17h8M6 15l3-5m9 5-3-5',
    models: 'M4 8h16v11H4V8Zm2-4h12v4H6V4Zm2 13h2m2 0h2m2 0h2',
    memory: 'M12 3a4 4 0 0 0-4 4v1a4 4 0 0 0 0 8v1a4 4 0 1 0 8 0v-1a4 4 0 0 0 0-8V7a4 4 0 0 0-4-4Z',
    automation: 'M12 8v4l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
    files: 'M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Zm0 0v5h5',
    analytics: 'M4 20V6m0 14h16M8 20v-6m4 6V9m4 11v-8m4 8V4',
    settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm8.4-3a8.4 8.4 0 0 0-.1-1.2l2-1.5-2-3.4-2.3 1a8.3 8.3 0 0 0-2-1.2L15.6 3h-4l-.4 2.5a8.3 8.3 0 0 0-2 1.2l-2.3-1-2 3.4 2 1.5a8.4 8.4 0 0 0 0 2.4l-2 1.5 2 3.4 2.3-1a8.3 8.3 0 0 0 2 1.2l.4 2.5h4l.4-2.5a8.3 8.3 0 0 0 2-1.2l2.3 1 2-3.4-2-1.5c.06-.4.1-.8.1-1.2Z',
    status: 'M3 12h4l2.5-7 4 14 2.5-7H21',
    plus: 'M12 5v14M5 12h14',
    trash: 'M4 7h16M9 7V4h6v3m-8 0 1 14h8l1-14',
    copy: 'M9 9h10v12H9V9Zm-4 6H4V3h12v1',
    refresh: 'M4 12a8 8 0 0 1 13.7-5.6L20 9V4m0 5h-5M20 12a8 8 0 0 1-13.7 5.6L4 15v5m0-5h5',
    send: 'M4 12 20 4l-4 8 4 8-16-8Z',
    play: 'M8 5v14l11-7L8 5Z',
    stop: 'M7 7h10v10H7z',
    upload: 'M12 16V4m0 0 4 4m-4-4L8 8M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2',
    download: 'M12 4v12m0 0 4-4m-4 4-4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2',
    search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm10 2-4.5-4.5',
    check: 'M5 13l4 4L19 7',
    close: 'M6 6l12 12M18 6 6 18',
    alert: 'M12 8v5m0 3.5v.5M10.3 3.9 2.6 17a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z',
    info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-13v.5m0 3.5v5',
    external: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
    clock: 'M12 7v5l3 2',
    pin: 'M12 17v5m-5-9 2-6h10l2 6-7 4-7-4Z',
    spark: 'M12 3v4m0 10v4M3 12h4m10 0h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18',
    cpu: 'M9 9h6v6H9V9Zm-2-5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm-3 5H2m2 4H2m2 4H2m20-8h-2m2 4h-2m2 4h-2',
    link: 'M10 13a5 5 0 0 0 7 0l2-2a5 5 0 0 0-7-7l-1 1m-1 8a5 5 0 0 1-7 0 5 5 0 0 1 0-7l2-2a5 5 0 0 1 7 0',
    star: 'M12 4l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 17.4 6.7 20.2l1.1-5.9L3.5 10.2l5.9-.8L12 4Z',
    moon: 'M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z',
    speaker: 'M4 9v6h3l5 4V5L7 9H4Zm12-1a5 5 0 0 1 0 8m2.5-11a8 8 0 0 1 0 14',
    pause: 'M9 5v14M15 5v14',
  };

  function icon(name, cls) {
    const path = ICONS[name] || ICONS.info;
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
      + 'stroke-linecap="round" stroke-linejoin="round" class="' + (cls || '') + '" '
      + 'aria-hidden="true"><path d="' + path + '"/></svg>';
  }

  // ── dom helpers ───────────────────────────────────────────────────
  function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function el(html) {
    const tpl = document.createElement('template');
    tpl.innerHTML = html.trim();
    return tpl.content.firstElementChild;
  }

  function debounce(fn, wait) {
    let timer = null;
    return function debounced() {
      const args = arguments;
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(null, args), wait || 250);
    };
  }

  function on(root, selector, event, handler) {
    root.addEventListener(event, (ev) => {
      const target = ev.target.closest(selector);
      if (target && root.contains(target)) handler(ev, target);
    });
  }

  // ── toast & modal ─────────────────────────────────────────────────
  function toast(message, options) {
    const opts = options || {};
    const host = document.getElementById('toasts');
    if (!host) return;
    const node = el(
      '<div class="toast ' + (opts.type || '') + '"><span class="t-icon"></span>'
      + '<div class="t-body"><div class="t-title">' + escapeHtml(opts.title || (opts.type === 'err' ? 'Error' : 'VERONICA')) + '</div>'
      + '<div class="t-msg">' + escapeHtml(message) + '</div></div></div>'
    );
    host.appendChild(node);
    const remove = () => {
      node.classList.add('out');
      setTimeout(() => node.remove(), 220);
    };
    node.addEventListener('click', remove);
    setTimeout(remove, opts.ms || (opts.type === 'err' ? 8000 : 3800));
  }

  function modal(options) {
    const opts = options || {};
    const host = document.getElementById('modal-root');
    const backdrop = el('<div class="modal-backdrop"></div>');
    const box = el(
      '<div class="modal" role="dialog" aria-modal="true">'
      + '<div class="modal-head"><h3>' + escapeHtml(opts.title || '') + '</h3></div>'
      + '<div class="modal-body"></div>'
      + '<div class="modal-foot"></div></div>'
    );
    const body = box.querySelector('.modal-body');
    if (typeof opts.body === 'string') body.innerHTML = opts.body;
    else if (opts.body) body.appendChild(opts.body);

    return new Promise((resolve) => {
      const close = (value) => {
        backdrop.remove();
        document.removeEventListener('keydown', onKey);
        resolve(value);
      };
      const onKey = (ev) => { if (ev.key === 'Escape') close(null); };
      document.addEventListener('keydown', onKey);

      const actions = opts.actions || [{ label: 'Close', value: null }];
      const foot = box.querySelector('.modal-foot');
      actions.forEach((action) => {
        const btn = el('<button class="btn ' + (action.variant || '') + '" type="button">'
          + escapeHtml(action.label) + '</button>');
        btn.addEventListener('click', () => {
          if (action.onClick) {
            action.onClick({ close, btn, body });
            if (action.keepOpen) return;
          }
          close(action.value === undefined ? action.label : action.value);
        });
        foot.appendChild(btn);
      });

      backdrop.appendChild(box);
      backdrop.addEventListener('mousedown', (ev) => { if (ev.target === backdrop) close(null); });
      host.appendChild(backdrop);
      const focusable = box.querySelector('input, textarea, select, button.primary');
      if (focusable) focusable.focus();
    });
  }

  function confirmDialog(title, message, confirmLabel) {
    return modal({
      title: title,
      body: '<p>' + escapeHtml(message) + '</p>',
      actions: [
        { label: 'Cancel', value: false, variant: 'ghost' },
        { label: confirmLabel || 'Confirm', value: true, variant: 'danger' },
      ],
    });
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copied to clipboard', { type: 'ok' });
      return true;
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      area.remove();
      toast(ok ? 'Copied to clipboard' : 'Copy failed — select the text manually', { type: ok ? 'ok' : 'err' });
      return ok;
    }
  }

  // ── markdown ──────────────────────────────────────────────────────
  const KEYWORDS = /^(?:const|let|var|function|return|if|else|for|while|class|new|async|await|import|from|export|default|def|try|except|finally|with|as|in|is|not|and|or|None|True|False|self|print|lambda|yield|raise|pass|elif|global|struct|impl|fn|pub|use|match|type|interface|public|private|static|void|int|float|string|bool|true|false|null|None)$/;

  function highlight(code) {
    const escaped = escapeHtml(code);
    const pattern = /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|#[^\n]*|--[^\n]*)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)/g;
    let out = '';
    let last = 0;
    let match;
    while ((match = pattern.exec(escaped)) !== null) {
      out += escaped.slice(last, match.index);
      if (match[1]) out += '<span class="tok-com">' + match[1] + '</span>';
      else if (match[2]) out += '<span class="tok-str">' + match[2] + '</span>';
      else if (match[3]) out += '<span class="tok-num">' + match[3] + '</span>';
      else if (match[4] && KEYWORDS.test(match[4])) out += '<span class="tok-key">' + match[4] + '</span>';
      else if (match[4] && /^[A-Za-z_][A-Za-z0-9_]*$/.test(match[4]) && escaped.charAt(match.index + match[4].length) === '(') {
        out += '<span class="tok-fn">' + match[4] + '</span>';
      } else {
        out += match[0];
      }
      last = pattern.lastIndex;
    }
    out += escaped.slice(last);
    return out;
  }

  function inline(text) {
    let out = text;
    out = out.replace(/`([^`\n]+)`/g, (m, code) => '<code>' + code + '</code>');
    out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    out = out.replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>');
    out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>');
    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    out = out.replace(/\b(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');
    return out;
  }

  function markdown(source) {
    if (!source) return '';
    let text = String(source).replace(/\r\n/g, '\n');
    const codeBlocks = [];
    text = text.replace(/```([\w+-]*)\n?([\s\S]*?)```/g, (m, lang, code) => {
      codeBlocks.push({ lang: lang || '', code: code.replace(/\n$/, '') });
      return '\u0000CODE' + (codeBlocks.length - 1) + '\u0000';
    });

    const lines = text.split('\n');
    const blocks = [];
    let list = null;
    let paragraph = [];
    let table = null;

    const flushParagraph = () => {
      if (paragraph.length) {
        const joined = paragraph.join(' ');
        blocks.push('<p>' + inline(joined) + '</p>');
        paragraph = [];
      }
    };
    const flushList = () => {
      if (list) {
        blocks.push('<' + list.type + '>' + list.items.map((i) => '<li>' + inline(i) + '</li>').join('') + '</' + list.type + '>');
        list = null;
      }
    };
    const flushTable = () => {
      if (table) {
        const head = table.head.map((c) => '<th>' + inline(c) + '</th>').join('');
        const rows = table.rows.map((r) => '<tr>' + r.map((c) => '<td>' + inline(c) + '</td>').join('') + '</tr>').join('');
        blocks.push('<table><thead><tr>' + head + '</tr></thead><tbody>' + rows + '</tbody></table>');
        table = null;
      }
    };
    const flushAll = () => { flushParagraph(); flushList(); flushTable(); };

    lines.forEach((raw) => {
      const line = raw.replace(/\s+$/, '');
      if (!line.trim()) { flushAll(); return; }

      const codeMatch = line.match(/^\u0000CODE(\d+)\u0000$/);
      if (codeMatch) {
        flushAll();
        const block = codeBlocks[Number(codeMatch[1])];
        blocks.push('<pre><code>' + highlight(block.code) + '</code></pre>');
        return;
      }

      if (/^```/.test(line)) { flushAll(); return; }

      const heading = line.match(/^(#{1,4})\s+(.*)$/);
      if (heading) {
        flushAll();
        const level = Math.min(4, heading[1].length + 1);
        blocks.push('<h' + level + '>' + inline(heading[2]) + '</h' + level + '>');
        return;
      }

      if (/^(\*\s*){3,}$|^(-\s*){3,}$|^(_\s*){3,}$/.test(line)) {
        flushAll(); blocks.push('<hr />'); return;
      }

      if (/^>\s?/.test(line)) {
        flushAll();
        blocks.push('<blockquote>' + inline(line.replace(/^>\s?/, '')) + '</blockquote>');
        return;
      }

      const bullet = line.match(/^\s*[-*+]\s+(.*)$/);
      if (bullet) {
        flushParagraph(); flushTable();
        if (!list || list.type !== 'ul') { flushList(); list = { type: 'ul', items: [] }; }
        list.items.push(bullet[1]);
        return;
      }
      const ordered = line.match(/^\s*(\d+)[.)]\s+(.*)$/);
      if (ordered) {
        flushParagraph(); flushTable();
        if (!list || list.type !== 'ol') { flushList(); list = { type: 'ol', items: [] }; }
        list.items.push(ordered[2]);
        return;
      }

      if (/\|/.test(line) && line.trim().startsWith('|')) {
        flushParagraph(); flushList();
        const cells = line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
        if (cells.every((c) => /^:?-{2,}:?$/.test(c))) return;
        if (!table) table = { head: cells, rows: [] };
        else table.rows.push(cells);
        return;
      }

      flushList(); flushTable();
      paragraph.push(line.trim());
    });

    flushAll();
    return blocks.join('');
  }

  // ── charts ────────────────────────────────────────────────────────
  function setupCanvas(canvas) {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(10, Math.round(rect.width || canvas.clientWidth || 300));
    const height = Math.max(10, Math.round(rect.height || canvas.clientHeight || 120));
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, width, height };
  }

  function lineChart(canvas, series, options) {
    if (!canvas) return;
    const opts = options || {};
    const { ctx, width, height } = setupCanvas(canvas);
    const pad = { top: 10, right: 8, bottom: 16, left: 30 };
    ctx.clearRect(0, 0, width, height);

    const all = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
    let max = opts.max;
    let min = opts.min;
    if (max === undefined) max = all.length ? Math.max.apply(null, all) : 100;
    if (min === undefined) min = 0;
    if (max === min) max = min + 1;
    const padded = max + (max - min) * 0.08;
    const innerW = width - pad.left - pad.right;
    const innerH = height - pad.top - pad.bottom;

    ctx.strokeStyle = 'rgba(94,140,200,0.12)';
    ctx.lineWidth = 1;
    ctx.font = '9px ' + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = 'rgba(100,120,145,0.85)';
    for (let i = 0; i <= 3; i += 1) {
      const y = pad.top + (innerH / 3) * i;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();
      const value = padded - ((padded - min) / 3) * i;
      ctx.fillText(String(Math.round(value)), 2, y + 3);
    }

    series.forEach((s) => {
      const values = s.values;
      if (!values.length) return;
      const stepX = innerW / Math.max(1, values.length - 1);
      const xFor = (i) => pad.left + (values.length === 1 ? innerW : stepX * i);
      const yFor = (v) => pad.top + innerH - ((Math.min(padded, Math.max(min, v)) - min) / (padded - min)) * innerH;

      if (s.fill !== false) {
        const gradient = ctx.createLinearGradient(0, pad.top, 0, pad.top + innerH);
        gradient.addColorStop(0, (s.color || '#3ee7ff') + '44');
        gradient.addColorStop(1, (s.color || '#3ee7ff') + '00');
        ctx.beginPath();
        ctx.moveTo(xFor(0), pad.top + innerH);
        values.forEach((v, i) => { if (v !== null && v !== undefined) ctx.lineTo(xFor(i), yFor(v)); });
        ctx.lineTo(xFor(values.length - 1), pad.top + innerH);
        ctx.closePath();
        ctx.fillStyle = gradient;
        ctx.fill();
      }

      ctx.beginPath();
      ctx.strokeStyle = s.color || '#3ee7ff';
      ctx.lineWidth = 1.8;
      ctx.lineJoin = 'round';
      let started = false;
      values.forEach((v, i) => {
        if (v === null || v === undefined) { started = false; return; }
        if (!started) { ctx.moveTo(xFor(i), yFor(v)); started = true; }
        else ctx.lineTo(xFor(i), yFor(v));
      });
      ctx.stroke();

      const lastIndex = values.length - 1;
      const lastValue = values[lastIndex];
      if (lastValue !== null && lastValue !== undefined) {
        ctx.beginPath();
        ctx.arc(xFor(lastIndex), yFor(lastValue), 2.6, 0, Math.PI * 2);
        ctx.fillStyle = s.color || '#3ee7ff';
        ctx.fill();
      }
    });
  }

  function donut(canvas, value, max, options) {
    if (!canvas) return;
    const opts = options || {};
    const { ctx, width, height } = setupCanvas(canvas);
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.min(cx, cy) - 6;
    const pct = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
    ctx.clearRect(0, 0, width, height);
    ctx.lineWidth = opts.thickness || 7;
    ctx.lineCap = 'round';
    ctx.strokeStyle = 'rgba(94,140,200,0.14)';
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.stroke();
    if (pct > 0) {
      const gradient = ctx.createLinearGradient(0, 0, width, height);
      gradient.addColorStop(0, opts.from || '#3ee7ff');
      gradient.addColorStop(1, opts.to || '#4b8bff');
      ctx.strokeStyle = gradient;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * pct);
      ctx.stroke();
    }
    ctx.fillStyle = '#eaf6ff';
    ctx.font = '600 ' + (opts.fontSize || 15) + 'px ' + getComputedStyle(document.body).fontFamily;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(opts.label || Math.round(pct * 100) + '%', cx, cy);
  }

  // ── neural visualisation (illustrative) ───────────────────────────
  class NeuralStage {
    constructor(canvas, options) {
      this.canvas = canvas;
      this.options = options || {};
      this.layers = this.options.layers || [5, 8, 8, 8, 4];
      this.pulses = [];
      this.activity = 0.25;
      this.frame = 0;
      this.running = false;
      this.reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      this.resize();
      this.loop = this.loop.bind(this);
      this.start();
    }

    resize() {
      if (!this.canvas) return;
      const dpr = window.devicePixelRatio || 1;
      const rect = this.canvas.getBoundingClientRect();
      this.width = Math.max(120, rect.width || 320);
      this.height = Math.max(80, rect.height || 180);
      this.canvas.width = Math.round(this.width * dpr);
      this.canvas.height = Math.round(this.height * dpr);
      this.ctx = this.canvas.getContext('2d');
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.nodes = this.layers.map((count, li) => {
        const x = 42 + (this.width - 96) * (this.layers.length === 1 ? 0.5 : li / (this.layers.length - 1));
        return Array.from({ length: count }, (unused, ni) => ({
          x,
          y: (this.height / (count + 1)) * (ni + 1),
          phase: Math.random() * Math.PI * 2,
        }));
      });
    }

    setActivity(value) {
      this.activity = Math.max(0.08, Math.min(1, value));
    }

    start() {
      if (this.running) return;
      this.running = true;
      this.raf = requestAnimationFrame(this.loop);
    }

    stop() {
      this.running = false;
      if (this.raf) cancelAnimationFrame(this.raf);
    }

    loop() {
      if (!this.running) return;
      this.frame += 1;
      this.draw();
      this.raf = requestAnimationFrame(this.loop);
    }

    draw() {
      const ctx = this.ctx;
      if (!ctx) return;
      const t = this.frame * 0.016;
      ctx.clearRect(0, 0, this.width, this.height);

      const bg = ctx.createRadialGradient(this.width * 0.5, this.height * 0.3, 10, this.width * 0.5, this.height * 0.5, this.width * 0.7);
      bg.addColorStop(0, 'rgba(38,80,160,0.16)');
      bg.addColorStop(1, 'rgba(4,7,14,0)');
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, this.width, this.height);

      // edges
      for (let li = 0; li < this.nodes.length - 1; li += 1) {
        const from = this.nodes[li];
        const to = this.nodes[li + 1];
        from.forEach((a) => {
          to.forEach((b) => {
            const strength = 0.05 + 0.13 * this.activity;
            ctx.strokeStyle = 'rgba(90,170,255,' + strength.toFixed(3) + ')';
            ctx.lineWidth = 0.7;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            const midX = (a.x + b.x) / 2;
            ctx.bezierCurveTo(midX, a.y, midX, b.y, b.x, b.y);
            ctx.stroke();
          });
        });
      }

      // travelling pulses
      if (!this.reduced && this.frame % Math.max(2, Math.round(7 - this.activity * 5)) === 0) {
        const li = Math.floor(Math.random() * (this.nodes.length - 1));
        const from = this.nodes[li];
        const to = this.nodes[li + 1];
        const a = from[Math.floor(Math.random() * from.length)];
        const b = to[Math.floor(Math.random() * to.length)];
        this.pulses.push({ ax: a.x, ay: a.y, bx: b.x, by: b.y, t: 0, hue: li % 2 === 0 ? '62,231,255' : '160,107,255' });
      }
      this.pulses = this.pulses.filter((p) => {
        p.t += 0.024 + this.activity * 0.02;
        if (p.t >= 1) return false;
        const x = p.ax + (p.bx - p.ax) * p.t;
        const y = p.ay + (p.by - p.ay) * p.t;
        const alpha = Math.sin(Math.PI * p.t);
        ctx.beginPath();
        ctx.arc(x, y, 1.7, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(' + p.hue + ',' + (alpha * 0.9).toFixed(2) + ')';
        ctx.shadowColor = 'rgba(' + p.hue + ',0.8)';
        ctx.shadowBlur = 7;
        ctx.fill();
        ctx.shadowBlur = 0;
        return true;
      });

      // nodes
      this.nodes.forEach((layer, li) => {
        layer.forEach((node) => {
          const pulse = 0.5 + 0.5 * Math.sin(t * (1 + this.activity) + node.phase);
          const radius = 2.2 + pulse * (1.1 + this.activity);
          const isInput = li === 0;
          const isOutput = li === this.nodes.length - 1;
          const color = isInput ? '62,231,255' : isOutput ? '61,220,151' : li % 2 ? '160,107,255' : '76,139,255';
          ctx.beginPath();
          ctx.arc(node.x, node.y, radius + 2.6, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(' + color + ',' + (0.05 + pulse * 0.09).toFixed(2) + ')';
          ctx.fill();
          ctx.beginPath();
          ctx.arc(node.x, node.y, radius, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(' + color + ',' + (0.45 + pulse * 0.5).toFixed(2) + ')';
          ctx.shadowColor = 'rgba(' + color + ',0.8)';
          ctx.shadowBlur = 8;
          ctx.fill();
          ctx.shadowBlur = 0;
        });
      });

      if (this.options.labels) {
        ctx.fillStyle = 'rgba(130,152,178,0.85)';
        ctx.font = '9px ' + getComputedStyle(document.body).fontFamily;
        ctx.textAlign = 'center';
        this.options.labels.forEach((label, i) => {
          const x = 42 + (this.width - 96) * (this.options.labels.length === 1 ? 0.5 : i / (this.options.labels.length - 1));
          ctx.fillText(label, x, this.height - 6);
        });
      }
    }
  }

  // ── app store ─────────────────────────────────────────────────────
  const state = {
    health: null,
    dashboard: null,
    listeners: new Set(),
    subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); },
    emit() { this.listeners.forEach((fn) => { try { fn(state); } catch (err) { console.error(err); } }); },
  };

  // ── microphone capture (real getUserMedia + MediaRecorder) ────────
  const recorder = {
    supported: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder),
    reason: null,
    async start(onLevel) {
      if (!recorder.supported) {
        throw new Error('This browser does not expose microphone recording (getUserMedia unavailable).');
      }

      // Pause background wake listener while the browser captures the microphone
      let wakeWasRunning = false;
      try {
        const wst = await api.get('/api/wake/status');
        if (wst && wst.running) {
          wakeWasRunning = true;
          await api.post('/api/wake/toggle', { enabled: false, persist: false });
          await new Promise((r) => setTimeout(r, 150));
        }
      } catch { /* non-fatal */ }

      const restoreWake = () => {
        if (wakeWasRunning) {
          wakeWasRunning = false;
          api.post('/api/wake/toggle', { enabled: true, persist: false }).catch(() => {});
        }
      };

      let stream;
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
          });
        } catch (firstErr) {
          const fname = firstErr && firstErr.name ? firstErr.name : '';
          if (fname === 'OverconstrainedError' || fname === 'NotReadableError' || fname === 'AbortError') {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          } else {
            throw firstErr;
          }
        }
      } catch (err) {
        restoreWake();
        const name = err && err.name ? err.name : 'Error';
        if (name === 'NotAllowedError') {
          throw new Error('Microphone permission was denied. Allow microphone access in the browser or Windows Privacy settings.');
        }
        if (name === 'NotFoundError') {
          throw new Error('No microphone was found on this device.');
        }
        if (name === 'NotReadableError') {
          throw new Error(
            'Microphone could not be opened (busy or blocked by Windows). Check Windows Settings → Privacy → Microphone, disable "Exclusive Mode" in Sound Recording properties, or close apps using the mic.'
          );
        }
        throw new Error('Microphone could not be opened: ' + (err.message || name));
      }

      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      const buffer = new Uint8Array(analyser.fftSize);
      const chunks = [];
      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '');
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size) chunks.push(ev.data); };

      let raf = null;
      let level = 0;
      const tick = () => {
        analyser.getByteTimeDomainData(buffer);
        let sum = 0;
        for (let i = 0; i < buffer.length; i += 1) {
          const v = (buffer[i] - 128) / 128;
          sum += v * v;
        }
        level = Math.min(1, Math.sqrt(sum / buffer.length) * 3.2);
        if (onLevel) onLevel(level);
        raf = requestAnimationFrame(tick);
      };
      tick();
      rec.start(250);

      const teardown = () => {
        if (raf) cancelAnimationFrame(raf);
        stream.getTracks().forEach((t) => t.stop());
        try { ctx.close(); } catch { /* noop */ }
        restoreWake();
      };

      return {
        get level() { return level; },
        stop() {
          return new Promise((resolve) => {
            if (rec.state === 'inactive') { teardown(); resolve(new Blob(chunks)); return; }
            rec.onstop = () => {
              teardown();
              resolve(new Blob(chunks, { type: (chunks[0] && chunks[0].type) || 'audio/webm' }));
            };
            rec.stop();
          });
        },
        cancel() {
          try { if (rec.state !== 'inactive') rec.stop(); } catch { /* noop */ }
          teardown();
        },
      };
    },
  };

  // ── speech playback ───────────────────────────────────────────────
  let audioEl = null;
  let audioUrl = null;
  const speech = {
    playing: false,
    lastMeta: null,
    async speak(text, options) {
      const opts = options || {};
      speech.stop();
      const endpoint = opts.endpoint || '/api/voice/speak';
      const payload = {
        text: text,
        voice_id: opts.voiceId || undefined,
        rate: opts.rate || undefined,
        profile: opts.profile || undefined,
        provider: opts.provider || undefined,
        tts_mode: opts.ttsMode || undefined,
        audio_processing: opts.audioProcessing || undefined,
      };
      const res = await fetch(API_BASE + endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        let message = 'Request failed (' + res.status + ')';
        try { const d = await res.json(); message = d.detail || message; } catch { /* noop */ }
        throw new Error(message);
      }
      speech.lastMeta = {
        profile: res.headers.get('X-Voice-Profile') || opts.profile || null,
        provider: res.headers.get('X-TTS-Provider') || null,
        fallbackUsed: res.headers.get('X-TTS-Fallback-Used') === 'true',
      };
      const blob = await res.blob();
      audioUrl = URL.createObjectURL(blob);
      audioEl = new Audio(audioUrl);
      speech.playing = true;
      audioEl.onended = () => { speech.playing = false; if (opts.onEnd) opts.onEnd(); };
      audioEl.onerror = () => {
        speech.playing = false;
        toast('The audio could not be played in this browser.', { type: 'err' });
      };
      await audioEl.play();
      return audioEl;
    },
    stop() {
      if (audioEl) {
        try { audioEl.pause(); } catch { /* noop */ }
        audioEl = null;
      }
      if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl = null; }
      speech.playing = false;
    },
  };

  window.VN = {
    api, fmt, icon, escapeHtml, el, debounce, on, toast, modal, confirmDialog,
    copyText, markdown, charts: { line: lineChart, donut, setupCanvas },
    NeuralStage, state, recorder, speech, pages: {},
    isDesktopShell: !isHttp,
  };
})();
