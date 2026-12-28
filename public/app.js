/* Cyber-Code Native Desktop Frontend Controller */
(function () {
  'use strict';

  const MODEL = window.CYBER_ENGINE_MODEL;
  if (!MODEL) {
    document.body.innerHTML = '<div style="padding:24px;font-family:sans-serif">Startup error: engine-model.js failed to load.</div>';
    return;
  }

  const TOKEN = document.querySelector('meta[name="cyber-token"]')?.getAttribute('content') || '';
  const qs = (sel, root = document) => root.querySelector(sel);
  const qsa = (sel, root = document) => [...root.querySelectorAll(sel)];

  const MASCOT_SVG_SM = `<span class="mascot-wrap"><svg width="20" height="17" viewBox="0 0 24 20" shape-rendering="crispEdges" class="cyber-mascot-svg" aria-hidden="true"><rect class="mascot-antenna-glow" x="11" y="0" width="2" height="2" fill="#22f3ff"/><rect x="10" y="1" width="4" height="1" fill="#06394c"/><rect x="11" y="2" width="2" height="2" fill="#06394c"/><rect x="5" y="3" width="3" height="1" fill="#06394c"/><rect x="16" y="3" width="3" height="1" fill="#06394c"/><rect x="4" y="4" width="16" height="10" fill="#06394c"/><rect x="5" y="4" width="3" height="1" fill="#67e8f9"/><rect x="16" y="4" width="3" height="1" fill="#67e8f9"/><rect x="5" y="5" width="14" height="8" fill="#0097a7"/><rect x="1" y="9" width="3" height="3" fill="#06394c"/><rect x="2" y="8" width="2" height="2" fill="#22d3ee"/><rect x="20" y="9" width="3" height="3" fill="#06394c"/><rect x="20" y="8" width="2" height="2" fill="#22d3ee"/><g class="mascot-eyes"><rect x="7" y="6" width="2" height="3" fill="#ffffff"/><rect x="15" y="6" width="2" height="3" fill="#ffffff"/></g><rect x="10" y="10" width="1" height="1" fill="#67e8f9"/><rect x="11" y="11" width="1" height="1" fill="#67e8f9"/><rect x="10" y="12" width="1" height="1" fill="#67e8f9"/><rect class="mascot-cursor" x="12" y="12" width="2" height="1" fill="#67e8f9"/><rect x="5" y="14" width="4" height="3" fill="#06394c"/><rect x="15" y="14" width="4" height="3" fill="#06394c"/></svg></span>`;
  const MASCOT_SVG_LG = MASCOT_SVG_SM.replace('width="20" height="17"', 'width="64" height="54"');

  const SLASH_COMMANDS = [
    { cmd: '/help', desc: 'Show helpful tips and keyboard shortcuts' },
    { cmd: '/diff', desc: 'Refresh live File Changes panel' },
    { cmd: '/mcp', desc: 'Open Connections & Tools' },
    { cmd: '/mods', desc: 'Open Extensions & Detected Plugins' },
    { cmd: '/policy', desc: 'Open Safety Rules & Privacy Guard' },
    { cmd: '/easel', desc: 'Open Project & Module Insights' },
    { cmd: '/clear', desc: 'Clear current chat messages (with Undo)' },
    { cmd: '/export', desc: 'Save chat transcript as Markdown' },
  ];

  const state = {
    settings: {},
    providers: [],
    threads: [],
    activeThreadId: null,
    messages: [],
    shortcuts: [],
    memory: { scope: 'global', enabled: true, content: '' },
    contextInfo: null,
    resources: null,
    mcpServers: [],
    workspaceFiles: [],
    attachedFiles: [],
    attachedMedia: [],
    diffData: { is_git: false, branch: '', hunks: [], status_lines: [] },
    activeHunkId: null,
    pluginsData: null,
    activeTab: 'chat',
    leftOpen: true,
    rightOpen: true,
    streaming: false,
    streamAbortCtrl: null,
    cmdHistory: JSON.parse(localStorage.getItem('cyber_cmd_history') || '[]'),
    historyIdx: -1,
    sortKey: 'hookLines',
    sortDir: 'desc',
    tierFilter: '',
    chartForm: 'columns',
    selectedTier: 'user',
    mcpTransport: 'stdio',
    lastSecretScan: null,
    toastTimer: null,
  };

  let neuralCore = null;
  let secretTimer = null;

  function escapeHtml(str) {
    return String(str ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#39;');
  }

  /* Reliable Cross-Environment Clipboard & File Save */
  async function copyToClipboard(text) {
    try {
      if (window.pywebview?.api?.copy_text) {
        const ok = await window.pywebview.api.copy_text(String(text));
        if (ok) return true;
      }
    } catch { /* fallback */ }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(String(text));
        return true;
      }
    } catch { /* fallback */ }
    const ta = document.createElement('textarea');
    ta.value = String(text);
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  }

  async function saveTextDownload(filename, content, mime = 'text/plain') {
    try {
      if (window.pywebview?.api?.save_text_file) {
        const saved = await window.pywebview.api.save_text_file(filename, content);
        if (saved) {
          showToast(`Saved to ${saved}`);
          return;
        }
      }
    } catch { /* fallback */ }
    const blob = new Blob([content], { type: mime });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast(`Saved ${filename}`);
  }

  async function api(path, options = {}) {
    const headers = { 'X-Cyber-Token': TOKEN, ...(options.headers || {}) };
    if (options.body && typeof options.body === 'object' && !(options.body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(options.body);
    }
    const resp = await fetch(path, { ...options, headers });
    if (!resp.ok) {
      let msg = `HTTP ${resp.status}`;
      try {
        const j = await resp.json();
        msg = j.detail || j.error || msg;
      } catch { /* ignore */ }
      throw new Error(msg);
    }
    const ct = resp.headers.get('content-type') || '';
    return ct.includes('application/json') ? resp.json() : resp.text();
  }

  function showToast(text, actionLabel = '', onAction = null) {
    const toast = qs('#toast');
    const txt = qs('#toast-text');
    const btn = qs('#toast-action');
    clearTimeout(state.toastTimer);
    txt.textContent = text;
    if (actionLabel && onAction) {
      btn.textContent = actionLabel;
      btn.hidden = false;
      btn.onclick = () => {
        toast.hidden = true;
        onAction();
      };
    } else {
      btn.hidden = true;
      btn.onclick = null;
    }
    toast.hidden = false;
    state.toastTimer = setTimeout(() => { toast.hidden = true; }, 6000);
  }

  /* ---------------- Full APG Custom Listbox ---------------- */
  function bindListbox(triggerSel, menuSel, valueSel, onPick) {
    const trigger = qs(triggerSel);
    const menu = qs(menuSel);
    const valueEl = qs(valueSel);
    if (!trigger || !menu || !valueEl) return;

    let focusedIdx = 0;
    let typeahead = '';
    let typeTimer = null;
    const getOptions = () => qsa('[role="option"]', menu);

    function highlight(idx) {
      const opts = getOptions();
      if (!opts.length) return;
      focusedIdx = ((idx % opts.length) + opts.length) % opts.length;
      opts.forEach((o, i) => o.classList.toggle('is-focused', i === focusedIdx));
      if (opts[focusedIdx].id) trigger.setAttribute('aria-activedescendant', opts[focusedIdx].id);
      opts[focusedIdx].scrollIntoView({ block: 'nearest' });
    }

    function commit(idx) {
      const opts = getOptions();
      const opt = opts[idx];
      if (!opt) return;
      opts.forEach((o) => o.setAttribute('aria-selected', 'false'));
      opt.setAttribute('aria-selected', 'true');
      valueEl.textContent = opt.textContent;
      onPick(opt.dataset.value);
      close();
      trigger.focus();
    }

    function open() {
      menu.hidden = false;
      trigger.setAttribute('aria-expanded', 'true');
      const opts = getOptions();
      const cur = opts.findIndex((o) => o.getAttribute('aria-selected') === 'true');
      highlight(cur >= 0 ? cur : 0);
    }

    function close() {
      menu.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
      trigger.removeAttribute('aria-activedescendant');
      getOptions().forEach((o) => o.classList.remove('is-focused'));
    }

    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      if (menu.hidden) open();
      else close();
    });
    menu.addEventListener('click', (e) => {
      const opt = e.target.closest('[role="option"]');
      if (!opt) return;
      commit(getOptions().indexOf(opt));
    });
    trigger.addEventListener('keydown', (e) => {
      const opts = getOptions();
      if (!opts.length) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); if (menu.hidden) open(); else highlight(focusedIdx + 1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (menu.hidden) open(); else highlight(focusedIdx - 1); }
      else if (e.key === 'Home') { e.preventDefault(); if (menu.hidden) open(); highlight(0); }
      else if (e.key === 'End') { e.preventDefault(); if (menu.hidden) open(); highlight(opts.length - 1); }
      else if ((e.key === 'Enter' || e.key === ' ') && !menu.hidden) { e.preventDefault(); commit(focusedIdx); }
      else if (e.key === 'Escape' && !menu.hidden) { e.preventDefault(); close(); }
      else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
        clearTimeout(typeTimer);
        typeahead += e.key.toLowerCase();
        typeTimer = setTimeout(() => { typeahead = ''; }, 500);
        const match = opts.findIndex((o) => o.textContent.toLowerCase().startsWith(typeahead));
        if (match >= 0) { if (menu.hidden) open(); highlight(match); }
      }
    });
    document.addEventListener('click', (e) => {
      if (!menu.hidden && !menu.contains(e.target) && !trigger.contains(e.target)) close();
    });
  }

  /* ---------------- Thinking Extractor & Markdown Renderer ---------------- */
  function splitInlineThink(rawContent, existingThinking = '') {
    let thinking = String(existingThinking || '');
    let content = String(rawContent || '');
    const re = /<think>([\s\S]*?)(?:<\/think>|$)/gi;
    let m;
    const found = [];
    while ((m = re.exec(content)) !== null) {
      if (m[1].trim()) found.push(m[1].trim());
    }
    if (found.length) {
      thinking = [thinking, ...found].filter(Boolean).join('\n\n');
      content = content.replace(re, '').trim();
    }
    return { thinking, content };
  }

  /* Reusable Native <dialog> Input Modal */
  function askInputModal({ title, label, value = '', placeholder = '', multiline = false, confirmText = 'Save' }) {
    return new Promise((resolve) => {
      const dlg = qs('#input-dialog');
      const form = qs('#input-dialog-form');
      const single = qs('#input-dialog-single');
      const multi = qs('#input-dialog-multi');
      const lbl = qs('#input-dialog-label');
      qs('#input-dialog-title').textContent = title;
      lbl.textContent = label;
      lbl.setAttribute('for', multiline ? 'input-dialog-multi' : 'input-dialog-single');
      qs('#input-dialog-submit').textContent = confirmText;
      qs('#input-dialog-hint').textContent = multiline ? 'Press Ctrl+Enter to save or Esc to cancel.' : 'Press Enter to save or Esc to cancel.';

      single.hidden = multiline;
      multi.hidden = !multiline;
      const active = multiline ? multi : single;
      active.value = value;
      active.placeholder = placeholder;

      let settled = false;
      const done = (val) => {
        if (settled) return;
        settled = true;
        form.onsubmit = null;
        qs('#close-input-dialog').onclick = null;
        dlg.oncancel = null;
        if (dlg.open) dlg.close();
        resolve(val);
      };

      form.onsubmit = (e) => {
        e.preventDefault();
        done(active.value);
      };
      qs('#close-input-dialog').onclick = () => done(null);
      dlg.oncancel = (e) => {
        e.preventDefault();
        done(null);
      };
      active.onkeydown = (e) => {
        if (multiline && (e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault();
          done(active.value);
        }
      };

      dlg.showModal();
      active.focus();
      if (!multiline) active.select();
    });
  }

  /* Zero-Dependency XSS-Safe Syntax Highlighter */
  function highlightCode(code, lang) {
    const escaped = escapeHtml(code);
    const l = (lang || '').toLowerCase();
    if (l === 'diff') {
      return escaped
        .split('\n')
        .map((ln) => {
          if (ln.startsWith('+')) return `<span class="tok-str">${ln}</span>`;
          if (ln.startsWith('-')) return `<span class="tok-tag">${ln}</span>`;
          if (ln.startsWith('@@')) return `<span class="tok-kw">${ln}</span>`;
          return ln;
        })
        .join('\n');
    }
    const tokenRe =
      /(\/\/[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\/|&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;|&#39;(?:\\.|[^&]|&(?!#39;))*?&#39;|`[^`]*`|\b(?:async|await|break|case|catch|class|const|continue|def|default|elif|else|export|extends|false|finally|for|from|function|if|import|in|interface|let|new|None|null|pass|return|SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|try|true|True|False|type|typeof|var|void|while|with|yield)\b|\b\d+(?:\.\d+)?\b|&lt;\/?[a-zA-Z][a-zA-Z0-9-]*)/g;
    return escaped.replace(tokenRe, (m) => {
      if (m.startsWith('//') || m.startsWith('#') || m.startsWith('/*')) return `<span class="tok-cmt">${m}</span>`;
      if (m.startsWith('&quot;') || m.startsWith('&#39;') || m.startsWith('`')) return `<span class="tok-str">${m}</span>`;
      if (m.startsWith('&lt;')) return `<span class="tok-tag">${m}</span>`;
      if (/^\d/.test(m)) return `<span class="tok-num">${m}</span>`;
      return `<span class="tok-kw">${m}</span>`;
    });
  }

  function renderMarkdown(raw) {
    const text = String(raw || '');
    const segments = [];
    const fenceRe = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;
    let last = 0;
    let match;
    while ((match = fenceRe.exec(text)) !== null) {
      if (match.index > last) segments.push({ kind: 'prose', text: text.slice(last, match.index) });
      segments.push({ kind: 'code', lang: (match[1] || 'text').toLowerCase(), code: match[2] });
      last = fenceRe.lastIndex;
    }
    if (last < text.length) segments.push({ kind: 'prose', text: text.slice(last) });

    return segments
      .map((seg) => {
        if (seg.kind === 'code') {
          const encoded = encodeURIComponent(seg.code);
          const canPreview = ['html', 'svg', 'htm'].includes(seg.lang);
          return `
            <div class="code-block-wrap">
              <div class="code-block-head">
                <span>${escapeHtml(seg.lang)}</span>
                <div class="chip-row">
                  ${canPreview ? `<button type="button" class="btn btn-ghost" data-preview-code="${encoded}">Live Preview</button>` : ''}
                  <button type="button" class="btn btn-ghost" data-copy-code="${encoded}">Copy</button>
                  <button type="button" class="btn btn-ghost" data-apply-code="${encoded}">Save to File</button>
                </div>
              </div>
              <pre class="code-block-pre"><code>${highlightCode(seg.code, seg.lang)}</code></pre>
            </div>`;
        }
        const safe = escapeHtml(seg.text)
          .replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>')
          .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
          .replace(/\n\n+/g, '</p><p>')
          .replace(/\n/g, '<br>');
        return `<p>${safe}</p>`;
      })
      .join('');
  }

  /* ---------------- Navigation & Layout ---------------- */
  function setActiveTab(tabId) {
    state.activeTab = tabId;
    qsa('[role="tab"][data-tab]').forEach((btn) => {
      const sel = btn.dataset.tab === tabId;
      btn.setAttribute('aria-selected', String(sel));
      btn.setAttribute('tabindex', sel ? '0' : '-1');
      btn.classList.toggle('is-selected', sel);
    });
    qsa('.tab-panel').forEach((panel) => { panel.hidden = panel.id !== `panel-${tabId}`; });
    localStorage.setItem('cyber_active_tab', tabId);
  }

  function isNarrow() {
    return window.innerWidth <= 960;
  }

  function closeMobileDrawers() {
    const body = qs('#app-body');
    body.classList.remove('mobile-left-open', 'mobile-right-open');
    qs('#drawer-backdrop').hidden = true;
  }

  function applyRailVisibility() {
    const body = qs('#app-body');
    if (isNarrow()) {
      qs('#drawer-backdrop').hidden = !(body.classList.contains('mobile-left-open') || body.classList.contains('mobile-right-open'));
      qs('#toggle-left-rail').setAttribute('aria-pressed', String(body.classList.contains('mobile-left-open')));
      qs('#toggle-right-rail').setAttribute('aria-pressed', String(body.classList.contains('mobile-right-open')));
      return;
    }
    closeMobileDrawers();
    body.classList.toggle('left-collapsed', !state.leftOpen);
    body.classList.toggle('right-collapsed', !state.rightOpen);
    qs('#toggle-left-rail').setAttribute('aria-pressed', String(state.leftOpen));
    qs('#toggle-right-rail').setAttribute('aria-pressed', String(state.rightOpen));
  }

  function initSplitter() {
    const splitter = qs('#right-splitter');
    const body = qs('#app-body');
    let dragging = false;
    splitter.addEventListener('mousedown', () => { dragging = true; splitter.classList.add('is-dragging'); });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const w = Math.max(260, Math.min(640, window.innerWidth - e.clientX));
      body.style.setProperty('--right-w', `${w}px`);
    });
    window.addEventListener('mouseup', () => {
      if (dragging) { dragging = false; splitter.classList.remove('is-dragging'); }
    });
  }

  /* ---------------- Live System Resources (CPU, RAM, Disk, GPU VRAM) ---------------- */
  async function pollResources() {
    try {
      const r = await api('/api/system/resources');
      state.resources = r;
      qs('#res-cpu-pill').textContent = `CPU ${r.cpu_percent}%`;
      qs('#res-ram-pill').textContent = `RAM ${r.ram_used_gb}/${r.ram_total_gb} GB`;
      qs('#res-disk-pill').textContent = `Disk ${r.disk_free_gb} GB free`;
      if (r.gpu) {
        qs('#res-vram-pill').textContent = `VRAM ${r.gpu.vram_used_gb}/${r.gpu.vram_total_gb} GB`;
        qs('#res-vram-pill').hidden = false;
      } else {
        qs('#res-vram-pill').hidden = true;
      }
      if (qs('#resources-dialog').open) renderResourcesDialog();
    } catch { /* ignore transient poll failure */ }
  }

  function renderResourcesDialog() {
    const r = state.resources;
    if (!r) return;
    const bar = (label, valueText, pct) => `
      <div class="panel-inset">
        <div class="panel-header">
          <strong>${escapeHtml(label)}</strong>
          <span class="panel-meta">${escapeHtml(valueText)} (${pct}%)</span>
        </div>
        <div class="meter-track"><div class="meter-fill" style="width:${Math.min(100, pct)}%"></div></div>
      </div>`;
    const gpuHtml = r.gpu
      ? bar(`GPU VRAM (${r.gpu.name})`, `${r.gpu.vram_used_gb} / ${r.gpu.vram_total_gb} GB | GPU Load: ${r.gpu.gpu_percent}%${r.gpu.temp_c ? ` | ${r.gpu.temp_c} C` : ''}`, r.gpu.vram_percent)
      : '<div class="panel-inset"><span class="panel-meta">No NVIDIA GPU detected via nvidia-smi.</span></div>';

    qs('#resources-detail-body').innerHTML =
      bar(`CPU (${r.cpu_cores} logical cores)`, `${r.cpu_percent}% active`, r.cpu_percent) +
      bar('System Memory (RAM)', `${r.ram_used_gb} / ${r.ram_total_gb} GB used`, r.ram_percent) +
      gpuHtml +
      bar('Drive Storage (Active Project Drive)', `${r.disk_used_gb} / ${r.disk_total_gb} GB used (${r.disk_free_gb} GB free)`, r.disk_percent);
  }

  /* ---------------- Context Window Meter, Memory & Compaction ---------------- */
  function fmtTokens(n) {
    if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
    return n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(n);
  }

  async function refreshContextMeter() {
    if (!state.activeThreadId) return;
    try {
      const c = await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/context`);
      state.contextInfo = c;
      const btn = qs('#context-meter-btn');
      btn.style.setProperty('--pct', String(c.percent));
      btn.classList.toggle('is-warn', c.percent >= 65 && c.percent < 85);
      btn.classList.toggle('is-danger', c.percent >= 85);
      qs('#context-meter-label').textContent = `Context: ${fmtTokens(c.used_tokens)} / ${fmtTokens(c.context_limit)} (${c.percent}%)`;
      if (qs('#context-dialog').open) renderContextDialog();
    } catch { /* ignore */ }
  }

  function renderContextDialog() {
    const c = state.contextInfo;
    if (!c) return;
    const costLabel = c.is_local ? 'Free (Running Locally)' : `~$${c.est_cost_usd.toFixed(4)} est. input cost`;
    qs('#context-breakdown-box').innerHTML = `
      <div class="panel-header">
        <strong>Active Context Usage: ${fmtTokens(c.used_tokens)} / ${fmtTokens(c.context_limit)} tokens (${c.percent}%)</strong>
        <span class="badge ${c.is_local ? 'badge-success' : 'badge-accent'}">${costLabel}</span>
      </div>
      <div class="meter-track"><div class="meter-fill" style="width:${c.percent}%"></div></div>
      <div class="chip-row">
        <span class="badge">Instructions: ${fmtTokens(c.breakdown.system)}</span>
        <span class="badge">Project Memory: ${fmtTokens(c.breakdown.memory)}</span>
        <span class="badge">Summary: ${fmtTokens(c.breakdown.summary)}</span>
        <span class="badge">Chat Messages: ${fmtTokens(c.breakdown.messages)}</span>
      </div>`;
    qsa('[data-set-ctx]').forEach((b) => {
      b.classList.toggle('is-selected', Number(b.dataset.setCtx) === c.context_limit);
    });
  }

  async function loadMemoryAndShortcuts() {
    const [mem, sc] = await Promise.all([api('/api/memory'), api('/api/shortcuts')]);
    state.memory = mem;
    state.shortcuts = sc.shortcuts || [];
    qs('#memory-textarea').value = mem.content || '';
    qs('#toggle-memory-enabled').setAttribute('aria-pressed', String(Boolean(mem.enabled)));
    qs('#toggle-memory-enabled').textContent = mem.enabled ? 'Memory: On' : 'Memory: Off';
    renderPromptShortcuts();
  }

  /* ---------------- Parallel Subagents Panel ---------------- */
  async function loadSubagents() {
    try {
      const data = await api(`/api/subagents?thread_id=${encodeURIComponent(state.activeThreadId || '')}`);
      const subs = data.subagents || [];
      const running = subs.filter((s) => s.status === 'running').length;
      const pill = qs('#open-subagents-pill');
      const lbl = qs('#subagents-pill-label');
      if (lbl) lbl.textContent = running ? `Subagents: ${running} running` : `Subagents: ${subs.length}`;
      if (pill) pill.classList.toggle('is-selected', running > 0);

      const listEl = qs('#subagents-list');
      if (!listEl) return;
      if (!subs.length) {
        listEl.innerHTML = '<p class="panel-meta">No subagents spawned yet. Use the form on the left, or ask the main AI to spawn subagents in parallel.</p>';
        return;
      }
      listEl.innerHTML = subs
        .map((s) => {
          const badgeCls = s.status === 'running' ? 'badge-thinking' : s.status === 'completed' ? 'badge-success' : 'badge-danger';
          const thinkHtml = s.thinking
            ? `<details class="thinking-block"><summary>Subagent thought process</summary><div class="thinking-body">${escapeHtml(s.thinking)}</div></details>`
            : '';
          return `
            <div class="panel-inset" style="margin-bottom:10px">
              <div class="panel-header">
                <div>
                  <strong>${escapeHtml(s.role)}</strong>
                  <span class="badge ${badgeCls}">${escapeHtml(s.status)}</span>
                  <span class="badge">${escapeHtml(s.model)}</span>
                </div>
                <div class="chip-row">
                  ${s.status === 'running' ? `<button type="button" class="btn btn-destructive" data-sub-cancel="${escapeHtml(s.id)}">Stop</button>` : ''}
                  ${s.output ? `<button type="button" class="btn btn-primary" data-sub-send="${escapeHtml(s.id)}">Send to Chat</button>` : ''}
                  <button type="button" class="btn btn-ghost" data-sub-del="${escapeHtml(s.id)}">Remove</button>
                </div>
              </div>
              <p class="panel-meta">Task: ${escapeHtml(s.task)} ${s.elapsed_s ? `| ${s.elapsed_s}s` : ''} ${(s.tool_calls || []).length ? `| ${s.tool_calls.length} tool events` : ''}</p>
              ${thinkHtml}
              ${s.output ? `<div class="msg-body">${renderMarkdown(s.output)}</div>` : '<p class="panel-meta">Working in background...</p>'}
            </div>`;
        })
        .join('');
    } catch { /* ignore transient error */ }
  }

  function renderPromptShortcuts() {
    qs('#prompt-shortcuts-bar').innerHTML = state.shortcuts
      .map(
        (s) => `
      <span class="chip-row" style="gap:2px">
        <button type="button" class="btn" data-use-shortcut="${escapeHtml(s.id)}">${escapeHtml(s.label)}</button>
        <button type="button" class="btn btn-ghost btn-icon" data-del-shortcut="${escapeHtml(s.id)}" aria-label="Remove shortcut" title="Remove">x</button>
      </span>`,
      )
      .join('');
  }

  /* ---------------- Threads Sidebar ---------------- */
  async function loadThreads(query = '') {
    const data = await api(`/api/threads?q=${encodeURIComponent(query)}`);
    state.threads = data.threads || [];
    if (!state.activeThreadId || !state.threads.some((t) => t.id === state.activeThreadId)) {
      state.activeThreadId = state.threads[0]?.id || null;
    }
    renderThreads();
    if (state.activeThreadId) await loadMessages(state.activeThreadId);
  }

  function renderThreads() {
    qs('#thread-list').innerHTML = state.threads
      .map(
        (t) => `
      <li class="thread-item ${t.id === state.activeThreadId ? 'is-active' : ''}">
        <button type="button" class="thread-select-btn" data-thread-id="${escapeHtml(t.id)}">
          <span class="thread-name">${t.pinned ? '[Pinned] ' : ''}${escapeHtml(t.title)}</span>
          <span class="thread-meta">${t.message_count} msgs | ${escapeHtml(t.model)}</span>
        </button>
        <div class="thread-actions">
          <button type="button" class="btn btn-ghost btn-icon" data-pin-thread="${escapeHtml(t.id)}" aria-label="Pin or unpin chat" title="Pin">P</button>
          <button type="button" class="btn btn-ghost btn-icon" data-rename-thread="${escapeHtml(t.id)}" aria-label="Rename chat" title="Rename">R</button>
          <button type="button" class="btn btn-ghost btn-icon" data-del-thread="${escapeHtml(t.id)}" aria-label="Delete chat" title="Delete">X</button>
        </div>
      </li>`,
      )
      .join('');
  }

  async function loadMessages(threadId) {
    const data = await api(`/api/threads/${encodeURIComponent(threadId)}/messages`);
    state.messages = data.messages || [];
    const t = data.thread;
    qs('#active-thread-title').textContent = t.title;
    document.title = `${t.title} - Cyber-Code`;
    updateProviderHeader(t.provider_id, t.model);
    renderMessages();
    await refreshContextMeter();
  }

  function updateProviderHeader(providerId, model) {
    const p = state.providers.find((x) => x.id === providerId);
    const label = p ? `${p.name}: ${model}` : model || 'Model & API';
    qs('#active-provider-pill').textContent = label.length > 26 ? label.slice(0, 25) + '...' : label;
    qs('#status-provider-text').textContent = `Model: ${model || '--'}`;
  }

  function renderMessages(forceScroll = true) {
    const box = qs('#chat-transcript');
    if (!state.messages.length) {
      box.innerHTML = `
        <div class="welcome-card">
          ${MASCOT_SVG_LG}
          <h2 class="welcome-title">What would you like to build today?</h2>
          <p class="welcome-sub">Cyber-Code connects to your local models (Ollama, LM Studio) or any AI API, reads your project files, and protects your system with built-in Safety Rules.</p>
          <div class="starter-grid">
            <button type="button" class="starter-card" data-starter-prompt="Summarize this project structure and key files in plain English.">
              <strong>Explain this project</strong>
              <span>Get a clear overview of the codebase</span>
            </button>
            <button type="button" class="starter-card" data-starter-prompt="Review my current file changes and suggest improvements.">
              <strong>Review my file changes</strong>
              <span>Inspect uncommitted diffs with AI</span>
            </button>
            <button type="button" class="starter-card" data-starter-action="providers">
              <strong>Auto-detect local AI or add API key</strong>
              <span>Connect Ollama, LM Studio, OpenAI, Claude, or Gemini</span>
            </button>
            <button type="button" class="starter-card" data-starter-action="mcp">
              <strong>Connect external apps (MCP)</strong>
              <span>Add GitHub, Filesystem, Notion, or custom tools</span>
            </button>
          </div>
        </div>`;
      return;
    }

    const wasNearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
    box.innerHTML = state.messages
      .map((m) => {
        const isUser = m.role === 'user';
        const { thinking, content } = splitInlineThink(m.content, m.thinking);
        const isLiveThinking = m.meta?.mode === 'streaming' && thinking && !content;
        const thinkWords = thinking ? thinking.trim().split(/\s+/).length : 0;
        const thinkingHtml = thinking
          ? `<details class="thinking-block" ${isLiveThinking ? 'open' : ''}>
               <summary>${isLiveThinking ? '<span class="thinking-pulse"></span>Thinking...' : `Thought process (${thinkWords} words)`}</summary>
               <div class="thinking-body">${escapeHtml(thinking)}</div>
             </details>`
          : '';
        const mode = m.meta?.mode && !['system', 'live', 'streaming'].includes(m.meta.mode) ? ` (${m.meta.mode})` : '';
        const authorHtml = isUser
          ? '<span class="msg-author">You</span>'
          : `<span class="msg-author">${MASCOT_SVG_SM}<span>Cyber-Code${escapeHtml(mode)}</span></span>`;
        const toolsHtml = (m.tool_calls || [])
          .map((tc) => {
            const label = tc.type === 'policy_deny' ? `Blocked by Safety Rule: ${tc.name}` : `Tool: ${tc.name}`;
            const body = JSON.stringify(tc.arguments || tc.result || tc.reason || tc, null, 2);
            return `<details class="tool-trace"><summary>${escapeHtml(label)}</summary><pre>${escapeHtml(body)}</pre></details>`;
          })
          .join('');

        const speedText =
          !isUser && m.meta?.elapsed_s
            ? `${m.meta.tok_per_s || 0} tok/s | ${m.meta.elapsed_s}s`
            : m.excluded
              ? 'Excluded from AI context'
              : '';
        const isSaved = m.id && !String(m.id).startsWith('tmp-') && !String(m.id).startsWith('local-');
        const actionsHtml = isSaved
          ? `<div class="msg-footer">
               <div class="msg-actions">
                 <button type="button" class="btn btn-ghost" data-msg-copy="${escapeHtml(m.id)}">Copy</button>
                 <button type="button" class="btn btn-ghost" data-msg-save="${escapeHtml(m.id)}">Save</button>
                 <button type="button" class="btn btn-ghost" data-msg-edit="${escapeHtml(m.id)}">Edit</button>
                 ${!isUser ? `<button type="button" class="btn btn-ghost" data-msg-regen="${escapeHtml(m.id)}">Regenerate</button>` : ''}
                 <button type="button" class="btn btn-ghost" data-msg-fork="${escapeHtml(m.id)}">Fork Chat</button>
                 <button type="button" class="btn btn-ghost" data-msg-ctx="${escapeHtml(m.id)}">${m.excluded ? 'Include in Context' : 'Exclude from Context'}</button>
                 <button type="button" class="btn btn-ghost" data-msg-del="${escapeHtml(m.id)}">Delete</button>
               </div>
               <span class="panel-meta">${escapeHtml(speedText)}</span>
             </div>`
          : '';

        const imgsHtml = (m.attachments || []).filter((a) => a.kind === 'image' && a.data_url).length
          ? `<div class="msg-images">${m.attachments
              .filter((a) => a.kind === 'image' && a.data_url)
              .map((a) => `<img class="msg-img" src="${escapeHtml(a.data_url)}" alt="${escapeHtml(a.name || 'Attached image')}">`)
              .join('')}</div>`
          : '';

        return `
          <article class="msg-card ${isUser ? 'msg-user' : ''} ${m.is_deny ? 'msg-deny' : ''} ${m.excluded ? 'is-excluded' : ''}">
            <div class="msg-header">
              ${authorHtml}
              <span class="panel-meta">${escapeHtml((m.created_at || '').slice(11, 19) || m.created_at || '')}</span>
            </div>
            ${thinkingHtml}
            ${toolsHtml}
            ${imgsHtml}
            <div class="msg-body">${content ? renderMarkdown(content) : (isLiveThinking ? '<p class="panel-meta">Working through reasoning...</p>' : '')}</div>
            ${actionsHtml}
          </article>`;
      })
      .join('');

    if (forceScroll || wasNearBottom) box.scrollTop = box.scrollHeight;
  }

  /* ---------------- Streaming Chat + Secret Shield + Slash Commands ---------------- */
  async function scanDraftForSecrets(text) {
    const banner = qs('#secret-banner');
    if (!text || text.length < 12) {
      banner.hidden = true;
      state.lastSecretScan = null;
      return;
    }
    try {
      const res = await api('/api/security/scan-prompt', { method: 'POST', body: { text } });
      state.lastSecretScan = res;
      if (res.has_secrets) {
        const kinds = [...new Set(res.findings.map((f) => f.kind))].join(', ');
        qs('#secret-banner-text').textContent = `Secret Shield: Detected ${res.count} potential secret(s) (${kinds}) in your draft.`;
        banner.hidden = false;
      } else {
        banner.hidden = true;
      }
    } catch {
      banner.hidden = true;
    }
  }

  async function handleSlashCommand(cmd) {
    const lower = cmd.toLowerCase();
    if (lower === '/clear') { await clearCurrentThread(); return true; }
    if (lower === '/diff') { state.rightOpen = true; applyRailVisibility(); await loadDiff(); return true; }
    if (lower === '/mcp') { setActiveTab('mcp'); return true; }
    if (lower === '/mods' || lower === '/hooks') { setActiveTab('mods'); return true; }
    if (lower === '/policy' || lower === '/sec') { setActiveTab('policy'); return true; }
    if (lower === '/easel') { setActiveTab('easel'); return true; }
    if (lower === '/export') { await exportCurrentThread(); return true; }
    if (lower === '/help') {
      state.messages.push({
        id: 'local-' + Date.now(),
        role: 'assistant',
        content: '**Quick Tips:**\n- Click **Model & API** -> **Scan Local Models** to auto-connect Ollama or LM Studio.\n- Click any file on the left to attach it to your question.\n- Click **Context** in the chat bar to manage Project Memory or summarize long chats.\n- Click the bottom **CPU/RAM/VRAM** strip for live hardware telemetry.\n- Press **Ctrl+K** for Quick Actions, or **Esc** to stop a reply.',
        meta: { mode: 'help' },
        created_at: new Date().toISOString().slice(11, 19) + 'Z',
      });
      renderMessages();
      return true;
    }
    return false;
  }

  async function sendChat(rawInput, { regenerate = false } = {}) {
    let prompt = String(rawInput || '').trim();
    const pendingMedia = !regenerate ? [...state.attachedMedia] : [];
    if ((!prompt && !pendingMedia.length && !regenerate) || !state.activeThreadId || state.streaming) return;

    if (!regenerate) {
      if (prompt) {
        state.cmdHistory.push(prompt);
        if (state.cmdHistory.length > 50) state.cmdHistory.shift();
        localStorage.setItem('cyber_cmd_history', JSON.stringify(state.cmdHistory));
        state.historyIdx = -1;
        if (prompt.startsWith('/') && (await handleSlashCommand(prompt))) return;
      }
    }

    if (!regenerate && (state.attachedFiles.length || pendingMedia.some((a) => a.kind === 'text'))) {
      const blocks = [];
      for (const fpath of state.attachedFiles) {
        try {
          const f = await api(`/api/workspace/file?path=${encodeURIComponent(fpath)}`);
          blocks.push(`\n\n--- File: ${f.path} ---\n\`\`\`\n${f.raw.slice(0, 8000)}\n\`\`\``);
        } catch { /* ignore */ }
      }
      for (const txtFile of pendingMedia.filter((a) => a.kind === 'text')) {
        blocks.push(`\n\n--- Attached File: ${txtFile.name} ---\n\`\`\`\n${(txtFile.text || '').slice(0, 8000)}\n\`\`\``);
      }
      prompt += blocks.join('');
      state.attachedFiles = [];
    }
    const imageAttachments = pendingMedia.filter((a) => a.kind === 'image');
    if (!regenerate) {
      state.attachedMedia = [];
      renderAttachedFiles();
    }

    qs('#secret-banner').hidden = true;
    const thread = state.threads.find((t) => t.id === state.activeThreadId);
    state.streaming = true;
    qs('#send-btn').hidden = true;
    qs('#abort-stream-btn').hidden = false;
    qs('#chat-mode-badge').textContent = 'Thinking...';
    qs('#chat-mode-badge').className = 'badge badge-thinking';
    if (neuralCore) neuralCore.setMode('thinking', 'nexus');

    const ctrl = new AbortController();
    state.streamAbortCtrl = ctrl;

    const tempAsst = { id: 'tmp-a', role: 'assistant', content: '', thinking: '', tool_calls: [], meta: { mode: 'streaming' }, created_at: 'now' };
    if (!regenerate) {
      state.messages.push({ id: 'tmp-u', role: 'user', content: prompt || '(Attached image)', attachments: imageAttachments, created_at: 'now' });
    }
    state.messages.push(tempAsst);
    renderMessages();

    try {
      const resp = await fetch(`/api/threads/${encodeURIComponent(state.activeThreadId)}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Cyber-Token': TOKEN },
        body: JSON.stringify({
          content: prompt,
          attachments: imageAttachments,
          regenerate,
          provider_id: thread?.provider_id,
          model: thread?.model,
          workspace: state.settings.active_workspace,
        }),
        signal: ctrl.signal,
      });

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop() || '';
        for (const chunk of parts) {
          if (!chunk.startsWith('data:')) continue;
          let ev;
          try { ev = JSON.parse(chunk.slice(5).trim()); } catch { continue; }
          if (ev.type === 'thinking_token') {
            tempAsst.thinking += ev.text;
            qs('#chat-mode-badge').textContent = 'Thinking...';
            if (neuralCore) neuralCore.setMode('thinking', 'nexus');
            renderMessages(false);
          } else if (ev.type === 'token') {
            tempAsst.content += ev.text;
            qs('#chat-mode-badge').textContent = 'Responding...';
            if (neuralCore) neuralCore.setMode('outputting', 'nexus');
            renderMessages(false);
          } else if (ev.type === 'tool_start' || ev.type === 'tool_result' || ev.type === 'policy_deny') {
            tempAsst.tool_calls.push(ev);
            if (ev.type === 'policy_deny') tempAsst.is_deny = true;
            if (neuralCore) neuralCore.setMode('thinking', ev.name || 'tools');
            renderMessages(false);
          } else if (ev.type === 'error') {
            tempAsst.content = ev.message;
            tempAsst.is_deny = true;
            renderMessages();
          } else if (ev.type === 'aborted') {
            tempAsst.content = tempAsst.content || '[Stopped by user]';
            renderMessages();
          }
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        tempAsst.content = `Connection error: ${err.message}`;
        tempAsst.is_deny = true;
        renderMessages();
      }
    } finally {
      state.streaming = false;
      state.streamAbortCtrl = null;
      qs('#send-btn').hidden = false;
      qs('#abort-stream-btn').hidden = true;
      qs('#chat-mode-badge').textContent = 'Ready';
      qs('#chat-mode-badge').className = 'badge badge-success';
      if (neuralCore) neuralCore.setMode('idle', 'nexus');
      await loadThreads(qs('#thread-search').value);
      await loadDiff();
    }
  }

  async function abortActiveStream() {
    if (!state.streaming || !state.activeThreadId) return;
    try { await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/abort`, { method: 'POST' }); } catch { /* ignore */ }
    if (state.streamAbortCtrl) state.streamAbortCtrl.abort();
  }

  async function clearCurrentThread() {
    if (!state.activeThreadId) return;
    await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/clear`, { method: 'POST' });
    await loadMessages(state.activeThreadId);
    showToast('Chat cleared.', 'Undo', async () => {
      await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/undo-clear`, { method: 'POST' });
      await loadMessages(state.activeThreadId);
    });
  }

  async function exportCurrentThread() {
    if (!state.activeThreadId) return;
    const md = await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/export?fmt=md`);
    await saveTextDownload('cyber-code-chat.md', md, 'text/markdown');
  }

  /* ---------------- Workspace Files, Live Git Diff & File Checkpoints ---------------- */
  async function loadWorkspaceFiles() {
    const data = await api('/api/workspace/files');
    state.workspaceFiles = data.files || [];
    const ws = data.workspace || '';
    const shortWs = ws.split(/[\\/]/).filter(Boolean).pop() || ws;
    qs('#workspace-label').textContent = shortWs;
    qs('#pick-workspace').title = ws;
    renderFileList();
  }

  function renderFileList() {
    const q = (qs('#file-search').value || '').trim().toLowerCase();
    const list = state.workspaceFiles.filter((f) => !q || f.path.toLowerCase().includes(q)).slice(0, 80);
    qs('#file-list').innerHTML = list
      .map((f) => `<li><button type="button" class="file-btn" data-attach-file="${escapeHtml(f.path)}" title="${escapeHtml(f.path)}">${escapeHtml(f.path)}</button></li>`)
      .join('');
  }

  function renderAttachedFiles() {
    const bar = qs('#attached-files-bar');
    bar.hidden = state.attachedFiles.length === 0 && state.attachedMedia.length === 0;
    const wsChips = state.attachedFiles.map(
      (f) => `<span class="att-chip"><span>@${escapeHtml(f)}</span><button type="button" class="btn btn-ghost btn-icon" style="min-height:24px;min-width:24px" data-remove-file="${escapeHtml(f)}" aria-label="Remove file">x</button></span>`,
    );
    const mediaChips = state.attachedMedia.map(
      (m, idx) => `<span class="att-chip">${m.kind === 'image' ? `<img class="att-thumb" src="${escapeHtml(m.data_url)}" alt="${escapeHtml(m.name)}">` : ''}<span>${escapeHtml(m.name)}</span><button type="button" class="btn btn-ghost btn-icon" style="min-height:24px;min-width:24px" data-remove-media="${idx}" aria-label="Remove attachment">x</button></span>`,
    );
    bar.innerHTML = [...wsChips, ...mediaChips].join('');
  }

  async function ingestBrowserFiles(fileList) {
    for (const file of [...fileList]) {
      if (file.type.startsWith('image/')) {
        const dataUrl = await new Promise((res) => {
          const reader = new FileReader();
          reader.onload = () => res(String(reader.result || ''));
          reader.readAsDataURL(file);
        });
        state.attachedMedia.push({ kind: 'image', name: file.name || 'image.png', data_url: dataUrl });
      } else {
        const text = await file.text();
        state.attachedMedia.push({ kind: 'text', name: file.name, text });
      }
    }
    renderAttachedFiles();
    showToast(`Attached ${fileList.length} file(s).`);
  }

  async function loadDiff() {
    state.diffData = await api('/api/workspace/diff');
    const branchBadge = qs('#git-branch-badge');
    if (state.diffData.is_git && state.diffData.branch) {
      branchBadge.hidden = false;
      branchBadge.textContent = state.diffData.branch;
    } else {
      branchBadge.hidden = true;
    }
    const hunks = state.diffData.hunks?.length ? state.diffData.hunks : MODEL.SAMPLE_DIFF_HUNKS;
    if (!state.activeHunkId || !hunks.some((h) => h.id === state.activeHunkId)) state.activeHunkId = hunks[0].id;
    qs('#diff-source-meta').textContent = state.diffData.hunks?.length
      ? `${state.diffData.hunks.length} modified file(s)`
      : state.diffData.is_git
        ? 'No uncommitted changes (sample preview)'
        : 'Not a git folder (sample preview)';
    renderDiffPane();
  }

  function renderDiffPane() {
    const hunks = state.diffData.hunks?.length ? state.diffData.hunks : MODEL.SAMPLE_DIFF_HUNKS;
    qs('#diff-file-tabs').innerHTML = hunks
      .map((h) => `<button type="button" class="btn ${h.id === state.activeHunkId ? 'is-selected' : ''}" data-hunk-id="${escapeHtml(h.id)}">${escapeHtml(h.path.split('/').slice(-2).join('/'))}</button>`)
      .join('');
    const active = hunks.find((h) => h.id === state.activeHunkId) || hunks[0];
    qs('#diff-hunk-meta').textContent = `${active.path} (+${active.additions} / -${active.deletions})`;
    qs('#stage-file-btn').hidden = !(state.diffData.is_git && state.diffData.hunks?.length);
    qs('#diff-hunk-view').innerHTML = active.lines
      .map((l) => `<span class="diff-line diff-line-${l.kind}">${escapeHtml(l.text)}</span>`)
      .join('');
  }

  async function openSnapshotsModal() {
    const data = await api('/api/snapshots');
    const snaps = data.snapshots || [];
    qs('#snapshots-list').innerHTML = snaps.length
      ? snaps
          .map(
            (s) => `
          <div class="panel-inset" style="margin-bottom:8px">
            <div class="panel-header">
              <div>
                <strong>${escapeHtml(s.rel_path)}</strong>
                <span class="badge">${s.existed ? `${s.size} bytes` : 'New file (will delete)'}</span>
              </div>
              <button type="button" class="btn btn-primary" data-restore-snap="${escapeHtml(s.id)}">Restore</button>
            </div>
            <span class="panel-meta">Saved before: ${escapeHtml(s.reason)} | ${escapeHtml(s.created_at)}</span>
          </div>`,
          )
          .join('')
      : '<p class="panel-meta">No file checkpoints recorded yet. Whenever Cyber-Code writes or edits a file, a backup appears here automatically.</p>';
    qs('#snapshots-dialog').showModal();
  }

  /* ---------------- Providers + 1-Click Local AI Auto-Discovery ---------------- */
  async function loadProviders() {
    const data = await api('/api/providers');
    state.providers = data.providers || [];
    renderProvidersDialog();
  }

  function renderProvidersDialog() {
    const thread = state.threads.find((t) => t.id === state.activeThreadId);
    const activePid = thread?.provider_id || state.settings.active_provider_id;
    const activeModel = thread?.model || state.settings.active_model;
    qs('#providers-list').innerHTML = state.providers
      .map(
        (p) => `
      <div class="panel-inset" style="margin-bottom:8px">
        <div class="panel-header">
          <div>
            <strong>${escapeHtml(p.name)}</strong>
            <span class="badge ${p.is_local ? 'badge-success' : p.has_key ? 'badge-accent' : ''}">${p.is_local ? 'Local' : p.has_key ? 'Key Saved' : 'Needs Key'}</span>
          </div>
          <div class="chip-row">
            <button type="button" class="btn ${p.id === activePid ? 'btn-primary' : ''}" data-use-provider="${escapeHtml(p.id)}">${p.id === activePid ? 'Active' : 'Use'}</button>
            <button type="button" class="btn" data-test-provider="${escapeHtml(p.id)}">Test &amp; List Models</button>
          </div>
        </div>
        <div class="grid-2">
          <input type="text" class="input" data-p-url="${escapeHtml(p.id)}" value="${escapeHtml(p.base_url)}" aria-label="Server URL">
          <input type="text" class="input" data-p-model="${escapeHtml(p.id)}" value="${escapeHtml(p.id === activePid ? activeModel : p.default_model)}" aria-label="Model ID">
        </div>
        <div class="chip-row">
          <input type="password" class="input" style="flex:1" data-p-key="${escapeHtml(p.id)}" placeholder="${p.has_key ? 'Key saved (' + escapeHtml(p.api_key_preview) + ')' : 'Paste API key (not needed for local models)'}">
          <button type="button" class="btn" data-save-provider="${escapeHtml(p.id)}">Save</button>
        </div>
        <div class="panel-meta" id="p-status-${escapeHtml(p.id)}"></div>
      </div>`,
      )
      .join('');
  }

  async function discoverLocalModels() {
    const box = qs('#discovered-local-box');
    box.hidden = false;
    box.innerHTML = '<span class="panel-meta">Scanning Ollama (:11434), LM Studio (:1234), vLLM (:8000), and llama.cpp (:8080)...</span>';
    const data = await api('/api/providers/discover');
    const found = data.discovered || [];
    if (!found.length) {
      box.innerHTML = '<span class="panel-meta">No running local AI engines detected right now. Start Ollama or LM Studio and click Scan again.</span>';
      return;
    }
    box.innerHTML =
      '<strong class="listbox-label">Detected Live Local Models (Click any model to connect instantly):</strong>' +
      found
        .map(
          (eng) => `
        <div style="margin-top:6px">
          <span class="badge badge-success">${escapeHtml(eng.name)} Online</span>
          <div class="chip-row" style="margin-top:6px">
            ${(eng.models.length ? eng.models : ['local-model'])
              .slice(0, 8)
              .map(
                (m) =>
                  `<button type="button" class="btn btn-primary" data-quick-local-id="${escapeHtml(eng.id)}" data-quick-local-url="${escapeHtml(eng.base_url)}" data-quick-local-name="${escapeHtml(eng.name)}" data-quick-local-kind="${escapeHtml(eng.kind)}" data-quick-local-model="${escapeHtml(m)}">Use ${escapeHtml(m)}</button>`,
              )
              .join('')}
          </div>
        </div>`,
        )
        .join('');
  }

  /* ---------------- MCP Servers, Tools, Mods, Safety Rules, Insights, Docs ---------------- */
  async function loadMcpAndTools() {
    const [mcpData, toolsData] = await Promise.all([api('/api/mcp/servers'), api('/api/tools')]);
    state.mcpServers = mcpData.servers || [];
    const connectedCount = state.mcpServers.filter((s) => s.runtime?.connected).length;
    qs('#status-mcp-text').textContent = `Connections: ${connectedCount}/${state.mcpServers.length}`;

    const listEl = qs('#mcp-servers-list');
    listEl.innerHTML = state.mcpServers.length
      ? state.mcpServers
          .map((s) => {
            const ok = s.runtime?.connected;
            const tools = s.runtime?.tools || [];
            return `
              <div class="panel-inset" style="margin-bottom:8px">
                <div class="panel-header">
                  <div>
                    <strong>${escapeHtml(s.name)}</strong>
                    <span class="badge ${ok ? 'badge-success' : ''}">${ok ? `Connected (${tools.length} tools)` : s.transport === 'http' ? 'Web Server' : 'Local App'}</span>
                  </div>
                  <div class="chip-row">
                    <button type="button" class="btn ${ok ? '' : 'btn-primary'}" data-mcp-toggle="${escapeHtml(s.id)}">${ok ? 'Disconnect' : 'Connect'}</button>
                    <button type="button" class="btn btn-destructive" data-mcp-del="${escapeHtml(s.id)}">Remove</button>
                  </div>
                </div>
                <span class="panel-meta">${escapeHtml(s.transport === 'http' ? s.url : `${s.command} ${(s.args || []).join(' ')}`)}</span>
                ${s.runtime?.error ? `<span class="panel-meta" style="color:var(--text-danger)">${escapeHtml(s.runtime.error)}</span>` : ''}
              </div>`;
          })
          .join('')
      : '<p class="panel-meta">No app connections added yet. Add one below or import from your project folder in Extensions.</p>';

    const allTools = [...(toolsData.builtin || []), ...(toolsData.mcp || [])];
    qs('#builtin-tools-chips').innerHTML = allTools
      .map((t) => `<button type="button" class="btn" data-pick-tool="${escapeHtml(t.name)}">${escapeHtml(t.name)}</button>`)
      .join('');
  }

  async function loadPlugins() {
    state.pluginsData = await api('/api/plugins');
    const p = state.pluginsData;
    qs('#discovered-plugins-grid').innerHTML = `
      <div class="panel-inset">
        <strong class="listbox-label">Project Guides &amp; Custom Commands</strong>
        <p class="panel-meta">Guide files: ${p.instruction_files.map((f) => f.path).join(', ') || 'None found in this folder'}</p>
        <p class="panel-meta">Custom commands: ${p.slash_commands.map((c) => c.command).join(', ') || 'None found'}</p>
        <p class="panel-meta">Hooks configured: ${p.hooks_configured.map((h) => `${h.event} (${h.count})`).join(', ') || 'None'}</p>
      </div>
      <div class="panel-inset">
        <strong class="listbox-label">Installed Plugins (${p.installed_plugins.length}) &amp; Found Connections (${p.discovered_mcp.length})</strong>
        <div class="chip-row">
          ${p.installed_plugins.slice(0, 8).map((pl) => `<span class="badge badge-accent">${escapeHtml(pl.name)} (${pl.skills} skills)</span>`).join('') || '<span class="panel-meta">No external plugins found</span>'}
        </div>
        <div class="chip-row">
          ${p.discovered_mcp.map((m, idx) => `<button type="button" class="btn" data-import-mcp="${idx}">Import: ${escapeHtml(m.name)}</button>`).join('')}
        </div>
      </div>`;
  }

  function renderModsView() {
    qs('#tier-chain').innerHTML =
      `<button type="button" class="btn ${state.tierFilter === '' ? 'is-selected' : ''}" data-tier-filter="">All Layers</button>` +
      MODEL.ENGINE_TIERS.map(
        (t) => `<button type="button" class="btn ${state.tierFilter === t.id ? 'is-selected' : ''}" data-tier-filter="${escapeHtml(t.id)}">${t.rank}. ${escapeHtml(t.role)}</button>`,
      ).join('');
    const filtered = MODEL.MOD_INVENTORY.filter((m) => !state.tierFilter || m.tier === state.tierFilter);
    const sorted = [...filtered].sort((a, b) => {
      const av = a[state.sortKey];
      const bv = b[state.sortKey];
      const cmp = typeof av === 'number' ? av - bv : String(av).localeCompare(String(bv));
      return state.sortDir === 'asc' ? cmp : -cmp;
    });
    qs('#mods-tbody').innerHTML = sorted
      .map(
        (m) => `
      <tr class="is-clickable" data-mod-id="${escapeHtml(m.id)}">
        <td><strong>${escapeHtml(m.name)}</strong><br><span class="panel-meta">${escapeHtml(m.sourcePath)}</span></td>
        <td><span class="badge">${escapeHtml(m.seat)}</span></td>
        <td class="num-cell">${m.hookFiles.toLocaleString()}</td>
        <td class="num-cell">${m.testFiles.toLocaleString()}</td>
        <td class="num-cell">${m.hookLines.toLocaleString()}</td>
        <td>${escapeHtml(m.summary)}</td>
      </tr>`,
      )
      .join('');
  }

  function renderPolicyPresets() {
    qs('#policy-preset-chips').innerHTML = MODEL.POLICY_PRESETS.map(
      (p) => `<button type="button" class="btn" data-policy-preset="${escapeHtml(p.id)}">${escapeHtml(p.label)}</button>`,
    ).join('');
  }

  async function evaluateLivePolicy() {
    const res = await api('/api/policy/evaluate', {
      method: 'POST',
      body: {
        event: qs('#policy-event-input').value,
        tool: qs('#policy-tool-input').value,
        payload: qs('#policy-payload-input').value,
        tier: state.selectedTier,
        hipaa_enabled: Boolean(state.settings.hipaa_enabled),
      },
    });
    const isDeny = res.decision === 'deny';
    qs('#policy-result-box').innerHTML = `
      <div class="panel-header">
        <span class="badge ${isDeny ? 'badge-danger' : 'badge-success'}">${isDeny ? 'Blocked' : 'Allowed'}</span>
        <span class="panel-meta">Checked by: ${escapeHtml(res.decider)}</span>
      </div>
      <p style="margin:4px 0 8px;font-weight:500">${escapeHtml(res.reason)}</p>
      <div style="display:flex;flex-direction:column;gap:8px">
        ${res.trace
          .map(
            (s) => `
          <div class="panel-inset" style="border-color:${s.outcome === 'deny' ? 'var(--border-danger)' : 'var(--border-subtle)'}">
            <div class="panel-header">
              <strong>${escapeHtml(s.friendly_name || s.mod)}</strong>
              <span class="badge ${s.outcome === 'deny' ? 'badge-danger' : 'badge-success'}">${s.outcome === 'deny' ? 'Blocked' : s.outcome === 'strip' ? 'Cleaned' : 'Passed'}</span>
            </div>
            <span class="panel-meta">${escapeHtml(s.detail)}</span>
          </div>`,
          )
          .join('')}
      </div>`;
  }

  function renderEaselCharts() {
    const sorted = [...MODEL.MOD_INVENTORY].sort((a, b) => b.hookLines - a.hookLines);
    const totalLoc = sorted.reduce((s, m) => s + m.hookLines, 0);
    const maxLoc = sorted[0].hookLines;
    const volFig = qs('#easel-volume-figure');

    if (state.chartForm === 'columns') {
      const yTicks = [0, 0.5, 1].map((frac) => {
        const y = Math.round(175 - frac * 135);
        return `<line x1="48" y1="${y}" x2="560" y2="${y}" stroke="var(--border-subtle)" stroke-dasharray="3 3" /><text x="42" y="${y + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)">${Math.round((frac * maxLoc) / 1000)}k</text>`;
      }).join('');
      const bars = sorted
        .map((m, i) => {
          const x = 62 + i * 70;
          const h = Math.max(8, Math.round((m.hookLines / maxLoc) * 135));
          const y = 175 - h;
          return `
            <rect tabindex="0" data-tip="${escapeHtml(m.name)}: ${m.hookLines.toLocaleString()} lines (${m.hookFiles} files)" x="${x}" y="${y}" width="42" height="${h}" rx="3" fill="${i === 0 ? 'var(--color-chart-1)' : 'var(--color-chart-3)'}" />
            <text x="${x + 21}" y="${y - 6}" text-anchor="middle" font-size="10" fill="var(--text-primary)">${m.hookLines.toLocaleString()}</text>
            <text x="${x + 21}" y="196" text-anchor="middle" font-size="10" fill="var(--text-secondary)">${escapeHtml(m.name.slice(0, 7))}</text>`;
        })
        .join('');
      volFig.innerHTML = `<svg id="easel-primary-svg" class="chart-svg" viewBox="0 0 580 220" role="img" aria-label="Sorted lines of code per module">${yTicks}<line x1="48" y1="175" x2="560" y2="175" stroke="var(--border-strong)" />${bars}</svg>`;
    } else if (state.chartForm === 'bars') {
      const rows = sorted
        .map((m, i) => {
          const y = 18 + i * 28;
          const w = Math.max(8, Math.round((m.hookLines / maxLoc) * 320));
          return `
            <text x="12" y="${y + 13}" font-size="11" fill="var(--text-secondary)">${escapeHtml(m.name)}</text>
            <rect tabindex="0" data-tip="${escapeHtml(m.name)}: ${m.hookLines.toLocaleString()} lines" x="130" y="${y}" width="${w}" height="18" rx="3" fill="${i === 0 ? 'var(--color-chart-1)' : 'var(--color-chart-3)'}" />
            <text x="${138 + w}" y="${y + 13}" font-size="11" fill="var(--text-primary)">${m.hookLines.toLocaleString()}</text>`;
        })
        .join('');
      volFig.innerHTML = `<svg id="easel-primary-svg" class="chart-svg" viewBox="0 0 580 220" role="img" aria-label="Ranked horizontal bars">${rows}</svg>`;
    } else {
      const byCov = [...MODEL.MOD_INVENTORY].map((m) => ({ ...m, ratio: Math.round((m.testFiles / Math.max(1, m.hookFiles)) * 100) })).sort((a, b) => b.ratio - a.ratio);
      const rows = byCov
        .map((m, i) => {
          const y = 18 + i * 28;
          const w = Math.max(6, Math.round((m.ratio / 100) * 320));
          return `
            <text x="12" y="${y + 13}" font-size="11" fill="var(--text-secondary)">${escapeHtml(m.name)}</text>
            <rect tabindex="0" data-tip="${escapeHtml(m.name)}: ${m.testFiles} tests / ${m.hookFiles} files (${m.ratio}%)" x="130" y="${y}" width="${w}" height="18" rx="3" fill="var(--color-chart-5)" />
            <text x="${138 + w}" y="${y + 13}" font-size="11" fill="var(--text-primary)">${m.ratio}% (${m.testFiles}/${m.hookFiles})</text>`;
        })
        .join('');
      volFig.innerHTML = `<svg id="easel-primary-svg" class="chart-svg" viewBox="0 0 580 220" role="img" aria-label="Test coverage ratio">${rows}</svg>`;
    }

    const maxVal = 80;
    const toPts = (k) => MODEL.TELEMETRY_SERIES.map((pt, i) => `${64 + i * 86},${Math.round(176 - (pt[k] / maxVal) * 140)}`).join(' ');
    const yTicks = [0, 40, 80].map((v) => {
      const y = Math.round(176 - (v / maxVal) * 140);
      return `<line x1="48" y1="${y}" x2="520" y2="${y}" stroke="var(--border-subtle)" stroke-dasharray="3 3" /><text x="42" y="${y + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)">${v}</text>`;
    }).join('');
    const dots = MODEL.TELEMETRY_SERIES.map((pt, i) => {
      const x = 64 + i * 86;
      const y = Math.round(176 - (pt.secChecks / maxVal) * 140);
      return `<circle tabindex="0" data-tip="${pt.label}: Safety checks=${pt.secChecks}, Diff polls=${pt.diffPolls}, Charts=${pt.easelRenders}" cx="${x}" cy="${y}" r="4.5" fill="var(--color-chart-2)" /><text x="${x}" y="198" text-anchor="middle" font-size="10" fill="var(--text-secondary)">${pt.label}</text>`;
    }).join('');
    qs('#easel-series-figure').innerHTML = `<svg class="chart-svg" viewBox="0 0 560 220" role="img" aria-label="Activity over time">${yTicks}<line x1="48" y1="176" x2="520" y2="176" stroke="var(--border-strong)" /><polyline fill="none" stroke="var(--color-chart-2)" stroke-width="2.5" points="${toPts('secChecks')}" /><polyline fill="none" stroke="var(--color-chart-1)" stroke-width="2.5" points="${toPts('diffPolls')}" /><polyline fill="none" stroke="var(--color-chart-3)" stroke-width="2.5" points="${toPts('easelRenders')}" />${dots}</svg>`;

    const colors = ['var(--color-chart-1)', 'var(--color-chart-3)', 'var(--color-chart-2)', 'var(--color-chart-4)', 'var(--color-chart-5)'];
    const slices = [...sorted.slice(0, 4).map((m) => ({ name: m.name, val: m.hookLines })), { name: 'Other (3)', val: sorted.slice(4).reduce((s, m) => s + m.hookLines, 0) }];
    let cx = 16;
    const maxRight = 984;
    const rects = slices
      .map((s, i) => {
        const remain = Math.max(0, maxRight - cx);
        const w = i === slices.length - 1 ? remain : Math.min(remain, Math.max(12, Math.round((s.val / totalLoc) * 968)));
        const r = `<rect tabindex="0" data-tip="${escapeHtml(s.name)}: ${s.val.toLocaleString()} lines (${((s.val / totalLoc) * 100).toFixed(1)}%)" x="${cx}" y="16" width="${w}" height="28" fill="${colors[i]}" />`;
        cx += w;
        return r;
      })
      .join('');
    qs('#easel-share-figure').innerHTML = `<svg class="chart-svg" viewBox="0 0 1000 60" role="img" aria-label="Share of total lines">${rects}</svg>`;
  }

  function renderApiExplorer(filter = '') {
    const q = filter.trim().toLowerCase();
    const nouns = MODEL.ENGINE_NOUNS.filter((n) => !q || n.noun.toLowerCase().includes(q) || n.methods.toLowerCase().includes(q) || n.notes.toLowerCase().includes(q));
    qs('#api-nouns-tbody').innerHTML = nouns
      .map((n) => `<tr class="is-clickable" data-api-noun="${escapeHtml(n.noun)}"><td><strong>${escapeHtml(n.noun)}</strong></td><td><code class="inline-code">${escapeHtml(n.methods)}</code></td><td>${escapeHtml(n.notes)}</td></tr>`)
      .join('');
    if (nouns[0]) { qs('#api-snippet-title').textContent = `${nouns[0].noun} (${nouns[0].source})`; qs('#api-snippet-code').textContent = nouns[0].snippet; }
    const sites = MODEL.RENDER_SITES.filter((s) => !q || s.toLowerCase().includes(q));
    qs('#render-sites-list').innerHTML = sites.map((s) => `<button type="button" class="btn" data-copy-site="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join('');
  }

  function openPalette() {
    const dlg = qs('#palette-dialog');
    dlg.showModal();
    const input = qs('#palette-input');
    input.value = '';
    renderPaletteItems('');
    input.focus();
  }

  function renderPaletteItems(query) {
    const q = query.trim().toLowerCase();
    const actions = [
      { label: 'New Chat', run: () => createThreadFlow() },
      { label: 'Scan Local AI Models (Ollama / LM Studio)', run: () => { renderProvidersDialog(); qs('#providers-dialog').showModal(); discoverLocalModels(); } },
      { label: 'AI Models & API Keys', run: () => { renderProvidersDialog(); qs('#providers-dialog').showModal(); } },
      { label: 'Context, Memory & Summarize Chat', run: () => { renderContextDialog(); qs('#context-dialog').showModal(); } },
      { label: 'System Resources (CPU / RAM / GPU VRAM)', run: () => { renderResourcesDialog(); qs('#resources-dialog').showModal(); } },
      { label: 'File Undo Checkpoints', run: () => openSnapshotsModal() },
      { label: 'Backup & Restore All Data', run: () => qs('#backup-dialog').showModal() },
      { label: 'Switch Theme (Dark / Light)', run: () => qs('#theme-toggle').click() },
      { label: 'Tab: Chat', run: () => setActiveTab('chat') },
      { label: 'Tab: Subagents (Spawn Parallel Workers)', run: () => setActiveTab('subagents') },
      { label: 'Tab: Connections & Tools', run: () => setActiveTab('mcp') },
      { label: 'Tab: Extensions', run: () => setActiveTab('mods') },
      { label: 'Tab: Safety Rules', run: () => setActiveTab('policy') },
      { label: 'Tab: Insights', run: () => setActiveTab('easel') },
      { label: 'Tab: Developer Docs', run: () => setActiveTab('api') },
      { label: 'Save Transcript (.md)', run: () => exportCurrentThread() },
    ].filter((a) => !q || a.label.toLowerCase().includes(q));

    const box = qs('#palette-results');
    box.innerHTML = actions.map((a, i) => `<button type="button" class="btn" data-pal-idx="${i}">${escapeHtml(a.label)}</button>`).join('');
    box.onclick = (e) => {
      const btn = e.target.closest('[data-pal-idx]');
      if (!btn) return;
      qs('#palette-dialog').close();
      actions[Number(btn.dataset.palIdx)].run();
    };
  }

  async function createThreadFlow() {
    const res = await api('/api/threads', { method: 'POST', body: { title: 'New Chat' } });
    state.activeThreadId = res.thread.id;
    await loadThreads(qs('#thread-search').value);
    setActiveTab('chat');
    qs('#composer-input').focus();
  }

  function startClock() {
    const el = qs('#status-clock');
    const pad = (n) => String(n).padStart(2, '0');
    const tick = () => {
      const d = new Date();
      el.textContent = `${d.getUTCFullYear()}.${pad(d.getUTCMonth() + 1)}.${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`;
    };
    tick();
    setInterval(tick, 1000);
  }

  async function init() {
    startClock();
    initSplitter();

    state.settings = await api('/api/settings');
    if (state.settings.theme === 'light') {
      document.documentElement.setAttribute('data-theme', 'light');
      qs('#theme-toggle').setAttribute('aria-pressed', 'true');
    }
    qs('#toggle-hipaa').setAttribute('aria-pressed', String(Boolean(state.settings.hipaa_enabled)));
    qs('#hipaa-label').textContent = state.settings.hipaa_enabled ? 'Strict HIPAA Mode: On' : 'Strict HIPAA Mode: Off';
    qs('#status-conn-label').textContent = window.pywebview ? 'Connected (Desktop)' : 'Connected';

    await loadProviders();
    await Promise.all([loadThreads(), loadMemoryAndShortcuts(), loadWorkspaceFiles(), loadDiff(), loadMcpAndTools(), loadPlugins(), pollResources(), loadSubagents()]);
    setInterval(pollResources, 3000);
    setInterval(loadSubagents, 2500);

    const savedTab = localStorage.getItem('cyber_active_tab');
    if (savedTab && qs(`#panel-${savedTab}`)) setActiveTab(savedTab);

    renderModsView();
    renderPolicyPresets();
    renderEaselCharts();
    renderApiExplorer();
    await evaluateLivePolicy();

    // Neural Core (Always visible!)
    if (window.CYBER_NEURAL_CORE) {
      neuralCore = window.CYBER_NEURAL_CORE.attachNeuralCore({
        canvas: qs('#neural-canvas'),
        statusEl: qs('#neural-status'),
        metricsEl: qs('#neural-metrics'),
        onHubSelect: (hub) => { if (hub?.tab) setActiveTab(hub.tab); },
      });
      qs('#neural-hub-buttons').innerHTML = neuralCore.hubs
        .map((h) => `<button type="button" class="btn" data-hub-id="${escapeHtml(h.id)}" data-hub-tab="${escapeHtml(h.tab)}">${escapeHtml(h.label)}</button>`)
        .join('');
      qs('#neural-hub-buttons').addEventListener('click', (e) => {
        const b = e.target.closest('[data-hub-id]');
        if (!b) return;
        neuralCore.selectHub(b.dataset.hubId);
        neuralCore.runThoughtCycle(b.dataset.hubId);
        setActiveTab(b.dataset.hubTab);
      });
      qs('#pulse-neural').addEventListener('click', () => neuralCore.runThoughtCycle('nexus'));
      qs('#neural-pause-btn').addEventListener('click', (e) => {
        const next = e.currentTarget.getAttribute('aria-pressed') !== 'true';
        e.currentTarget.setAttribute('aria-pressed', String(next));
        e.currentTarget.textContent = next ? 'Resume' : 'Pause';
        neuralCore.setPaused(next);
      });
    }

    // Tabs + keyboard arrows
    qsa('[role="tab"][data-tab]').forEach((b) => b.addEventListener('click', () => setActiveTab(b.dataset.tab)));
    qs('.nav-tabs').addEventListener('keydown', (e) => {
      const tabs = qsa('[role="tab"][data-tab]');
      const idx = tabs.indexOf(document.activeElement);
      if (idx === -1) return;
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault();
        const next = tabs[(idx + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
        setActiveTab(next.dataset.tab);
        next.focus();
      }
    });

    // Rail & Theme toggles (desktop collapse + narrow-window slide-over drawers)
    qs('#toggle-left-rail').addEventListener('click', () => {
      if (isNarrow()) {
        const body = qs('#app-body');
        const next = !body.classList.contains('mobile-left-open');
        closeMobileDrawers();
        if (next) body.classList.add('mobile-left-open');
        applyRailVisibility();
      } else {
        state.leftOpen = !state.leftOpen;
        applyRailVisibility();
      }
    });
    qs('#toggle-right-rail').addEventListener('click', () => {
      if (isNarrow()) {
        const body = qs('#app-body');
        const next = !body.classList.contains('mobile-right-open');
        closeMobileDrawers();
        if (next) body.classList.add('mobile-right-open');
        applyRailVisibility();
      } else {
        state.rightOpen = !state.rightOpen;
        applyRailVisibility();
      }
    });
    qs('#drawer-backdrop').addEventListener('click', () => { closeMobileDrawers(); applyRailVisibility(); });
    window.addEventListener('resize', applyRailVisibility);

    // Backup & Restore All Data
    qs('#close-backup-dialog').addEventListener('click', () => qs('#backup-dialog').close());
    qs('#export-backup-safe-btn').addEventListener('click', async () => {
      const data = await api('/api/backup/export?include_keys=false');
      await saveTextDownload('cyber-code-backup.json', JSON.stringify(data, null, 2), 'application/json');
    });
    qs('#export-backup-full-btn').addEventListener('click', async () => {
      const data = await api('/api/backup/export?include_keys=true');
      await saveTextDownload('cyber-code-backup-full.json', JSON.stringify(data, null, 2), 'application/json');
    });
    qs('#import-backup-btn').addEventListener('click', () => qs('#import-backup-input').click());
    qs('#import-backup-input').addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        const res = await api('/api/backup/import', { method: 'POST', body: parsed });
        qs('#backup-status-text').textContent = `Restored ${res.imported.threads} chats, ${res.imported.messages} messages, ${res.imported.providers} providers, ${res.imported.mcp_servers} connections.`;
        await Promise.all([loadProviders(), loadThreads(), loadMemoryAndShortcuts(), loadMcpAndTools()]);
        showToast('Backup restored cleanly!');
      } catch (err) {
        qs('#backup-status-text').textContent = `Restore failed: ${err.message}`;
      }
      e.target.value = '';
    });

    // Drag-and-Drop + File Attach + Screenshot Paste
    qs('#attach-file-btn').addEventListener('click', () => qs('#composer-file-input').click());
    qs('#composer-file-input').addEventListener('change', async (e) => {
      if (e.target.files?.length) await ingestBrowserFiles(e.target.files);
      e.target.value = '';
    });
    const chatStage = qs('#chat-stage');
    const dropOverlay = qs('#drop-overlay');
    let dragDepth = 0;
    chatStage.addEventListener('dragenter', (e) => { e.preventDefault(); dragDepth += 1; dropOverlay.hidden = false; });
    chatStage.addEventListener('dragover', (e) => { e.preventDefault(); });
    chatStage.addEventListener('dragleave', () => { dragDepth = Math.max(0, dragDepth - 1); if (dragDepth === 0) dropOverlay.hidden = true; });
    chatStage.addEventListener('drop', async (e) => {
      e.preventDefault();
      dragDepth = 0;
      dropOverlay.hidden = true;
      if (e.dataTransfer?.files?.length) await ingestBrowserFiles(e.dataTransfer.files);
    });
    qs('#composer-input').addEventListener('paste', async (e) => {
      const items = [...(e.clipboardData?.items || [])];
      const imgs = items.filter((i) => i.type.startsWith('image/')).map((i) => i.getAsFile()).filter(Boolean);
      if (imgs.length) {
        e.preventDefault();
        await ingestBrowserFiles(imgs);
      }
    });

    qs('#theme-toggle').addEventListener('click', async () => {
      const next = document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', next);
      qs('#theme-toggle').setAttribute('aria-pressed', String(next === 'light'));
      if (neuralCore) neuralCore.refreshTokens();
      await api('/api/settings', { method: 'PATCH', body: { theme: next } });
    });

    // Workspace picker
    qs('#pick-workspace').addEventListener('click', async () => {
      let folder = '';
      if (window.pywebview?.api?.pick_folder) folder = await window.pywebview.api.pick_folder();
      else folder = (await askInputModal({ title: 'Choose Project Folder', label: 'Folder Path', value: state.settings.active_workspace || '', confirmText: 'Open Folder' })) || '';
      if (!folder) return;
      state.settings = await api('/api/settings', { method: 'PATCH', body: { active_workspace: folder } });
      await Promise.all([loadWorkspaceFiles(), loadDiff(), loadPlugins(), pollResources()]);
      showToast(`Switched project folder to ${folder}`);
    });

    // Resources modal
    qs('#open-resources-btn').addEventListener('click', () => { renderResourcesDialog(); qs('#resources-dialog').showModal(); });
    qs('#close-resources-dialog').addEventListener('click', () => qs('#resources-dialog').close());

    // Context & Memory modal
    const openCtxDlg = () => { renderContextDialog(); qs('#context-dialog').showModal(); };
    qs('#context-meter-btn').addEventListener('click', openCtxDlg);
    qs('#open-memory-btn').addEventListener('click', openCtxDlg);
    qs('#close-context-dialog').addEventListener('click', () => qs('#context-dialog').close());
    qs('#auto-detect-ctx-btn').addEventListener('click', async () => {
      const thread = state.threads.find((t) => t.id === state.activeThreadId);
      const pid = thread?.provider_id || state.settings.active_provider_id;
      const mdl = thread?.model || state.settings.active_model;
      try {
        const det = await api(`/api/providers/${encodeURIComponent(pid)}/context-limit?model=${encodeURIComponent(mdl)}`);
        if (state.activeThreadId) await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}`, { method: 'PATCH', body: { context_limit: det.context_limit } });
        await api('/api/settings', { method: 'PATCH', body: { context_limit: det.context_limit } });
        await refreshContextMeter();
        showToast(`Detected context limit: ${fmtTokens(det.context_limit)} (${det.source})`);
      } catch (err) {
        showToast(`Auto-detect failed: ${err.message}`);
      }
    });
    qs('#apply-custom-ctx-btn').addEventListener('click', async () => {
      const val = Number(qs('#custom-ctx-input').value);
      if (!val || val < 2048) { showToast('Enter a number >= 2048.'); return; }
      if (state.activeThreadId) await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}`, { method: 'PATCH', body: { context_limit: val } });
      await api('/api/settings', { method: 'PATCH', body: { context_limit: val } });
      await refreshContextMeter();
      showToast(`Context limit set to ${fmtTokens(val)} tokens.`);
    });

    // Subagents Tab & Spawner
    qs('#open-subagents-pill').addEventListener('click', () => { setActiveTab('subagents'); loadSubagents(); });
    qs('#refresh-subagents-btn').addEventListener('click', loadSubagents);
    qs('#subagent-role-presets').addEventListener('click', (e) => {
      const b = e.target.closest('[data-sub-preset]');
      if (!b) return;
      const [role, task] = b.dataset.subPreset.split('|');
      qs('#subagent-role-input').value = role;
      qs('#subagent-task-input').value = task;
    });
    qs('#spawn-subagent-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const role = qs('#subagent-role-input').value.trim();
      const task = qs('#subagent-task-input').value.trim();
      const model = qs('#subagent-model-input').value.trim() || undefined;
      if (!task) return;
      await api('/api/subagents', { method: 'POST', body: { thread_id: state.activeThreadId || '', role, task, model } });
      qs('#subagent-task-input').value = '';
      showToast(`Spawned subagent: ${role}`);
      await loadSubagents();
    });
    qs('#subagents-list').addEventListener('click', async (e) => {
      const can = e.target.closest('[data-sub-cancel]');
      if (can) { await api(`/api/subagents/${encodeURIComponent(can.dataset.subCancel)}/cancel`, { method: 'POST' }); await loadSubagents(); return; }
      const del = e.target.closest('[data-sub-del]');
      if (del) { await api(`/api/subagents/${encodeURIComponent(del.dataset.subDel)}`, { method: 'DELETE' }); await loadSubagents(); return; }
      const snd = e.target.closest('[data-sub-send]');
      if (snd) {
        const data = await api(`/api/subagents?thread_id=${encodeURIComponent(state.activeThreadId || '')}`);
        const sub = (data.subagents || []).find((x) => x.id === snd.dataset.subSend);
        if (sub) {
          setActiveTab('chat');
          qs('#composer-input').value = `Subagent report (${sub.role}):\n\n${sub.output}`;
          qs('#composer-input').focus();
        }
      }
    });
    qsa('[data-set-ctx]').forEach((b) =>
      b.addEventListener('click', async () => {
        const limit = Number(b.dataset.setCtx);
        if (state.activeThreadId) await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}`, { method: 'PATCH', body: { context_limit: limit } });
        await api('/api/settings', { method: 'PATCH', body: { context_limit: limit } });
        await refreshContextMeter();
        showToast(`Context limit set to ${fmtTokens(limit)} tokens.`);
      }),
    );
    const runCompact = async () => {
      if (!state.activeThreadId) return;
      showToast('Summarizing older messages...');
      try {
        await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/compact`, { method: 'POST' });
        await refreshContextMeter();
        showToast('Older messages summarized! Context window freed.');
      } catch (err) {
        showToast(`Could not summarize: ${err.message}`);
      }
    };
    qs('#compact-now-btn').addEventListener('click', runCompact);
    qs('#compact-chat-quick-btn').addEventListener('click', runCompact);
    qs('#toggle-memory-enabled').addEventListener('click', (e) => {
      const next = e.currentTarget.getAttribute('aria-pressed') !== 'true';
      e.currentTarget.setAttribute('aria-pressed', String(next));
      e.currentTarget.textContent = next ? 'Memory: On' : 'Memory: Off';
    });
    qs('#save-memory-btn').addEventListener('click', async () => {
      const enabled = qs('#toggle-memory-enabled').getAttribute('aria-pressed') === 'true';
      state.memory = await api('/api/memory', { method: 'PUT', body: { scope: 'global', content: qs('#memory-textarea').value, enabled } });
      await refreshContextMeter();
      showToast('Project memory saved.');
    });

    // Prompt shortcuts + Paste button
    qs('#paste-clipboard-btn').addEventListener('click', async () => {
      let clip = '';
      try {
        if (window.pywebview?.api?.read_clipboard) clip = await window.pywebview.api.read_clipboard();
        else if (navigator.clipboard?.readText) clip = await navigator.clipboard.readText();
      } catch { /* ignore */ }
      if (clip) {
        const inp = qs('#composer-input');
        inp.value += clip;
        inp.focus();
        scanDraftForSecrets(inp.value);
      } else {
        showToast('Clipboard is empty or unavailable.');
      }
    });
    qs('#add-shortcut-btn').addEventListener('click', async () => {
      const draft = qs('#composer-input').value.trim();
      const label = await askInputModal({ title: 'Save Prompt Shortcut', label: 'Short button label (e.g. Fix Bug)', placeholder: 'Fix Bug', confirmText: 'Next' });
      if (!label || !label.trim()) return;
      const prompt = draft || (await askInputModal({ title: 'Prompt Text', label: `Prompt for "${label.trim()}"`, multiline: true, confirmText: 'Save Shortcut' }));
      if (!prompt || !prompt.trim()) return;
      await api('/api/shortcuts', { method: 'POST', body: { label: label.trim(), prompt: prompt.trim() } });
      await loadMemoryAndShortcuts();
      showToast(`Saved prompt shortcut "${label.trim()}"`);
    });
    qs('#prompt-shortcuts-bar').addEventListener('click', async (e) => {
      const use = e.target.closest('[data-use-shortcut]');
      if (use) {
        const sc = state.shortcuts.find((x) => x.id === use.dataset.useShortcut);
        if (sc) { qs('#composer-input').value = sc.prompt; qs('#composer-input').focus(); }
        return;
      }
      const del = e.target.closest('[data-del-shortcut]');
      if (del) {
        await api(`/api/shortcuts/${encodeURIComponent(del.dataset.delShortcut)}`, { method: 'DELETE' });
        await loadMemoryAndShortcuts();
      }
    });

    // Secret Redaction 1-click Mask
    qs('#mask-secrets-btn').addEventListener('click', () => {
      if (state.lastSecretScan?.redacted) {
        qs('#composer-input').value = state.lastSecretScan.redacted;
        qs('#secret-banner').hidden = true;
        showToast('Secrets masked safely in your draft.');
      }
    });

    // Jump to latest scroll detector
    const transcriptEl = qs('#chat-transcript');
    const jumpBtn = qs('#jump-latest-btn');
    transcriptEl.addEventListener('scroll', () => {
      const dist = transcriptEl.scrollHeight - transcriptEl.scrollTop - transcriptEl.clientHeight;
      jumpBtn.hidden = dist < 160;
    });
    jumpBtn.addEventListener('click', () => {
      transcriptEl.scrollTop = transcriptEl.scrollHeight;
      jumpBtn.hidden = true;
    });

    // Thread sidebar
    qs('#new-thread-btn').addEventListener('click', createThreadFlow);
    qs('#thread-search').addEventListener('input', (e) => loadThreads(e.target.value));
    qs('#thread-list').addEventListener('click', async (e) => {
      const sel = e.target.closest('[data-thread-id]');
      if (sel) { state.activeThreadId = sel.dataset.threadId; renderThreads(); await loadMessages(state.activeThreadId); return; }
      const pin = e.target.closest('[data-pin-thread]');
      if (pin) {
        const t = state.threads.find((x) => x.id === pin.dataset.pinThread);
        if (t) { await api(`/api/threads/${encodeURIComponent(t.id)}`, { method: 'PATCH', body: { pinned: !t.pinned } }); await loadThreads(qs('#thread-search').value); }
        return;
      }
      const ren = e.target.closest('[data-rename-thread]');
      if (ren) {
        const t = state.threads.find((x) => x.id === ren.dataset.renameThread);
        const name = await askInputModal({ title: 'Rename Chat', label: 'Chat Title', value: t?.title || '', confirmText: 'Rename' });
        if (name && name.trim()) { await api(`/api/threads/${encodeURIComponent(t.id)}`, { method: 'PATCH', body: { title: name.trim() } }); await loadThreads(qs('#thread-search').value); }
        return;
      }
      const del = e.target.closest('[data-del-thread]');
      if (del) { await api(`/api/threads/${encodeURIComponent(del.dataset.delThread)}`, { method: 'DELETE' }); await loadThreads(qs('#thread-search').value); }
    });

    // Files sidebar
    qs('#refresh-files-btn').addEventListener('click', loadWorkspaceFiles);
    qs('#file-search').addEventListener('input', renderFileList);
    qs('#file-list').addEventListener('click', (e) => {
      const b = e.target.closest('[data-attach-file]');
      if (!b) return;
      const p = b.dataset.attachFile;
      if (!state.attachedFiles.includes(p)) { state.attachedFiles.push(p); renderAttachedFiles(); }
      setActiveTab('chat');
      qs('#composer-input').focus();
    });
    qs('#attached-files-bar').addEventListener('click', (e) => {
      const b = e.target.closest('[data-remove-file]');
      if (b) { state.attachedFiles = state.attachedFiles.filter((x) => x !== b.dataset.removeFile); renderAttachedFiles(); return; }
      const m = e.target.closest('[data-remove-media]');
      if (m) { state.attachedMedia.splice(Number(m.dataset.removeMedia), 1); renderAttachedFiles(); }
    });

    // Composer, Slash Autocomplete, Secret Shield, History, Abort
    const input = qs('#composer-input');
    const slashPopup = qs('#slash-popup');
    input.addEventListener('input', () => {
      const val = input.value;
      clearTimeout(secretTimer);
      secretTimer = setTimeout(() => scanDraftForSecrets(val), 280);
      if (val.startsWith('/') && !val.includes(' ')) {
        const matches = SLASH_COMMANDS.filter((s) => s.cmd.startsWith(val.toLowerCase()));
        if (matches.length) {
          slashPopup.innerHTML = matches.map((m) => `<button type="button" class="slash-item" data-pick-slash="${m.cmd}"><span>${m.cmd}</span><span class="panel-meta">${escapeHtml(m.desc)}</span></button>`).join('');
          slashPopup.hidden = false;
          return;
        }
      }
      slashPopup.hidden = true;
    });
    slashPopup.addEventListener('click', (e) => {
      const b = e.target.closest('[data-pick-slash]');
      if (!b) return;
      input.value = b.dataset.pickSlash;
      slashPopup.hidden = true;
      input.focus();
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        slashPopup.hidden = true;
        const v = input.value;
        input.value = '';
        sendChat(v);
      } else if (e.key === 'ArrowUp' && !input.value.includes('\n') && state.cmdHistory.length) {
        e.preventDefault();
        state.historyIdx = state.historyIdx === -1 ? state.cmdHistory.length - 1 : Math.max(0, state.historyIdx - 1);
        input.value = state.cmdHistory[state.historyIdx];
      } else if (e.key === 'ArrowDown' && state.historyIdx !== -1) {
        e.preventDefault();
        state.historyIdx += 1;
        input.value = state.historyIdx >= state.cmdHistory.length ? '' : state.cmdHistory[state.historyIdx];
        if (state.historyIdx >= state.cmdHistory.length) state.historyIdx = -1;
      } else if (e.key === 'Escape') {
        slashPopup.hidden = true;
        if (state.streaming) abortActiveStream();
      }
    });
    qs('#composer-form').addEventListener('submit', (e) => {
      e.preventDefault();
      slashPopup.hidden = true;
      const v = input.value;
      input.value = '';
      sendChat(v);
    });
    qs('#abort-stream-btn').addEventListener('click', abortActiveStream);
    qs('#clear-thread-btn').addEventListener('click', clearCurrentThread);
    qs('#export-thread-btn').addEventListener('click', exportCurrentThread);

    // Chat Transcript Click Handlers (Starter Cards, Code Copy/Save/Preview, Per-Message Actions)
    transcriptEl.addEventListener('click', async (e) => {
      const sp = e.target.closest('[data-starter-prompt]');
      if (sp) { sendChat(sp.dataset.starterPrompt); return; }
      const sa = e.target.closest('[data-starter-action]');
      if (sa) {
        if (sa.dataset.starterAction === 'providers') { renderProvidersDialog(); qs('#providers-dialog').showModal(); discoverLocalModels(); }
        else if (sa.dataset.starterAction === 'mcp') setActiveTab('mcp');
        return;
      }
      const pv = e.target.closest('[data-preview-code]');
      if (pv) {
        qs('#preview-iframe').srcdoc = decodeURIComponent(pv.dataset.previewCode);
        qs('#preview-dialog').showModal();
        return;
      }
      const cp = e.target.closest('[data-copy-code]');
      if (cp) { await copyToClipboard(decodeURIComponent(cp.dataset.copyCode)); showToast('Copied code to clipboard.'); return; }
      const ap = e.target.closest('[data-apply-code]');
      if (ap) {
        const rel = await askInputModal({ title: 'Save Code to Project File', label: 'Relative File Path', placeholder: 'src/snippet.py', confirmText: 'Save File' });
        if (!rel || !rel.trim()) return;
        try {
          await api('/api/workspace/file', { method: 'POST', body: { path: rel.trim(), content: decodeURIComponent(ap.dataset.applyCode) } });
          showToast(`Saved ${rel.trim()} (backup checkpoint created)`);
          await Promise.all([loadWorkspaceFiles(), loadDiff()]);
        } catch (err) { showToast(`Save failed: ${err.message}`); }
        return;
      }

      // Per-message actions
      const mCopy = e.target.closest('[data-msg-copy]');
      if (mCopy) {
        const msg = state.messages.find((x) => x.id === mCopy.dataset.msgCopy);
        if (msg) { await copyToClipboard(msg.content); showToast('Copied message.'); }
        return;
      }
      const mSave = e.target.closest('[data-msg-save]');
      if (mSave) {
        const msg = state.messages.find((x) => x.id === mSave.dataset.msgSave);
        if (msg) await saveTextDownload('message.md', msg.content, 'text/markdown');
        return;
      }
      const mEdit = e.target.closest('[data-msg-edit]');
      if (mEdit) {
        const msg = state.messages.find((x) => x.id === mEdit.dataset.msgEdit);
        if (!msg) return;
        const edited = await askInputModal({ title: 'Edit Message', label: 'Message Content', value: msg.content, multiline: true, confirmText: 'Save Edit' });
        if (edited !== null && edited.trim()) {
          await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/messages/${encodeURIComponent(msg.id)}`, { method: 'PATCH', body: { content: edited } });
          await loadMessages(state.activeThreadId);
        }
        return;
      }
      const mRegen = e.target.closest('[data-msg-regen]');
      if (mRegen) {
        await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/messages/${encodeURIComponent(mRegen.dataset.msgRegen)}`, { method: 'DELETE' });
        await loadMessages(state.activeThreadId);
        await sendChat('', { regenerate: true });
        return;
      }
      const mFork = e.target.closest('[data-msg-fork]');
      if (mFork) {
        const res = await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/fork`, { method: 'POST', body: { up_to_message_id: mFork.dataset.msgFork } });
        state.activeThreadId = res.thread.id;
        await loadThreads(qs('#thread-search').value);
        showToast(`Created branched chat: ${res.thread.title}`);
        return;
      }
      const mCtx = e.target.closest('[data-msg-ctx]');
      if (mCtx) {
        const msg = state.messages.find((x) => x.id === mCtx.dataset.msgCtx);
        if (msg) {
          await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/messages/${encodeURIComponent(msg.id)}`, { method: 'PATCH', body: { excluded: !msg.excluded } });
          await loadMessages(state.activeThreadId);
        }
        return;
      }
      const mDel = e.target.closest('[data-msg-del]');
      if (mDel) {
        await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}/messages/${encodeURIComponent(mDel.dataset.msgDel)}`, { method: 'DELETE' });
        await loadMessages(state.activeThreadId);
      }
    });

    qs('#close-preview-dialog').addEventListener('click', () => qs('#preview-dialog').close());

    // Diff & File Checkpoints
    qs('#open-snapshots-btn').addEventListener('click', openSnapshotsModal);
    qs('#close-snapshots-dialog').addEventListener('click', () => qs('#snapshots-dialog').close());
    qs('#snapshots-list').addEventListener('click', async (e) => {
      const b = e.target.closest('[data-restore-snap]');
      if (!b) return;
      try {
        const res = await api(`/api/snapshots/${encodeURIComponent(b.dataset.restoreSnap)}/restore`, { method: 'POST' });
        showToast(`Restored ${res.path}!`);
        qs('#snapshots-dialog').close();
        await Promise.all([loadWorkspaceFiles(), loadDiff()]);
      } catch (err) { showToast(`Restore failed: ${err.message}`); }
    });
    qs('#refresh-diff-btn').addEventListener('click', loadDiff);
    qs('#diff-file-tabs').addEventListener('click', (e) => {
      const b = e.target.closest('[data-hunk-id]');
      if (!b) return;
      state.activeHunkId = b.dataset.hunkId;
      renderDiffPane();
    });
    qs('#ask-hunk-btn').addEventListener('click', () => {
      const hunks = state.diffData.hunks?.length ? state.diffData.hunks : MODEL.SAMPLE_DIFF_HUNKS;
      const active = hunks.find((h) => h.id === state.activeHunkId) || hunks[0];
      setActiveTab('chat');
      qs('#composer-input').value = `Review these changes in ${active.path}:\n\`\`\`diff\n${active.lines.map((l) => l.text).join('\n')}\n\`\`\``;
      qs('#composer-input').focus();
    });
    qs('#stage-file-btn').addEventListener('click', async () => {
      const active = state.diffData.hunks.find((h) => h.id === state.activeHunkId);
      if (!active) return;
      const res = await api('/api/workspace/diff/stage', { method: 'POST', body: { path: active.path } });
      showToast(res.ok ? `Staged ${active.path}` : `Stage failed: ${res.stderr}`);
      await loadDiff();
    });

    // Providers modal + 1-Click Auto-Discovery
    qs('#open-providers').addEventListener('click', () => { renderProvidersDialog(); qs('#providers-dialog').showModal(); });
    qs('#close-providers-dialog').addEventListener('click', () => qs('#providers-dialog').close());
    qs('#discover-local-btn').addEventListener('click', discoverLocalModels);
    qs('#discovered-local-box').addEventListener('click', async (e) => {
      const b = e.target.closest('[data-quick-local-id]');
      if (!b) return;
      const pid = b.dataset.quickLocalId;
      const mdl = b.dataset.quickLocalModel;
      await api(`/api/providers/${encodeURIComponent(pid)}`, {
        method: 'PATCH',
        body: { name: b.dataset.quickLocalName, kind: b.dataset.quickLocalKind, base_url: b.dataset.quickLocalUrl, default_model: mdl, is_local: true },
      });
      await api('/api/settings', { method: 'PATCH', body: { active_provider_id: pid, active_model: mdl } });
      if (state.activeThreadId) await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}`, { method: 'PATCH', body: { provider_id: pid, model: mdl } });
      await loadProviders();
      await loadThreads(qs('#thread-search').value);
      qs('#providers-dialog').close();
      showToast(`Connected to local model: ${mdl}`);
    });
    qs('#providers-list').addEventListener('click', async (e) => {
      const saveBtn = e.target.closest('[data-save-provider]');
      if (saveBtn) {
        const pid = saveBtn.dataset.saveProvider;
        const p = state.providers.find((x) => x.id === pid);
        await api(`/api/providers/${encodeURIComponent(pid)}`, {
          method: 'PATCH',
          body: { ...p, base_url: qs(`[data-p-url="${pid}"]`).value.trim(), default_model: qs(`[data-p-model="${pid}"]`).value.trim(), api_key: qs(`[data-p-key="${pid}"]`).value.trim() },
        });
        await loadProviders();
        qs(`#p-status-${pid}`).textContent = 'Saved.';
        return;
      }
      const useBtn = e.target.closest('[data-use-provider]');
      if (useBtn) {
        const pid = useBtn.dataset.useProvider;
        const mdl = qs(`[data-p-model="${pid}"]`).value.trim();
        await api('/api/settings', { method: 'PATCH', body: { active_provider_id: pid, active_model: mdl } });
        if (state.activeThreadId) await api(`/api/threads/${encodeURIComponent(state.activeThreadId)}`, { method: 'PATCH', body: { provider_id: pid, model: mdl } });
        await loadThreads(qs('#thread-search').value);
        renderProvidersDialog();
        showToast(`Switched active model to ${mdl}`);
        return;
      }
      const testBtn = e.target.closest('[data-test-provider]');
      if (testBtn) {
        const pid = testBtn.dataset.testProvider;
        const st = qs(`#p-status-${pid}`);
        st.textContent = 'Testing connection...';
        const res = await api(`/api/providers/${encodeURIComponent(pid)}/test`, { method: 'POST' });
        st.textContent = res.ok ? `Connected! Models: ${(res.models || []).slice(0, 6).join(', ') || 'ready'}` : `Could not connect: ${res.error}`;
      }
    });
    qs('#custom-provider-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await api('/api/providers', {
        method: 'POST',
        body: {
          name: qs('#cp-name').value.trim(),
          kind: 'custom',
          base_url: qs('#cp-url').value.trim(),
          default_model: qs('#cp-model').value.trim(),
          api_key: qs('#cp-key').value.trim(),
          is_local: qs('#cp-url').value.includes('127.0.0.1') || qs('#cp-url').value.includes('localhost'),
        },
      });
      e.target.reset();
      await loadProviders();
      showToast('Added custom AI provider.');
    });

    // MCP & Tools
    bindListbox('#mcp-transport-trigger', '#mcp-transport-menu', '#mcp-transport-val', (val) => {
      state.mcpTransport = val;
      qs('#mcp-command').hidden = val === 'http';
      qs('#mcp-args').hidden = val === 'http';
      qs('#mcp-url').hidden = val !== 'http';
    });
    qs('#add-mcp-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await api('/api/mcp/servers', {
        method: 'POST',
        body: {
          name: qs('#mcp-name').value.trim(),
          transport: state.mcpTransport,
          command: qs('#mcp-command').value.trim(),
          args: qs('#mcp-args').value.trim() ? qs('#mcp-args').value.trim().split(/\s+/) : [],
          url: qs('#mcp-url').value.trim(),
        },
      });
      e.target.reset();
      await loadMcpAndTools();
      showToast('Saved connection.');
    });
    qs('#refresh-mcp-btn').addEventListener('click', loadMcpAndTools);
    qs('#mcp-servers-list').addEventListener('click', async (e) => {
      const tog = e.target.closest('[data-mcp-toggle]');
      if (tog) {
        const sid = tog.dataset.mcpToggle;
        const srv = state.mcpServers.find((x) => x.id === sid);
        const ep = srv?.runtime?.connected ? 'disconnect' : 'connect';
        try {
          await api(`/api/mcp/servers/${encodeURIComponent(sid)}/${ep}`, { method: 'POST' });
          showToast(ep === 'connect' ? `Connected: ${srv.name}` : `Disconnected: ${srv.name}`);
        } catch (err) { showToast(`Connection error: ${err.message}`); }
        await loadMcpAndTools();
        return;
      }
      const del = e.target.closest('[data-mcp-del]');
      if (del) { await api(`/api/mcp/servers/${encodeURIComponent(del.dataset.mcpDel)}`, { method: 'DELETE' }); await loadMcpAndTools(); }
    });
    qs('#builtin-tools-chips').addEventListener('click', (e) => {
      const b = e.target.closest('[data-pick-tool]');
      if (!b) return;
      qs('#tool-run-name').value = b.dataset.pickTool;
      const defaults = { list_files: '{"limit": 30}', read_file: '{"path": "package.json"}', search_files: '{"query": "Cyber-Code"}', git_diff: '{}', run_command: '{"command": "Get-Location"}' };
      qs('#tool-run-args').value = defaults[b.dataset.pickTool] || '{}';
    });
    qs('#run-tool-btn').addEventListener('click', async () => {
      const name = qs('#tool-run-name').value.trim();
      let args = {};
      try { args = JSON.parse(qs('#tool-run-args').value || '{}'); } catch { qs('#tool-run-output').textContent = 'Invalid JSON options.'; return; }
      const res = await api('/api/tools/run', { method: 'POST', body: { name, arguments: args } });
      qs('#tool-run-output').textContent = JSON.stringify(res, null, 2);
    });

    // Extensions & Safety Rules & Insights & Docs
    qs('#rescan-plugins-btn').addEventListener('click', loadPlugins);
    qs('#discovered-plugins-grid').addEventListener('click', async (e) => {
      const imp = e.target.closest('[data-import-mcp]');
      if (!imp || !state.pluginsData) return;
      const spec = state.pluginsData.discovered_mcp[Number(imp.dataset.importMcp)];
      if (!spec) return;
      await api('/api/mcp/servers', { method: 'POST', body: spec });
      await loadMcpAndTools();
      showToast(`Imported connection: ${spec.name}`);
    });
    qs('#tier-chain').addEventListener('click', (e) => { const b = e.target.closest('[data-tier-filter]'); if (b) { state.tierFilter = b.dataset.tierFilter; renderModsView(); } });
    qsa('#mods-table [data-sort]').forEach((b) => b.addEventListener('click', () => { const k = b.dataset.sort; state.sortDir = state.sortKey === k && state.sortDir === 'desc' ? 'asc' : 'desc'; state.sortKey = k; renderModsView(); }));
    qs('#mods-tbody').addEventListener('click', (e) => {
      const tr = e.target.closest('[data-mod-id]');
      if (!tr) return;
      const mod = MODEL.MOD_INVENTORY.find((m) => m.id === tr.dataset.modId);
      if (!mod) return;
      qs('#mod-dialog-title').textContent = `${mod.name} (${mod.seat})`;
      qs('#mod-dialog-body').innerHTML = `<p>${escapeHtml(mod.summary)}</p><p class="panel-meta">${mod.hookFiles} files | ${mod.testFiles} tests | ${mod.hookLines.toLocaleString()} lines of code</p><div class="chip-row">${mod.hooks.map((h) => `<span class="badge badge-accent">${escapeHtml(h)}</span>`).join('')}</div>`;
      qs('#mod-dialog').showModal();
    });
    qs('#close-mod-dialog').addEventListener('click', () => qs('#mod-dialog').close());

    bindListbox('#tier-trigger', '#tier-menu', '#tier-value', (val) => { state.selectedTier = val; evaluateLivePolicy(); });
    qs('#toggle-hipaa').addEventListener('click', async () => {
      const next = !state.settings.hipaa_enabled;
      state.settings = await api('/api/settings', { method: 'PATCH', body: { hipaa_enabled: next } });
      qs('#toggle-hipaa').setAttribute('aria-pressed', String(next));
      qs('#hipaa-label').textContent = next ? 'Strict HIPAA Mode: On' : 'Strict HIPAA Mode: Off';
      evaluateLivePolicy();
    });
    qs('#policy-preset-chips').addEventListener('click', (e) => {
      const b = e.target.closest('[data-policy-preset]');
      if (!b) return;
      const p = MODEL.POLICY_PRESETS.find((x) => x.id === b.dataset.policyPreset);
      if (!p) return;
      qs('#policy-event-input').value = p.event;
      qs('#policy-tool-input').value = p.tool;
      qs('#policy-payload-input').value = p.payload;
      evaluateLivePolicy();
    });
    qs('#run-policy-sim').addEventListener('click', () => { evaluateLivePolicy(); if (neuralCore) neuralCore.runThoughtCycle('sec'); });

    bindListbox('#chart-form-trigger', '#chart-form-menu', '#chart-form-value', (val) => { state.chartForm = val; renderEaselCharts(); });
    qs('#panel-easel').addEventListener('mouseover', (e) => { const tip = e.target.closest('[data-tip]')?.dataset.tip; if (tip) qs('#chart-readout').textContent = tip; });
    qs('#panel-easel').addEventListener('focusin', (e) => { const tip = e.target.closest('[data-tip]')?.dataset.tip; if (tip) qs('#chart-readout').textContent = tip; });
    qs('#export-svg-btn').addEventListener('click', () => saveTextDownload('cyber-code-chart.svg', qs('#easel-primary-svg')?.outerHTML || '', 'image/svg+xml'));
    qs('#export-csv-btn').addEventListener('click', () => {
      const rows = ['module,layer,files,tests,lines', ...MODEL.MOD_INVENTORY.map((m) => `${m.name},"${m.seat}",${m.hookFiles},${m.testFiles},${m.hookLines}`)];
      saveTextDownload('cyber-code-insights.csv', rows.join('\n'), 'text/csv');
    });

    qs('#api-filter').addEventListener('input', (e) => renderApiExplorer(e.target.value));
    qs('#api-nouns-tbody').addEventListener('click', (e) => {
      const tr = e.target.closest('[data-api-noun]');
      if (!tr) return;
      const obj = MODEL.ENGINE_NOUNS.find((n) => n.noun === tr.dataset.apiNoun);
      if (obj) { qs('#api-snippet-title').textContent = `${obj.noun} (${obj.source})`; qs('#api-snippet-code').textContent = obj.snippet; }
    });
    qs('#copy-api-snippet').addEventListener('click', async () => { await copyToClipboard(qs('#api-snippet-code').textContent); showToast('Copied code snippet.'); });
    qs('#render-sites-list').addEventListener('click', async (e) => { const b = e.target.closest('[data-copy-site]'); if (b) { await copyToClipboard(b.dataset.copySite); showToast(`Copied slot: ${b.dataset.copySite}`); } });

    qs('#open-palette').addEventListener('click', openPalette);
    qs('#close-palette-dialog').addEventListener('click', () => qs('#palette-dialog').close());
    qs('#palette-input').addEventListener('input', (e) => renderPaletteItems(e.target.value));

    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); }
      else if (e.key === '?' && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) { e.preventDefault(); openPalette(); }
      else if (e.key === 'Escape') {
        if (isNarrow() && !qs('#drawer-backdrop').hidden) { closeMobileDrawers(); applyRailVisibility(); }
        else if (state.streaming) abortActiveStream();
      }
    });
  }

  init().catch((err) => { console.error(err); showToast(`Startup error: ${err.message}`); });
})();
