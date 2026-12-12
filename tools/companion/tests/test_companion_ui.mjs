import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const companionDir = resolve(import.meta.dirname, '..');
const sourceRoot = resolve(companionDir, '..', '..');
const shotsDir = process.env.COMPANION_SHOTS_DIR || await mkdtemp(join(tmpdir(), 'companion-ui-shots-'));
await mkdir(shotsDir, { recursive: true });

const workTmp = await mkdtemp(join(tmpdir(), 'companion-ui-e2e-'));
const dataDir = join(workTmp, 'data');
const projDir = join(workTmp, 'demo-backend');
await mkdir(dataDir, { recursive: true });
await mkdir(projDir, { recursive: true });

// Compile fake app-server via helper python one-liner from test_companion.py
await new Promise((res, rej) => {
  const p = spawn('python', ['-B', '-c', `import sys; from pathlib import Path; sys.path.insert(0, r'${join(companionDir, 'tests')}'); from test_companion import compile_fake_backend; print(compile_fake_backend(Path(r'${workTmp}')))`], { stdio: 'inherit' });
  p.on('exit', (code) => (code === 0 ? res() : rej(new Error('fake backend compile failed'))));
});
const fakeExe = join(workTmp, 'fake-app-server.exe');
const proxyExe = resolve('outputs/PromptHelper-无控制台版/prompt-proxy.exe');
await copyFile(resolve(sourceRoot, 'packages/explorer-ui/src/features/prompt-profiles/native-blocks.json'), join(dataDir, 'native-blocks.json'));

const srv = spawn(
  'python',
  ['-B', join(companionDir, 'companion.py'), '--data-root', dataDir, 'serve', '--port', '0', '--proxy-exe', proxyExe, '--real-codex', fakeExe],
  { stdio: ['ignore', 'pipe', 'pipe'] },
);

const url = await new Promise((res, rej) => {
  let buf = '';
  const timer = setTimeout(() => rej(new Error('Companion server startup timeout')), 12000);
  srv.stdout.on('data', (chunk) => {
    buf += chunk.toString('utf8');
    const nl = buf.indexOf('\n');
    if (nl >= 0) {
      clearTimeout(timer);
      const line = buf.slice(0, nl).trim();
      res(JSON.parse(line).listening);
    }
  });
  srv.stderr.on('data', (d) => process.stderr.write(d));
  srv.on('exit', (code) => rej(new Error('Server exited early: ' + code)));
});

const playwright = await import(pathToFileURL(resolve(process.env.PLAYWRIGHT_MODULE, 'index.mjs')));
const browser = await playwright.chromium.launch({ headless: true, executablePath: process.env.PROMPT_TEST_BROWSER });

try {
  for (const [scenario, kinds] of Object.entries({
    standby: [], single: ['file_read'], three: Array(3).fill('file_edit'),
    dense4: ['file_read', 'file_edit', 'command', 'file_edit'],
    groups: ['file_edit', 'command', 'output'],
    dense9: ['file_read', 'file_edit', 'command', 'file_edit', 'tool', 'file_read', 'file_read', 'file_edit', 'output', 'command', 'output'],
    five: [...Array(4).fill('file_read'), ...Array(5).fill('file_edit'), 'command', 'file_read'],
    four: ['file_read','file_edit','file_edit','tool','output'],
    seven: [...Array(4).fill('command'), 'file_read','file_edit','file_read','file_edit','tool','file_read','output'],
    twelve: Array(12).fill('file_read'),
    guard: Array(12).fill('file_edit'),
    sevenMulti: Array(21).fill('file_edit'),
    twelveMulti: Array(36).fill('file_edit'),
    converge: ['file_edit','file_edit','file_read','command','command','file_read','file_edit','command','output'],
  })) {
    const probe = await browser.newPage();
    try {
      const groupNames = scenario === 'groups' ? ['SRC', 'SHELL', 'OUTPUT'] :
        scenario === 'dense9' ? [...Array(9).fill('SRC'), 'SHELL', 'OUTPUT'] :
        scenario === 'five' ? ['A','A','A','A','B','B','B','C','C','D','E'] :
        scenario === 'four' ? ['A','B','B','C','D'] :
        scenario === 'seven' ? ['SHELL','SHELL','SHELL','SHELL','SRC','SRC','LIB','DOC','MCP','TEST','OUTPUT'] :
        scenario === 'twelve' ? kinds.map((_,i) => 'G'+i) :
        scenario === 'guard' ? kinds.map((_,i) => 'G'+Math.floor(i/4)) :
        scenario === 'converge' ? ['SRC','SRC','SRC','SHELL','SHELL','LIB','LIB','TEST','OUTPUT'] :
        scenario.endsWith('Multi') ? kinds.map((_,i) => 'G'+Math.floor(i/3)) : kinds.map(() => 'SRC');
      const artifacts = kinds.map((kind, i) => ({
        id: 'g' + i, kind, group_name: groupNames[i],
        label: kind, detail: kind, created_at: i + 1, updated_at: i + 1,
        refs: scenario === 'converge'
          ? (i === 7 ? ['g1', 'g6'] : i === 8 ? ['g4', 'g7'] : [])
          : [],
      }));
      await probe.route('**/api/bootstrap', async route => {
        const response = await route.fetch();
        await route.fulfill({ response, json: { ...await response.json(), artifacts, threads: [] } });
      });
      await probe.goto(url);
      await probe.locator('[data-node-id="' + (kinds.length ? 'g0' : 's1') + '"]').waitFor();
      const { paths, boxes, ports, w, h } = await probe.locator('svg.flow-svg').evaluate(svg => ({
        paths: [...svg.querySelectorAll('.flow-curve')].map(p => ({
          d: p.getAttribute('d'),
          isLongArc: p.getAttribute('data-long-arc') === '1',
        })),
        boxes: [...svg.querySelectorAll('polygon[data-node-id]')].map(p => {
          const { x, y, width, height } = p.getBBox();
          return { id: p.dataset.nodeId, x, y, width, height };
        }), ports: [...svg.querySelectorAll('polygon.flow-diamond-port')].map(el => {
          const b = el.getBBox(); return [b.x + b.width / 2, b.y + b.height / 2];
        }), w: svg.viewBox.baseVal.width, h: svg.viewBox.baseVal.height,
      }));
      const minEdges = kinds.length ? kinds.length + new Set(groupNames).size + 1 : 7;
      assert.ok(paths.length >= minEdges, scenario + ': expected at least ' + minEdges + ' edges, got ' + paths.length);
      const incoming = new Map();
      let longArcCount = 0;
      let underpassCount = 0;
      const drops = paths.map(({ d, isLongArc }) => {
        if (isLongArc) longArcCount++;
        assert.deepEqual(d.match(/[A-Za-z]/g), ['M', 'C'], scenario + ': expected a single cubic');
        const [x1,y1,c1x,c1y,c2x,c2y,x2,y2] = d.match(/-?\d+(?:\.\d+)?/g).map(Number);
        assert.equal(c1y, y1); assert.equal(c2y, y2);
        const fromBox = boxes.find(b => Math.abs(b.x + b.width - x1) < 0.05 && Math.abs(b.y + b.height / 2 - y1) < 0.05);
        const toBox = boxes.find(b => Math.abs(b.x - x2) < 0.05 && Math.abs(b.y + b.height / 2 - y2) < 0.05);
        assert.ok(fromBox, 'missing source box for ' + d);
        assert.ok(toBox, 'missing target box for ' + d);
        if (!incoming.has(toBox.id)) incoming.set(toBox.id, []);
        incoming.get(toBox.id).push(fromBox.id);
        for (const [x,y] of [[x1,y1],[x2,y2]]) {
          assert.ok(ports.some(([px,py]) => Math.hypot(px-x,py-y) < 0.05), d);
        }
        // Both coordinates are monotone (c1x, c2x lie strictly within [x1, x2]).
        assert.ok(x1 < x2);
        assert.ok(c1x >= x1 && c1x <= c2x && c2x <= x2, 'non-monotone cubic ' + d);
        const yAt = x => {
          let lo = 0, hi = 1;
          for (let i = 0; i < 40; i++) {
            const t = (lo+hi)/2, u = 1-t;
            if (u**3*x1 + 3*u*u*t*c1x + 3*u*t*t*c2x + t**3*x2 < x) lo = t; else hi = t;
          }
          const t = (lo+hi)/2;
          return y1 + (y2-y1)*t*t*(3-2*t);
        };
        let crossedBoxes = 0;
        let coveredLen = 0;
        for (const b of boxes) {
          const left = Math.max(x1,b.x), right = Math.min(x2,b.x+b.width);
          if (left >= right) continue;
          const a = yAt(left), z = yAt(right);
          if (!(Math.max(a,z) <= b.y+1e-7 || Math.min(a,z) >= b.y+b.height-1e-7)) {
            crossedBoxes++;
            coveredLen += (right - left);
          }
        }
        if (isLongArc) {
          assert.ok(crossedBoxes <= 2 && coveredLen <= 285, `${scenario}: long-arc exceeded underpass budget (${crossedBoxes} boxes, ${coveredLen.toFixed(1)}px): ${d}`);
          if (crossedBoxes > 0) underpassCount++;
        } else {
          assert.equal(crossedBoxes, 0, `${scenario}: regular curve crosses ${crossedBoxes} box(es): ${d}`);
        }
        return Math.abs(y2 - y1);
      });
      const cy = b => b.y + b.height / 2;
      const hubs = boxes.filter(b => b.id.startsWith('grp-'));
      // Parabolic envelope + long-arc overpass + real convergence invariants:
      const directHubs = hubs.filter(b => (incoming.get(b.id) || []).includes('node-cdx'));
      assert.ok(directHubs.length >= 1, scenario + ': expected at least 1 CODEX branch');
      for (const hub of hubs) {
        const railStarts = boxes.filter(b => (incoming.get(b.id) || []).includes(hub.id));
        assert.ok(railStarts.length >= 1 && railStarts.length <= 2, scenario + ': rails from ' + hub.id + ' = ' + railStarts.length);
      }
      if (scenario === 'standby') {
        assert.equal((incoming.get('grp-OUTPUT') || []).length, 2, 'standby OUTPUT should converge WORKSPACE + SHELL');
      }
      if (scenario === 'converge') {
        assert.equal((incoming.get('grp-TEST') || []).length, 2, 'converge TEST should merge SRC + LIB');
        assert.equal((incoming.get('grp-OUTPUT') || []).length, 2, 'converge OUTPUT should merge SHELL + TEST');
      }
      assert.ok(h <= 520, scenario + ': canvas height should stay compact/flat, got ' + h);
      if (kinds.length >= 4) {
        assert.ok(w > h * 1.5, scenario + ': expected wide flat topology, got ' + w + 'x' + h);
      }
      if (['standby', 'groups', 'dense9', 'seven', 'twelve', 'twelveMulti', 'converge'].includes(scenario)) {
        await probe.setViewportSize({ width: Math.min(1400, Math.max(760, Math.ceil(w + 40))), height: Math.min(600, Math.max(320, Math.ceil(h + 60))) });
        await probe.locator('svg.flow-svg').screenshot({ path: join(shotsDir, `flow-${scenario}.png`) });
      }
      boxes.forEach((a, i) => {
        assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.width <= w && a.y + a.height <= h, a.id);
        if (a.id === 'node-agy') assert.ok(a.y >= 24);
        for (const b of boxes.slice(i + 1)) {
          assert.ok(a.x + a.width <= b.x || b.x + b.width <= a.x ||
            a.y + a.height <= b.y || b.y + b.height <= a.y, scenario + ': ' + a.id + '/' + b.id);
        }
      });
      const joins = hubs.filter(b => (incoming.get(b.id) || []).length >= 2).map(b => b.id);
      console.log(JSON.stringify({ scenario, curves: paths.length, w: Math.round(w), h: Math.round(h),
        ratio: +(w / h).toFixed(2), cdxLinks: directHubs.length, longArcs: longArcCount, underpass: underpassCount, joins }));
    } finally {
      await probe.close();
    }
  }
  // Exercise the real UI scheduler with a synthetic burst and a slow bootstrap.
  const burstPage = await browser.newPage();
  await burstPage.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    window.bootstrapCalls = 0;
    window.sseUrl = '';
    window.fetch = async (url, options) => {
      if (String(url).startsWith('/api/events?')) {
        window.sseUrl = String(url);
        return new Response(new ReadableStream({ start(c) { window.eventController = c; } }), { status: 200 });
      }
      if (url === '/api/bootstrap') {
        window.bootstrapCalls++;
        const response = await originalFetch(url, options);
        const data = await response.json();
        if (window.bootstrapCalls > 1) await new Promise(r => setTimeout(r, 300));
        return new Response(JSON.stringify({ ...data, latest_event_seq: 40000 }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return originalFetch(url, options);
    };
  });
  await burstPage.goto(url);
  await burstPage.waitForFunction(() => window.eventController && window.sseUrl);
  assert.match(await burstPage.evaluate(() => window.sseUrl), /since=40000$/);
  await burstPage.evaluate(() => {
    const enc = new TextEncoder();
    for (let i = 1; i <= 100; i++) window.eventController.enqueue(enc.encode(`id: ${40000+i}\nevent: thread_updated\ndata: {"payload":{}}\n\n`));
  });
  await burstPage.waitForTimeout(1000);
  assert.equal(await burstPage.evaluate(() => window.bootstrapCalls), 2, 'SSE burst must be coalesced');
  await burstPage.close();

  // Startup and event refresh must recover without another SSE event.
  const recoveryPage = await browser.newPage();
  await recoveryPage.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    window.attempts = [];
    window.sseAfterAttempt = 0;
    window.fetch = async (url, options) => {
      if (String(url).startsWith('/api/events?')) {
        window.sseAfterAttempt = window.attempts.length;
        return new Response(new ReadableStream({ start(c) { window.recoveryEvents = c; } }), { status: 200 });
      }
      if (url === '/api/bootstrap') {
        window.attempts.push(Date.now());
        const n = window.attempts.length;
        if (n === 1 || n === 2 || n === 4) {
          return new Response('{"error":"temporary"}', { status: 503, headers: { 'Content-Type': 'application/json' } });
        }
        const response = await originalFetch(url, options);
        const data = await response.json();
        if (n >= 5) data.threads = [{ thread_id: 'recovered', title: 'recovered snapshot', state: 'idle' }];
        return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return originalFetch(url, options);
    };
  });
  await recoveryPage.goto(url);
  await recoveryPage.waitForFunction(() => window.recoveryEvents, null, { timeout: 8000 });
  const startup = await recoveryPage.evaluate(() => ({ times: window.attempts, sse: window.sseAfterAttempt }));
  assert.equal(startup.sse, 3, 'SSE starts only after successful first snapshot');
  assert.ok(startup.times[1] - startup.times[0] >= 1400, 'first retry backs off');
  assert.ok(startup.times[2] - startup.times[1] >= 2900, 'second retry backs off');
  await recoveryPage.evaluate(() => window.recoveryEvents.enqueue(new TextEncoder().encode('id: 1\nevent: thread_updated\ndata: {"payload":{}}\n\n')));
  await recoveryPage.waitForFunction(() => window.attempts.length >= 5, null, { timeout: 5000 });
  await recoveryPage.locator('#collab-thread-select option').filter({ hasText: 'recovered snapshot' }).waitFor({ state: 'attached', timeout: 3000 });
  const attempts = await recoveryPage.evaluate(() => window.attempts);
  assert.ok(attempts[4] - attempts[3] >= 1400, 'failed event refresh retries with backoff');
  await recoveryPage.close();

  const page = await browser.newPage({ viewport: { width: 320, height: 800 } });
  const errors = [];
  for (const asset of ['/app.js', '/styles.css']) {
    const res = await page.request.get(new URL(asset, url).href);
    assert.equal(res.status(), 200, asset);
    assert.equal(res.headers()['cache-control'], 'no-store', asset);
  }
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });

  await page.goto(url);
  await page.locator('#stage-foot-status').filter({ hasText: '通道已连接 · 就绪' }).waitFor();
  assert.equal(await page.locator('#companion-win').getAttribute('data-surface'), 'stage');
  assert.equal(await page.locator('#stage-hero').isVisible(), true);
  assert.equal(await page.locator('#stage-flow-canvas svg.flow-svg').isVisible(), true);
  await page.waitForTimeout(240);
  await page.screenshot({ path: join(shotsDir, '00-stage-dark.png') });

  // Stage light theme preview
  await page.locator('#btn-theme').click();
  await page.waitForTimeout(180);
  await page.screenshot({ path: join(shotsDir, '00-stage-light.png') });
  await page.locator('#btn-theme').click();
  await page.waitForTimeout(140);

  // Switch into Developer Console sub-view (developer purple)
  await page.locator('#btn-surface-toggle').click();
  assert.equal(await page.locator('#companion-win').getAttribute('data-surface'), 'dev');

  // 1. Open Profiles view: verify built-in Work profile is read-only & create a custom backend profile
  await page.locator('#nav-profiles').click();
  await page.locator('#prof-select').selectOption('builtin-work');
  assert.equal(await page.locator('#prof-name').isDisabled(), true);
  assert.equal(await page.locator('#prof-builtin-badge').isVisible(), true);

  await page.locator('#prof-add').click();
  await page.locator('#prof-name').fill('后端架构副手');
  await page.locator('#prof-sandbox').selectOption('workspace-write');
  await page.locator('#prof-base-mode').selectOption('replace');
  await page.locator('#prof-base').fill('BACKEND_COMPANION_BASE');
  await page.locator('#foot-primary-btn').click();
  await page.locator('#foot-status').filter({ hasText: '已保存并同步至 profiles.json' }).waitFor();
  await page.waitForTimeout(240);
  await page.screenshot({ path: join(shotsDir, '02-profiles-dark.png') });

  // 2. Open New Chat view: register project + launch headless companion thread
  await page.locator('#nav-newchat').click();
  await page.locator('#btn-toggle-add-proj').click();
  await page.locator('#new-proj-path').fill(projDir);
  await page.locator('#new-proj-name').fill('demo-backend');
  await page.locator('#btn-add-proj').click();
  await page.locator('#foot-status').filter({ hasText: '项目已登记' }).waitFor();

  await page.locator('#nc-prompt').fill('检查 API 契约并返回摘要');
  await page.waitForTimeout(220);
  await page.screenshot({ path: join(shotsDir, '03-newchat-dark.png') });
  await page.locator('#foot-primary-btn').click();

  // 3. Collab view: verify SSE live reply + follow-up + capture + hot permission switch
  await page.locator('#collab-reply-box').filter({ hasText: 'BACKEND_COMPANION_BASE' }).waitFor({ timeout: 10000 });
  await page.locator('#collab-followup').fill('补充错误码列表');
  await page.locator('#btn-send-followup').click();
  await page.locator('#collab-reply-box').filter({ hasText: '补充错误码列表' }).waitFor({ timeout: 10000 });

  await page.locator('#perm-sandbox').selectOption('danger-full-access');
  await page.locator('#foot-status').filter({ hasText: '全局默认权限已更新：danger-full-access' }).waitFor();
  await page.waitForTimeout(240);
  await page.screenshot({ path: join(shotsDir, '01-collab-dark.png') });

  // Light theme check in Dev view
  await page.locator('#btn-theme').click();
  await page.waitForTimeout(160);
  await page.screenshot({ path: join(shotsDir, '04-collab-light.png') });

  // 4. Mode drawer check
  await page.locator('#btn-theme').click();
  await page.locator('#mode-trigger').click();
  await page.getByRole('option', { name: /群组连续模式/ }).click();
  await page.locator('#foot-status').filter({ hasText: '已切换至群组连续模式' }).waitFor();
  await page.locator('#nav-mode').click();
  await page.locator('#mode-enabled-toggle').check();
  await page.locator('#foot-primary-btn').click();
  await page.locator('#foot-status').filter({ hasText: '模式设置已保存' }).waitFor();

  // 5. Return to Stage showcase and verify Compact has NO HUD overlay, Wide has LIVE STREAM HUD + Storyboard
  await page.locator('#btn-surface-toggle').click();
  assert.equal(await page.locator('#companion-win').getAttribute('data-surface'), 'stage');
  assert.equal(await page.locator('#stage-hud-stream').isVisible(), false);

  // Switch to Wide 620px Blueprint Canvas & verify Live Stream HUD overlay + Storyboard pans camera
  await page.setViewportSize({ width: 620, height: 800 });
  if ((await page.locator('#companion-win').getAttribute('data-layout')) !== 'wide') {
    await page.locator('#btn-window-mode').click();
  }
  assert.equal(await page.locator('#companion-win').getAttribute('data-layout'), 'wide');
  await page.locator('#stage-hud-stream-lines').filter({ hasText: '补充错误码列表' }).waitFor();
  await page.locator('#stage-trace-list .trace-item').first().click();
  await page.locator('#flow-reticle-group').waitFor();
  await page.waitForTimeout(420);
  await page.screenshot({ path: join(shotsDir, '05-stage-wide-dark.png') });

  // Wide Light theme (Rhine Lab) screenshot
  await page.locator('#btn-theme').click();
  await page.waitForTimeout(200);
  await page.screenshot({ path: join(shotsDir, '06-stage-wide-light.png') });

  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ passed: true, url, shotsDir, errors }));
} finally {
  await browser.close();
  if (srv.exitCode === null && srv.signalCode === null) {
    const exited = new Promise(resolve => srv.once('exit', resolve));
    srv.kill();
    await exited;
  }
  await rm(workTmp, { recursive: true, force: true }).catch(() => {});
}
