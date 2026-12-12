(function () {
  'use strict';

  const WORK_PROFILE_ID = 'builtin-work';
  const AUDIT_PROFILE_ID = 'builtin-audit';
  const isBuiltinProfile = (id) => id === WORK_PROFILE_ID || id === AUDIT_PROFILE_ID;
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

  async function api(method, path, body, timeoutMs = 12000) {
    const headers = { 'X-Companion-Token': TOKEN };
    const init = { method, headers };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    const controller = new AbortController();
    init.signal = controller.signal;
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const resp = await fetch(path, init);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
      return data;
    } finally { clearTimeout(timer); }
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
    state.accentHex = hex;
    const root = document.documentElement.style;
    root.setProperty('--ph-stage-accent', hex);
    root.setProperty('--ph-stage-hairline', hexToRgba(hex, 0.45));
    root.setProperty('--ph-stage-whisper', hexToRgba(hex, 0.12));
    root.setProperty('--ph-stage-wipe', hexToRgba(hex, 0.16));
    syncWindowChromeTheme();
  }

  const state = {
    surface: 'stage', // 'stage' (rose-magenta showcase) | 'dev' (purple developer console)
    activeView: 'collab',
    engine: 'codex', // 'codex' | 'deepseek'
    dshTheme: 'amber', // 'amber' | 'cobalt' | 'slate'
    dshState: null,
    accentHex: '#EA005E',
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
    prevCurveGeom: {},
    flowPlansByThread: {},
    reflowAnimFrame: 0,
    // Project context hydration & live-read telemetry state
    contextState: null,
    ctxOpen: false,
    ctxSettleTimer: 0,
    lastCtxPhase: '',
    lastCtxTarget: '',
    seenCtxPaths: new Set(),
    serverStartedAt: 0,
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

  const DSH_PALETTES = {
    amber: {
      dark: { caption: '#09090b', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
      light: { caption: '#141417', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
    },
    cobalt: {
      dark: { caption: '#09090b', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
      light: { caption: '#141417', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
    },
    slate: {
      dark: { caption: '#09090b', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
      light: { caption: '#141417', border: '#ffdd00', text: '#ffdd00', accent: '#ffdd00' },
    },
  };

  let lastChromeTheme = "";
  function syncWindowChromeTheme() {
    const isLight = document.body.classList.contains('light');
    const modeKey = isLight ? 'light' : 'dark';
    let spec;
    if (state.engine === 'deepseek') {
      const pal = DSH_PALETTES[state.dshTheme] || DSH_PALETTES.amber;
      spec = pal[modeKey];
      document.title = 'DeepSeek 应急副手 · PromptHelper Companion';
    } else if (state.surface === 'dev') {
      spec = isLight
        ? { caption: '#f5f3ff', border: '#6246ea', text: '#1e1b4b', accent: '#6246ea' }
        : { caption: '#141022', border: '#8e75f5', text: '#ede9fe', accent: '#8e75f5' };
      document.title = 'Codex 开发者 · PromptHelper Companion';
    } else {
      spec = isLight
        ? { caption: '#fafafa', border: state.accentHex || '#EA005E', text: '#111114', accent: state.accentHex || '#EA005E' }
        : { caption: '#0d0d0f', border: state.accentHex || '#EA005E', text: '#f4f4f6', accent: state.accentHex || '#EA005E' };
      document.title = 'Codex 副手 · PromptHelper Companion';
    }
    const metaTheme = $('meta-theme-color');
    if (metaTheme) metaTheme.setAttribute('content', spec.caption);
    const pill = $('titlebar-mode-pill');
    if (pill) {
      pill.textContent = state.engine === 'deepseek'
        ? 'DSH-AUX'
        : (state.surface === 'dev' ? 'DEV' : 'CODEX');
    }
    const fav = $('dynamic-favicon');
    if (fav) {
      const bg = encodeURIComponent(isLight ? '#ffffff' : '#111113');
      const dot = encodeURIComponent(spec.accent);
      fav.setAttribute('href', `data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' rx='3' fill='${bg}'/%3E%3Ccircle cx='8' cy='8' r='3.5' fill='${dot}'/%3E%3C/svg%3E`);
    }
    const themeKey = JSON.stringify([spec.caption, spec.border, spec.text, isLight]);
    if (themeKey === lastChromeTheme) return;
    lastChromeTheme = themeKey;
    api('POST', '/api/window/theme', {
      caption: spec.caption,
      border: spec.border,
      text: spec.text,
      dark: !isLight,
    }).catch(() => {});
  }

  function applyEngineState(engine, dshTheme) {
    const nextEngine = engine === 'deepseek' ? 'deepseek' : 'codex';
    const nextTheme = DSH_PALETTES[dshTheme] ? dshTheme : (state.dshTheme || 'amber');
    state.engine = nextEngine;
    state.dshTheme = nextTheme;
    win.dataset.engine = nextEngine;
    win.dataset.dshTheme = nextTheme;
    const engBtn = $('btn-engine-toggle');
    if (engBtn) {
      engBtn.setAttribute('aria-pressed', String(nextEngine === 'deepseek'));
      engBtn.title = nextEngine === 'deepseek'
        ? '点击退出 DeepSeek 接管并恢复 Codex 副手'
        : '切换 DeepSeek Harness 应急接管模式（自动封存 Codex 额度）';
    }
    const brandTag = $('stage-brand-tag');
    if (brandTag) brandTag.textContent = nextEngine === 'deepseek' ? 'ENDFIELD // DSH-AUX' : 'ENDFIELD // CDX';
    if (nextEngine === 'deepseek' && state.surface === 'dev') {
      setSurface('stage');
    } else {
      $('chrome-title').textContent = nextEngine === 'deepseek'
        ? 'DEEPSEEK · AUX'
        : (state.surface === 'dev' ? 'CODEX · DEV' : 'CODEX');
      syncWindowChromeTheme();
    }
  }

  function setSurface(next, initial = false) {
    if (state.engine === 'deepseek' && next === 'dev') return;
    state.surface = next;
    const isDev = next === 'dev';
    win.dataset.surface = next;
    $('surface-stage').classList.toggle('hidden', isDev);
    $('surface-dev').classList.toggle('hidden', !isDev);
    $('chrome-title').textContent = state.engine === 'deepseek'
      ? 'DEEPSEEK · AUX'
      : (isDev ? 'CODEX · DEV' : 'CODEX');
    $('surface-toggle-label').textContent = isDev ? '主屏' : '开发者';
    if (!initial) requestWindowResize(isDev ? 'dev' : state.layoutMode);
    syncWindowChromeTheme();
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

  // Own Custom Frameless Titlebar Window Controls (pywebview.api + Win32 fallback)
  async function invokeWindowControl(action) {
    const pw = window.pywebview && window.pywebview.api;
    try {
      if (pw) {
        if (action === 'minimize' && typeof pw.minimize === 'function') { await pw.minimize(); return; }
        if (action === 'maximize' && typeof pw.toggle_maximize === 'function') { await pw.toggle_maximize(); return; }
        if (action === 'close' && typeof pw.close === 'function') { await pw.close(); return; }
      }
    } catch (_) {}
    api('POST', '/api/window/control', { action }).catch(() => {});
  }
  const btnWinMin = $('win-btn-min');
  const btnWinMax = $('win-btn-max');
  const btnWinClose = $('win-btn-close');
  const tbDrag = $('titlebar-drag');
  if (btnWinMin) btnWinMin.addEventListener('click', () => invokeWindowControl('minimize'));
  if (btnWinMax) btnWinMax.addEventListener('click', () => invokeWindowControl('maximize'));
  if (btnWinClose) btnWinClose.addEventListener('click', () => invokeWindowControl('close'));
  if (tbDrag) {
    tbDrag.addEventListener('mousedown', (e) => {
      if (e.button !== 0 || e.detail !== 1) return;
      const pw = window.pywebview && window.pywebview.api;
      if (pw && typeof pw.start_drag === 'function') {
        e.preventDefault();
        pw.start_drag().catch(() => {});
      }
    });
    tbDrag.addEventListener('dblclick', () => invokeWindowControl('maximize'));
  }
  $('btn-surface-toggle').addEventListener('click', () => setSurface(state.surface === 'stage' ? 'dev' : 'stage'));
  $('stage-open-dev').addEventListener('click', () => setSurface('dev'));
  $('btn-engine-toggle').addEventListener('click', async () => {
    if (state.busy) return;
    const nextEngine = state.engine === 'deepseek' ? 'codex' : 'deepseek';
    try {
      const res = await api('POST', '/api/engine', { engine: nextEngine, dshTheme: state.dshTheme });
      state.paused = Boolean(res.paused);
      applyEngineState(res.engine_config.engine, res.engine_config.dshTheme);
      await loadBootstrap(true);
      setFoot(nextEngine === 'deepseek'
        ? 'DSH 应急接管已开启 · Codex 已自动停用保额'
        : '已退出 DSH 接管 · Codex 副手通道已恢复');
    } catch (e) { setFoot(e.message, true); }
  });
  document.querySelectorAll('[data-dsh-swatch]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const theme = btn.getAttribute('data-dsh-swatch');
      if (!theme) return;
      applyEngineState(state.engine, theme);
      try {
        await api('POST', '/api/engine', { engine: state.engine, dshTheme: theme });
      } catch (_) {}
    });
  });

  // Theme toggle
  const btnTheme = $('btn-theme');
  function applyTheme(light) {
    document.body.classList.toggle('light', light);
    btnTheme.textContent = light ? '深色' : '浅色';
    try { localStorage.setItem('ph-companion-theme', light ? 'light' : 'dark'); } catch (_) {}
    syncWindowChromeTheme();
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
    const isDsh = state.engine === 'deepseek';
    const pool = isDsh
      ? state.threads.filter((t) => String(t.thread_id || '').startsWith('dsh-'))
      : state.threads.filter((t) => !String(t.thread_id || '').startsWith('dsh-'));
    if (!pool.length) return null;
    // Always prioritize an actively running thread on Stage so new delegations auto-focus & auto-expand!
    const activeRunning = pool.find((t) => t.state === 'running' || t.state === 'starting');
    if (activeRunning && state.surface === 'stage') {
      state.selectedThreadId = activeRunning.thread_id;
      return activeRunning;
    }
    return pool.find((t) => t.thread_id === state.selectedThreadId) || pool[0];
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
      rig.style.transform = `translate(${Math.round(tx)}px, ${Math.round(ty)}px) scale(${scale.toFixed(3)})`;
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
    svg.querySelectorAll('.flow-curve.long-arc.lit').forEach((el) => el.classList.remove('lit'));
    const nd = state.flowNodes[state.focusedNodeId];
    if (!nd) return;
    const targetEl = svg.querySelector(`[data-node-id="${CSS.escape(nd.id)}"]`);
    if (targetEl) targetEl.classList.add('focused');
    svg.querySelectorAll('.flow-curve.long-arc').forEach((el) => {
      if (el.getAttribute('data-to-id') === nd.id || el.getAttribute('data-from-id') === nd.id) {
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
    // Match the live artifact cache: twelve multi-node groups must not lose their
    // siblings before the density guard has even seen them.
    const items = threadArts.slice(-40);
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

    // Parabolic Contour + Real Multi-Chain Join Topology:
    // - Borrowed from d3-flextree: exact X-interval top/bottom contour fitting (no boxy bounding-rect waste).
    // - Borrowed from elkjs: center-heavy parabolic symmetry (longest chains near axis, shorter wings outside)
    //   and real solid convergence (Join) edges when a new node genuinely merges results from >=2 chains.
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

    const MAX_DIRECT = 4;
    const grpW = 98;
    const grpH = 28;
    const railGapY = 10;
    const padY = 32;
    const chainGapX = 24;
    const forkGapX = 30;
    const relayGapX = 26;
    const joinGapX = 36;
    const agyX = 20, agyW = 68, agyH = 42;
    const cdxX = 122, cdxW = 86, cdxH = 50;

    // Step 1: Build compact local shapes for each group (1 rail for <=3 nodes, max 2 rails for >=4 nodes).
    const builtGroups = [];
    const nodeToGroup = new Map();
    let globalIdx = 0;

    groupOrder.forEach((gname, orderIdx) => {
      const children = groupMap.get(gname);
      const indexed = children.map((nd, i) => ({
        nd,
        plate: plateFor(nd.kind),
        seq: String(globalIdx + i + 1).padStart(2, '0'),
      }));
      globalIdx += children.length;

      let rails;
      if (indexed.length <= 3) {
        rails = [indexed];
      } else {
        const reads = indexed.filter((item) => item.nd.kind === 'file_read');
        const nonReads = indexed.filter((item) => item.nd.kind !== 'file_read');
        if (reads.length > 0 && nonReads.length > 0) {
          rails = [nonReads, reads];
        } else {
          const split = Math.ceil(indexed.length / 2);
          rails = [indexed.slice(0, split), indexed.slice(split)];
        }
      }

      const railHeights = rails.map((rail) => Math.max(...rail.map((it) => it.plate.h)));
      const childLayouts = [];
      const railTails = [];
      let localTop = -grpH / 2;
      let localBottom = grpH / 2;
      let localMaxX = grpW;

      const placeRail = (rail, railCY, firstGapX, waveAmp = 0, waveDir = 1) => {
        let parent = null;
        // Subtle vertical wave stagger (e.g. +7 / -6 / +5 px) turns rigid straight bars into graceful micro S-curves
        // while adding almost zero height to the parabolic envelope.
        const waveCycle = [0, 1, -0.85, 0.7, -0.6];
        rail.forEach((item, idx) => {
          const stepGap = idx === 0 ? firstGapX : (chainGapX + (idx % 2 === 1 ? 8 : 0));
          const x = parent ? (parent.x + parent.w + stepGap) : (grpW + stepGap);
          const dy = waveAmp ? Math.round(waveCycle[idx % waveCycle.length] * waveAmp * waveDir) : 0;
          const cy = railCY + dy;
          const rec = {
            nd: item.nd,
            ...item.plate,
            x,
            y: cy - item.plate.h / 2,
            cy,
            parentBox: parent,
            seq: item.seq,
            hasOutputPort: false,
          };
          if (parent) parent.hasOutputPort = true;
          childLayouts.push(rec);
          localTop = Math.min(localTop, rec.y);
          localBottom = Math.max(localBottom, rec.y + rec.h);
          localMaxX = Math.max(localMaxX, rec.x + rec.w);
          parent = rec;
        });
        if (parent) railTails.push(parent);
      };

      if (rails.length === 1) {
        // Single-rail groups get a gentle +/-8px staggered rhythm so consecutive nodes flow with micro S-curves.
        const dir = orderIdx % 2 === 0 ? 1 : -1;
        placeRail(rails[0], 0, chainGapX + 6, rails[0].length > 1 ? 8 : 0, dir);
      } else {
        const totalRailH = railHeights[0] + railGapY + railHeights[1];
        const r0CY = -totalRailH / 2 + railHeights[0] / 2;
        const r1CY = totalRailH / 2 - railHeights[1] / 2;
        // Dual-rail groups stagger their entry X (upper 28px, lower 46px) so the two rails never align like a grid.
        placeRail(rails[0], r0CY, forkGapX - 2, 5, -1);
        placeRail(rails[1], r1CY, forkGapX + 16, 5, 1);
      }

      const localBoxes = [
        { lx: 0, ly: -grpH / 2, w: grpW, h: grpH },
        ...childLayouts.map((ch) => ({ lx: ch.x, ly: ch.y, w: ch.w, h: ch.h })),
      ];

      const gl = {
        id: 'grp-' + gname,
        name: gname,
        orderIdx,
        isFat: rails.length > 1,
        isOutput: gname === 'OUTPUT',
        localTop,
        localBottom,
        height: localBottom - localTop,
        width: localMaxX,
        localBoxes,
        children: childLayouts,
        railTails,
        x: 0,
        cy: 0,
        incomingSources: [], // Empty => direct from CODEX; [src] => relay; [s1, s2, ...] => real multi-chain join!
        refGroupNames: new Set(),
      };
      children.forEach((nd) => nodeToGroup.set(nd.id, gname));
      builtGroups.push(gl);
    });

    // Identify real multi-chain merge groups: groups whose nodes genuinely reference artifacts from >=2 distinct upstream groups.
    const groupByName = new Map(builtGroups.map((g) => [g.name, g]));
    builtGroups.forEach((gl) => {
      gl.children.forEach((ch) => {
        (ch.nd.refs || []).forEach((refId) => {
          const srcGroup = nodeToGroup.get(refId);
          if (srcGroup && srcGroup !== gl.name && groupByName.has(srcGroup)) {
            gl.refGroupNames.add(srcGroup);
          }
        });
      });
      gl.isMerge = gl.refGroupNames.size >= 2;
    });

    // Step 2: Sticky per-thread plan (write-once placement memory for layout stability) + Parabolic placement order.
    const planKey = isStandby ? '' : (tid || '__global__');
    if (planKey && !state.flowPlansByThread[planKey]) {
      state.flowPlansByThread[planKey] = {};
    }
    const threadPlan = planKey ? state.flowPlansByThread[planKey] : null;

    // Locked groups restore first (in their original lock order) so they never jump or flip modes;
    // brand-new groups enter the 4-tier funnel afterwards (longest/heaviest forks first, real merges last).
    const lockedGroups = threadPlan
      ? builtGroups.filter((g) => Boolean(threadPlan[g.name])).sort((a, b) => threadPlan[a.name].seq - threadPlan[b.name].seq)
      : [];
    const freshGroups = threadPlan
      ? builtGroups.filter((g) => !threadPlan[g.name])
      : builtGroups.slice();

    const freshForks = freshGroups.filter((g) => !g.isMerge).sort((a, b) => {
      if (a.isOutput !== b.isOutput) return a.isOutput ? 1 : -1;
      return b.width - a.width || b.children.length - a.children.length || a.orderIdx - b.orderIdx;
    });
    const freshMerges = freshGroups.filter((g) => g.isMerge).sort((a, b) => a.orderIdx - b.orderIdx);
    const placementQueue = [...lockedGroups, ...freshForks, ...freshMerges];

    // Step 3: Exact 2D contour & asymmetric cubic Bezier crossing-budget helpers.
    const ORIGIN_Y = 600;
    const placedBoxes = [
      { x: agyX, y: ORIGIN_Y - agyH / 2, w: agyW, h: agyH },
      { x: cdxX, y: ORIGIN_Y - cdxH / 2, w: cdxW, h: cdxH },
    ];
    const placedCurves = [
      { x1: agyX + agyW, y1: ORIGIN_Y, c1x: (agyX + agyW + cdxX) / 2, c2x: (agyX + agyW + cdxX) / 2, x2: cdxX, y2: ORIGIN_Y, isLongArc: false },
    ];
    const placedGroups = [];
    const placedByName = new Map();
    let directCount = 0;

    const makeCurve = (x1, y1, x2, y2, bias = [0.5, 0.5], isLongArc = false) => {
      const dx = x2 - x1;
      return { x1, y1, c1x: x1 + dx * bias[0], c2x: x1 + dx * bias[1], x2, y2, bias, isLongArc };
    };

    const curveYAt = (c, x) => {
      let lo = 0, hi = 1;
      for (let i = 0; i < 32; i++) {
        const t = (lo + hi) / 2, u = 1 - t;
        const cx = u * u * u * c.x1 + 3 * u * u * t * c.c1x + 3 * u * t * t * c.c2x + t * t * t * c.x2;
        if (cx < x) lo = t; else hi = t;
      }
      const t = (lo + hi) / 2;
      return c.y1 + (c.y2 - c.y1) * t * t * (3 - 2 * t);
    };

    const curveBoxOverlapLen = (c, b, padY = 2) => {
      if (c.x1 >= c.x2) return Infinity;
      const left = Math.max(c.x1, b.x);
      const right = Math.min(c.x2, b.x + b.w);
      if (left >= right) return 0;
      const ya = curveYAt(c, left);
      const yz = curveYAt(c, right);
      if (Math.max(ya, yz) <= b.y - padY || Math.min(ya, yz) >= b.y + b.h + padY) return 0;
      return right - left;
    };

    const boxesOverlap = (a, b, mx = 10, my = 12) => !(
      a.x + a.w + mx <= b.x || b.x + b.w + mx <= a.x ||
      a.y + a.h + my <= b.y || b.y + b.h + my <= a.y
    );

    const contourSnapYs = (gl, ax, my = 12) => {
      let topLimit = Infinity;
      let bottomLimit = -Infinity;
      let hasOverlapX = false;
      for (const lb of gl.localBoxes) {
        const x1 = ax + lb.lx - 10;
        const x2 = ax + lb.lx + lb.w + 10;
        for (const pb of placedBoxes) {
          if (x2 <= pb.x || pb.x + pb.w <= x1) continue;
          hasOverlapX = true;
          topLimit = Math.min(topLimit, pb.y - my - (lb.ly + lb.h));
          bottomLimit = Math.max(bottomLimit, pb.y + pb.h + my - lb.ly);
        }
      }
      return hasOverlapX ? [topLimit, bottomLimit] : [ORIGIN_Y];
    };

    // Evaluate an anchor with crossing budget:
    // - Regular curves & merges: strictly 0 crossings.
    // - Long-arc overpass: 0 crossings preferred, or controlled underpass (<= 1 box, <= 260px covered).
    const evalAnchor = (gl, ax, ay, sources, opts = {}) => {
      const { portOffset = 0, bias = [0.5, 0.5], isLongArc = false, maxUnderpass = 0 } = opts;
      const srcPoints = sources.length
        ? sources.map((s) => ({ x: s.x + s.w, y: s.cy }))
        : [{ x: cdxX + cdxW, y: ORIGIN_Y + portOffset }];
      if (srcPoints.some((p) => p.x >= ax - 8)) return null;

      const candBoxes = gl.localBoxes.map((lb) => ({ x: ax + lb.lx, y: ay + lb.ly, w: lb.w, h: lb.h }));
      const incomingCurves = srcPoints.map((p) => makeCurve(p.x, p.y, ax, ay, bias, isLongArc));
      const internalCurves = [];
      gl.children.forEach((ch) => {
        const sx = ch.parentBox ? (ax + ch.parentBox.x + ch.parentBox.w) : (ax + grpW);
        const sy = ch.parentBox ? (ay + ch.parentBox.cy) : ay;
        internalCurves.push(makeCurve(sx, sy, ax + ch.x, ay + ch.cy, [0.5, 0.5], false));
      });

      // Boxes must never overlap each other, and existing non-long-arc curves must not be crossed by new boxes.
      for (const cb of candBoxes) {
        for (const pb of placedBoxes) {
          if (boxesOverlap(cb, pb)) return null;
        }
        for (const pc of placedCurves) {
          if (!pc.isLongArc && curveBoxOverlapLen(pc, cb, 2) > 0) return null;
        }
      }
      // Internal curves inside a group must never cross any existing box.
      for (const ic of internalCurves) {
        for (const pb of placedBoxes) {
          if (curveBoxOverlapLen(ic, pb, 2) > 0) return null;
        }
      }
      // Check incoming curves against crossing budget.
      let crossedCount = 0;
      let coveredLen = 0;
      for (const nc of incomingCurves) {
        for (const pb of placedBoxes) {
          const ov = curveBoxOverlapLen(nc, pb, 2);
          if (ov > 0) {
            crossedCount++;
            coveredLen += ov;
          }
        }
      }
      if (crossedCount > maxUnderpass || (crossedCount > 0 && coveredLen > 280)) return null;
      return { candBoxes, newCurves: [...incomingCurves, ...internalCurves], crossedCount, coveredLen };
    };

    const envBounds = (extraBoxes = []) => {
      let minY = Infinity, maxY = -Infinity, maxX = 0;
      const scan = (b) => {
        if (b.y < minY) minY = b.y;
        if (b.y + b.h > maxY) maxY = b.y + b.h;
        if (b.x + b.w > maxX) maxX = b.x + b.w;
      };
      placedBoxes.forEach(scan);
      extraBoxes.forEach(scan);
      return { minY, maxY, h: maxY - minY, maxX };
    };

    const cdxOutX = cdxX + cdxW;
    const COMFORT_H = 260;
    const TARGET_MAX_H = 320;
    const totalForkCount = builtGroups.filter((g) => !g.isMerge).length;
    const DESIRED_DIRECT = Math.min(MAX_DIRECT, totalForkCount);
    const LONG_ARC_BIASES = [[0.10, 0.30], [0.16, 0.42], [0.24, 0.56], [0.5, 0.5]];

    placementQueue.forEach((gl) => {
      const curEnv = envBounds();
      let chosen = null;

      // Sticky restore: if this group already has a locked plan in this thread, preserve its mode/sources/Y!
      // If an upstream group grew wider and encroaches on it, only slide right cleanly without changing its scheme.
      const saved = threadPlan ? threadPlan[gl.name] : null;
      if (saved) {
        const restoredSources = (saved.sourceGroups || [])
          .map((gName) => placedByName.get(gName))
          .filter(Boolean)
          .map((pg) => pg.railTails.reduce((best, t) => (!best || (t.x + t.w) > (best.x + best.w) ? t : best), null))
          .filter(Boolean);
        if (restoredSources.length === (saved.sourceGroups || []).length) {
          let ax = saved.x;
          const ay = saved.cy;
          const minSrcX = restoredSources.length
            ? Math.max(...restoredSources.map((s) => s.x + s.w)) + (saved.mode === 'merge' ? joinGapX : relayGapX)
            : cdxOutX + 26;
          if (ax < minSrcX) ax = Math.round(minSrcX);
          const opts = {
            portOffset: saved.portOffset || 0,
            bias: saved.bezierBias || [0.5, 0.5],
            isLongArc: saved.mode === 'long-arc',
            maxUnderpass: saved.mode === 'long-arc' ? 2 : 0,
          };
          // Only slide horizontally if needed to avoid box collision when an upstream group expanded.
          for (let tries = 0; tries < 24; tries++) {
            const candBoxes = gl.localBoxes.map((lb) => ({ x: ax + lb.lx, y: ay + lb.ly, w: lb.w, h: lb.h }));
            const collides = candBoxes.some((cb) => placedBoxes.some((pb) => boxesOverlap(cb, pb)));
            if (!collides) {
              const srcPoints = restoredSources.length
                ? restoredSources.map((s) => ({ x: s.x + s.w, y: s.cy }))
                : [{ x: cdxOutX, y: ORIGIN_Y + opts.portOffset }];
              const incomingCurves = srcPoints.map((p) => makeCurve(p.x, p.y, ax, ay, opts.bias, opts.isLongArc));
              const internalCurves = gl.children.map((ch) => {
                const sx = ch.parentBox ? (ax + ch.parentBox.x + ch.parentBox.w) : (ax + grpW);
                const sy = ch.parentBox ? (ay + ch.parentBox.cy) : ay;
                return makeCurve(sx, sy, ax + ch.x, ay + ch.cy, [0.5, 0.5], false);
              });
              chosen = {
                ax, ay, sources: restoredSources, mode: saved.mode,
                portOffset: opts.portOffset, bias: opts.bias, isLongArc: opts.isLongArc,
                candBoxes, newCurves: [...incomingCurves, ...internalCurves],
              };
              saved.x = ax; // Persist the gentle horizontal slide
              break;
            }
            ax += 28;
          }
        }
      }

      if (!chosen) {
        const candidates = [];
        const seenKeys = new Set();
        const pushCand = (ax, ay, sources, mode, opts = {}) => {
          const rx = Math.round(ax), ry = Math.round(ay);
          const bias = opts.bias || [0.5, 0.5];
          const portOffset = opts.portOffset || 0;
          const skey = sources.length ? sources.map((s) => s.nd.id).join(',') : `cdx:${portOffset}`;
          const key = `${mode}:${rx}:${ry}:${skey}:${bias[0]}:${bias[1]}`;
          if (seenKeys.has(key)) return;
          seenKeys.add(key);
          candidates.push({ ax: rx, ay: ry, sources, mode, portOffset, bias, isLongArc: mode === 'long-arc', maxUnderpass: opts.maxUnderpass || 0 });
        };

        // Tier 0: Real multi-chain convergence (Join) — connect >=2 upstream chains with solid curves.
        if (gl.isMerge) {
          const refGroups = [...gl.refGroupNames].map((name) => placedByName.get(name)).filter(Boolean);
          const rawSources = refGroups
            .map((pg) => pg.railTails.reduce((best, t) => (!best || (t.x + t.w) > (best.x + best.w) ? t : best), null))
            .filter(Boolean)
            .sort((a, b) => (b.x + b.w) - (a.x + a.w))
            .slice(0, 3);
          const sourceSets = [];
          if (rawSources.length >= 2) sourceSets.push(rawSources);
          if (rawSources.length === 3) {
            sourceSets.push([rawSources[0], rawSources[1]], [rawSources[0], rawSources[2]], [rawSources[1], rawSources[2]]);
          }
          sourceSets.forEach((srcs) => {
            const maxSrcX = Math.max(...srcs.map((s) => s.x + s.w));
            const avgY = srcs.reduce((sum, s) => sum + s.cy, 0) / srcs.length;
            for (const gap of [joinGapX, joinGapX + 18, joinGapX + 36]) {
              const ax = maxSrcX + gap;
              pushCand(ax, avgY, srcs, 'merge');
              srcs.forEach((s) => {
                pushCand(ax, s.cy, srcs, 'merge');
                pushCand(ax, s.cy - 28, srcs, 'merge');
                pushCand(ax, s.cy + 28, srcs, 'merge');
              });
              contourSnapYs(gl, ax).forEach((sy) => pushCand(ax, sy, srcs, 'merge'));
              pushCand(ax, curEnv.minY - 12 - gl.localBottom, srcs, 'merge');
              pushCand(ax, curEnv.maxY + 12 - gl.localTop, srcs, 'merge');
            }
          });
        }

        // Tier 1: Near-field direct-from-CODEX parabolic anchors (curved parabolic nose).
        if (!gl.isMerge && directCount < MAX_DIRECT) {
          const xSlots = directCount === 0
            ? [276]
            : (directCount === 1 ? [254, 266] : (gl.isFat ? [262, 286] : [234, 246]));
          for (const xs of xSlots) {
            pushCand(xs, ORIGIN_Y, [], 'direct');
            contourSnapYs(gl, xs).forEach((sy) => pushCand(xs, sy, [], 'direct'));
            placedBoxes.forEach((b) => {
              if (b.x + b.w >= 220) {
                pushCand(xs, b.y - 12 - gl.localBottom, [], 'direct');
                pushCand(xs, b.y + b.h + 12 - gl.localTop, [], 'direct');
              }
            });
          }
        }

        // Tier 2 & 3: Outer-Rim Single-Segment Long-Arc Overpass from CODEX's single central hub.
        // Only for compact/short overflow groups, strictly flying along the top/bottom outer rim
        // (never squeezing through narrow inner gaps between central chains!).
        if (!gl.isMerge && !gl.isFat && gl.children.length <= 2 && directCount >= 3) {
          const outerPockets = [];
          const topChain = placedGroups.reduce((a, b) => (!a || b.cy < a.cy ? b : a), null);
          const botChain = placedGroups.reduce((a, b) => (!a || b.cy > a.cy ? b : a), null);
          [topChain, botChain].forEach((edgeGrp, idx) => {
            if (!edgeGrp) return;
            const tail = edgeGrp.railTails.reduce((a, b) => (!a || (b.x + b.w) > (a.x + a.w) ? b : a), null);
            if (!tail) return;
            const px = tail.x + tail.w + 46;
            const dir = idx === 0 ? -1 : 1; // top rim goes upward, bottom rim goes downward
            outerPockets.push(
              { x: px, y: tail.cy + dir * 16 },
              { x: px, y: tail.cy + dir * 28 },
              { x: px, y: (idx === 0 ? curEnv.minY - 8 - gl.localTop : curEnv.maxY + 8 - gl.localBottom) },
            );
          });
          outerPockets.forEach((pk) => {
            LONG_ARC_BIASES.forEach((bias) => {
              pushCand(pk.x, pk.y, [], 'long-arc', { portOffset: 0, bias, maxUnderpass: 1 });
            });
          });
        }

        // Tier 4: Minimal Relay fallback (only chosen when near-field is full and long-arc cannot fit cleanly).
        placedGroups.forEach((pg) => {
          pg.railTails.forEach((tail) => {
            const tx = tail.x + tail.w;
            const xList = [tx + relayGapX + 4, tx + relayGapX + 16];
            if (gl.isFat && curEnv.maxX > tx) xList.push(curEnv.maxX + relayGapX + 4);
            for (const rx of xList) {
              pushCand(rx, tail.cy - 12, [tail], 'relay');
              pushCand(rx, tail.cy + 12, [tail], 'relay');
              pushCand(rx, tail.cy, [tail], 'relay');
              pushCand(rx, pg.cy, [tail], 'relay');
              contourSnapYs(gl, rx).forEach((sy) => pushCand(rx, sy, [tail], 'relay'));
            }
          });
        });

        for (const cand of candidates) {
          const res = evalAnchor(gl, cand.ax, cand.ay, cand.sources, cand);
          if (!res) continue;

          const nextEnv = envBounds(res.candBoxes);
          const wGrowth = Math.max(0, nextEnv.maxX - curEnv.maxX);
          const srcPoints = cand.sources.length
            ? cand.sources.map((s) => ({ x: s.x + s.w, y: s.cy }))
            : [{ x: cdxOutX, y: ORIGIN_Y + cand.portOffset }];
          const avgDx = srcPoints.reduce((s, p) => s + (cand.ax - p.x), 0) / srcPoints.length;
          const avgDy = srcPoints.reduce((s, p) => s + Math.abs(cand.ay - p.y), 0) / srcPoints.length;
          const distFromAxis = Math.abs(cand.ay - ORIGIN_Y);

          let score = 0;
          const comfortGrowth = Math.max(0, Math.min(nextEnv.h, COMFORT_H) - curEnv.h);
          const excessGrowth = Math.max(0, nextEnv.h - Math.max(curEnv.h, COMFORT_H));
          score += comfortGrowth * 0.9 + excessGrowth * 5.8;
          if (nextEnv.h > TARGET_MAX_H) score += (nextEnv.h - TARGET_MAX_H) * 10.0;
          score += wGrowth * 0.52;
          score += avgDy * 0.45;
          score += distFromAxis * 0.32;

          if (cand.mode === 'merge') {
            score -= 600 * cand.sources.length;
            score += Math.max(0, avgDx - 56) * 0.15;
          } else if (cand.mode === 'direct') {
            score += Math.max(0, avgDx - 56) * 0.9;
            if (directCount < DESIRED_DIRECT && !(gl.isOutput && totalForkCount >= 4)) score -= 72;
            if (directCount >= 2 && !gl.isFat && cand.ax <= 246) score -= 14;
          } else if (cand.mode === 'long-arc') {
            // Prefer true-parent long-arc overpass over fake relay when near-field is saturated!
            score -= 48;
            if (wGrowth === 0) score -= 28;
            score += Math.max(0, avgDx - 480) * 0.08;
            // Zero-crossing long-arc beats underpass; controlled 1-box underpass still beats fake relay if coverage is light.
            if (res.crossedCount > 0) score += 32 + res.coveredLen * 0.18;
          } else {
            // Minimal relay fallback: gentle micro S-curve stagger.
            score += Math.max(0, avgDx - 56) * 0.9;
            if (avgDy >= 8 && avgDy <= 22) score -= 22;
            else if (avgDy <= 1) score += 8;
            if (wGrowth === 0) score -= 20;
            score += distFromAxis * 0.25;
            if (gl.isOutput && builtGroups.length >= 4) score -= 75 + cand.ax * 0.04;
          }

          if (!chosen || score < chosen.score) {
            chosen = { ...cand, ...res, score };
          }
        }

        // Guaranteed safe fallback at the right end of the widest chain.
        if (!chosen) {
          const lastTail = placedGroups.flatMap((pg) => pg.railTails)
            .reduce((a, b) => (!a || (b.x + b.w) > (a.x + a.w) ? b : a), null);
          const fallbackX = lastTail ? Math.round(lastTail.x + lastTail.w + relayGapX) : 238;
          const fallbackY = lastTail ? Math.round(lastTail.cy) : Math.round(curEnv.maxY + 14 - gl.localTop);
          const fallbackSrc = lastTail ? [lastTail] : [];
          const candBoxes = gl.localBoxes.map((lb) => ({ x: fallbackX + lb.lx, y: fallbackY + lb.ly, w: lb.w, h: lb.h }));
          const srcPt = lastTail ? { x: lastTail.x + lastTail.w, y: lastTail.cy } : { x: cdxOutX, y: ORIGIN_Y };
          const newCurves = [makeCurve(srcPt.x, srcPt.y, fallbackX, fallbackY, [0.5, 0.5], false)];
          gl.children.forEach((ch) => {
            const sx = ch.parentBox ? (fallbackX + ch.parentBox.x + ch.parentBox.w) : (fallbackX + grpW);
            const sy = ch.parentBox ? (fallbackY + ch.parentBox.cy) : fallbackY;
            newCurves.push(makeCurve(sx, sy, fallbackX + ch.x, fallbackY + ch.cy, [0.5, 0.5], false));
          });
          chosen = {
            ax: fallbackX, ay: fallbackY, sources: fallbackSrc, mode: lastTail ? 'relay' : 'direct',
            portOffset: 0, bias: [0.5, 0.5], isLongArc: false, candBoxes, newCurves,
          };
        }

        // Write-once lock into per-thread plan so future additions never rewrite this group's scheme!
        if (threadPlan) {
          threadPlan[gl.name] = {
            seq: Object.keys(threadPlan).length,
            mode: chosen.mode,
            x: chosen.ax,
            cy: chosen.ay,
            sourceGroups: chosen.sources.map((s) => nodeToGroup.get(s.nd.id)).filter(Boolean),
            portOffset: chosen.portOffset || 0,
            bezierBias: chosen.bias || [0.5, 0.5],
          };
        }
      }

      gl.x = chosen.ax;
      gl.cy = chosen.ay;
      gl.mode = chosen.mode;
      gl.portOffset = chosen.portOffset || 0;
      gl.bezierBias = chosen.bias || [0.5, 0.5];
      gl.isLongArc = Boolean(chosen.isLongArc);
      gl.incomingSources = chosen.sources;
      if (gl.incomingSources.length) {
        gl.incomingSources.forEach((s) => { s.hasOutputPort = true; });
      } else {
        if (gl.mode === 'direct') directCount++;
      }
      gl.children.forEach((ch) => {
        ch.x += gl.x;
        ch.y += gl.cy;
        ch.cy += gl.cy;
      });
      placedBoxes.push(...chosen.candBoxes);
      placedCurves.push(...chosen.newCurves);
      placedGroups.push(gl);
      placedByName.set(gl.name, gl);
    });

    // Step 4: Normalize vertical coordinates so top margin equals padY, preserving all exact relative geometry.
    const finalEnv = envBounds();
    const shiftY = padY - finalEnv.minY;
    const groupLayouts = placedGroups.slice().sort((a, b) => a.orderIdx - b.orderIdx);
    groupLayouts.forEach((gl) => {
      gl.cy += shiftY;
      gl.children.forEach((ch) => {
        ch.y += shiftY;
        ch.cy += shiftY;
      });
    });

    const cdxCY = ORIGIN_Y + shiftY;
    const agyCY = cdxCY;
    const totalH = Math.max(180, Math.ceil(finalEnv.h + padY * 2));
    const totalW = Math.max(760, Math.ceil(finalEnv.maxX + 40));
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
    const agyY = agyCY - agyH / 2;
    const cdxY = cdxCY - cdxH / 2;

    state.flowNodes['node-agy'] = { id: 'node-agy', kind: 'agy', x: agyX, y: agyY, w: agyW, h: agyH, label: 'AGY HOST', detail: cur ? (cur.last_prompt || cur.title) : 'Antigravity 主控' };
    state.flowNodes['node-cdx'] = { id: 'node-cdx', kind: 'cdx', x: cdxX, y: cdxY, w: cdxW, h: cdxH, label: 'CODEX ENGINE', detail: cur ? `${cur.profile_name} · ${cur.sandbox}` : '无头协作引擎' };

    // Pure iconic single cubic Bezier curves (supporting asymmetric long-arc overpass & synchronized reflow interpolation)
    const nextCurveGeom = {};
    const addCurveEl = (edgeKey, x1, y1, c1x, c1y, c2x, c2y, x2, y2, cls, extraAttrs = {}) => {
      nextCurveGeom[edgeKey] = [x1, y1, c1x, c1y, c2x, c2y, x2, y2];
      const pEl = svgEl('path', {
        d: `M ${x1} ${y1} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${x2} ${y2}`,
        class: cls,
        'data-edge-key': edgeKey,
        ...extraAttrs,
      });
      svg.appendChild(pEl);
      return pEl;
    };

    const c1s = agyX + agyW, c1e = cdxX, c1m = (c1s + c1e) / 2;
    addCurveEl(
      'node-agy->node-cdx',
      c1s, agyCY, c1m, agyCY, c1m, cdxCY, c1e, cdxCY,
      'flow-curve' + (shellState === 'running' ? ' active' : (cur ? ' done' : ' standby')),
      { 'data-from-id': 'node-agy', 'data-to-id': 'node-cdx' },
    );

    const c2s = cdxX + cdxW;
    groupLayouts.forEach((gl) => {
      const hasActive = gl.children.some((c) => c.nd.status === 'active');
      const incoming = gl.incomingSources.length
        ? gl.incomingSources.map((s) => ({ x: s.x + s.w, y: s.cy, fromId: s.nd.id }))
        : [{ x: c2s, y: cdxCY + (gl.portOffset || 0), fromId: 'node-cdx' }];
      const [b1, b2] = gl.bezierBias || [0.5, 0.5];
      incoming.forEach((src) => {
        const c2e = gl.x;
        const dx = c2e - src.x;
        const c1x = +(src.x + dx * b1).toFixed(2);
        const c2x = +(src.x + dx * b2).toFixed(2);
        addCurveEl(
          `${src.fromId}->${gl.id}`,
          src.x, src.y, c1x, src.y, c2x, gl.cy, c2e, gl.cy,
          'flow-curve' + (isStandby ? ' standby' : (hasActive ? ' active' : ' done')) + (gl.isLongArc ? ' long-arc' : ''),
          { 'data-from-id': src.fromId, 'data-to-id': gl.id, ...(gl.isLongArc ? { 'data-long-arc': '1' } : {}) },
        );
      });
      gl.children.forEach((ch) => {
        const sx = ch.parentBox ? (ch.parentBox.x + ch.parentBox.w) : (gl.x + grpW);
        const sy = ch.parentBox ? ch.parentBox.cy : gl.cy;
        const fromId = ch.parentBox ? ch.parentBox.nd.id : gl.id;
        const c3e = ch.x, c3m = (sx + c3e) / 2;
        const born = !isStandby && state.tracesBootstrapped && !state.seenArtifactIds.has(ch.nd.id);
        addCurveEl(
          `${fromId}->${ch.nd.id}`,
          sx, sy, c3m, sy, c3m, ch.cy, c3e, ch.cy,
          'flow-curve' + (isStandby ? ' standby' : (ch.nd.status === 'active' ? ' active' : ' done')) + (born ? ' arwes-draw' : ''),
          { 'data-from-id': fromId, 'data-to-id': ch.nd.id },
        );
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

    // Col 2: CODEX / DEEPSEEK Hub Plate
    const isDsh = state.engine === 'deepseek';
    const cdxG = svgEl('g', { class: 'flow-node clickable' });
    cdxG.appendChild(svgEl('polygon', {
      points: chamferPts(cdxX, cdxY, cdxW, cdxH, 8),
      class: 'flow-plate-cdx' + (shellState === 'running' ? ' active' : ''),
      'data-node-id': 'node-cdx',
    }));
    cdxG.appendChild(svgEl('rect', { x: cdxX, y: cdxY, width: 4, height: cdxH, class: 'flow-plate-accent-bar' }));
    const cdxT = svgEl('text', { x: cdxX + cdxW / 2 + 2, y: cdxY + 21, 'text-anchor': 'middle', class: 'flow-node-title' }); cdxT.textContent = isDsh ? 'DEEPSEEK' : 'CODEX';
    const stageShort = shellState === 'running'
      ? (state.liveStage === 'tool' ? 'TOOL' : (state.liveStage === 'writing' ? 'WRITE' : 'THINK'))
      : (shellState === 'paused' ? 'PAUSE' : (isDsh ? 'AUX' : 'READY'));
    const cdxS = svgEl('text', { x: cdxX + cdxW / 2 + 2, y: cdxY + 35, 'text-anchor': 'middle', class: 'flow-node-sub' }); cdxS.textContent = '//' + stageShort;
    const pCls = shellState === 'running' ? ' active' : (cur ? ' done' : '');
    cdxG.append(
      cdxT, cdxS,
      svgEl('polygon', { points: diamondPts(cdxX, cdxCY, 3.2), class: 'flow-diamond-port' + pCls }),
      svgEl('polygon', { points: diamondPts(c2s, cdxCY, 3.2), class: 'flow-diamond-port' + pCls }),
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

        if (ch.hasOutputPort) {
          face.appendChild(svgEl('polygon', {
            points: diamondPts(ax + w, ch.cy, 3.2),
            class: 'flow-diamond-port' + (nd.status === 'active' ? ' active' : ' done'),
          }));
        }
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

    // Synchronized Node + Curve Reflow Animation (FLIP + per-frame cubic Bezier interpolation)
    // so both plates and connecting fibers glide together continuously on any reflow or horizontal shift.
    if (state.reflowAnimFrame) {
      cancelAnimationFrame(state.reflowAnimFrame);
      state.reflowAnimFrame = 0;
    }

    const animNodes = [];
    const animCurves = [];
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
          if (Math.hypot(dx, dy) > 1.5) {
            g.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px)`;
            animNodes.push({ el: g, nid, dx, dy, nextX: next.x, nextY: next.y });
          }
        }
      });
      svg.querySelectorAll('path.flow-curve:not(.arwes-draw)').forEach((pEl) => {
        const key = pEl.getAttribute('data-edge-key');
        const prevG = key ? state.prevCurveGeom[key] : null;
        const nextG = key ? nextCurveGeom[key] : null;
        if (prevG && nextG) {
          const maxDelta = Math.max(...prevG.map((v, i) => Math.abs(v - nextG[i])));
          if (maxDelta > 1.5) {
            pEl.setAttribute('d', `M ${prevG[0]} ${prevG[1]} C ${prevG[2]} ${prevG[3]}, ${prevG[4]} ${prevG[5]}, ${prevG[6]} ${prevG[7]}`);
            animCurves.push({ el: pEl, key, from: prevG, to: nextG });
          }
        }
      });
    }

    const nextPosSnapshot = {};
    Object.values(state.flowNodes).forEach((n) => { nextPosSnapshot[n.id] = { x: n.x, y: n.y }; });
    state.prevNodePos = nextPosSnapshot;
    state.prevCurveGeom = nextCurveGeom;

    const runSyncReflow = () => {
      if (!animNodes.length && !animCurves.length) return;
      const duration = 380;
      const t0 = performance.now();
      const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
      const tick = (now) => {
        const raw = Math.min(1, (now - t0) / duration);
        const k = easeOutCubic(raw);
        const inv = 1 - k;
        for (const item of animNodes) {
          if (raw >= 1) {
            item.el.style.transform = '';
            state.prevNodePos[item.nid] = { x: item.nextX, y: item.nextY };
          } else {
            const cx = item.dx * inv;
            const cy = item.dy * inv;
            item.el.style.transform = `translate(${cx.toFixed(2)}px, ${cy.toFixed(2)}px)`;
            // Continuously record live visual coordinates so rapid mid-flight updates never snap back!
            state.prevNodePos[item.nid] = { x: item.nextX + cx, y: item.nextY + cy };
          }
        }
        for (const item of animCurves) {
          if (raw >= 1) {
            const g = item.to;
            item.el.setAttribute('d', `M ${g[0]} ${g[1]} C ${g[2]} ${g[3]}, ${g[4]} ${g[5]}, ${g[6]} ${g[7]}`);
            state.prevCurveGeom[item.key] = g;
          } else {
            const g = item.from.map((v, i) => +(v + (item.to[i] - v) * k).toFixed(2));
            item.el.setAttribute('d', `M ${g[0]} ${g[1]} C ${g[2]} ${g[3]}, ${g[4]} ${g[5]}, ${g[6]} ${g[7]}`);
            state.prevCurveGeom[item.key] = g;
          }
        }
        if (raw < 1) {
          state.reflowAnimFrame = requestAnimationFrame(tick);
        } else {
          state.reflowAnimFrame = 0;
        }
      };
      state.reflowAnimFrame = requestAnimationFrame(tick);
    };

    // Position virtual camera cleanly & trigger synchronized reflow glide
    requestAnimationFrame(() => {
      runSyncReflow();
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
        previewProjectContext(p);
      });
      chips.appendChild(btn);
    });
    const active = state.projects.find((p) => p.id === state.stageProjectId) || state.projects[0];
    if (copyBtn) {
      copyBtn.disabled = !active;
      copyBtn.title = active ? ('复制：' + active.path) : '';
    }
  }

  const CTX_PHASE_LABELS = {
    standby: 'STANDBY',
    mount: 'MOUNT',
    resume: 'RESUME',
    reading: 'READING',
    synced: 'SYNCED',
  };

  function scheduleCtxSettle() {
    if (state.ctxSettleTimer) clearTimeout(state.ctxSettleTimer);
    state.ctxSettleTimer = setTimeout(() => {
      state.ctxSettleTimer = 0;
      const ctx = state.contextState;
      if (ctx && (ctx.mode === 'mount' || ctx.mode === 'resume' || ctx.mode === 'reading')) {
        state.contextState = { ...ctx, mode: 'synced' };
        renderContextStrip(currentThread(), false);
      }
    }, 2200);
  }

  function renderContextStrip(cur, animate) {
    const strip = $('stage-ctx-strip');
    if (!strip) return;
    const phaseEl = $('stage-ctx-phase');
    const targetEl = $('stage-ctx-target');
    const branchEl = $('stage-ctx-branch');
    const countEl = $('stage-ctx-count');
    const drawer = $('stage-ctx-drawer');
    const metaEl = $('stage-ctx-meta');
    const filesEl = $('stage-ctx-files');
    const toggleBtn = $('stage-ctx-toggle');

    const ctx = state.contextState || {};
    const mode = CTX_PHASE_LABELS[ctx.mode] ? ctx.mode : (cur ? 'synced' : 'standby');
    const phaseText = CTX_PHASE_LABELS[mode] || 'STANDBY';
    const files = Array.isArray(ctx.files) ? ctx.files : [];
    const topEntries = Array.isArray(ctx.top_entries) ? ctx.top_entries : [];
    const readCount = Number(ctx.read_count || files.length || 0);
    const entryCount = Number(ctx.entry_count || topEntries.length || 0);
    const projName = ctx.project_name || (cur && cur.project_path ? cur.project_path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() : '');
    const lastFile = ctx.file || (files.length ? files[files.length - 1].path : '');

    let targetText = '等待接入项目上下文';
    if (mode === 'reading' && lastFile) {
      targetText = lastFile;
    } else if (mode === 'mount') {
      targetText = projName ? ('挂载项目 · ' + projName) : '正在挂载项目上下文…';
    } else if (mode === 'resume') {
      targetText = projName ? ('续接上下文 · ' + projName) : '正在水合会话上下文…';
    } else if (mode === 'synced') {
      if (lastFile) targetText = (projName ? (projName + ' · ') : '') + lastFile;
      else if (projName) targetText = projName + (entryCount ? (' · ' + entryCount + ' 项') : ' · 上下文已就绪');
    }

    strip.dataset.ctxMode = mode;
    strip.dataset.ctxOpen = String(Boolean(state.ctxOpen));
    if (toggleBtn) toggleBtn.setAttribute('aria-expanded', String(Boolean(state.ctxOpen)));
    if (drawer) drawer.hidden = !state.ctxOpen;

    if (phaseEl) {
      if (animate && state.lastCtxPhase && state.lastCtxPhase !== phaseText) {
        asciiMorph(phaseEl, phaseText, { duration: 180, mono: true });
      } else {
        phaseEl.textContent = phaseText;
      }
      state.lastCtxPhase = phaseText;
    }
    if (targetEl) {
      if (animate && state.lastCtxTarget && state.lastCtxTarget !== targetText) {
        asciiMorph(targetEl, targetText, { duration: 220, mono: true });
      } else {
        targetEl.textContent = targetText;
      }
      targetEl.title = ctx.project_path || targetText;
      state.lastCtxTarget = targetText;
    }
    if (branchEl) {
      const br = (ctx.git_branch || '').trim();
      branchEl.hidden = !br;
      if (br) branchEl.textContent = '⎇ ' + br;
    }
    if (countEl) {
      if (readCount > 0) countEl.textContent = readCount + ' READ';
      else if (entryCount > 0) countEl.textContent = entryCount + ' ITEM';
      else countEl.textContent = '0 FILE';
    }

    if (metaEl) {
      const parts = [];
      if (ctx.project_path) parts.push(ctx.project_path);
      if (ctx.profile_name) parts.push('方案: ' + ctx.profile_name);
      if (entryCount > 0 && !files.length) parts.push('顶层 ' + entryCount + ' 项');
      metaEl.textContent = parts.join('  ·  ') || '点击上方项目芯片可预览目录上下文，任务执行时实时显示已读文件';
    }
    if (filesEl) {
      filesEl.replaceChildren();
      const items = files.length
        ? files.slice(-16).reverse()
        : topEntries.slice(0, 6).map((name) => ({ path: name, op: 'dir' }));
      if (!items.length) {
        const empty = document.createElement('span');
        empty.className = 'ph-note';
        empty.textContent = '本轮尚未读取具体文件';
        filesEl.appendChild(empty);
      } else {
        items.forEach((item) => {
          const path = typeof item === 'string' ? item : (item && item.path ? String(item.path) : '');
          if (!path) return;
          const op = (item && item.op ? String(item.op) : 'read').toUpperCase();
          const btn = document.createElement('button');
          btn.type = 'button';
          const isFresh = animate && !state.seenCtxPaths.has(path);
          btn.className = 'ef-ctx-chip' + (isFresh ? ' fresh' : '');
          btn.title = '点击复制：' + path;
          const opEl = document.createElement('span');
          opEl.className = 'ef-ctx-chip-op';
          opEl.textContent = op;
          const pEl = document.createElement('span');
          pEl.className = 'ef-ctx-chip-path';
          pEl.textContent = path;
          btn.append(opEl, pEl);
          btn.addEventListener('click', () => copyPathText(path));
          filesEl.appendChild(btn);
          state.seenCtxPaths.add(path);
        });
      }
    }
  }

  let ctxPreviewReqId = 0;
  async function previewProjectContext(proj) {
    if (!proj || !proj.path) return;
    const reqId = ++ctxPreviewReqId;
    state.contextState = {
      ...(state.contextState || {}),
      project_name: proj.name || '',
      project_path: proj.path || '',
      mode: 'mount',
      file: '',
    };
    pulseSignal(2, 'forward');
    renderContextStrip(currentThread(), true);
    try {
      const resp = await api('GET', '/api/context?project=' + encodeURIComponent(proj.id || proj.path), undefined, 6000);
      if (reqId !== ctxPreviewReqId) return;
      if (resp && resp.context) {
        state.contextState = { ...resp.context, mode: 'reading' };
        renderContextStrip(currentThread(), true);
        scheduleCtxSettle();
      }
    } catch (_) {
      if (reqId !== ctxPreviewReqId) return;
      state.contextState = { ...(state.contextState || {}), mode: 'synced' };
      renderContextStrip(currentThread(), false);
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
    const isDsh = state.engine === 'deepseek';
    const badgeMap = {
      idle: isDsh ? 'AUXILIARY' : 'STANDBY',
      running: state.liveStage === 'tool' ? 'TOOL EXEC' : (state.liveStage === 'writing' ? 'STREAMING' : 'THINKING'),
      paused: 'PAUSED',
      unknown: 'REVIEW',
      error: 'ERROR',
    };
    const detailMap = {
      idle: isDsh
        ? 'DeepSeek 应急接管待命 · Codex 额度已封存'
        : (state.backendRunning ? '无头引擎在线，随时响应委托' : '无头引擎就绪，等待反重力派发'),
      running: state.liveStageDetail || (isDsh ? 'DeepSeek Harness 后台执行中…' : '正在后台执行协作任务…'),
      paused: '已暂停介入 · 仅保留配置与路径复制',
      unknown: '上次轮次异常中断，需核查后继续',
      error: (cur && cur.error_note) || '上次执行发生错误',
    };

    if (isDsh) {
      const dshCwd = (cur && cur.project_path) || (state.dshState && state.dshState.cwd) || '';
      const cwdBase = dshCwd ? dshCwd.replace(/[\\/]+$/, '').split(/[\\/]/).pop() : '';
      const projStamp = $('dsh-proj-veil-stamp');
      if (projStamp) projStamp.textContent = cwdBase ? `LOCKED // CWD: ${cwdBase}` : 'LOCKED // CWD BY ANTIGRAVITY';
      const metaStamp = $('dsh-meta-veil-stamp');
      if (metaStamp) {
        const dshModel = (cur && cur.model) || (state.dshState && state.dshState.model) || 'deepseek-flash';
        const dshEff = (state.dshState && state.dshState.reasoning_effort) || 'high';
        metaStamp.textContent = `SEALED // ${dshModel} · ${dshEff}`;
      }
    }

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
      : (isDsh
        ? 'DSH 应急通道就绪 · 等待 Antigravity 通过 deepseek-harness 派发'
        : '尚无活跃委托 · 在 Antigravity 中直接指派任务');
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
    renderContextStrip(cur, false);

    $('stage-reply-box').textContent = replyText;
    renderHudStream(replyText, shellState);
    renderTraceItems($('stage-trace-list'), 10, true, true);

    if (isDsh) {
      stagePrimaryBtn.textContent = '退出 DSH 接管 · 恢复 Codex';
      stagePrimaryBtn.classList.remove('danger');
    } else if (shellState === 'running') {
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
    const isDsh = state.engine === 'deepseek';

    let shellState = 'idle';
    let label = isDsh ? 'DSH 接管 · Codex 已保额' : '待命 · 静候委托';
    let hint = isDsh ? 'DSH 待命' : '待命';
    if (!isDsh && state.paused) {
      shellState = 'paused';
      label = '已暂停 · 仅监听配置';
      hint = '已暂停';
    } else if (cur && (cur.state === 'running' || cur.state === 'starting' || cur.state === 'interrupting')) {
      shellState = 'running';
      label = state.liveStageDetail ? ('← ' + state.liveStageDetail) : (isDsh ? '← DeepSeek · 执行中' : '← 协作者 · 执行中');
      hint = '执行中';
    } else if (cur && cur.state === 'outcome_unknown') {
      shellState = 'unknown';
      label = '待核查 · 异常挂起';
      hint = '待核查';
    } else if (cur && cur.state === 'failed') {
      shellState = 'error';
      label = isDsh ? 'DSH 上次执行异常' : '上次轮次失败';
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
      if (cur) sel.value = cur.thread_id;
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

    const builtin = isBuiltinProfile(cur.id);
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
    syncNewChatSandbox();
  }

  function syncNewChatSandbox() {
    const control = $('nc-sandbox');
    if (!control) return;
    const profile = state.profilesSettings.profiles.find((p) => p.id === $('nc-profile').value);
    const workOrigin = $('nc-work-origin');
    if (profile && profile.id === AUDIT_PROFILE_ID) {
      if (!control.disabled) state.savedNcSandbox = control.value;
      control.value = 'read-only';
      control.disabled = true;
      if (workOrigin) { workOrigin.checked = false; workOrigin.disabled = true; }
    } else {
      if (control.disabled) control.value = state.savedNcSandbox ?? '';
      control.disabled = false;
      if (workOrigin) workOrigin.disabled = false;
    }
  }
  $('nc-profile').addEventListener('change', syncNewChatSandbox);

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
  async function performBootstrap(silent) {
    const data = await api('GET', '/api/bootstrap');
    const startedAt = Number(data.server_started_at) || 0;
    const nextSeq = Number(data.latest_event_seq) || 0;
    if (startedAt && state.serverStartedAt && startedAt !== state.serverStartedAt) {
      state.lastSeq = nextSeq;
    } else {
      state.lastSeq = Math.max(state.lastSeq, nextSeq);
    }
    if (startedAt) state.serverStartedAt = startedAt;
    if (data.accent_color) applyWindowsAccent(data.accent_color);
    state.paused = Boolean(data.paused);
    state.backendRunning = Boolean(data.backend_running);
    state.dshState = data.dsh_state || null;
    if (data.engine_config) {
      applyEngineState(data.engine_config.engine, data.engine_config.dshTheme);
    }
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
    if (data.context_state) {
      state.contextState = data.context_state;
    }
    renderAll();
    state.traces.forEach((tr) => {
      const trId = tr.id != null ? String(tr.id) : (String(tr.created_at || '') + '|' + String(tr.msg || ''));
      state.seenTraceIds.add(trId);
    });
    state.seenArtifactIds = new Set(state.artifacts.map((a) => a.id).filter(Boolean));
    state.tracesBootstrapped = true;
    if (!silent) {
      if (state.engine === 'deepseek') {
        setFoot('DSH 应急接管中 · Codex 额度已封存');
      } else {
        setFoot(state.paused ? '已暂停介入 · 仅保留监听' : '通道已连接 · 就绪');
      }
    }
  }

  let bootstrapPromise = null;
  function loadBootstrap(silent) {
    if (!bootstrapPromise) {
      bootstrapPromise = performBootstrap(silent).finally(() => { bootstrapPromise = null; });
    }
    return bootstrapPromise;
  }

  let bootstrapTimer = null;
  let bootstrapInFlight = false;
  let bootstrapPending = false;
  let bootstrapRetry = 0;
  const bootstrapRetryDelays = [1500, 3000, 5000];
  function scheduleBootstrap(delay = 150) {
    bootstrapPending = true;
    if (bootstrapTimer || bootstrapInFlight) return;
    bootstrapTimer = setTimeout(async () => {
      bootstrapTimer = null;
      bootstrapPending = false;
      bootstrapInFlight = true;
      try {
        if (bootstrapPromise) await bootstrapPromise.catch(() => {});
        await loadBootstrap(true);
        bootstrapRetry = 0;
        delay = 150;
      } catch (error) {
        bootstrapPending = true;
        setFoot('\u8fde\u63a5\u5931\u8d25\uff1a' + error.message, true);
        delay = bootstrapRetryDelays[Math.min(bootstrapRetry++, bootstrapRetryDelays.length - 1)];
      } finally {
        bootstrapInFlight = false;
        if (bootstrapPending) scheduleBootstrap(delay);
      }
    }, delay);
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
              } else if ((evType === 'context_sync' || evType === 'context_read') && parsed.payload) {
                state.contextState = { ...(state.contextState || {}), ...parsed.payload };
                pulseSignal(evType === 'context_read' ? 2 : 3, 'forward');
                renderContextStrip(currentThread(), true);
                if (state.contextState.mode === 'reading' || state.contextState.mode === 'mount' || state.contextState.mode === 'resume') {
                  scheduleCtxSettle();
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
                scheduleBootstrap();
              }
            } catch (_) {}
          }
        }
      })
      .catch(() => {
        scheduleBootstrap(300);
      })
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
  const ctxToggle = $('stage-ctx-toggle');
  if (ctxToggle) {
    ctxToggle.addEventListener('click', () => {
      state.ctxOpen = !state.ctxOpen;
      renderContextStrip(currentThread(), false);
    });
  }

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
      if (state.engine === 'deepseek') {
        const res = await api('POST', '/api/engine', { engine: 'codex', dshTheme: state.dshTheme });
        state.paused = Boolean(res.paused);
        applyEngineState(res.engine_config.engine, res.engine_config.dshTheme);
        setFoot('已退出 DSH 接管 · 恢复 Codex 副手通道');
      } else if (shellState === 'running') {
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
    if (isBuiltinProfile(curId)) return;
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
        if (!isBuiltinProfile(cur.id)) {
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
        syncNewChatSandbox();
        setFoot('已保存并同步至 profiles.json');
      } else if (state.activeView === 'newchat') {
        const project = $('nc-project').value;
        const profile_id = $('nc-profile').value;
        const prompt = $('nc-prompt').value.trim();
        const sandbox = profile_id === AUDIT_PROFILE_ID ? 'read-only' : ($('nc-sandbox').value || undefined);
        const origin = profile_id === AUDIT_PROFILE_ID ? 'codex' : ($('nc-work-origin').checked ? 'work' : 'codex');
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
  let initialRetry = 0;
  async function startInitialBootstrap() {
    try {
      await loadBootstrap();
      startSse();
    } catch (error) {
      setFoot('\u8fde\u63a5\u5931\u8d25\uff1a' + error.message, true);
      const delay = bootstrapRetryDelays[Math.min(initialRetry++, bootstrapRetryDelays.length - 1)];
      setTimeout(startInitialBootstrap, delay);
    }
  }
  startInitialBootstrap();
})();
