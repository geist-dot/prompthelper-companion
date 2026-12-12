import { createPromptRuntime } from './runtime';
import { isBuiltinProfileId, freshProfile, type PromptProfile, type Choice } from './policy';
import { mountNewChat } from './new-chat-panel';
import { panelStyles } from './panel-styles';
import { PanelCoordinator, asciiMorph, bindInteractiveRail } from './ui-kit';

const KEY = Symbol.for('code-codex:prompt-panel:v1');
type Mount = { dispose(): void };

export function mountPromptProfiles(): void {
  const globals = window as unknown as Record<symbol, Mount>;
  globals[KEY]?.dispose();

  const runtime = createPromptRuntime();
  const host = document.createElement('div');
  host.dataset.codeCodexPromptProfiles = 'true';
  const shadow = host.attachShadow({ mode: 'open' });
  document.body.append(host);

  const style = document.createElement('style');
  style.textContent = panelStyles;
  shadow.append(style);

  const colorScheme = window.matchMedia('(prefers-color-scheme: light)');
  const syncTheme = () => {
    host.dataset.theme = colorScheme.matches ? 'light' : 'dark';
  };
  syncTheme();
  colorScheme.addEventListener('change', syncTheme);

  const el = <K extends keyof HTMLElementTagNameMap>(
    tag: K,
    text?: string,
    parent: Node = shadow,
  ): HTMLElementTagNameMap[K] => {
    const v = document.createElement(tag);
    if (text !== undefined) v.textContent = text;
    parent.appendChild(v);
    return v;
  };

  const coordinator = new PanelCoordinator();

  // Floating Dock
  const dock = el('div');
  dock.className = 'ph-dock';

  const launch = el('button', undefined, dock);
  launch.type = 'button';
  launch.className = 'mini-launch';
  launch.setAttribute('aria-label', '方案 / Prompts');
  launch.setAttribute('aria-expanded', 'false');
  el('span', '/', launch).className = 'ph-slash';
  const launchLabel = el('span', '方案', launch);
  launchLabel.className = 'ph-dock-label';

  const quickNew = el('button', '＋', dock);
  quickNew.type = 'button';
  quickNew.className = 'subtle-action';
  quickNew.setAttribute('aria-label', '直接新建方案 / Create profile');
  quickNew.title = '新建方案';

  // Panel 1: Prompt Profiles Editor
  const panel = el('section');
  panel.className = 'panel hidden';
  panel.setAttribute('aria-label', '指令方案 / Prompt profiles');
  bindInteractiveRail(panel, shadow);

  const bar = el('div', undefined, panel);
  bar.className = 'bar';
  const barTitle = el('div', undefined, bar);
  barTitle.className = 'bar-title';
  el('h2', '会话指令方案', barTitle);
  el('span', 'PROFILES', barTitle).className = 'bar-sub';
  const close = el('button', '关闭', bar);
  close.type = 'button';
  close.setAttribute('aria-label', '关闭 / Close');

  el('p', '在本地创建请求送出前替换指令；不把文本塞进首条用户消息。', panel);
  const status = el('div', undefined, panel);
  status.className = 'status';
  status.setAttribute('role', 'status');

  // Section 1: Profile & Scope
  const profileSection = el('div', undefined, panel);
  profileSection.className = 'ph-section';
  const profileHead = el('div', undefined, profileSection);
  profileHead.className = 'ph-section-title';
  el('span', '方案与作用域', profileHead);
  const builtinBadge = el('span', '内置只读', profileHead);
  builtinBadge.className = 'ph-badge hidden';

  const row = el('div', undefined, profileSection);
  row.className = 'row';
  const select = el('select', undefined, row);
  select.className = 'grow';
  select.setAttribute('aria-label', '已保存方案 / Saved profiles');
  const add = el('button', '新增', row);
  add.type = 'button';
  add.setAttribute('aria-label', '新增 / New');
  const remove = el('button', '删除', row);
  remove.type = 'button';
  remove.className = 'ph-danger-btn';
  remove.setAttribute('aria-label', '删除 / Delete');

  const enabledLabel = el('label', undefined, profileSection);
  enabledLabel.className = 'ph-check-row';
  const enabled = el('input', undefined, enabledLabel);
  enabled.type = 'checkbox';
  enabled.setAttribute('aria-label', '为接下来新建的本地对话启用 / Enable for new local chats');
  enabledLabel.append('为接下来新建的本地对话默认启用');
  el('div', '默认开关影响未来新建 · 新建对话支持单次覆盖 · 已有会话锁定不改写', profileSection).className = 'ph-scope-line';

  // Section 2: Identity & Origin
  const metaSection = el('div', undefined, panel);
  metaSection.className = 'ph-section';
  el('div', '标识与来源', metaSection).className = 'ph-section-title';
  const nameField = el('div', undefined, metaSection);
  nameField.className = 'ph-field';
  el('label', '方案名称', nameField);
  const name = el('input', undefined, nameField);
  name.maxLength = 120;
  name.placeholder = '输入便于区分的方案名称…';
  name.setAttribute('aria-label', '方案名称 / Profile name');

  const originLabel = el('label', undefined, metaSection);
  originLabel.className = 'ph-check-row';
  const workOrigin = el('input', undefined, originLabel);
  workOrigin.type = 'checkbox';
  workOrigin.setAttribute('role', 'switch');
  workOrigin.setAttribute('aria-label', '使用 Work 来源 / Use Work origin');
  workOrigin.setAttribute('aria-describedby', 'work-origin-help');
  originLabel.append('使用 Work 来源');
  const originHelp = el('p', '开启后，宿主会按本地 Work 的条件接入搜索，具体入口由宿主决定。', metaSection);
  originHelp.id = 'work-origin-help';
  originHelp.className = 'small';

  // Section 3: Instructions Body
  const instructions = el('div', undefined, panel);
  instructions.className = 'ph-section';
  el('div', '指令正文', instructions).className = 'ph-section-title';
  const modeSelect = (title: string, ariaLabel: string) => {
    const r = el('div', undefined, instructions);
    r.className = 'row ph-row-between ph-inst-row';
    el('strong', title, r);
    const s = el('select', undefined, r);
    s.setAttribute('aria-label', ariaLabel);
    for (const [value, text] of [
      ['native', '保留原生'],
      ['replace', '完全替换此字段'],
    ]) {
      const o = el('option', text, s);
      o.value = value!;
    }
    return s;
  };
  const baseMode = modeSelect('基础指令', '基础指令 / Base');
  const base = el('textarea', undefined, instructions);
  base.setAttribute('aria-label', '基础指令全文 / Base instructions');
  base.placeholder = '保留原生时折叠；切换「完全替换此字段」后展开编辑…';
  base.spellcheck = false;

  const devMode = modeSelect('开发者指令', '开发者指令 / Developer');
  const developer = el('textarea', undefined, instructions);
  developer.setAttribute('aria-label', '开发者指令全文 / Developer instructions');
  developer.placeholder = '保留原生时折叠；空文本表示明确清空该字段…';
  developer.spellcheck = false;
  el('p', '替换开发者字段会移除该字段原有的客户端说明；工具权限和运行程序仍独立生效。空文本表示明确清空该字段。', instructions).className = 'small';

  // Section 4: Extra Blocks
  const blocks = el('div', undefined, panel);
  blocks.className = 'ph-section';
  el('div', '附加指令块', blocks).className = 'ph-section-title';
  const grid = el('div', undefined, blocks);
  grid.className = 'grid';
  const choice = (title: string, ariaLabel: string) => {
    const box = el('div', undefined, grid);
    box.className = 'ph-field';
    el('label', title, box);
    const s = el('select', undefined, box);
    s.setAttribute('aria-label', ariaLabel);
    for (const [value, text] of [
      ['native', '保留原样'],
      ['on', '加入'],
      ['off', '移除'],
    ]) {
      const o = el('option', text, s);
      o.value = value!;
    }
    return s;
  };
  const nontechnical = choice('日常工作交流', '日常工作交流 / Non-technical UI');
  const writing = choice('写作块', '写作块 / Writing blocks');

  // Footer
  const footer = el('div', undefined, panel);
  footer.className = 'ph-footer';
  const actions = el('div', undefined, footer);
  actions.className = 'ph-footer-actions';
  const save = el('button', '保存并用于新对话', actions);
  save.type = 'button';
  save.className = 'save';
  save.setAttribute('aria-label', '保存并用于新对话 / Save');
  const reset = el('button', '重新读取', actions);
  reset.type = 'button';
  reset.setAttribute('aria-label', '重新读取 / Reload');
  const message = el('div', undefined, footer);
  message.className = 'small';
  message.setAttribute('role', 'status');

  // Capture Details
  const details = el('details', undefined, panel);
  el('summary', '实际请求记录', details);
  el('p', '仅显示本窗口捕获的请求字段，不代表服务端完整输入（prepared 待发送 / returned 已返回 / failed 失败）。文本保留在本机内存。', details).className = 'small';
  const capture = el('pre', undefined, details);
  const copy = el('button', '复制请求记录', details);
  copy.type = 'button';
  copy.setAttribute('aria-label', '复制请求记录 / Copy capture');

  // State & Form Sync
  let draft: PromptProfile = structuredClone(runtime.controller.settings.profiles[0]!);
  let dirty = false;
  let returnToChooser: ((id?: string) => void) | undefined;

  const repaint = () => {
    status.textContent = runtime.status + (runtime.controller.error ? '\n' + runtime.controller.error : '');
    status.classList.toggle('error', !!runtime.controller.error || !runtime.ready);
    capture.textContent = runtime.controller.last
      ? JSON.stringify(runtime.controller.last, null, 2)
      : '尚无实际请求 / No request captured';
  };

  const form = () => {
    name.value = draft.name;
    workOrigin.checked = draft.origin === 'work';
    baseMode.value = draft.base.mode;
    base.value = draft.base.text;
    devMode.value = draft.developer.mode;
    developer.value = draft.developer.text;
    nontechnical.value = draft.nontechnical;
    writing.value = draft.writing;
    enabled.checked = runtime.controller.settings.enabled;
    const builtin = isBuiltinProfileId(draft.id);
    builtinBadge.classList.toggle('hidden', !builtin);
    for (const field of [name, baseMode, devMode, nontechnical, writing, workOrigin]) {
      field.disabled = builtin;
    }
    remove.disabled = builtin || !!returnToChooser;
    base.disabled = baseMode.value === 'native';
    base.readOnly = builtin;
    developer.disabled = devMode.value === 'native';
    developer.readOnly = builtin;
  };

  const options = () => {
    select.replaceChildren();
    for (const p of runtime.controller.settings.profiles) {
      const o = el('option', p.name, select);
      o.value = p.id;
    }
    select.value = draft.id;
  };

  const reload = () => {
    const s = runtime.controller.settings;
    draft = structuredClone(s.profiles.find(p => p.id === s.selected) ?? s.profiles[0]!);
    dirty = false;
    options();
    form();
    message.textContent = '';
  };

  const read = (): PromptProfile =>
    isBuiltinProfileId(draft.id)
      ? draft
      : {
          ...draft,
          name: name.value,
          origin: workOrigin.checked ? 'work' : 'codex',
          base: { mode: baseMode.value as 'native' | 'replace', text: base.value },
          developer: { mode: devMode.value as 'native' | 'replace', text: developer.value },
          nontechnical: nontechnical.value as Choice,
          writing: writing.value as Choice,
        };

  runtime.controller.changed = () => {
    const s = runtime.controller.settings;
    const p = s.profiles.find(item => item.id === s.selected);
    if (!dirty && p && JSON.stringify(p) !== JSON.stringify(draft)) reload();
    repaint();
  };
  reload();
  repaint();

  const lockModeNavigation = (locked: boolean) => {
    for (const field of shadow.querySelectorAll<HTMLButtonElement | HTMLSelectElement>('[data-mode-navigation]')) {
      field.disabled = locked;
    }
    if (locked) coordinator.closeAllMenus();
  };

  const restoreCreatorUi = () => {
    enabledLabel.classList.remove('hidden');
    select.disabled = add.disabled = remove.disabled = reset.disabled = false;
    lockModeNavigation(false);
    save.textContent = '保存并用于新对话';
    save.setAttribute('aria-label', '保存并用于新对话 / Save');
  };

  const leave = () => {
    restoreCreatorUi();
    coordinator.showOnly(null);
  };

  const openCreator = (done: (id?: string) => void): boolean => {
    if (dirty && !confirm('放弃尚未保存的修改？ / Discard unsaved changes?')) return false;
    returnToChooser = done;
    draft = freshProfile();
    dirty = true;
    options();
    const o = el('option', draft.name, select);
    o.value = draft.id;
    select.value = draft.id;
    form();
    enabledLabel.classList.add('hidden');
    select.disabled = add.disabled = remove.disabled = reset.disabled = true;
    lockModeNavigation(true);
    save.textContent = '保存方案并返回';
    save.setAttribute('aria-label', '保存方案并返回 / Save and return');
    message.textContent = '';
    coordinator.showOnly('profiles', true, true);
    repaint();
    name.focus();
    return true;
  };

  coordinator.register({
    id: 'profiles',
    element: panel,
    trigger: launch,
    labelEl: launchLabel,
    getCollapsedLabel: () => '方案',
    getExpandedLabel: () => 'PROMPTS',
    canClose: () => {
      if (!returnToChooser) return true;
      if (dirty && !confirm('放弃尚未保存的方案？ / Discard unsaved profile?')) return false;
      const done = returnToChooser;
      returnToChooser = undefined;
      restoreCreatorUi();
      reload();
      done();
      return true;
    },
  });

  // Mount New Chat & Mode Panels onto Dock and Shadow
  const newChatHandle = mountNewChat(shadow, dock, runtime, coordinator, done => openCreator(done));

  quickNew.onclick = () => {
    if (returnToChooser) {
      name.focus();
      return;
    }
    if (coordinator.isOpen('new-chat')) {
      shadow.querySelector<HTMLButtonElement>('[aria-label="新建方案 / New profile"]')?.click();
      return;
    }
    const groupCreator = shadow.querySelector<HTMLButtonElement>('[aria-label="新建群组方案 / New group profile"]');
    if (groupCreator && groupCreator.getClientRects().length) {
      groupCreator.click();
      return;
    }
    openCreator(() => quickNew.focus());
  };

  launch.onclick = () => {
    if (returnToChooser) {
      close.click();
      return;
    }
    if (coordinator.isOpen('profiles')) {
      coordinator.showOnly(null);
    } else if (coordinator.showOnly('profiles')) {
      repaint();
      name.focus();
    }
  };

  close.onclick = () => {
    if (returnToChooser) {
      if (dirty && !confirm('放弃尚未保存的方案？ / Discard unsaved profile?')) return;
      const done = returnToChooser;
      returnToChooser = undefined;
      restoreCreatorUi();
      coordinator.showOnly(null);
      reload();
      done();
      return;
    }
    asciiMorph(close, 'CLOSE', { duration: 150, mono: true, holdReturn: '关闭', holdMs: 240 });
    leave();
    launch.focus();
  };

  panel.onkeydown = e => {
    if (e.key === 'Escape') close.click();
  };

  for (const field of [name, workOrigin, base, developer, nontechnical, writing, enabled]) {
    field.addEventListener('input', () => {
      dirty = true;
    });
  }
  for (const mode of [baseMode, devMode]) {
    mode.onchange = () => {
      dirty = true;
      base.disabled = baseMode.value === 'native';
      developer.disabled = devMode.value === 'native';
    };
  }

  select.onchange = () => {
    if (dirty && !confirm('放弃尚未保存的修改？ / Discard unsaved changes?')) {
      select.value = draft.id;
      return;
    }
    draft = structuredClone(runtime.controller.settings.profiles.find(p => p.id === select.value)!);
    dirty = false;
    form();
  };

  add.onclick = () => {
    if (dirty && !confirm('放弃尚未保存的修改？ / Discard unsaved changes?')) return;
    asciiMorph(add, 'NEW +', { duration: 190, mono: true, holdReturn: '新增', holdMs: 560 });
    draft = freshProfile();
    dirty = true;
    const o = el('option', draft.name, select);
    o.value = draft.id;
    select.value = draft.id;
    form();
    name.focus();
  };

  save.onclick = async () => {
    try {
      if (enabled.checked && !runtime.ready) {
        throw Error('本地适配尚未就绪，不能启用。请先通过测试启动器连接代理。 / Local adapter not ready');
      }
      const current = runtime.controller.settings;
      draft = read();
      const profiles = current.profiles.filter(p => p.id !== draft.id);
      profiles.push(draft);
      const next = {
        ...current,
        enabled: returnToChooser ? current.enabled : enabled.checked,
        selected: returnToChooser ? current.selected : draft.id,
        profiles,
      };
      await runtime.saveSettings(next);
      dirty = false;
      options();
      if (returnToChooser) {
        const done = returnToChooser;
        const id = draft.id;
        returnToChooser = undefined;
        restoreCreatorUi();
        coordinator.showOnly(null, false);
        reload();
        done(id);
        return;
      }
      asciiMorph(save, 'SAVED ✓', { duration: 200, mono: true, holdReturn: '保存并用于新对话', holdMs: 800 });
      message.textContent = '已保存；只用于接下来新建的本地对话。 / Saved for new local chats.';
      message.className = 'small';
    } catch (error) {
      message.textContent = String(error);
      message.className = 'small error';
    }
  };

  reset.onclick = async () => {
    if (!dirty || confirm('放弃尚未保存的修改？ / Discard unsaved changes?')) {
      try {
        await runtime.reloadSettings();
        reload();
        asciiMorph(reset, 'RELOADED', { duration: 190, mono: true, holdReturn: '重新读取', holdMs: 650 });
      } catch (error) {
        message.textContent = String(error);
      }
    }
  };

  remove.onclick = async () => {
    try {
      const s = runtime.controller.settings;
      if (s.profiles.length === 1) throw Error('至少保留一个方案 / Keep at least one profile');
      const profiles = s.profiles.filter(p => p.id !== draft.id);
      const next = { ...s, profiles, selected: profiles[0]!.id };
      await runtime.saveSettings(next);
      asciiMorph(remove, 'DELETED', { duration: 190, mono: true, holdReturn: '删除', holdMs: 650 });
      reload();
    } catch (error) {
      message.textContent = String(error);
    }
  };

  copy.onclick = () => {
    void navigator.clipboard.writeText(capture.textContent ?? '').then(
      () => {
        asciiMorph(copy, 'COPIED ✓', { duration: 200, mono: true, holdReturn: '复制请求记录', holdMs: 760 });
        message.textContent = '已复制 / Copied';
      },
      () => {
        message.textContent = '复制失败；可手动选择记录文本。 / Select the capture text to copy.';
      },
    );
  };

  // Close menus on outside click (and safely collapse clean panels if desired)
  const onDocClick = (e: MouseEvent) => {
    const path = e.composedPath ? e.composedPath() : [];
    if (path.includes(host)) return;
    coordinator.closeAllMenus();
  };
  document.addEventListener('click', onDocClick);

  globals[KEY] = {
    dispose() {
      document.removeEventListener('click', onDocClick);
      colorScheme.removeEventListener('change', syncTheme);
      newChatHandle.dispose();
      runtime.dispose();
      host.remove();
    },
  };
}
