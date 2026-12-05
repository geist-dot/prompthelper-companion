import type { WorkMode } from './draft-state';

const ASCII_GLYPHS = '░▒▓╱╲┼▪▫·:+/\\|_-=';
const morphState = new WeakMap<HTMLElement, { raf: number; hold?: ReturnType<typeof setTimeout> }>();

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

export interface MorphOptions {
  duration?: number;
  mono?: boolean;
  holdReturn?: string;
  holdMs?: number;
}

export function asciiMorph(el: HTMLElement, toText: string, opts?: MorphOptions): void {
  const prev = morphState.get(el);
  if (prev) {
    cancelAnimationFrame(prev.raf);
    if (prev.hold !== undefined) clearTimeout(prev.hold);
  }
  const reduced = prefersReducedMotion();
  if (reduced) {
    el.textContent = toText;
    el.classList.remove('ph-morphing');
    el.classList.toggle('ph-mono-state', !!opts?.mono);
    if (opts?.holdReturn !== undefined) {
      const hold = setTimeout(() => {
        el.textContent = opts.holdReturn!;
        el.classList.remove('ph-mono-state');
        morphState.delete(el);
      }, opts.holdMs ?? 720);
      morphState.set(el, { raf: 0, hold });
    } else {
      morphState.delete(el);
    }
    return;
  }

  const fromText = el.textContent ?? '';
  const duration = opts?.duration ?? 220;
  const maxLen = Math.max(fromText.length, toText.length);
  const start = performance.now();
  el.classList.add('ph-morphing');

  const step = (now: number) => {
    const t = Math.min(1, (now - start) / duration);
    const out: string[] = [];
    for (let i = 0; i < maxLen; i++) {
      const revealAt = (i / Math.max(1, maxLen)) * 0.62;
      const targetChar = toText[i] ?? '';
      const fromChar = fromText[i] ?? '';
      if (t >= revealAt + 0.38) {
        if (targetChar) out.push(targetChar);
      } else if (t >= revealAt) {
        const phase = (t - revealAt) / 0.38;
        if (targetChar === ' ' && phase > 0.5) out.push(' ');
        else if (!targetChar && phase > 0.62) {
          // dissolve trailing characters
        } else {
          out.push(ASCII_GLYPHS[(Math.floor(now / 26) + i * 7) % ASCII_GLYPHS.length]!);
        }
      } else if (fromChar) {
        out.push(fromChar);
      }
    }
    el.textContent = out.join('');
    if (t < 1) {
      morphState.set(el, { raf: requestAnimationFrame(step) });
    } else {
      el.textContent = toText;
      el.classList.remove('ph-morphing');
      el.classList.toggle('ph-mono-state', !!opts?.mono);
      if (opts?.holdReturn !== undefined) {
        const hold = setTimeout(() => {
          asciiMorph(el, opts.holdReturn!, { duration: 200, mono: false });
        }, opts.holdMs ?? 740);
        morphState.set(el, { raf: 0, hold });
      } else {
        morphState.delete(el);
      }
    }
  };
  morphState.set(el, { raf: requestAnimationFrame(step) });
}

export function setLabelStatic(el: HTMLElement, text: string, mono: boolean): void {
  const prev = morphState.get(el);
  if (prev) {
    cancelAnimationFrame(prev.raf);
    if (prev.hold !== undefined) clearTimeout(prev.hold);
    morphState.delete(el);
  }
  el.textContent = text;
  el.classList.remove('ph-morphing');
  el.classList.toggle('ph-mono-state', mono);
}

export function bindInteractiveRail(panel: HTMLElement, shadow: ShadowRoot): void {
  const rail = document.createElement('span');
  rail.className = 'ph-beam-rail';
  rail.setAttribute('aria-hidden', 'true');
  const cursor = document.createElement('span');
  cursor.className = 'ph-beam-cursor';
  rail.appendChild(cursor);
  panel.appendChild(rail);

  const track = (target: HTMLElement | null) => {
    if (!target) {
      cursor.style.opacity = '0';
      return;
    }
    const top = Math.max(0, target.offsetTop - 56);
    cursor.style.transform = `translateY(${top}px)`;
    cursor.style.height = `${Math.max(24, target.offsetHeight)}px`;
    cursor.style.opacity = '1';
  };

  panel.addEventListener('mouseover', e => {
    const sec = (e.target as HTMLElement | null)?.closest?.('.ph-section,details') as HTMLElement | null;
    if (sec && panel.contains(sec)) track(sec);
  });
  panel.addEventListener('focusin', e => {
    const sec = (e.target as HTMLElement | null)?.closest?.('.ph-section,details') as HTMLElement | null;
    if (sec && panel.contains(sec)) track(sec);
  });
  panel.addEventListener('mouseleave', () => {
    const active = (shadow.activeElement as HTMLElement | null)?.closest?.('.ph-section,details') as HTMLElement | null;
    track(active && panel.contains(active) ? active : null);
  });
}

export interface ModeMeta {
  name: string;
  en: string;
  desc: string;
  icon: string;
}

export const MODE_ORDER: WorkMode[] = ['continuous', 'group', 'developer'];

export const MODE_META: Record<WorkMode, ModeMeta> = {
  continuous: {
    name: '连续工作模式',
    en: 'CONTINUOUS',
    desc: '沿用当前对话的项目与方案，快速连续开启新会话',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M17 2.1l4 4-4 4"/><path d="M3 12.2v-2a4 4 0 0 1 4-4h12.8"/><path d="M7 21.9l-4-4 4-4"/><path d="M21 11.8v2a4 4 0 0 1-4 4H4.2"/></svg>',
  },
  group: {
    name: '群组连续模式',
    en: 'GROUP MODE',
    desc: '跨多个候选项目，统一使用一个共用指令方案',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M17.5 14v7M14 17.5h7"/></svg>',
  },
  developer: {
    name: '开发者专注模式',
    en: 'DEV FOCUS',
    desc: '为每个候选项目绑定专有方案，选择项目自动带出',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><line x1="14" y1="4" x2="10" y2="20"/></svg>',
  },
};

export const CHEVRON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';
export const CHECK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';

export type PanelId = 'profiles' | 'new-chat' | 'mode';

export interface PanelEntry {
  id: PanelId;
  element: HTMLElement;
  trigger: HTMLElement;
  labelEl: HTMLElement;
  getCollapsedLabel: () => string;
  getExpandedLabel: () => string;
  canClose?: () => boolean;
  onClosed?: () => void;
}

export class PanelCoordinator {
  private entries = new Map<PanelId, PanelEntry>();
  private closeMenus: Array<() => void> = [];

  register(entry: PanelEntry): void {
    this.entries.set(entry.id, entry);
  }

  registerMenuCloser(fn: () => void): void {
    this.closeMenus.push(fn);
  }

  closeAllMenus(): void {
    for (const fn of this.closeMenus) fn();
  }

  isOpen(id: PanelId): boolean {
    const entry = this.entries.get(id);
    return !!entry && !entry.element.classList.contains('hidden');
  }

  showOnly(target: PanelId | null, animate = true, force = false): boolean {
    this.closeAllMenus();
    if (!force) {
      for (const entry of this.entries.values()) {
        if (entry.id !== target && !entry.element.classList.contains('hidden')) {
          if (entry.canClose && !entry.canClose()) return false;
        }
      }
    }
    for (const entry of this.entries.values()) {
      const wasOpen = !entry.element.classList.contains('hidden');
      const shouldOpen = entry.id === target;
      entry.element.classList.toggle('hidden', !shouldOpen);
      entry.trigger.setAttribute('aria-expanded', String(shouldOpen));
      if (shouldOpen && !wasOpen) {
        const text = entry.getExpandedLabel();
        if (animate) asciiMorph(entry.labelEl, text, { duration: 220, mono: true });
        else setLabelStatic(entry.labelEl, text, true);
      } else if (!shouldOpen && wasOpen) {
        const text = entry.getCollapsedLabel();
        if (animate) asciiMorph(entry.labelEl, text, { duration: 200, mono: false });
        else setLabelStatic(entry.labelEl, text, false);
        entry.onClosed?.();
      }
    }
    return true;
  }

  syncLabel(id: PanelId, animate = false): void {
    const entry = this.entries.get(id);
    if (!entry) return;
    const isOpen = !entry.element.classList.contains('hidden');
    const text = isOpen ? entry.getExpandedLabel() : entry.getCollapsedLabel();
    if (animate) asciiMorph(entry.labelEl, text, { duration: 200, mono: isOpen });
    else setLabelStatic(entry.labelEl, text, isOpen);
  }
}
