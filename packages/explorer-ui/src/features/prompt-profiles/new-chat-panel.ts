import { resolveNewChatHost, type NewChatHost } from './native-new-chat';
import { readDraftState, writeDraftState, type DraftChoice, type ModeConfig, type WorkMode } from './draft-state';
import { sameProfile } from './policy';
import type { PromptRuntime } from './runtime';
import { validateMode, modeProjects, modeProfile } from './mode-policy';
import {
  CHECK_SVG,
  CHEVRON_SVG,
  MODE_META,
  MODE_ORDER,
  PanelCoordinator,
  asciiMorph,
  bindInteractiveRail,
} from './ui-kit';

export interface NewChatHandle {
  dispose(): void;
}

export function mountNewChat(
  shadow: ShadowRoot,
  dock: HTMLElement,
  runtime: PromptRuntime,
  coordinator: PanelCoordinator,
  openProfileCreator: (done: (id?: string) => void) => boolean,
): NewChatHandle {
  const add = <K extends keyof HTMLElementTagNameMap>(
    tag: K,
    text?: string,
    parent: Node = shadow,
  ): HTMLElementTagNameMap[K] => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    parent.appendChild(e);
    return e;
  };

  // Dock: New Chat Trigger
  const open = add('button', undefined, dock);
  open.type = 'button';
  open.className = 'launch';
  open.dataset.modeNavigation = 'true';
  open.setAttribute('aria-label', '新建对话 / New chat');
  open.setAttribute('aria-expanded', 'false');
  add('span', '/', open).className = 'ph-slash';
  const openLabel = add('span', '新建对话', open);
  openLabel.className = 'ph-dock-label';

  // Dock: Split Work Mode Control + Custom Listbox Menu
  const modeControls = add('div', undefined, dock);
  modeControls.className = 'ph-mode-group';

  const mode = add('button', undefined, modeControls);
  mode.type = 'button';
  mode.className = 'ph-mode-btn';
  mode.dataset.modeNavigation = 'true';
  mode.setAttribute('aria-expanded', 'false');
  add('span', '/', mode).className = 'ph-slash';
  const modeLabel = add('span', '连续工作模式：关', mode);
  modeLabel.className = 'ph-dock-label';
  add('span', undefined, mode).className = 'ph-status-dot';

  add('span', undefined, modeControls).className = 'ph-mode-divider';

  const modeTrigger = add('button', undefined, modeControls);
  modeTrigger.type = 'button';
  modeTrigger.className = 'ph-mode-trigger';
  modeTrigger.dataset.modeNavigation = 'true';
  modeTrigger.setAttribute('aria-label', '选择工作模式 / Choose work mode');
  modeTrigger.setAttribute('aria-haspopup', 'listbox');
  modeTrigger.setAttribute('aria-expanded', 'false');
  modeTrigger.title = '切换工作模式';
  modeTrigger.innerHTML = CHEVRON_SVG;

  const modeMenu = add('div', undefined, modeControls);
  modeMenu.className = 'ph-mode-menu hidden';
  modeMenu.setAttribute('role', 'listbox');
  modeMenu.setAttribute('aria-label', '选择工作模式 / Choose work mode');

  const menuHead = add('div', undefined, modeMenu);
  menuHead.className = 'ph-mode-menu-head';
  add('span', 'WORK MODE', menuHead);
  add('span', String(MODE_ORDER.length), menuHead);

  const modeList = add('div', undefined, modeMenu);
  modeList.className = 'ph-mode-list';
  const modeTracker = add('div', undefined, modeList);
  modeTracker.className = 'ph-mode-tracker';

  const moveTracker = (btn: HTMLButtonElement | undefined) => {
    if (!btn) {
      modeTracker.style.opacity = '0';
      return;
    }
    modeTracker.style.transform = `translateY(${btn.offsetTop}px)`;
    modeTracker.style.height = `${btn.offsetHeight}px`;
    modeTracker.style.opacity = '1';
  };

  const modeOptionButtons = {} as Record<WorkMode, HTMLButtonElement>;
  for (const id of MODE_ORDER) {
    const meta = MODE_META[id];
    const opt = add('button', undefined, modeList);
    opt.type = 'button';
    opt.className = 'ph-mode-option';
    opt.dataset.mode = id;
    opt.setAttribute('role', 'option');
    opt.setAttribute('aria-selected', 'false');
    opt.setAttribute('aria-label', meta.name);

    const iconWrap = add('span', undefined, opt);
    iconWrap.className = 'ph-mode-opt-icon';
    iconWrap.innerHTML = meta.icon;

    const copy = add('span', undefined, opt);
    add('span', meta.name, copy).className = 'ph-mode-opt-title';
    add('span', meta.desc, copy).className = 'ph-mode-opt-desc';

    const check = add('span', undefined, opt);
    check.className = 'ph-mode-opt-check';
    check.innerHTML = CHECK_SVG;

    opt.addEventListener('mouseenter', () => moveTracker(opt));
    opt.addEventListener('focus', () => moveTracker(opt));
    opt.addEventListener('click', () => {
      void selectWorkMode(id);
    });
    modeOptionButtons[id] = opt;
  }

  modeList.addEventListener('mouseleave', () => {
    const current = readDraftState().modeConfig.mode;
    moveTracker(modeOptionButtons[current]);
  });

  const menuFoot = add('div', undefined, modeMenu);
  menuFoot.className = 'ph-mode-menu-foot';
  add('span', '↑↓ · Enter', menuFoot);
  add('span', 'Esc', menuFoot);

  const closeModeMenu = () => {
    modeMenu.classList.add('hidden');
    modeTrigger.setAttribute('aria-expanded', 'false');
  };
  const openModeMenu = () => {
    if (modeTrigger.disabled) return;
    modeMenu.classList.remove('hidden');
    modeTrigger.setAttribute('aria-expanded', 'true');
    const activeBtn = modeOptionButtons[readDraftState().modeConfig.mode];
    requestAnimationFrame(() => {
      moveTracker(activeBtn);
      activeBtn?.focus();
    });
  };
  coordinator.registerMenuCloser(closeModeMenu);

  // Panel 3: Work Mode Settings
  const modePanel = add('section');
  modePanel.className = 'panel panel-compact hidden';
  modePanel.setAttribute('aria-label', '连续工作模式 / Continuous work');
  bindInteractiveRail(modePanel, shadow);

  const modeTitle = add('div', undefined, modePanel);
  modeTitle.className = 'bar';
  const modeBarTitle = add('div', undefined, modeTitle);
  modeBarTitle.className = 'bar-title';
  const modeHeading = add('h2', '连续工作模式', modeBarTitle);
  const modeBarSub = add('span', 'CONTINUOUS', modeBarTitle);
  modeBarSub.className = 'bar-sub';
  const modeClose = add('button', '关闭', modeTitle);
  modeClose.type = 'button';
  modeClose.setAttribute('aria-label', '关闭 / Close');

  const modeDescription = add('p', undefined, modePanel);

  const modeStateSection = add('div', undefined, modePanel);
  modeStateSection.className = 'ph-section';
  add('div', '运行状态', modeStateSection).className = 'ph-section-title';
  const modeTopRow = add('div', undefined, modeStateSection);
  modeTopRow.className = 'row ph-row-between';
  const toggle = add('button', '切换', modeTopRow);
  toggle.type = 'button';
  const cancelPending = add('button', '放弃待创建选择', modeTopRow);
  cancelPending.type = 'button';
  cancelPending.className = 'ph-danger-btn';
  cancelPending.setAttribute('aria-label', '放弃待创建的选择 / Discard pending choice');
  const modeStatus = add('div', undefined, modeStateSection);
  modeStatus.className = 'status';
  modeStatus.setAttribute('role', 'status');

  const groupBox = add('div', undefined, modePanel);
  groupBox.className = 'ph-section hidden';
  add('h3', '群组项目', groupBox);
  add('p', '选定候选项目；建议为跨项目的复合任务设计一个共用方案。', groupBox);
  const groupProjects = add('div', undefined, groupBox);
  groupProjects.className = 'ph-list-box';
  const groupHeading = add('div', undefined, groupBox);
  groupHeading.className = 'profile-heading';
  add('label', '群组共用方案', groupHeading);
  const groupNew = add('button', '＋ 新建方案', groupHeading);
  groupNew.type = 'button';
  groupNew.className = 'subtle-action';
  groupNew.setAttribute('aria-label', '新建群组方案 / New group profile');
  const groupProfile = add('select', undefined, groupBox);
  groupProfile.className = 'ph-full';
  groupProfile.setAttribute('aria-label', '群组共用方案 / Group profile');

  const developerBox = add('div', undefined, modePanel);
  developerBox.className = 'ph-section hidden';
  add('h3', '项目与专有方案', developerBox);
  add('p', '为要加入的项目各选一个方案；未选择方案的项目不会加入。', developerBox);
  const developerProjects = add('div', undefined, developerBox);
  developerProjects.className = 'ph-list-box';

  const modeFooter = add('div', undefined, modePanel);
  modeFooter.className = 'ph-footer hidden';
  const saveMode = add('button', '保存模式设置', modeFooter);
  saveMode.type = 'button';
  saveMode.className = 'save';
  saveMode.setAttribute('aria-label', '保存模式设置 / Save mode settings');

  // Panel 2: New Chat Chooser
  const panel = add('section');
  panel.className = 'panel panel-compact hidden';
  panel.setAttribute('aria-label', '新建对话 / New chat');
  bindInteractiveRail(panel, shadow);

  const title = add('div', undefined, panel);
  title.className = 'bar';
  const ncBarTitle = add('div', undefined, title);
  ncBarTitle.className = 'bar-title';
  add('h2', '新建对话', ncBarTitle);
  add('span', 'NEW CHAT', ncBarTitle).className = 'bar-sub';
  const close = add('button', '关闭', title);
  close.type = 'button';
  close.setAttribute('aria-label', '关闭 / Close');

  const fields = add('div', undefined, panel);
  fields.className = 'ph-section';
  add('div', '对话配置', fields).className = 'ph-section-title';
  add('label', '项目', fields);
  const project = add('select', undefined, fields);
  project.className = 'ph-full';
  project.setAttribute('aria-label', '项目 / Project');

  const profileHeading = add('div', undefined, fields);
  profileHeading.className = 'profile-heading';
  add('label', '指令方案', profileHeading);
  const newProfile = add('button', '＋ 新建方案', profileHeading);
  newProfile.type = 'button';
  newProfile.className = 'subtle-action';
  newProfile.setAttribute('aria-label', '新建方案 / New profile');
  const profile = add('select', undefined, fields);
  profile.className = 'ph-full';
  profile.setAttribute('aria-label', '指令方案 / Prompt profile');

  const modeAndOriginSection = add('div', undefined, panel);
  modeAndOriginSection.className = 'ph-section';
  add('div', '模式与来源', modeAndOriginSection).className = 'ph-section-title';
  const label = add('label', undefined, modeAndOriginSection);
  label.className = 'ph-check-row';
  const continuous = add('input', undefined, label);
  continuous.type = 'checkbox';
  const continuousText = document.createTextNode('连续工作模式');
  label.append(continuousText);

  const originLabel = add('label', undefined, modeAndOriginSection);
  originLabel.className = 'ph-check-row';
  const workOrigin = add('input', undefined, originLabel);
  workOrigin.type = 'checkbox';
  workOrigin.setAttribute('role', 'switch');
  workOrigin.setAttribute('aria-label', '使用 Work 来源 / Use Work origin');
  workOrigin.setAttribute('aria-describedby', 'new-chat-origin-help');
  originLabel.append('使用 Work 来源');
  const originHelp = add('p', '开启后，宿主会按本地 Work 的条件接入搜索，具体入口由宿主决定。', modeAndOriginSection);
  originHelp.id = 'new-chat-origin-help';
  originHelp.className = 'small';

  const status = add('div', undefined, panel);
  status.setAttribute('role', 'status');
  status.className = 'status';

  const buttons = add('div', undefined, panel);
  buttons.className = 'ph-footer';
  const create = add('button', '确认新建', buttons);
  create.type = 'button';
  create.className = 'save';
  create.setAttribute('aria-label', '确认新建 / Create');

  // State
  let host: NewChatHost | undefined;
  let busy = false;
  let modeDirty = false;
  let chooserInitialized = false;
  let chooserPreservesCheck = false;
  let chooserProjects: Awaited<ReturnType<NewChatHost['projects']>> = [];

  const profileLabel = (p: { name: string }) => p.name;

  const report = (e: unknown) => {
    status.textContent = String(e);
    status.classList.add('error');
    coordinator.showOnly('new-chat');
  };

  const getModeCollapsedText = () => {
    const state = readDraftState();
    const kind = state.modeConfig.mode;
    return `${MODE_META[kind].name}：${state.continuous ? '开' : '关'}`;
  };

  const getModeExpandedText = () => {
    const state = readDraftState();
    const kind = state.modeConfig.mode;
    return `${MODE_META[kind].en} · ${state.continuous ? 'ON' : 'OFF'}`;
  };

  coordinator.register({
    id: 'new-chat',
    element: panel,
    trigger: open,
    labelEl: openLabel,
    getCollapsedLabel: () => '新建对话',
    getExpandedLabel: () => 'NEW CHAT',
  });

  coordinator.register({
    id: 'mode',
    element: modePanel,
    trigger: mode,
    labelEl: modeLabel,
    getCollapsedLabel: getModeCollapsedText,
    getExpandedLabel: getModeExpandedText,
    canClose: () => {
      if (modeDirty && !confirm('放弃尚未保存的模式设置？ / Discard unsaved mode settings?')) return false;
      modeDirty = false;
      return true;
    },
  });

  const refreshMode = (animateLabel = false) => {
    const state = readDraftState();
    const kind = state.modeConfig.mode;
    const meta = MODE_META[kind];

    modeControls.dataset.active = String(state.continuous);
    mode.setAttribute('aria-label', `${meta.name}：${state.continuous ? '开' : '关'}`);
    coordinator.syncLabel('mode', animateLabel);

    for (const id of MODE_ORDER) {
      modeOptionButtons[id].setAttribute('aria-selected', String(id === kind));
    }

    modeHeading.textContent = meta.name;
    modeBarSub.textContent = meta.en;
    toggle.textContent = `${state.continuous ? '关闭' : '开启'}${meta.name}`;
    modeDescription.textContent =
      kind === 'continuous'
        ? '开启后沿用当前对话的项目和方案。'
        : kind === 'group'
          ? '从候选项目中选择，统一使用一个共用方案。'
          : '从候选项目中选择，自动使用该项目绑定的方案。';
    modeStatus.textContent = state.continuous
      ? kind === 'continuous'
        ? '下次新建将沿用已确认的项目与方案。'
        : '下次新建将从已配置的候选项目中选择。'
      : '工作模式已关闭。';
    modeStatus.classList.remove('error');

    if (!chooserPreservesCheck && !coordinator.isOpen('new-chat')) {
      continuous.checked = state.continuous;
    }
    continuousText.textContent = kind === 'continuous' ? '连续工作模式' : `启用${meta.name}`;
    continuous.setAttribute('aria-label', kind === 'continuous' ? '连续工作模式 / Continuous work' : `启用${meta.name}`);

    cancelPending.classList.toggle('hidden', !state.pending);
    groupBox.classList.toggle('hidden', kind !== 'group');
    developerBox.classList.toggle('hidden', kind !== 'developer');
    modeFooter.classList.toggle('hidden', kind === 'continuous');
  };

  async function ready() {
    if (!runtime.ready) throw Error('请求代理尚未连接 / Prompt proxy unavailable');
    host ??= await resolveNewChatHost();
    await runtime.reloadSettings();
    return host;
  }

  function profileOptions(select: HTMLSelectElement, selected: string, emptyText: string) {
    select.replaceChildren();
    const blank = add('option', emptyText, select);
    blank.value = '';
    for (const p of runtime.controller.settings.profiles) {
      const o = add('option', profileLabel(p), select);
      o.value = p.id;
    }
    if (selected && !runtime.controller.settings.profiles.some(p => p.id === selected)) {
      const o = add('option', `不可用的方案：${selected}`, select);
      o.value = selected;
    }
    select.value = selected;
  }

  async function renderModeConfig() {
    const h = await ready();
    const projects = await h.projects();
    const config = readDraftState().modeConfig;
    const known = new Set(projects.map(p => p.id));

    groupProjects.replaceChildren();
    developerProjects.replaceChildren();

    for (const p of [
      ...projects,
      ...config.group.projectIds.filter(id => !known.has(id)).map(id => ({ id, name: `不可用的项目：${id}`, roots: [] })),
    ]) {
      const l = add('label', undefined, groupProjects);
      l.className = 'ph-list-item';
      const c = add('input', undefined, l);
      c.type = 'checkbox';
      c.value = p.id;
      c.checked = config.group.projectIds.includes(p.id);
      l.append(p.name);
      c.addEventListener('change', () => {
        modeDirty = true;
      });
    }
    profileOptions(groupProfile, config.group.profileId, '请选择群组共用方案');

    for (const p of [
      ...projects,
      ...Object.keys(config.developer).filter(id => !known.has(id)).map(id => ({ id, name: `不可用的项目：${id}`, roots: [] })),
    ]) {
      const row = add('div', undefined, developerProjects);
      row.className = 'ph-dev-row';
      const lbl = add('label', p.name, row);
      lbl.title = p.name;
      const select = add('select', undefined, row);
      select.className = 'ph-full';
      select.dataset.projectId = p.id;
      select.setAttribute('aria-label', `项目方案 / ${p.name}`);
      profileOptions(select, config.developer[p.id] ?? '', '不加入');
      select.addEventListener('change', () => {
        modeDirty = true;
      });
    }
    modeDirty = false;
  }

  function renderChooser() {
    const state = readDraftState();
    const enabled = continuous.checked;
    const configured = enabled && state.modeConfig.mode !== 'continuous';
    const oldProject = project.value;
    const oldProfile = profile.value;
    if (configured) validateMode(state.modeConfig, chooserProjects, runtime.controller.settings.profiles);
    const projects = configured ? modeProjects(state.modeConfig, chooserProjects) : chooserProjects;

    project.replaceChildren();
    const blank = add('option', '请选择项目', project);
    blank.value = '';
    for (const p of projects) {
      const o = add('option', `${p.name} — ${p.roots.join(', ')}`, project);
      o.value = p.id;
    }
    project.value = projects.some(p => p.id === oldProject) ? oldProject : '';
    const selected = configured
      ? modeProfile(state.modeConfig, project.value) ?? ''
      : oldProfile || runtime.controller.settings.selected;
    profileOptions(profile, selected, configured ? '选择项目后自动带出方案' : '请选择方案');
    profile.disabled = configured;
    if (configured && state.modeConfig.mode === 'group') {
      profile.value = state.modeConfig.group.profileId;
    }
  }

  async function options(checkedOverride?: boolean) {
    const h = await ready();
    chooserProjects = await h.projects();
    refreshMode();
    continuous.checked = checkedOverride ?? readDraftState().continuous;
    renderChooser();
    chooserInitialized = true;
    status.textContent = chooserProjects.length
      ? project.value
        ? '已选择项目，请确认新建。'
        : '请选择项目。'
      : '没有可用项目，请先在 Codex 中添加本地项目。';
    status.classList.remove('error');
  }

  async function syncChooserState(preserveCheck = false) {
    if (!chooserInitialized && !coordinator.isOpen('new-chat')) return;
    chooserPreservesCheck = preserveCheck;
    try {
      await options(preserveCheck ? continuous.checked : undefined);
    } finally {
      if (!preserveCheck) chooserPreservesCheck = false;
    }
  }

  async function begin(choice: DraftChoice, enable: boolean) {
    const h = await ready();
    const current = runtime.controller.settings.profiles.find(p => p.id === choice.profile.id);
    if (!current || !sameProfile(current, choice.profile)) {
      throw Error('所选方案已删除或修改，请重新选择 / Selected profile unavailable');
    }
    const projects = await h.projects();
    if (!projects.some(p => p.id === choice.projectId)) {
      throw Error('所选项目已不可用，请重新选择 / Selected project unavailable');
    }
    const old = readDraftState();
    if (enable && old.modeConfig.mode !== 'continuous') {
      validateMode(old.modeConfig, projects, runtime.controller.settings.profiles);
      if (
        !modeProjects(old.modeConfig, projects).some(p => p.id === choice.projectId) ||
        modeProfile(old.modeConfig, choice.projectId) !== choice.profile.id
      ) {
        throw Error('项目与模式方案不匹配 / Project and mode profile mismatch');
      }
    }
    writeDraftState({ ...old, continuous: enable, pending: choice });
    try {
      const draftId = await h.open(choice.projectId);
      writeDraftState({ ...readDraftState(), pending: { ...choice, draftId } });
    } catch (e) {
      writeDraftState(old);
      throw e;
    }
    chooserInitialized = false;
    chooserPreservesCheck = false;
    project.value = '';
    profile.value = '';
    refreshMode();
    coordinator.showOnly(null);
  }

  async function selectWorkMode(next: WorkMode) {
    try {
      const old = readDraftState();
      if (modeDirty && !confirm('放弃尚未保存的模式设置？ / Discard unsaved mode settings?')) {
        closeModeMenu();
        return;
      }
      modeDirty = false;
      if (!Object.hasOwn(MODE_META, next)) throw Error('未知工作模式 / Invalid work mode');
      writeDraftState({
        ...old,
        continuous: next === old.modeConfig.mode ? old.continuous : false,
        modeConfig: { ...old.modeConfig, mode: next },
      });
      closeModeMenu();
      chooserPreservesCheck = false;
      refreshMode(true);
      if (coordinator.isOpen('mode') && next !== 'continuous') {
        await renderModeConfig();
      }
      await syncChooserState(false);
    } catch (e) {
      modeStatus.textContent = String(e);
      modeStatus.classList.add('error');
    }
  }

  // Event Bindings
  modeTrigger.addEventListener('click', e => {
    e.stopPropagation();
    if (modeMenu.classList.contains('hidden')) openModeMenu();
    else closeModeMenu();
  });

  modeMenu.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      e.preventDefault();
      closeModeMenu();
      modeTrigger.focus();
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const btns = MODE_ORDER.map(id => modeOptionButtons[id]);
      const idx = btns.indexOf(shadow.activeElement as HTMLButtonElement);
      const next = (idx + (e.key === 'ArrowDown' ? 1 : -1) + btns.length) % btns.length;
      btns[next]?.focus();
    }
  });

  open.onclick = async () => {
    if (busy) return;
    busy = true;
    try {
      const s = readDraftState();
      if (s.continuous && s.modeConfig.mode === 'continuous') {
        if (!s.last) {
          throw Error('尚无通过此入口创建的对话，请关闭连续工作模式并先选择项目和方案 / No previous selection');
        }
        await begin(s.last, true);
      } else if (coordinator.isOpen('new-chat')) {
        coordinator.showOnly(null);
      } else if (coordinator.showOnly('new-chat')) {
        if (!chooserInitialized) {
          workOrigin.checked = false;
        }
        await options(chooserPreservesCheck ? continuous.checked : undefined);
        project.focus();
      }
    } catch (e) {
      report(e);
    } finally {
      busy = false;
    }
  };

  create.onclick = async () => {
    if (busy) return;
    busy = true;
    try {
      const p = runtime.controller.settings.profiles.find(item => item.id === profile.value);
      if (!project.value || !p) throw Error('请选择项目和方案 / Select a project and profile');
      asciiMorph(create, 'CREATED ✓', { duration: 190, mono: true, holdReturn: '确认新建', holdMs: 700 });
      await begin(
        { projectId: project.value, profile: structuredClone(p), origin: workOrigin.checked ? 'work' : 'codex' },
        continuous.checked,
      );
    } catch (e) {
      report(e);
    } finally {
      busy = false;
    }
  };

  close.onclick = () => {
    chooserInitialized = false;
    chooserPreservesCheck = false;
    workOrigin.checked = false;
    asciiMorph(close, 'CLOSE', { duration: 150, mono: true, holdReturn: '关闭', holdMs: 240 });
    coordinator.showOnly(null);
    open.focus();
  };

  panel.onkeydown = e => {
    if (e.key === 'Escape') close.click();
  };

  newProfile.onclick = () => {
    openProfileCreator(id => {
      coordinator.showOnly('new-chat');
      if (id) {
        const s = readDraftState();
        if (continuous.checked && s.modeConfig.mode !== 'continuous') {
          renderChooser();
          status.textContent = '方案已保存；如需使用，请在模式设置中绑定。';
          newProfile.focus();
        } else {
          profile.replaceChildren();
          for (const p of runtime.controller.settings.profiles) {
            const o = add('option', profileLabel(p), profile);
            o.value = p.id;
          }
          profile.value = id;
          status.textContent = '方案已保存，继续选择新建对话。';
          profile.focus();
        }
        status.classList.remove('error');
      } else {
        newProfile.focus();
      }
    });
  };

  project.onchange = () => {
    const s = readDraftState();
    if (continuous.checked && s.modeConfig.mode !== 'continuous') {
      profile.value = modeProfile(s.modeConfig, project.value) ?? '';
    }
    status.textContent = project.value ? '已选择项目，请确认新建。' : '请选择项目。';
    status.classList.remove('error');
  };

  continuous.onchange = () => {
    try {
      chooserPreservesCheck = true;
      renderChooser();
    } catch (e) {
      continuous.checked = !continuous.checked;
      report(e);
    }
  };

  groupProfile.onchange = () => {
    modeDirty = true;
  };

  mode.onclick = async () => {
    try {
      if (coordinator.isOpen('mode')) {
        if (modeDirty && !confirm('放弃尚未保存的模式设置？ / Discard unsaved mode settings?')) return;
        modeDirty = false;
        coordinator.showOnly(null);
        refreshMode();
        return;
      }
      if (!coordinator.showOnly('mode')) return;
      refreshMode();
      if (readDraftState().modeConfig.mode !== 'continuous') {
        await renderModeConfig();
      }
    } catch (e) {
      modeStatus.textContent = String(e);
      modeStatus.classList.add('error');
    }
  };

  modeClose.onclick = () => {
    if (modeDirty && !confirm('放弃尚未保存的模式设置？ / Discard unsaved mode settings?')) return;
    modeDirty = false;
    asciiMorph(modeClose, 'CLOSE', { duration: 150, mono: true, holdReturn: '关闭', holdMs: 240 });
    coordinator.showOnly(null);
    refreshMode();
    mode.focus();
  };

  modePanel.onkeydown = e => {
    if (e.key === 'Escape') modeClose.click();
  };

  saveMode.onclick = async () => {
    if (busy) return;
    busy = true;
    try {
      const h = await ready();
      const old = readDraftState();
      const current = old.modeConfig;
      const developer: Record<string, string> = Object.create(null);
      for (const s of developerProjects.querySelectorAll<HTMLSelectElement>('select[data-project-id]')) {
        if (s.value) developer[s.dataset.projectId!] = s.value;
      }
      const group = {
        projectIds: Array.from(groupProjects.querySelectorAll<HTMLInputElement>('input[type=checkbox]:checked'), v => v.value),
        profileId: groupProfile.value,
      };
      const next: ModeConfig = current.mode === 'group' ? { ...current, group } : { ...current, developer };
      validateMode(next, await h.projects(), runtime.controller.settings.profiles);
      writeDraftState({ ...old, modeConfig: next });
      modeDirty = false;
      refreshMode();
      await syncChooserState(true);
      asciiMorph(saveMode, 'SAVED ✓', { duration: 200, mono: true, holdReturn: '保存模式设置', holdMs: 760 });
      modeStatus.textContent = '模式设置已保存。';
    } catch (e) {
      modeStatus.textContent = String(e);
      modeStatus.classList.add('error');
    } finally {
      busy = false;
    }
  };

  groupNew.onclick = () => {
    openProfileCreator(id => {
      coordinator.showOnly('mode');
      if (id) {
        profileOptions(groupProfile, id, '请选择群组共用方案');
        modeDirty = true;
        groupProfile.focus();
      } else {
        groupNew.focus();
      }
    });
  };

  cancelPending.onclick = () => {
    try {
      const { pending: _discarded, ...rest } = readDraftState();
      writeDraftState(rest);
      asciiMorph(cancelPending, 'CLEARED', { duration: 190, mono: true, holdReturn: '放弃待创建选择', holdMs: 600 });
      refreshMode();
    } catch (e) {
      modeStatus.textContent = String(e);
      modeStatus.classList.add('error');
    }
  };

  toggle.onclick = async () => {
    if (busy) return;
    busy = true;
    try {
      const s = readDraftState();
      if (s.continuous) {
        writeDraftState({ ...s, continuous: false });
      } else if (s.modeConfig.mode === 'continuous') {
        const h = await ready();
        const current = await h.current();
        const bound = await runtime.threadProfile(current.threadId);
        const saved = bound && runtime.controller.settings.profiles.find(p => p.id === bound.id && sameProfile(p, bound));
        if (!saved) {
          throw Error('无法确认当前对话的已保存方案；请从新建入口选择 / Current prompt profile unavailable');
        }
        if (!(await h.projects()).some(p => p.id === current.projectId)) {
          throw Error('当前项目不可用 / Current project unavailable');
        }
        writeDraftState({
          ...s,
          continuous: true,
          last: { projectId: current.projectId, profile: structuredClone(saved) },
        });
      } else {
        if (modeDirty) throw Error('请先保存模式设置 / Save mode settings first');
        const h = await ready();
        validateMode(s.modeConfig, await h.projects(), runtime.controller.settings.profiles);
        writeDraftState({ ...s, continuous: true });
      }
      chooserPreservesCheck = false;
      refreshMode(true);
      await syncChooserState(false);
    } catch (e) {
      modeStatus.textContent = String(e);
      modeStatus.classList.add('error');
    } finally {
      busy = false;
    }
  };

  try {
    refreshMode();
  } catch (e) {
    report(e);
  }

  return {
    dispose() {
      closeModeMenu();
    },
  };
}
