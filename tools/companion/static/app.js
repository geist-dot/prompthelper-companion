(function () {
  'use strict';

  const WORK_PROFILE_ID = 'builtin-work';
  const TOKEN = document.querySelector('meta[name="companion-token"]')?.getAttribute('content') || '';
  const GLYPHS = '░▒▓╱╲┼▪▫·:+/\\|_-=';
  const morphTimers = new WeakMap();

  const MODE_META = {
    continuous: { name: '连续工作模式', short: '连续工作', en: 'CONTINUOUS', desc: '沿用当前对话的项目与方案，保持单线程连续上下文。' },
    group: { name: '群组连续模式', short: '群组连续', en: 'GROUP', desc: '从候选项目中自由切换，统一应用同一个共用方案。' },
    developer: { name: '开发者专注模式', short: '开发者专注', en: 'DEV FOCUS', desc: '每个候选项目绑定独立方案，切项目自动切换指令。' },
  };

  function asciiMorph(el, toText, opts) {
    const prev = morphTimers.get(el);
    if (prev) cancelAnimationFrame(prev.raf);
    const mono = Boolean(opts && opts.mono);
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      el.textContent = toText;
      el.classList.toggle('ph-mono-state', mono);
      return;
    }
    const fromText = el.textContent || '';
    const dur = (opts && opts.duration) || 200;
    const maxLen = Math.max(fromText.length, toText.length);
    const start = performance.now();
    const s = { raf: 0 };
    morphTimers.set(el, s);
    function step(now) {
      const p = Math.min(1, (now - start) / dur);
      if (p >= 1) {
        el.textContent = toText;
        el.classList.toggle('ph-mono-state', mono);
        morphTimers.delete(el);
        return;
      }
      const curLen = Math.round(fromText.length + (toText.length - fromText.length) * p);
      let out = '';
      for (let i = 0; i < curLen; i++) {
        const threshold = (i + 0.5) / Math.max(1, maxLen);
        if (p > threshold + 0.14) out += toText[i] || '';
        else if (p < threshold - 0.14) out += fromText[i] || GLYPHS[(i + Math.floor(now / 28)) % GLYPHS.length];
        else out += GLYPHS[(i * 7 + Math.floor(now / 24)) % GLYPHS.length];
      }
      el.textContent = out;
      el.classList.toggle('ph-mono-state', mono && p > 0.45);
      s.raf = requestAnimationFrame(step);
    }
    s.raf = requestAnimationFrame(step);
  }

  async function api(method, path, body) {
    const headers = { 'X-Companion-Token': TOKEN };
    const init = { method, headers };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    const resp = await fetch(path, init);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
    return data;
  }

  function fmtTime(ts) {
    const d = new Date((ts || Date.now() / 1000) * 1000);
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') + ':' + String(d.getSeconds()).padStart(2, '0');
  }

  function hexToRgba(hex, alpha) {
    const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
    if (!m) return 'rgba(234, 0, 94, ' + alpha + ')';
    return 'rgba(' + parseInt(m[1], 16) + ',' + parseInt(m[2], 16) + ',' + parseInt(m[3], 16) + ',' + alpha + ')';
  }

  function applyWindowsAccent(hex) {
    if (!hex || !/^#[0-9a-f]{6}$/i.test(hex)) return;
    const root = document.documentElement.style;
    root.setProperty('--ph-stage-accent', hex);
    root.setProperty('--ph-stage-hairline', hexToRgba(hex, 0.45));
    root.setProperty('--ph-stage-whisper', hexToRgba(hex, 0.12));
    root.setProperty('--ph-stage-wipe', hexToRgba(hex, 0.16));
  }

  const state = {
    surface: 'stage', // 'stage' (rose-magenta showcase) | 'dev' (purple developer console)
    activeView: 'collab',
    paused: false,
    backendRunning: false,
    liveStage: 'idle',
    liveStageDetail: '',
    projects: [],
    profilesSettings: { version: 1, enabled: false, selected: '', profiles: [] },
    editingProfileId: '',
    modeConfig: { mode: 'continuous', continuous: false, group: { projectIds: [], profileId: '' }, developer: {} },
    permissions: { sandbox: 'workspace-write', approvalPolicy: 'never', autoAcceptReadOnly: true },
    threads: [],
    selectedThreadId: '',
    streamBuffer: {},
    traces: [],
    artifacts: [],
    stageProjectId: '',
    capture: {},
    lastSeq: 0,
    busy: false,
    // Industrial telemetry state (strictly event-driven, zero idle loops)
    eventCount: 0,
    reticleAngle: 0,
    bridgeIdx: -1,
    turnStartedAt: 0,
    lastElapsedText: '00.0s',
    lastCascadeKey: '',
    seenTraceIds: new Set(),
    seenArtifactIds: new Set(),
    seenGroupIds: new Set(),
    tracesBootstrapped: false,
    // Wide-canvas & Virtual Tactical Camera state
    layoutMode: 'compact', // 'compact' (320px) | 'wide' (620px)
    manualCollapsed: false,
    camAuto: true,
    camX: 0,
    camY: 0,
    camScale: 1,
    worldW: 620,
    worldH: 220,
    focusedNodeId: '',
    activeStoryboardId: '',
    flowNodes: {},
    prevNodePos: {},
  };

  const $ = (id) => document.getElementById(id);
  const win = $('companion-win');
  const winBody = $('win-body');
  const railCursor = $('rail-cursor');
  const footStatus = $('foot-status');
  const footBtn = $('foot-primary-btn');
  const stageFootStatus = $('stage-foot-status');
  const stagePrimaryBtn = $('stage-primary-btn');

  // --- Teenage Engineering OP-1/OP-XY 1px Event-Driven Signal Meter & Rail ---
  const SEG_COUNT = 32;
  const signalLevels = new Array(SEG_COUNT).fill(0);
  let railSegs = [];
  let meterSegs = [];
  let bridgeSteps = [];
  let decayTimer = 0;
  let elapsedTimer = 0;

  function initTelemetryBars() {
    const rail = $('chrome-signal-rail');
    const meter = $('telem-signal-bar');
    if (rail && !railSegs.length) {
      for (let i = 0; i < SEG_COUNT; i++) {
        const s = document.createElement('div');
        s.className = 'signal-rail-seg';
        rail.appendChild(s);
        railSegs.push(s);
      }
    }
    if (meter && !meterSegs.length) {
      for (let i = 0; i < SEG_COUNT; i++) {
        const s = document.createElement('div');
        s.className = 'telem-seg';
        meter.appendChild(s);
        meterSegs.push(s);
      }
    }
    bridgeSteps = Array.from(document.querySelectorAll('#svg-bridge-steps .svg-step'));
  }

  function paintSignalBars() {
    for (let i = 0; i < SEG_COUNT; i++) {
      const lv = signalLevels[i];
      const cls = lv >= 3 ? 'on-hi' : (lv === 2 ? 'on-mid' : (lv === 1 ? 'on-lo' : ''));
      if (railSegs[i]) railSegs[i].className = 'signal-rail-seg' + (cls ? ' ' + cls : '');
      if (meterSegs[i]) meterSegs[i].className = 'telem-seg' + (cls ? ' ' + cls : '');
    }
  }

  function clearBridgeSteps() {
    state.bridgeIdx = -1;
    bridgeSteps.forEach((el) => { el.classList.remove('active', 'trail'); });
  }

  function stepBridge(direction) {
    if (!bridgeSteps.length) return;
    const n = bridgeSteps.length;
    if (direction === 'return') {
      state.bridgeIdx = state.bridgeIdx <= 0 ? n - 1 : state.bridgeIdx - 1;
    } else {
      state.bridgeIdx = (state.bridgeIdx + 1) % n;
    }
    const trailIdx = direction === 'return'
      ? (state.bridgeIdx + 1) % n
      : (state.bridgeIdx - 1 + n) % n;
    bridgeSteps.forEach((el, idx) => {
      el.classList.toggle('active', idx === state.bridgeIdx);
      el.classList.toggle('trail', idx === trailIdx);
    });
  }

  function pulseSignal(intensity, direction) {
    initTelemetryBars();
    state.eventCount += 1;
    const evtEl = $('stage-tok');
    if (evtEl) evtEl.textContent = String(state.eventCount).padStart(2, '0') + ' EVT';

    // Shift signal strip by 1 cell in direction of data flow
    if (direction === 'return') {
      signalLevels.shift();
      signalLevels.push(intensity || 3);
    } else {
      signalLevels.pop();
      signalLevels.unshift(intensity || 3);
    }
    // Add crisp secondary harmonic tick
    const mid = direction === 'return' ? SEG_COUNT - 2 : 1;
    signalLevels[mid] = Math.max(signalLevels[mid], Math.max(1, (intensity || 3) - 1));
    paintSignalBars();

    // Step Codex reticle by 15deg discrete mechanical detent per real event
    state.reticleAngle += direction === 'return' ? -15 : 15;
    const reticle = $('svg-cdx-reticle');
    if (reticle) reticle.style.transform = 'rotate(' + state.reticleAngle + 'deg)';
    stepBridge(direction);

    // Decay timer runs ONLY while signal > 0 and stops itself completely at rest
    if (!decayTimer) {
      decayTimer = window.setInterval(() => {
        let any = false;
        for (let i = 0; i < SEG_COUNT; i++) {
          if (signalLevels[i] > 0) {
            signalLevels[i] -= 1;
            if (signalLevels[i] > 0) any = true;
          }
        }
        paintSignalBars();
        if (!any) {
          window.clearInterval(decayTimer);
          decayTimer = 0;
          if (win.dataset.state !== 'running') clearBridgeSteps();
        }
      }, 110);
    }
  }

  function stopSignalImmediate() {
    for (let i = 0; i < SEG_COUNT; i++) signalLevels[i] = 0;
    paintSignalBars();
    clearBridgeSteps();
    if (decayTimer) {
      window.clearInterval(decayTimer);
      decayTimer = 0;
    }
  }

  // SpaceX Tabular-Nums Elapsed Timer (active ONLY while running)
  function syncElapsedTimer(isRunning) {
    const el = $('stage-metric-elapsed');
    if (!el) return;
    if (isRunning) {
      if (!state.turnStartedAt) state.turnStartedAt = Date.now();
      if (!elapsedTimer) {
        elapsedTimer = window.setInterval(() => {
          const sec = (Date.now() - state.turnStartedAt) / 1000;
          state.lastElapsedText = sec.toFixed(1).padStart(4, '0') + 's';
          el.textContent = state.lastElapsedText;
        }, 100);
      }
    } else {
      if (elapsedTimer) {
        window.clearInterval(elapsedTimer);
        elapsedTimer = 0;
      }
      if (state.turnStartedAt) {
        const sec = (Date.now() - state.turnStartedAt) / 1000;
        state.lastElapsedText = sec.toFixed(1).padStart(4, '0') + 's';
        state.turnStartedAt = 0;
      }
      el.textContent = state.lastElapsedText || '00.0s';
    }
  }

  // ARWES 0ms -> 60ms -> 120ms State-Machine Cascade on New Delegation
  function triggerArwesCascade(taskText) {
    const hero = $('stage-hero');
    const bridge = $('svg-bridge-line');
    const taskEl = $('stage-task-text');
    // 0ms: Status lock + 1px SVG path trace
    if (hero) hero.classList.add('arwes-lock');
    if (bridge) {
      bridge.classList.remove('arwes-draw');
      void bridge.offsetWidth;
      bridge.classList.add('arwes-draw');
    }
    pulseSignal(3, 'forward');

    // 60ms: Task title stream decrypt
    window.setTimeout(() => {
      if (taskEl && taskText) {
        asciiMorph(taskEl, taskText, { duration: 220, mono: false });
      }
    }, 60);

    // 120ms: Release lock cleanly
    window.setTimeout(() => {
      if (hero) hero.classList.remove('arwes-lock');
    }, 180);
  }

  function setFoot(text, isError) {
    footStatus.textContent = text;
    footStatus.classList.toggle('error', Boolean(isError));
    stageFootStatus.textContent = text;
    stageFootStatus.classList.toggle('error', Boolean(isError));
  }

  // Window Mode & Surface Switcher: Compact (320px) <-> Wide Blueprint (620px) <-> Dev Console (340px)
  function requestWindowResize(mode) {
    api('POST', '/api/window', { mode }).catch(() => {});
  }

  function setLayoutMode(nextMode, notifyServer) {
    const mode = nextMode === 'wide' ? 'wide' : 'compact';
    const changed = state.layoutMode !== mode;
    state.layoutMode = mode;
    win.dataset.layout = mode;
    const btn = $('btn-window-mode');
    if (btn) btn.textContent = mode === 'wide' ? '收起' : '展开';
    const repDet = $('stage-reply-details');
    if (repDet && mode === 'wide') repDet.open = true;
    if (notifyServer && state.surface === 'stage') requestWindowResize(mode);
    if (changed) {
      window.setTimeout(() => {
        if (state.focusedNodeId && state.flowNodes[state.focusedNodeId]) {
          cameraFocusNode(state.focusedNodeId);
        } else {
          cameraFit();
        }
      }, 220);
    }
  }

  function setSurface(next) {
    state.surface = next;
    const isDev = next === 'dev';
    win.dataset.surface = next;
    $('surface-stage').classList.toggle('hidden', isDev);
    $('surface-dev').classList.toggle('hidden', !isDev);
    $('chrome-title').textContent = isDev ? 'CODEX · DEV' : 'CODEX';
    $('surface-toggle-label').textContent = isDev ? '主屏' : '开发者';
    requestWindowResize(isDev ? 'dev' : state.layoutMode);
    if (!isDev) {
      window.setTimeout(() => {
        if (state.camAuto && state.focusedNodeId && state.flowNodes[state.focusedNodeId]) {
          cameraFocusNode(state.focusedNodeId);
        } else {
          cameraFit();
        }
      }, 180);
    }
  }
  $('btn-window-mode').addEventListener('click', () => {
    const next = state.layoutMode === 'wide' ? 'compact' : 'wide';
    state.manualCollapsed = next === 'compact';
    setLayoutMode(next, true);
  });
  $('btn-surface-toggle').addEventListener('click', () => setSurface(state.surface === 'stage' ? 'dev' : 'stage'));
  $('stage-open-dev').addEventListener('click', () => setSurface('dev'));

  // Theme toggle
  const btnTheme = $('btn-theme');
  function applyTheme(light) {
    document.body.classList.toggle('light', light);
    btnTheme.textContent = light ? '深色' : '浅色';
    try { localStorage.setItem('ph-companion-theme', light ? 'light' : 'dark'); } catch (_) {}
  }
  const savedTheme = (() => { try { return localStorage.getItem('ph-companion-theme'); } catch (_) { return null; } })();
  applyTheme(savedTheme === 'light');
  btnTheme.addEventListener('click', () => applyTheme(!document.body.classList.contains('light')));

  // Left rail tracking (Dev view)
  function trackSection(sec) {
    if (!sec) { railCursor.style.opacity = '0'; return; }
    railCursor.style.transform = 'translateY(' + Math.max(0, sec.offsetTop - 12) + 'px)';
    railCursor.style.height = Math.max(20, Math.min(sec.offsetHeight - 6, 36)) + 'px';
    railCursor.style.opacity = '1';
  }
  winBody.addEventListener('mouseover', (e) => {
    const sec = e.target.closest('.ph-section');
    if (sec && winBody.contains(sec)) trackSection(sec);
  });
  winBody.addEventListener('mouseleave', () => trackSection(null));

  // Dev Navigation
  const navBtns = {
    collab: { btn: $('nav-collab'), lbl: $('lbl-collab'), zh: '介入', en: 'INTERVENE', pane: $('view-collab') },
    profiles: { btn: $('nav-profiles'), lbl: $('lbl-profiles'), zh: '方案', en: 'PROMPTS', pane: $('view-profiles') },
    newchat: { btn: $('nav-newchat'), lbl: $('lbl-newchat'), zh: '新建对话', en: 'NEW CHAT', pane: $('view-newchat') },
    mode: { btn: $('nav-mode'), lbl: $('lbl-mode'), pane: $('view-mode') },
  };

  function modeLabelText(isOpen) {
    const meta = MODE_META[state.modeConfig.mode] || MODE_META.continuous;
    return isOpen ? meta.en : meta.name;
  }

  function updateStickyFooter() {
    if (state.activeView === 'collab') {
      footBtn.textContent = state.paused ? '恢复 Codex 介入' : '暂停 Codex 介入';
    } else if (state.activeView === 'profiles') {
      footBtn.textContent = '保存并同步方案';
    } else if (state.activeView === 'newchat') {
      footBtn.textContent = '确认后台新建对话';
    } else if (state.activeView === 'mode') {
      const m = state.modeConfig.mode;
      footBtn.textContent = m === 'continuous'
        ? (state.modeConfig.continuous ? '关闭连续工作模式' : '开启连续工作模式')
        : '保存模式设置';
    }
  }

  function setView(nextView) {
    const prevView = state.activeView;
    state.activeView = nextView;
    Object.entries(navBtns).forEach(([key, item]) => {
      const active = key === nextView;
      item.pane.classList.toggle('hidden', !active);
      item.btn.setAttribute('aria-expanded', String(active));
      if (key === 'mode') {
        if (active && prevView !== 'mode') asciiMorph(item.lbl, modeLabelText(true), { duration: 200, mono: true });
        else if (!active && prevView === 'mode') asciiMorph(item.lbl, modeLabelText(false), { duration: 190, mono: false });
      } else {
        if (active && prevView !== key) asciiMorph(item.lbl, item.en, { duration: 200, mono: true });
        else if (!active && prevView === key) asciiMorph(item.lbl, item.zh, { duration: 190, mono: false });
      }
    });
    updateStickyFooter();
    trackSection(null);
  }

  // Inline Mode Drawer
  const modeTrigger = $('mode-trigger');
  const modeDrawer = $('mode-drawer');
  const modeList = $('mode-list');
  const modeTracker = $('mode-tracker');
  const modeButtons = {};

  function moveTracker(btn) {
    if (!btn) { modeTracker.style.opacity = '0'; return; }
    modeTracker.style.transform = 'translateY(' + btn.offsetTop + 'px)';
    modeTracker.style.height = btn.offsetHeight + 'px';
    modeTracker.style.opacity = '1';
  }
  function closeModeDrawer() {
    modeDrawer.classList.add('hidden');
    modeTrigger.setAttribute('aria-expanded', 'false');
    moveTracker(null);
  }
  function openModeDrawer() {
    modeDrawer.classList.remove('hidden');
    modeTrigger.setAttribute('aria-expanded', 'true');
    requestAnimationFrame(() => moveTracker(modeButtons[state.modeConfig.mode]));
  }
  modeTrigger.addEventListener('click', (e) => {
    e.stopPropagation();
    if (modeDrawer.classList.contains('hidden')) openModeDrawer();
    else closeModeDrawer();
  });

  Object.entries(MODE_META).forEach(([id, meta]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'ph-mode-option';
    b.setAttribute('role', 'option');
    b.setAttribute('aria-selected', 'false');
    const copy = document.createElement('span');
    const t = document.createElement('div'); t.className = 'ph-mode-opt-title'; t.textContent = meta.name;
    const d = document.createElement('div'); d.className = 'ph-mode-opt-desc'; d.textContent = meta.desc;
    copy.append(t, d);
    const chk = document.createElement('span');
    chk.className = 'ph-mode-opt-check';
    chk.innerHTML = '<svg viewBox="0 0 16 16" fill="none"><path d="M3.5 8.5l3 3 6-6.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    b.append(copy, chk);
    b.addEventListener('mouseenter', () => moveTracker(b));
    b.addEventListener('click', async () => {
      closeModeDrawer();
      const nextCfg = { ...state.modeConfig, mode: id, continuous: id === state.modeConfig.mode ? state.modeConfig.continuous : false };
      try {
        state.modeConfig = await api('PUT', '/api/mode', nextCfg);
        const isModeOpen = state.activeView === 'mode';
        asciiMorph(navBtns.mode.lbl, modeLabelText(isModeOpen), { duration: 190, mono: isModeOpen });
        renderAll();
        setFoot('已切换至' + meta.name);
      } catch (err) {
        setFoot(err.message, true);
      }
    });
    modeList.appendChild(b);
    modeButtons[id] = b;
  });

  navBtns.collab.btn.addEventListener('click', () => { closeModeDrawer(); setView('collab'); });
  navBtns.profiles.btn.addEventListener('click', () => { closeModeDrawer(); setView('profiles'); });
  navBtns.newchat.btn.addEventListener('click', () => { closeModeDrawer(); setView('newchat'); });
  navBtns.mode.btn.addEventListener('click', () => { closeModeDrawer(); setView('mode'); });

  function currentThread() {
    if (!state.threads.length) return null;
    // Always prioritize an actively running thread on Stage so new delegations auto-focus & auto-expand!
    const activeRunning = state.threads.find((t) => t.state === 'running' || t.state === 'starting');
    if (activeRunning && state.surface === 'stage') {
      state.selectedThreadId = activeRunning.thread_id;
      return activeRunning;
    }
    return state.threads.find((t) => t.thread_id === state.selectedThreadId) || state.threads[0];
  }

  function copyPathText(path) {
    if (!path) { setFoot('当前没有可复制的项目路径', true); return; }
    const done = () => setFoot('已复制路径：' + path);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(path).then(done, () => setFoot('复制失败，请手动复制', true));
    } else {
      done();
    }
  }

  function resolveTraceTargetNode(tr) {
    const msg = String(tr.msg || '').toLowerCase();
    const sub = String(tr.sub || '').toLowerCase();
    const entries = Object.values(state.flowNodes);
    // Try matching artifact by filename/detail snippet
    for (const nd of entries) {
      if (nd.kind === 'agy' || nd.kind === 'cdx' || nd.kind === 'group') continue;
      const lbl = String(nd.label || '').toLowerCase();
      if (lbl && lbl.length >= 3 && (msg.includes(lbl) || sub.includes(lbl))) return nd.id;
    }
    if (tr.actor === 'antigravity' || tr.actor === 'user') return 'node-agy';
    if (tr.actor === 'codex') {
      const arts = entries.filter((n) => n.kind !== 'agy' && n.kind !== 'cdx' && n.kind !== 'group');
      if (arts.length) return arts[arts.length - 1].id;
    }
    return 'node-cdx';
  }

  function renderTraceItems(container, limit, animateNew, isStoryboard) {
    container.replaceChildren();
    if (!state.traces.length) {
      const empty = document.createElement('div');
      empty.className = 'ph-note';
      empty.textContent = '尚无协作记录';
      container.appendChild(empty);
      return;
    }
    const total = state.traces.length;
    state.traces.slice(0, limit).forEach((tr, i) => {
      const trId = tr.seq != null ? String(tr.seq) : (String(tr.created_at || '') + '|' + String(tr.msg || ''));
      const isNew = Boolean(animateNew && state.tracesBootstrapped && !state.seenTraceIds.has(trId));
      const seqNum = String(Math.max(1, total - i)).padStart(2, '0');
      const item = document.createElement('div');
      item.className = 'trace-item'
        + (isNew ? ' prts-enter' : '')
        + (isStoryboard && state.activeStoryboardId === trId ? ' sb-active' : '');
      item.dataset.actor = tr.actor || 'system';
      const row = document.createElement('div');
      row.className = 'trace-meta-row';
      const left = document.createElement('span');
      left.className = 'trace-head-left';
      const idx = document.createElement('span');
      idx.className = 'trace-idx';
      idx.textContent = '#' + seqNum;
      const actor = document.createElement('span');
      actor.className = 'trace-actor';
      const actorText = String(tr.actor || '').toUpperCase();
      actor.textContent = actorText;
      left.append(idx, actor);
      const tm = document.createElement('span');
      tm.className = 'trace-time';
      tm.textContent = fmtTime(tr.created_at);
      row.append(left, tm);
      const msg = document.createElement('div');
      msg.className = 'trace-msg';
      msg.textContent = tr.msg || '';
      const sub = document.createElement('div');
      sub.className = 'trace-sub';
      sub.textContent = tr.sub || '';
      item.append(row, msg, sub);
      if (isStoryboard) {
        item.title = '点击回溯镜头至此分镜节点';
        item.addEventListener('click', () => {
          state.activeStoryboardId = trId;
          state.camAuto = false;
          syncCamButtons();
          const targetId = resolveTraceTargetNode(tr);
          cameraFocusNode(targetId);
          container.querySelectorAll('.trace-item.sb-active').forEach((el) => el.classList.remove('sb-active'));
          item.classList.add('sb-active');
        });
      }
      container.appendChild(item);
      if (isNew) {
        window.setTimeout(() => asciiMorph(actor, actorText, { duration: 140, mono: true }), 120);
      }
    });
  }

  function syncProjectPreview(selectId, previewId, btnId) {
    const found = state.projects.find((p) => p.id === $(selectId).value);
    const preview = $(previewId);
    const btn = $(btnId);
    if (found && found.path) {
      preview.textContent = found.path;
      preview.title = '点击复制：' + found.path;
      btn.disabled = false;
    } else {
      preview.textContent = '';
      btn.disabled = true;
    }
  }

  function svgEl(tag, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    }
    return el;
  }

  function chamferPts(x, y, w, h, c) {
    return `${x},${y} ${x + w - c},${y} ${x + w},${y + c} ${x + w},${y + h} ${x},${y + h}`;
  }

  function diamondPts(cx, cy, r) {
    return `${cx},${cy - r} ${cx + r},${cy} ${cx},${cy + r} ${cx - r},${cy}`;
  }

  function syncCamButtons() {
    const bAuto = $('btn-cam-auto');
    const bFit = $('btn-cam-fit');
    if (bAuto) bAuto.classList.toggle('active', state.camAuto);
    if (bFit) bFit.classList.toggle('active', !state.camAuto && !state.focusedNodeId);
  }

  function applyCamera(tx, ty, scale, label) {
    state.camX = tx;
    state.camY = ty;
    state.camScale = scale;
    const rig = $('stage-flow-canvas');
    if (rig) {
      rig.style.transform = `translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, 0) scale(${scale.toFixed(3)})`;
    }
    const coord = $('stage-cam-coord');
    if (coord) {
      coord.textContent = label || `CAM // ${Math.round(-tx)},${Math.round(-ty)} · ${scale.toFixed(2)}x`;
    }
  }

  function cameraFit() {
    const vp = $('stage-flow-viewport');
    if (!vp) return;
    const vw = vp.clientWidth || 280;
    const vh = vp.clientHeight || 205;
    const scale = Math.min((vw - 16) / Math.max(1, state.worldW), (vh - 16) / Math.max(1, state.worldH), 1.15);
    const tx = (vw - state.worldW * scale) / 2;
    const hudBiasY = state.layoutMode === 'wide' ? -44 : 0;
    const ty = Math.max(10, (vh - state.worldH * scale) / 2 + hudBiasY);
    state.focusedNodeId = '';
    syncCamButtons();
    applyCamera(tx, ty, scale, `CAM // FIT · ${scale.toFixed(2)}x`);
    updateReticleLock();
  }

  function cameraFocusNode(nodeId) {
    const vp = $('stage-flow-viewport');
    const nd = state.flowNodes[nodeId];
    if (!vp || !nd) { cameraFit(); return; }
    const vw = vp.clientWidth || 280;
    const vh = vp.clientHeight || 205;
    const scale = state.layoutMode === 'wide' ? 1.14 : 0.88;
    const cx = nd.x + nd.w / 2;
    const cy = nd.y + nd.h / 2;
    const tx = vw / 2 - cx * scale;
    const ty = vh / 2 - cy * scale;
    state.focusedNodeId = nodeId;
    applyCamera(tx, ty, scale, `CAM // ${Math.round(cx)},${Math.round(cy)} · ${scale.toFixed(2)}x`);
    const info = $('stage-focus-info');
    if (info) info.textContent = `LOCK // ${nd.group ? nd.group + ' / ' : ''}${nd.detail || nd.label}`;
    updateReticleLock();
  }

  function updateReticleLock() {
    const svg = $('stage-flow-canvas')?.querySelector('svg.flow-svg');
    if (!svg) return;
    const old = svg.querySelector('#flow-reticle-group');
    if (old) old.remove();
    svg.querySelectorAll('.focused').forEach((el) => el.classList.remove('focused'));
    svg.querySelectorAll('.flow-curve.cross-ref.lit').forEach((el) => el.classList.remove('lit'));
    const nd = state.flowNodes[state.focusedNodeId];
    if (!nd) return;
    const targetEl = svg.querySelector(`[data-node-id="${CSS.escape(nd.id)}"]`);
    if (targetEl) targetEl.classList.add('focused');
    // Light up any cross-branch convergence curves connected to the focused node
    svg.querySelectorAll('.flow-curve.cross-ref').forEach((el) => {
      if (el.getAttribute('data-ref-from') === nd.id || el.getAttribute('data-ref-to') === nd.id || el.getAttribute('data-ref-hub') === nd.id) {
        el.classList.add('lit');
      }
    });

    const pad = 5;
    const x1 = nd.x - pad, y1 = nd.y - pad;
    const x2 = nd.x + nd.w + pad, y2 = nd.y + nd.h + pad;
    const L = 9;
    const rg = svgEl('g', { id: 'flow-reticle-group', 'pointer-events': 'none' });
    const corners = [
      `M ${x1} ${y1 + L} L ${x1} ${y1} L ${x1 + L} ${y1}`,
      `M ${x2 - L} ${y1} L ${x2} ${y1} L ${x2} ${y1 + L}`,
      `M ${x1} ${y2 - L} L ${x1} ${y2} L ${x1 + L} ${y2}`,
      `M ${x2 - L} ${y2} L ${x2} ${y2} L ${x2} ${y2 - L}`,
    ];
    corners.forEach((d) => rg.appendChild(svgEl('path', { d, class: 'flow-reticle' })));
    svg.appendChild(rg);
  }

  function renderFlowGraph(cur, shellState) {
    const wrap = $('stage-flow-canvas');
    if (!wrap) return;
    wrap.replaceChildren();
    state.flowNodes = {};

    const tid = cur ? cur.thread_id : '';
    const threadArts = (tid
      ? state.artifacts.filter((a) => a.thread_id === tid)
      : state.artifacts.slice()
    ).sort((a, b) => (a.updated_at || 0) - (b.updated_at || 0));
    const items = threadArts.slice(-12);
    const isStandby = items.length === 0;
    const nodes = isStandby
      ? [
          { id: 's1', kind: 'file_add', group_name: 'WORKSPACE', label: 'FILE PATCH', detail: '文件新增 / 修改节点', status: 'standby', refs: [] },
          { id: 's2', kind: 'command', group_name: 'SHELL', label: 'SHELL EXEC', detail: '命令构建 / 测试节点', status: 'standby', refs: ['s1'] },
          { id: 's3', kind: 'output', group_name: 'OUTPUT', label: 'DELIVERABLE', detail: '分析结论 / 回执产物', status: 'standby', refs: ['s1', 's2'] },
        ]
      : items;

    const countEl = $('stage-graph-count');
    if (countEl) {
      countEl.textContent = isStandby
        ? 'STANDBY // 03'
        : (String(nodes.length).padStart(2, '0') + ' NODES');
    }

    // Classic clean staggered Endfield Bezier tree (pure single smooth cubic Beziers, zero awkward detours)
    const groupOrder = [];
    const groupMap = new Map();
    nodes.forEach((nd) => {
      const gname = (nd.group_name || ({ command: 'SHELL', tool: 'MCP', output: 'OUTPUT' }[nd.kind]) || 'ROOT').toUpperCase();
      if (!groupMap.has(gname)) {
        groupMap.set(gname, []);
        groupOrder.push(gname);
      }
      groupMap.get(gname).push(nd);
    });

    const plates = {
      heavy: { w: 240, h: 46, bar: 4, tier: 'heavy' },
      execution: { w: 212, h: 38, bar: 3, tier: 'execution' },
      read: { w: 176, h: 28, bar: 2, tier: 'read' },
    };
    const plateFor = (kind) => kind === 'file_read' ? plates.read
      : ['file_add', 'file_edit', 'file_del', 'output'].includes(kind) ? plates.heavy : plates.execution;

    const rowGap = 11;
    const groupGap = 20;
    const padY = 30;
    const grpW = 98;
    const grpH = 28;
    const MAX_ROWS_PER_COL = 3;
    const grpStaggerCycle = [0, 38, 18, 56, 28];
    const itemStaggerCycle = [0, 28, 12];

    const groupLayouts = [];
    const childLayoutById = new Map();
    let cursorY = padY;
    let globalIdx = 0;
    let maxRightX = 680;

    groupOrder.forEach((gname, gIdx) => {
      const children = groupMap.get(gname);
      const kindBias = gname === 'OUTPUT' ? 60 : (gname === 'SHELL' || gname === 'MCP' ? 32 : 0);
      const gx = 238 + grpStaggerCycle[gIdx % grpStaggerCycle.length] + Math.round(kindBias * 0.4);
      const startY = cursorY;

      // Split children into horizontal sub-columns of at most 3 vertical rows (prevents tall vertical walls!)
      const subCols = [];
      for (let i = 0; i < children.length; i += MAX_ROWS_PER_COL) {
        subCols.push(children.slice(i, i + MAX_ROWS_PER_COL));
      }

      // Compute vertical height of this branch from its tallest sub-column (at most 3 rows!)
      const subColHeights = subCols.map((col) =>
        col.reduce((sum, nd) => sum + plateFor(nd.kind).h, 0) + Math.max(0, col.length - 1) * rowGap
      );
      const waveY = subCols.length > 1 ? 16 : 0;
      const branchH = Math.max(grpH, ...subColHeights) + waveY;
      const childLayouts = [];
      let colBaseX = gx + grpW + 44 + Math.round(kindBias * 0.35);

      subCols.forEach((col, scIdx) => {
        const colH = subColHeights[scIdx];
        const staggerY = scIdx % 2 === 1 ? waveY : 0;
        let cyCursor = startY + Math.round((branchH - waveY - colH) / 2) + staggerY;
        let colMaxRight = colBaseX + 180;
        const prevCol = scIdx > 0 ? childLayouts.slice((scIdx - 1) * MAX_ROWS_PER_COL, scIdx * MAX_ROWS_PER_COL) : null;

        col.forEach((nd, rIdx) => {
          globalIdx += 1;
          const plate = plateFor(nd.kind);
          const y = cyCursor;
          cyCursor += plate.h + rowGap;
          const ax = colBaseX + itemStaggerCycle[(rIdx + scIdx) % itemStaggerCycle.length];
          colMaxRight = Math.max(colMaxRight, ax + plate.w);
          maxRightX = Math.max(maxRightX, ax + plate.w + 40);
          const parentBox = prevCol ? prevCol[Math.min(rIdx, prevCol.length - 1)] : null;
          const rec = {
            nd, ...plate, x: ax, y, cy: y + plate.h / 2,
            seq: String(globalIdx).padStart(2, '0'),
            parentBox,
          };
          childLayouts.push(rec);
          childLayoutById.set(nd.id, rec);
        });
        colBaseX = colMaxRight + 48;
      });

      const endY = startY + branchH;
      groupLayouts.push({
        id: 'grp-' + gname,
        name: gname,
        x: gx,
        cy: (startY + endY) / 2,
        children: childLayouts,
      });
      cursorY = endY + groupGap;
    });

    const totalH = Math.max(224, cursorY - groupGap + padY);
    const totalW = Math.max(760, maxRightX);
    const midY = Math.round(totalH / 2);
    state.worldW = totalW;
    state.worldH = totalH;

    const svg = svgEl('svg', { class: 'flow-svg', viewBox: `0 0 ${totalW} ${totalH}`, width: String(totalW), height: String(totalH) });

    // Top Endfield horizontal coordinate ruler + subtle registration crosshairs
    svg.appendChild(svgEl('line', { x1: 0, y1: 16, x2: totalW, y2: 16, class: 'flow-ruler-line' }));
    for (let rx = 40; rx < totalW; rx += 140) {
      svg.appendChild(svgEl('line', { x1: rx, y1: 11, x2: rx, y2: 16, class: 'flow-ruler-line' }));
      const rt = svgEl('text', { x: rx + 4, y: 12, class: 'flow-ruler-txt' });
      rt.textContent = 'X:' + String(rx).padStart(4, '0');
      svg.appendChild(rt);
      const cyCross = Math.round(totalH * 0.72);
      svg.appendChild(svgEl('line', { x1: rx - 4, y1: cyCross, x2: rx + 4, y2: cyCross, class: 'flow-cross' }));
      svg.appendChild(svgEl('line', { x1: rx, y1: cyCross - 4, x2: rx, y2: cyCross + 4, class: 'flow-cross' }));
    }

    // Background watermark
    const wm = svgEl('text', { x: totalW * 0.48, y: midY + 12, 'text-anchor': 'middle', class: 'flow-watermark' });
    wm.textContent = 'AIC // TOPOLOGY';
    svg.appendChild(wm);

    // Col 1 & 2: AGY -> CODEX Spine
    const agyX = 20, agyW = 68, agyH = 42, agyCY = midY, agyY = midY - agyH / 2;
    const cdxX = 122, cdxW = 86, cdxH = 50, cdxY = midY - cdxH / 2;

    state.flowNodes['node-agy'] = { id: 'node-agy', kind: 'agy', x: agyX, y: agyY, w: agyW, h: agyH, label: 'AGY HOST', detail: cur ? (cur.last_prompt || cur.title) : 'Antigravity 主控' };
    state.flowNodes['node-cdx'] = { id: 'node-cdx', kind: 'cdx', x: cdxX, y: cdxY, w: cdxW, h: cdxH, label: 'CODEX ENGINE', detail: cur ? `${cur.profile_name} · ${cur.sandbox}` : '无头协作引擎' };

    // Pure iconic single cubic Bezier curves: AGY -> CODEX -> Group -> Sub-Column 0 -> Sub-Column 1...
    const c1s = agyX + agyW, c1e = cdxX, c1m = (c1s + c1e) / 2;
    svg.appendChild(svgEl('path', {
      d: `M ${c1s} ${midY} C ${c1m} ${midY}, ${c1m} ${midY}, ${c1e} ${midY}`,
      class: 'flow-curve' + (shellState === 'running' ? ' active' : (cur ? ' done' : ' standby')),
    }));

    const c2s = cdxX + cdxW;
    groupLayouts.forEach((gl) => {
      const hasActive = gl.children.some((c) => c.nd.status === 'active');
      const c2e = gl.x, c2m = (c2s + c2e) / 2;
      svg.appendChild(svgEl('path', {
        d: `M ${c2s} ${midY} C ${c2m} ${midY}, ${c2m} ${gl.cy}, ${c2e} ${gl.cy}`,
        class: 'flow-curve' + (isStandby ? ' standby' : (hasActive ? ' active' : ' done')),
      }));
      gl.children.forEach((ch) => {
        const sx = ch.parentBox ? (ch.parentBox.x + ch.parentBox.w) : (gl.x + grpW);
        const sy = ch.parentBox ? ch.parentBox.cy : gl.cy;
        const c3e = ch.x, c3m = (sx + c3e) / 2;
        const born = !isStandby && state.tracesBootstrapped && !state.seenArtifactIds.has(ch.nd.id);
        svg.appendChild(svgEl('path', {
          d: `M ${sx} ${sy} C ${c3m} ${sy}, ${c3m} ${ch.cy}, ${c3e} ${ch.cy}`,
          class: 'flow-curve' + (isStandby ? ' standby' : (ch.nd.status === 'active' ? ' active' : ' done')) + (born ? ' arwes-draw' : ''),
        }));
      });
    });

    // Col 1: AGY Anchor Plate
    const agyG = svgEl('g', { class: 'flow-node clickable' });
    agyG.appendChild(svgEl('polygon', { points: chamferPts(agyX, agyY, agyW, agyH, 7), class: 'flow-plate-agy', 'data-node-id': 'node-agy' }));
    const agyT = svgEl('text', { x: agyX + agyW / 2, y: agyY + 19, 'text-anchor': 'middle', class: 'flow-txt-inv' }); agyT.textContent = 'AGY';
    const agyS = svgEl('text', { x: agyX + agyW / 2, y: agyY + 31, 'text-anchor': 'middle', class: 'flow-txt-inv-sub' }); agyS.textContent = '00//HOST';
    agyG.append(agyT, agyS, svgEl('polygon', { points: diamondPts(c1s, agyCY, 3.2), class: 'flow-diamond-port' + (cur ? ' done' : '') }));
    agyG.addEventListener('click', () => { state.camAuto = false; syncCamButtons(); cameraFocusNode('node-agy'); });
    svg.appendChild(agyG);

    // Col 2: CODEX Hub Plate
    const cdxG = svgEl('g', { class: 'flow-node clickable' });
    cdxG.appendChild(svgEl('polygon', {
      points: chamferPts(cdxX, cdxY, cdxW, cdxH, 8),
      class: 'flow-plate-cdx' + (shellState === 'running' ? ' active' : ''),
      'data-node-id': 'node-cdx',
    }));
    cdxG.appendChild(svgEl('rect', { x: cdxX, y: cdxY, width: 4, height: cdxH, class: 'flow-plate-accent-bar' }));
    const cdxT = svgEl('text', { x: cdxX + cdxW / 2 + 2, y: cdxY + 21, 'text-anchor': 'middle', class: 'flow-node-title' }); cdxT.textContent = 'CODEX';
    const stageShort = shellState === 'running'
      ? (state.liveStage === 'tool' ? 'TOOL' : (state.liveStage === 'writing' ? 'WRITE' : 'THINK'))
      : (shellState === 'paused' ? 'PAUSE' : 'READY');
    const cdxS = svgEl('text', { x: cdxX + cdxW / 2 + 2, y: cdxY + 35, 'text-anchor': 'middle', class: 'flow-node-sub' }); cdxS.textContent = '//' + stageShort;
    const pCls = shellState === 'running' ? ' active' : (cur ? ' done' : '');
    cdxG.append(
      cdxT, cdxS,
      svgEl('polygon', { points: diamondPts(cdxX, midY, 3.2), class: 'flow-diamond-port' + pCls }),
      svgEl('polygon', { points: diamondPts(c2s, midY, 3.2), class: 'flow-diamond-port' + pCls })
    );
    cdxG.addEventListener('click', () => { state.camAuto = false; syncCamButtons(); cameraFocusNode('node-cdx'); });
    svg.appendChild(cdxG);

    // Col 3: Staggered Directory / Module Group Junctions + Col 4: Staggered Wide Artifact Plates
    const tagMap = {
      file_read: { txt: '◉RD', cls: 'read' },
      file_add: { txt: '+ADD', cls: 'add' },
      file_edit: { txt: '~MOD', cls: 'mod' },
      file_del: { txt: '-DEL', cls: 'mod' },
      command: { txt: '>CMD', cls: '' },
      tool: { txt: '#MCP', cls: '' },
      output: { txt: '✦OUT', cls: 'out' },
    };

    const latestNodeId = nodes[nodes.length - 1]?.id;
    groupLayouts.forEach((gl) => {
      const gx = gl.x;
      const gy = gl.cy - grpH / 2;
      const c3s = gx + grpW;
      const isNewGroup = !isStandby && state.tracesBootstrapped && !state.seenGroupIds.has(gl.id);
      if (!isStandby) state.seenGroupIds.add(gl.id);
      state.flowNodes[gl.id] = { id: gl.id, kind: 'group', x: gx, y: gy, w: grpW, h: grpH, label: gl.name, detail: `${gl.name} (${gl.children.length})` };
      const gEl = svgEl('g', { class: 'flow-node clickable' + (isNewGroup ? ' node-spawn' : '') });
      gEl.appendChild(svgEl('polygon', { points: chamferPts(gx, gy, grpW, grpH, 5), class: 'flow-plate-group', 'data-node-id': gl.id }));
      const gTxt = svgEl('text', { x: gx + 9, y: gy + 17, class: 'flow-node-sub' });
      gTxt.textContent = (gl.name.length > 12 ? gl.name.slice(0, 11) + '…' : gl.name) + '/';
      gEl.append(
        gTxt,
        svgEl('polygon', { points: diamondPts(gx, gl.cy, 2.8), class: 'flow-diamond-port' + (isStandby ? '' : ' done') }),
        svgEl('polygon', { points: diamondPts(c3s, gl.cy, 2.8), class: 'flow-diamond-port' + (isStandby ? '' : ' done') })
      );
      gEl.addEventListener('click', () => { state.camAuto = false; syncCamButtons(); cameraFocusNode(gl.id); });
      svg.appendChild(gEl);

      gl.children.forEach((ch) => {
        const nd = ch.nd;
        const ax = ch.x;
        const { w, h, tier, bar } = ch;
        const singleLine = tier === 'read';
        const isNewNode = !isStandby && state.tracesBootstrapped && !state.seenArtifactIds.has(nd.id);
        state.flowNodes[nd.id] = {
          id: nd.id, kind: nd.kind, group: gl.name,
          x: ax, y: ch.y, w, h,
          label: nd.label, detail: nd.detail || nd.label,
        };
        const aEl = svgEl('g', { class: 'flow-node' + (isStandby ? '' : ' clickable') + (isNewNode ? ' node-spawn' : '') });
        const face = svgEl('g', { class: 'flow-face-' + tier });
        aEl.appendChild(face);
        face.appendChild(svgEl('polygon', {
          points: chamferPts(ax, ch.y, w, h, singleLine ? 4 : 7),
          class: 'flow-plate-art' + (!isStandby && nd.status === 'active' ? ' active' : ''),
          'data-node-id': nd.id,
        }));
        face.appendChild(svgEl('rect', {
          x: ax, y: ch.y, width: bar, height: h, class: 'flow-plate-accent-bar',
        }));
        face.appendChild(svgEl('polygon', {
          points: diamondPts(ax, ch.cy, 3.2),
          class: 'flow-diamond-port' + (isStandby ? '' : (nd.status === 'active' ? ' active' : ' done')),
        }));

        const tm = tagMap[nd.kind] || { txt: 'NODE', cls: '' };
        const tCls = isStandby ? '' : tm.cls;
        const tagY = singleLine ? ch.cy - 6 : ch.y + 5;
        face.appendChild(svgEl('rect', { x: ax + 10, y: tagY, width: 32, height: 12, class: 'flow-tag-bg' + (tCls ? ' ' + tCls : '') }));
        const tt = svgEl('text', { x: ax + 26, y: tagY + 9, 'text-anchor': 'middle', class: 'flow-tag-txt' + (tCls ? ' ' + tCls : '') });
        tt.textContent = tm.txt;

        const idxEl = svgEl('text', { x: ax + w - 10, y: tagY + 9, 'text-anchor': 'end', class: 'flow-node-idx' });
        idxEl.textContent = ch.seq;

        const labelX = singleLine ? 48 : 10;
        const labelBox = svgEl('svg', {
          x: ax + labelX, y: ch.y, width: w - labelX - (singleLine ? 26 : 10), height: h, overflow: 'hidden',
        });
        const lbl = svgEl('text', { x: 0, y: singleLine ? h / 2 + 3 : h - 8, class: 'flow-node-title' });
        labelBox.appendChild(lbl);
        const rawLabel = String(nd.label || '');
        const finalLabel = rawLabel.length > 28 ? (rawLabel.slice(0, 27) + '…') : rawLabel;
        lbl.textContent = finalLabel;
        if (isNewNode) {
          window.setTimeout(() => asciiMorph(lbl, finalLabel, { duration: 180, mono: false }), 90);
        }

        face.append(tt, idxEl, labelBox);
        if (!isStandby) {
          const titleEl = svgEl('title');
          titleEl.textContent = (nd.detail || nd.label) + '（点击锁定镜头并复制）';
          aEl.appendChild(titleEl);
          aEl.addEventListener('click', () => {
            state.camAuto = false;
            syncCamButtons();
            cameraFocusNode(nd.id);
            copyPathText(nd.detail || nd.label);
          });
        }
        svg.appendChild(aEl);
      });
    });

    wrap.appendChild(svg);

    // Keynote Magic Move smooth reflow for existing nodes whose optimal station changed
    const movedNodes = [];
    if (!isStandby && state.tracesBootstrapped) {
      svg.querySelectorAll('g.flow-node:not(.node-spawn)').forEach((g) => {
        const poly = g.querySelector('[data-node-id]');
        if (!poly) return;
        const nid = poly.getAttribute('data-node-id');
        const prev = state.prevNodePos[nid];
        const next = state.flowNodes[nid];
        if (prev && next) {
          const dx = prev.x - next.x;
          const dy = prev.y - next.y;
          if (Math.hypot(dx, dy) > 6) {
            g.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px)`;
            movedNodes.push(g);
          }
        }
      });
    }
    const nextPosSnapshot = {};
    Object.values(state.flowNodes).forEach((n) => { nextPosSnapshot[n.id] = { x: n.x, y: n.y }; });
    state.prevNodePos = nextPosSnapshot;

    // Position virtual camera cleanly & trigger Magic Move glide
    requestAnimationFrame(() => {
      if (movedNodes.length) {
        movedNodes.forEach((g) => {
          g.classList.add('magic-move');
          g.style.transform = 'translate(0px, 0px)';
        });
      }
      if (isStandby || (!state.camAuto && !state.focusedNodeId)) {
        cameraFit();
      } else if (state.camAuto && latestNodeId && shellState === 'running') {
        cameraFocusNode(latestNodeId);
      } else if (state.focusedNodeId && state.flowNodes[state.focusedNodeId]) {
        cameraFocusNode(state.focusedNodeId);
      } else {
        cameraFit();
      }
    });
  }

  function renderStageProjects(cur) {
    const chips = $('stage-proj-chips');
    const copyBtn = $('stage-btn-copy-path');
    if (!chips) return;
    chips.replaceChildren();
    if (!state.projects.length) {
      const empty = document.createElement('span');
      empty.className = 'ph-note';
      empty.textContent = '暂无已发现项目';
      chips.appendChild(empty);
      if (copyBtn) copyBtn.disabled = true;
      return;
    }
    if (!state.stageProjectId || !state.projects.some((p) => p.id === state.stageProjectId)) {
      if (cur && cur.project_id && state.projects.some((p) => p.id === cur.project_id)) {
        state.stageProjectId = cur.project_id;
      } else {
        state.stageProjectId = state.projects[0].id;
      }
    }
    state.projects.forEach((p) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'st-proj-chip' + (p.id === state.stageProjectId ? ' selected' : '');
      btn.setAttribute('role', 'option');
      btn.setAttribute('aria-selected', String(p.id === state.stageProjectId));
      btn.title = p.path;
      const dot = document.createElement('span');
      dot.className = 'dot';
      const txt = document.createElement('span');
      txt.textContent = p.name;
      btn.append(dot, txt);
      btn.addEventListener('click', () => {
        state.stageProjectId = p.id;
        renderStageProjects(cur);
      });
      chips.appendChild(btn);
    });
    const active = state.projects.find((p) => p.id === state.stageProjectId) || state.projects[0];
    if (copyBtn) {
      copyBtn.disabled = !active;
      copyBtn.title = active ? ('复制：' + active.path) : '';
    }
  }

  function renderHudStream(replyText, shellState) {
    const box = $('stage-hud-stream-lines');
    const st = $('stage-hud-stream-state');
    if (st) st.textContent = shellState === 'running' ? 'STREAMING' : (replyText && replyText !== '暂无回复内容' ? 'SYNCED' : 'STANDBY');
    if (!box) return;
    box.replaceChildren();
    const raw = (replyText || '').trim();
    if (!raw || raw === '暂无回复内容') {
      const d = document.createElement('div');
      d.className = 'ef-hud-line';
      d.textContent = '等待副手实时输出…';
      box.appendChild(d);
      return;
    }
    // Split into clean readable lines (oldest on top -> newest bright at bottom)
    const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).slice(-14);
    lines.forEach((line) => {
      const d = document.createElement('div');
      d.className = 'ef-hud-line';
      d.textContent = line;
      box.appendChild(d);
    });
    box.scrollTop = box.scrollHeight;
  }

  // Render Stage Surface (Wide/Compact Endfield Tactical Camera + PRTS Storyboard)
  function renderStage(cur, shellState, tokText, replyText) {
    const badgeMap = {
      idle: 'STANDBY',
      running: state.liveStage === 'tool' ? 'TOOL EXEC' : (state.liveStage === 'writing' ? 'STREAMING' : 'THINKING'),
      paused: 'PAUSED',
      unknown: 'REVIEW',
      error: 'ERROR',
    };
    const detailMap = {
      idle: state.backendRunning ? '无头引擎在线，随时响应委托' : '无头引擎就绪，等待反重力派发',
      running: state.liveStageDetail || '正在后台执行协作任务…',
      paused: '已暂停介入 · 仅保留配置与路径复制',
      unknown: '上次轮次异常中断，需核查后继续',
      error: (cur && cur.error_note) || '上次执行发生错误',
    };

    const hasTask = Boolean(cur);
    win.dataset.hasTask = String(hasTask);
    win.dataset.stage = shellState === 'running' ? (state.liveStage || 'thinking') : shellState;
    $('stage-phase-badge').textContent = badgeMap[shellState] || 'STANDBY';
    $('stage-live-detail').textContent = detailMap[shellState] || '';
    $('stage-tok').textContent = String(state.eventCount).padStart(2, '0') + ' EVT';

    // Auto-expand to wide blueprint canvas when a task starts running!
    if (shellState === 'running' && state.surface === 'stage' && state.layoutMode !== 'wide' && !state.manualCollapsed) {
      setLayoutMode('wide', true);
    } else if (shellState !== 'running') {
      state.manualCollapsed = false;
    }

    // SpaceX / Endfield Tabular-Nums Readouts
    const seqIdx = cur ? (state.threads.length - state.threads.findIndex((t) => t.thread_id === cur.thread_id)) : 0;
    const seqText = seqIdx > 0 ? ('TR-' + String(seqIdx).padStart(2, '0')) : '--';
    $('stage-metric-seq').textContent = '< ' + seqText + ' >';
    const tokUpper = tokText ? tokText.toUpperCase() : '0 TOK';
    $('stage-metric-stream').textContent = tokUpper;
    syncElapsedTimer(shellState === 'running');

    const activeProf = state.profilesSettings.profiles.find((p) => p.id === state.profilesSettings.selected);
    const profName = cur ? cur.profile_name : (activeProf ? activeProf.name : '默认方案');
    const sbName = cur ? cur.sandbox : state.permissions.sandbox;
    $('stage-pill-profile').textContent = profName;
    $('stage-pill-sandbox').textContent = sbName;
    $('stage-thread-id').textContent = cur ? cur.thread_id.slice(0, 12) : 'NONE';
    const flowMeta = $('stage-flow-meta-pill');
    if (flowMeta) flowMeta.textContent = `${profName} · ${sbName}`;

    const nextTaskText = cur
      ? (cur.last_prompt || cur.title || cur.thread_id)
      : '尚无活跃委托 · 在 Antigravity 中直接指派任务';
    const inlineTitle = $('stage-hud-inline-title');
    if (inlineTitle) inlineTitle.textContent = nextTaskText;
    const inlineMetrics = $('stage-hud-inline-metrics');
    if (inlineMetrics) inlineMetrics.textContent = `${seqText} · ${state.lastElapsedText || '00.0s'} · ${tokUpper}`;

    const cascadeKey = cur ? (cur.thread_id + '|' + nextTaskText) : '';
    if (cascadeKey && cascadeKey !== state.lastCascadeKey) {
      const isInitial = !state.lastCascadeKey && !state.tracesBootstrapped;
      state.lastCascadeKey = cascadeKey;
      $('stage-task-text').textContent = nextTaskText;
      if (!isInitial) triggerArwesCascade(nextTaskText);
    } else if (!cascadeKey) {
      $('stage-task-text').textContent = nextTaskText;
    }

    renderFlowGraph(cur, shellState);
    renderStageProjects(cur);

    $('stage-reply-box').textContent = replyText;
    renderHudStream(replyText, shellState);
    renderTraceItems($('stage-trace-list'), 10, true, true);

    if (shellState === 'running') {
      stagePrimaryBtn.textContent = '■ 紧急中断并暂停 Codex 介入';
      stagePrimaryBtn.classList.add('danger');
    } else if (shellState === 'unknown') {
      stagePrimaryBtn.textContent = '已核查，解除挂起';
      stagePrimaryBtn.classList.add('danger');
    } else {
      stagePrimaryBtn.textContent = state.paused ? '恢复 Codex 介入' : '暂停 Codex 介入';
      stagePrimaryBtn.classList.remove('danger');
    }
  }

  // Render View 1: Dev Collab
  function renderCollab() {
    const cur = currentThread();
    if (cur) state.selectedThreadId = cur.thread_id;

    let shellState = 'idle';
    let label = '待命 · 静候委托';
    let hint = '待命';
    if (state.paused) {
      shellState = 'paused';
      label = '已暂停 · 仅监听配置';
      hint = '已暂停';
    } else if (cur && (cur.state === 'running' || cur.state === 'starting' || cur.state === 'interrupting')) {
      shellState = 'running';
      label = state.liveStageDetail ? ('← ' + state.liveStageDetail) : '← 协作者 · 执行中';
      hint = '执行中';
    } else if (cur && cur.state === 'outcome_unknown') {
      shellState = 'unknown';
      label = '待核查 · 异常挂起';
      hint = '待核查';
    } else if (cur && cur.state === 'failed') {
      shellState = 'error';
      label = '上次轮次失败';
      hint = '失败';
    }

    win.dataset.state = shellState;
    $('presence-state-label').textContent = label;
    const hintEl = $('hint-collab');
    hintEl.textContent = hint;
    hintEl.classList.toggle('accent', shellState === 'running');
    hintEl.classList.toggle('danger', shellState === 'unknown' || shellState === 'error');

    const sel = $('collab-thread-select');
    sel.replaceChildren();
    if (!state.threads.length) {
      const o = document.createElement('option');
      o.value = '';
      o.textContent = '暂无副手线程';
      sel.appendChild(o);
      sel.disabled = true;
    } else {
      sel.disabled = false;
      state.threads.forEach((t) => {
        const o = document.createElement('option');
        o.value = t.thread_id;
        o.textContent = '[' + t.state + '] ' + (t.title || t.thread_id.slice(0, 10));
        sel.appendChild(o);
      });
      sel.value = cur.thread_id;
    }

    $('collab-thread-id').textContent = cur ? cur.thread_id.slice(0, 12) : 'NONE';
    $('collab-task-title').textContent = cur
      ? (cur.last_prompt || cur.title || cur.thread_id)
      : '尚无副手线程；可由 Antigravity 通过 MCP 派发，或在「新建对话」中后台发起。';

    const activeProf = state.profilesSettings.profiles.find((p) => p.id === state.profilesSettings.selected);
    const threadProjEl = $('collab-active-project');
    const copyThreadPathBtn = $('btn-copy-thread-path');
    if (cur && cur.project_path) {
      const matchedProj = state.projects.find((p) => p.id === cur.project_id || p.path.toLowerCase() === cur.project_path.toLowerCase());
      threadProjEl.textContent = matchedProj ? matchedProj.name : cur.project_path.split(/[\\/]/).filter(Boolean).pop() || cur.project_path;
      threadProjEl.title = cur.project_path;
      copyThreadPathBtn.disabled = false;
    } else {
      threadProjEl.textContent = '—';
      threadProjEl.title = '';
      copyThreadPathBtn.disabled = true;
    }
    $('collab-active-profile').textContent = cur ? cur.profile_name : (activeProf ? activeProf.name : '—');
    $('hint-profile').textContent = activeProf ? activeProf.name : '—';
    $('collab-active-sandbox').textContent = cur ? (cur.sandbox + ' · ' + cur.approval_policy) : (state.permissions.sandbox + ' · ' + state.permissions.approvalPolicy);
    $('collab-backend-state').textContent = state.backendRunning ? '运行中 · app-server' : '按需待命 · 无头引擎';

    const unknownBanner = $('unknown-banner');
    unknownBanner.classList.toggle('hidden', !(cur && cur.state === 'outcome_unknown'));
    if (cur && cur.state === 'outcome_unknown') {
      $('unknown-note').textContent = cur.error_note || '该线程上次运行异常中断，需确认后解除挂起。';
    }

    const streamed = cur ? (state.streamBuffer[cur.thread_id] || '') : '';
    const replyText = streamed || (cur && cur.last_reply) || (cur && cur.error_note) || '暂无回复内容';
    $('collab-reply-box').textContent = replyText;

    let tokText = '';
    if (cur && cur.token_usage && typeof cur.token_usage === 'object') {
      const total = cur.token_usage.total || cur.token_usage.total_tokens || cur.token_usage.totalTokens;
      tokText = total ? (total + ' tok') : '';
    }
    $('collab-token-meta').textContent = tokText;

    const isBusyThread = Boolean(cur && (cur.state === 'running' || cur.state === 'starting' || cur.state === 'interrupting'));
    $('btn-send-followup').disabled = !cur || isBusyThread || state.paused || (cur && cur.state === 'outcome_unknown');
    $('btn-interrupt').disabled = !cur || !isBusyThread;

    $('perm-sandbox').value = state.permissions.sandbox;
    $('perm-approval').value = state.permissions.approvalPolicy;

    renderTraceItems($('trace-list'), 12);

    $('capture-pre').textContent = state.capture && Object.keys(state.capture).length
      ? JSON.stringify(state.capture, null, 2)
      : '尚无请求捕获';

    $('hint-mode').textContent = state.modeConfig.continuous ? '开' : '关';
    $('hint-mode').classList.toggle('accent', state.modeConfig.continuous);
    updateStickyFooter();

    renderStage(cur, shellState, tokText, replyText);
  }

  // Render View 2: Profiles
  function renderProfiles() {
    const ps = state.profilesSettings;
    const sel = $('prof-select');
    sel.replaceChildren();
    ps.profiles.forEach((p) => {
      const o = document.createElement('option');
      o.value = p.id;
      o.textContent = p.name;
      sel.appendChild(o);
    });
    const cur = ps.profiles.find((p) => p.id === state.editingProfileId)
      || ps.profiles.find((p) => p.id === ps.selected)
      || ps.profiles[0];
    if (!cur) return;
    state.editingProfileId = cur.id;
    sel.value = cur.id;

    const builtin = cur.id === WORK_PROFILE_ID;
    $('prof-builtin-badge').classList.toggle('hidden', !builtin);
    $('prof-default-enabled').checked = Boolean(ps.enabled);
    $('prof-name').value = cur.name;
    $('prof-work-origin').checked = cur.origin === 'work';
    $('prof-sandbox').value = cur.sandbox || '';
    $('prof-base-mode').value = cur.base.mode;
    $('prof-base').value = cur.base.text;
    $('prof-dev-mode').value = cur.developer.mode;
    $('prof-dev').value = cur.developer.text;
    $('prof-nontechnical').value = cur.nontechnical || 'native';
    $('prof-writing').value = cur.writing || 'native';

    ['prof-name', 'prof-work-origin', 'prof-sandbox', 'prof-base-mode', 'prof-dev-mode', 'prof-nontechnical', 'prof-writing', 'prof-del'].forEach((id) => {
      $(id).disabled = builtin;
    });
    $('prof-base').disabled = cur.base.mode === 'native';
    $('prof-base').readOnly = builtin;
    $('prof-dev').disabled = cur.developer.mode === 'native';
    $('prof-dev').readOnly = builtin;
  }

  // Render View 3: New Chat
  function renderNewChat() {
    const ncProj = $('nc-project');
    const oldProj = ncProj.value;
    ncProj.replaceChildren();
    if (!state.projects.length) {
      const o = document.createElement('option');
      o.value = '';
      o.textContent = '请先点右上角「＋ 登记项目」';
      ncProj.appendChild(o);
    } else {
      state.projects.forEach((p) => {
        const o = document.createElement('option');
        o.value = p.id;
        o.textContent = p.name + (p.source === 'codex' ? ' [Codex]' : '');
        ncProj.appendChild(o);
      });
      if (state.projects.some((p) => p.id === oldProj)) ncProj.value = oldProj;
    }
    syncProjectPreview('nc-project', 'nc-project-path', 'btn-copy-proj-path');

    const ncProf = $('nc-profile');
    const oldProf = ncProf.value;
    ncProf.replaceChildren();
    state.profilesSettings.profiles.forEach((p) => {
      const o = document.createElement('option');
      o.value = p.id;
      o.textContent = p.name;
      ncProf.appendChild(o);
    });
    ncProf.value = state.profilesSettings.profiles.some((p) => p.id === oldProf)
      ? oldProf
      : (state.profilesSettings.selected || (state.profilesSettings.profiles[0] && state.profilesSettings.profiles[0].id) || '');
  }

  // Render View 4: Mode Panel
  function renderModePanel() {
    const cfg = state.modeConfig;
    const meta = MODE_META[cfg.mode] || MODE_META.continuous;
    $('mode-meta-en').textContent = meta.en;
    $('mode-desc').textContent = meta.desc;
    $('mode-enabled-toggle').checked = Boolean(cfg.continuous);
    $('mode-toggle-label').textContent = '开启' + meta.name;
    Object.entries(modeButtons).forEach(([id, btn]) => btn.setAttribute('aria-selected', String(id === cfg.mode)));
    if (state.activeView !== 'mode') {
      navBtns.mode.lbl.textContent = meta.name;
    }

    $('mode-group-box').classList.toggle('hidden', cfg.mode !== 'group');
    $('mode-dev-box').classList.toggle('hidden', cfg.mode !== 'developer');

    const gp = $('mode-group-projects');
    gp.replaceChildren();
    if (!state.projects.length) {
      const n = document.createElement('div'); n.className = 'ph-note'; n.textContent = '尚无已登记项目'; gp.appendChild(n);
    } else {
      state.projects.forEach((p) => {
        const lbl = document.createElement('label'); lbl.className = 'check-list-item';
        const cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = p.id;
        cb.checked = (cfg.group.projectIds || []).includes(p.id);
        lbl.append(cb, p.name);
        gp.appendChild(lbl);
      });
    }

    const gProf = $('mode-group-profile');
    gProf.replaceChildren();
    const gBlank = document.createElement('option'); gBlank.value = ''; gBlank.textContent = '请选择群组共用方案'; gProf.appendChild(gBlank);
    state.profilesSettings.profiles.forEach((p) => {
      const o = document.createElement('option'); o.value = p.id; o.textContent = p.name; gProf.appendChild(o);
    });
    gProf.value = cfg.group.profileId || '';

    const dp = $('mode-dev-projects');
    dp.replaceChildren();
    if (!state.projects.length) {
      const n = document.createElement('div'); n.className = 'ph-note'; n.textContent = '尚无已登记项目'; dp.appendChild(n);
    } else {
      state.projects.forEach((p) => {
        const wrap = document.createElement('div');
        const lbl = document.createElement('label'); lbl.className = 'field-label'; lbl.textContent = p.name;
        const sel = document.createElement('select'); sel.dataset.projectId = p.id;
        const b = document.createElement('option'); b.value = ''; b.textContent = '不加入'; sel.appendChild(b);
        state.profilesSettings.profiles.forEach((pr) => {
          const o = document.createElement('option'); o.value = pr.id; o.textContent = pr.name; sel.appendChild(o);
        });
        sel.value = (cfg.developer && cfg.developer[p.id]) || '';
        wrap.append(lbl, sel);
        dp.appendChild(wrap);
      });
    }
  }

  function renderAll() {
    renderCollab();
    renderProfiles();
    renderNewChat();
    renderModePanel();
  }

  // Bootstrap & SSE
  async function loadBootstrap(silent) {
    const data = await api('GET', '/api/bootstrap');
    if (data.accent_color) applyWindowsAccent(data.accent_color);
    state.paused = Boolean(data.paused);
    state.backendRunning = Boolean(data.backend_running);
    state.projects = data.projects || [];
    state.profilesSettings = data.profiles_settings || state.profilesSettings;
    state.modeConfig = data.mode_config || state.modeConfig;
    state.permissions = data.permissions || state.permissions;
    state.threads = data.threads || [];
    state.traces = data.traces || [];
    const mergedArts = new Map();
    state.artifacts.forEach((a) => { if (a && a.id) mergedArts.set(a.id, a); });
    (data.artifacts || []).forEach((a) => {
      if (!a || !a.id) return;
      const prev = mergedArts.get(a.id);
      if (!prev || (a.updated_at || 0) >= (prev.updated_at || 0)) mergedArts.set(a.id, a);
    });
    state.artifacts = Array.from(mergedArts.values()).sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0)).slice(0, 40);
    state.capture = data.capture || {};
    renderAll();
    state.traces.forEach((tr) => {
      const trId = tr.id != null ? String(tr.id) : (String(tr.created_at || '') + '|' + String(tr.msg || ''));
      state.seenTraceIds.add(trId);
    });
    state.seenArtifactIds = new Set(state.artifacts.map((a) => a.id).filter(Boolean));
    state.tracesBootstrapped = true;
    if (!silent) {
      setFoot(state.paused ? '已暂停介入 · 仅保留监听' : '通道已连接 · 就绪');
    }
  }

  function startSse() {
    const url = '/api/events?since=' + state.lastSeq;
    fetch(url, { headers: { 'X-Companion-Token': TOKEN } })
      .then(async (resp) => {
        if (!resp.ok || !resp.body) throw new Error('SSE ' + resp.status);
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const frames = buf.split('\n\n');
          buf = frames.pop() || '';
          for (const frame of frames) {
            let evType = '';
            let evData = '';
            for (const line of frame.split('\n')) {
              if (line.startsWith('id:')) state.lastSeq = Math.max(state.lastSeq, parseInt(line.slice(3).trim(), 10) || 0);
              else if (line.startsWith('event:')) evType = line.slice(6).trim();
              else if (line.startsWith('data:')) evData += line.slice(5).trim();
            }
            if (!evData) continue;
            try {
              const parsed = JSON.parse(evData);
              if (evType === 'stage_changed' && parsed.payload) {
                state.liveStage = parsed.payload.stage || 'thinking';
                state.liveStageDetail = parsed.payload.detail || '';
                pulseSignal(3, state.liveStage === 'writing' ? 'return' : 'forward');
                renderCollab();
              } else if (evType === 'delta' && parsed.payload && parsed.payload.thread_id) {
                const tid = parsed.payload.thread_id;
                state.liveStage = 'writing';
                state.streamBuffer[tid] = (state.streamBuffer[tid] || '') + (parsed.payload.delta || '');
                pulseSignal(2, 'return');
                if (state.selectedThreadId === tid) {
                  $('collab-reply-box').textContent = state.streamBuffer[tid];
                  $('stage-reply-box').textContent = state.streamBuffer[tid];
                  renderHudStream(state.streamBuffer[tid], 'running');
                }
              } else if (evType === 'artifact_updated' && parsed.payload) {
                const art = parsed.payload;
                if (art.thread_id && state.surface === 'stage') state.selectedThreadId = art.thread_id;
                const idx = state.artifacts.findIndex((a) => a.id === art.id);
                if (idx >= 0) state.artifacts[idx] = art;
                else state.artifacts.push(art);
                pulseSignal(3, 'forward');
                renderCollab();
                if (art.id) state.seenArtifactIds.add(art.id);
              } else {
                if (evType === 'thread_updated' && parsed.payload) {
                  if (parsed.payload.state === 'running' || parsed.payload.state === 'starting') {
                    if (parsed.payload.thread_id) state.selectedThreadId = parsed.payload.thread_id;
                    pulseSignal(3, 'forward');
                    if (state.surface === 'stage' && state.layoutMode !== 'wide' && !state.manualCollapsed) {
                      setLayoutMode('wide', true);
                    }
                  } else {
                    delete state.streamBuffer[parsed.payload.thread_id];
                    state.liveStage = 'idle';
                    state.liveStageDetail = '';
                    stopSignalImmediate();
                  }
                } else if (evType === 'trace_added') {
                  pulseSignal(2, 'forward');
                }
                loadBootstrap(true).catch(() => {});
              }
            } catch (_) {}
          }
        }
      })
      .catch(() => {})
      .finally(() => setTimeout(startSse, 1500));
  }

  // Event Bindings
  $('btn-refresh').addEventListener('click', () => loadBootstrap().catch((e) => setFoot(e.message, true)));
  $('collab-thread-select').addEventListener('change', (e) => { state.selectedThreadId = e.target.value; renderCollab(); });
  $('btn-copy-thread-path').addEventListener('click', () => {
    const cur = currentThread();
    copyPathText(cur && cur.project_path);
  });
  $('nc-project').addEventListener('change', () => syncProjectPreview('nc-project', 'nc-project-path', 'btn-copy-proj-path'));
  $('btn-copy-proj-path').addEventListener('click', () => {
    const found = state.projects.find((p) => p.id === $('nc-project').value);
    copyPathText(found && found.path);
  });
  $('nc-project-path').addEventListener('click', () => {
    const found = state.projects.find((p) => p.id === $('nc-project').value);
    copyPathText(found && found.path);
  });
  $('stage-btn-copy-path').addEventListener('click', () => {
    const found = state.projects.find((p) => p.id === state.stageProjectId);
    copyPathText(found && found.path);
  });

  // Tactical Camera Controls + Mouse Drag Panning
  $('btn-cam-auto').addEventListener('click', () => {
    state.camAuto = true;
    syncCamButtons();
    const arts = Object.values(state.flowNodes).filter((n) => n.kind !== 'agy' && n.kind !== 'cdx' && n.kind !== 'group');
    if (arts.length) cameraFocusNode(arts[arts.length - 1].id);
    else cameraFit();
  });
  $('btn-cam-fit').addEventListener('click', () => {
    state.camAuto = false;
    cameraFit();
  });

  (function bindCameraDrag() {
    const vp = $('stage-flow-viewport');
    if (!vp) return;
    let dragging = false;
    let startX = 0, startY = 0, baseX = 0, baseY = 0;
    vp.addEventListener('pointerdown', (e) => {
      if (e.target.closest('.flow-node.clickable') || e.target.closest('.ef-hud-stream')) return;
      dragging = true;
      startX = e.clientX; startY = e.clientY;
      baseX = state.camX; baseY = state.camY;
      state.camAuto = false;
      syncCamButtons();
      vp.classList.add('dragging');
      vp.setPointerCapture(e.pointerId);
    });
    vp.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      applyCamera(baseX + (e.clientX - startX), baseY + (e.clientY - startY), state.camScale);
    });
    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      vp.classList.remove('dragging');
    };
    vp.addEventListener('pointerup', endDrag);
    vp.addEventListener('pointercancel', endDrag);
    window.addEventListener('resize', () => {
      if (state.surface === 'stage') {
        if (state.focusedNodeId && state.flowNodes[state.focusedNodeId]) cameraFocusNode(state.focusedNodeId);
        else cameraFit();
      }
    });
  })();

  stagePrimaryBtn.addEventListener('click', async () => {
    const cur = currentThread();
    const shellState = win.dataset.state;
    try {
      if (shellState === 'running') {
        await api('POST', '/api/estop', {});
        stopSignalImmediate();
        setFoot('已紧急中断并暂停 Codex 介入');
      } else if (shellState === 'unknown' && cur) {
        await api('POST', '/api/control', { action: 'resolve_unknown', thread_id: cur.thread_id });
        setFoot('已解除挂起');
      } else {
        const action = state.paused ? 'resume' : 'pause';
        await api('POST', '/api/control', { action });
        setFoot(action === 'pause' ? '已暂停 Codex 介入' : '已恢复 Codex 介入');
      }
      await loadBootstrap(true);
    } catch (e) { setFoot(e.message, true); }
  });

  $('btn-send-followup').addEventListener('click', async () => {
    const cur = currentThread();
    const prompt = $('collab-followup').value.trim();
    if (!cur || !prompt) { setFoot('请输入追问内容', true); return; }
    $('collab-followup').value = '';
    setFoot('正在向副手发送追问…');
    try {
      await api('POST', '/api/threads/' + encodeURIComponent(cur.thread_id) + '/turns', { prompt, actor: 'user', wait: false });
      setFoot('追问已派发');
      await loadBootstrap(true);
    } catch (e) { setFoot(e.message, true); }
  });

  $('btn-interrupt').addEventListener('click', async () => {
    const cur = currentThread();
    if (!cur) return;
    try {
      await api('POST', '/api/threads/' + encodeURIComponent(cur.thread_id) + '/interrupt', {});
      setFoot('已中断当前轮次');
      await loadBootstrap(true);
    } catch (e) { setFoot(e.message, true); }
  });

  $('btn-resolve-unknown').addEventListener('click', async () => {
    const cur = currentThread();
    if (!cur) return;
    try {
      await api('POST', '/api/control', { action: 'resolve_unknown', thread_id: cur.thread_id });
      setFoot('已解除挂起');
      await loadBootstrap(true);
    } catch (e) { setFoot(e.message, true); }
  });

  async function savePermissions() {
    try {
      state.permissions = await api('PUT', '/api/permissions', {
        sandbox: $('perm-sandbox').value,
        approvalPolicy: $('perm-approval').value,
      });
      renderCollab();
      setFoot('全局默认权限已更新：' + state.permissions.sandbox);
    } catch (e) { setFoot(e.message, true); }
  }
  $('perm-sandbox').addEventListener('change', savePermissions);
  $('perm-approval').addEventListener('change', savePermissions);

  $('btn-copy-trace').addEventListener('click', () => {
    const text = state.traces.map((t) => '[' + fmtTime(t.created_at) + '] ' + String(t.actor).toUpperCase() + ': ' + t.msg).join('\n');
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).catch(() => {});
    setFoot('已复制介入脉络');
  });

  // Profile editor events
  $('prof-select').addEventListener('change', (e) => { state.editingProfileId = e.target.value; renderProfiles(); });
  $('prof-base-mode').addEventListener('change', () => { $('prof-base').disabled = $('prof-base-mode').value === 'native'; });
  $('prof-dev-mode').addEventListener('change', () => { $('prof-dev').disabled = $('prof-dev-mode').value === 'native'; });

  function createDraftProfile() {
    const id = 'p-' + Date.now();
    const fresh = {
      id,
      name: '新副手方案 ' + (state.profilesSettings.profiles.length + 1),
      origin: 'codex',
      base: { mode: 'native', text: '' },
      developer: { mode: 'replace', text: '' },
      nontechnical: 'native',
      writing: 'native',
    };
    state.profilesSettings.profiles.unshift(fresh);
    state.editingProfileId = id;
    renderProfiles();
    setSurface('dev');
    setView('profiles');
    $('prof-name').focus();
    setFoot('已新建草稿方案，填写后点击保存');
  }
  $('nav-quick-new').addEventListener('click', () => { closeModeDrawer(); createDraftProfile(); });
  $('prof-add').addEventListener('click', createDraftProfile);

  $('prof-del').addEventListener('click', async () => {
    const curId = state.editingProfileId;
    if (curId === WORK_PROFILE_ID) return;
    const nextProfiles = state.profilesSettings.profiles.filter((p) => p.id !== curId);
    if (!nextProfiles.length) { setFoot('至少保留一个方案', true); return; }
    const nextSelected = state.profilesSettings.selected === curId ? nextProfiles[0].id : state.profilesSettings.selected;
    try {
      state.profilesSettings = await api('PUT', '/api/profiles', {
        version: 1,
        enabled: state.profilesSettings.enabled,
        selected: nextSelected,
        profiles: nextProfiles,
      });
      state.editingProfileId = state.profilesSettings.selected;
      renderAll();
      setFoot('已删除方案');
    } catch (e) { setFoot(e.message, true); }
  });

  // New Chat: register project
  $('btn-toggle-add-proj').addEventListener('click', () => {
    $('add-proj-box').classList.toggle('hidden');
    if (!$('add-proj-box').classList.contains('hidden')) $('new-proj-path').focus();
  });
  $('btn-add-proj').addEventListener('click', async () => {
    const path = $('new-proj-path').value.trim();
    const name = $('new-proj-name').value.trim();
    if (!path) { setFoot('请输入本地项目路径', true); return; }
    try {
      await api('POST', '/api/projects', { path, name: name || undefined });
      $('new-proj-path').value = '';
      $('new-proj-name').value = '';
      $('add-proj-box').classList.add('hidden');
      await loadBootstrap(true);
      setFoot('项目已登记');
    } catch (e) { setFoot(e.message, true); }
  });

  // Dev Sticky Footer Primary Action
  footBtn.addEventListener('click', async () => {
    if (state.busy) return;
    state.busy = true;
    try {
      if (state.activeView === 'collab') {
        const action = state.paused ? 'resume' : 'pause';
        await api('POST', '/api/control', { action });
        setFoot(action === 'pause' ? '已暂停 Codex 介入' : '已恢复 Codex 介入');
        await loadBootstrap(true);
      } else if (state.activeView === 'profiles') {
        const cur = state.profilesSettings.profiles.find((p) => p.id === state.editingProfileId);
        if (!cur) return;
        let updated = cur;
        if (cur.id !== WORK_PROFILE_ID) {
          updated = {
            ...cur,
            name: $('prof-name').value.trim() || '未命名方案',
            origin: $('prof-work-origin').checked ? 'work' : 'codex',
            base: { mode: $('prof-base-mode').value, text: $('prof-base').value },
            developer: { mode: $('prof-dev-mode').value, text: $('prof-dev').value },
            nontechnical: $('prof-nontechnical').value,
            writing: $('prof-writing').value,
          };
          const sb = $('prof-sandbox').value;
          if (sb) updated.sandbox = sb; else delete updated.sandbox;
        }
        const nextProfiles = state.profilesSettings.profiles.map((p) => (p.id === cur.id ? updated : p));
        state.profilesSettings = await api('PUT', '/api/profiles', {
          version: 1,
          enabled: $('prof-default-enabled').checked,
          selected: cur.id,
          profiles: nextProfiles,
        });
        renderAll();
        $('nc-profile').value = state.profilesSettings.selected;
        setFoot('已保存并同步至 profiles.json');
      } else if (state.activeView === 'newchat') {
        const project = $('nc-project').value;
        const profile_id = $('nc-profile').value;
        const prompt = $('nc-prompt').value.trim();
        const sandbox = $('nc-sandbox').value || undefined;
        const origin = $('nc-work-origin').checked ? 'work' : 'codex';
        if (!project) throw new Error('请先登记并选择目标项目');
        if (!prompt) throw new Error('请输入首条任务指令');
        setFoot('正在发起无头副手线程…');
        const created = await api('POST', '/api/threads', {
          project,
          profile_id,
          origin,
          sandbox,
          prompt,
          actor: 'user',
          wait: false,
        });
        $('nc-prompt').value = '';
        if (created.thread && created.thread.thread_id) state.selectedThreadId = created.thread.thread_id;
        setView('collab');
        setFoot('副手线程已启动');
        await loadBootstrap(true);
      } else if (state.activeView === 'mode') {
        const cfg = { ...state.modeConfig };
        if (cfg.mode === 'continuous') {
          cfg.continuous = !cfg.continuous;
        } else {
          cfg.continuous = $('mode-enabled-toggle').checked;
          if (cfg.mode === 'group') {
            cfg.group = {
              projectIds: Array.from(document.querySelectorAll('#mode-group-projects input:checked'), (i) => i.value),
              profileId: $('mode-group-profile').value,
            };
          } else if (cfg.mode === 'developer') {
            const dev = {};
            document.querySelectorAll('#mode-dev-projects select[data-project-id]').forEach((s) => {
              if (s.value) dev[s.dataset.projectId] = s.value;
            });
            cfg.developer = dev;
          }
        }
        state.modeConfig = await api('PUT', '/api/mode', cfg);
        renderAll();
        setFoot('模式设置已保存');
      }
    } catch (e) {
      setFoot(e.message, true);
    } finally {
      state.busy = false;
    }
  });

  // Init on Rose-Magenta Industrial Telemetry Stage
  initTelemetryBars();
  setSurface('stage');
  loadBootstrap()
    .then(() => startSse())
    .catch((e) => setFoot('连接失败：' + e.message, true));
})();
