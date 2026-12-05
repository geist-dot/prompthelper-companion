import { mountPromptProfiles } from './features/prompt-profiles/panel';

// A verified Code-Codex attach evaluates this bundle in the official document.
// Re-evaluation replaces the old panel and releases its request wrapper.
function start(): void { mountPromptProfiles(); }
if (document.body) start();
else document.addEventListener('DOMContentLoaded', start, { once: true });
