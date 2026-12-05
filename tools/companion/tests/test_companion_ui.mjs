import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const companionDir = resolve(import.meta.dirname, '..');
const sourceRoot = resolve(companionDir, '..', '..');
const shotsDir = resolve(sourceRoot, 'artifacts', 'companion-ui');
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
const proxyExe = resolve(process.env.PROMPT_HELPER_PROXY_EXE || join(sourceRoot, 'artifacts/prompt-proxy-test/proxy.exe'));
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
  const page = await browser.newPage({ viewport: { width: 320, height: 800 } });
  const errors = [];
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
  srv.kill();
  await rm(workTmp, { recursive: true, force: true }).catch(() => {});
}
