export const panelStyles = `
:host{
  all:initial;
  --ph-panel-bg:#111113;
  --ph-dock-bg:#111113;
  --ph-input-bg:#0a0a0c;
  --ph-hover-bg:#1b1b1f;
  --ph-line:rgba(255,255,255,0.09);
  --ph-line-strong:rgba(255,255,255,0.16);
  --ph-ink:#ededef;
  --ph-muted:#8a8a93;
  --ph-subtle:#5e5e68;
  --ph-accent:#8e75f5;
  --ph-accent-soft:#b4a2f8;
  --ph-accent-hairline:rgba(142,117,245,0.48);
  --ph-accent-wipe:rgba(142,117,245,0.10);
  --ph-accent-whisper:rgba(142,117,245,0.06);
  --ph-danger-ink:#e07070;
  --ph-danger-line:rgba(224,112,112,0.42);
  --ph-danger-wipe:rgba(224,112,112,0.08);
  --ph-shadow-dock:0 10px 28px rgba(0,0,0,0.45);
  --ph-shadow-panel:0 24px 64px rgba(0,0,0,0.62);
  --ph-spring:cubic-bezier(0.34,1.56,0.64,1);
  --ph-kinetic:cubic-bezier(0.22,1,0.36,1);
  --ph-sans:"Geist","Inter","Segoe UI Variable","Segoe UI","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif;
  --ph-mono:"Geist Mono","Cascadia Code","JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --ph-chevron:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%238a8a93' stroke-width='1.75' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  position:fixed;
  right:18px;
  top:52px;
  z-index:2147483000;
  display:flex;
  flex-direction:column;
  align-items:flex-end;
  font-family:var(--ph-sans);
  font-size:13px;
  line-height:1.55;
  font-feature-settings:"cv01" 1,"ss01" 1;
  color:var(--ph-ink);
  color-scheme:dark;
  -webkit-font-smoothing:antialiased;
}
:host([data-theme="light"]){
  --ph-panel-bg:#ffffff;
  --ph-dock-bg:#ffffff;
  --ph-input-bg:#f7f7f9;
  --ph-hover-bg:#f0f0f4;
  --ph-line:rgba(17,17,20,0.09);
  --ph-line-strong:rgba(17,17,20,0.16);
  --ph-ink:#141417;
  --ph-muted:#60606b;
  --ph-subtle:#8e8e9a;
  --ph-accent:#6246ea;
  --ph-accent-soft:#7c63ef;
  --ph-accent-hairline:rgba(98,70,234,0.44);
  --ph-accent-wipe:rgba(98,70,234,0.07);
  --ph-accent-whisper:rgba(98,70,234,0.05);
  --ph-danger-ink:#c43c3c;
  --ph-danger-line:rgba(196,60,60,0.36);
  --ph-danger-wipe:rgba(196,60,60,0.07);
  --ph-shadow-dock:0 8px 24px rgba(17,17,20,0.08);
  --ph-shadow-panel:0 20px 56px rgba(17,17,20,0.12);
  --ph-chevron:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%2360606b' stroke-width='1.75' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  color-scheme:light;
}
*{box-sizing:border-box}
button,input,select,textarea{font:inherit;color:inherit}

.ph-morphing{font-family:var(--ph-mono)!important;color:var(--ph-accent)!important;letter-spacing:0.04em}
.ph-mono-state{font-family:var(--ph-mono)!important;letter-spacing:0.05em;font-size:11.5px!important}

@keyframes ph-panel-in{0%{opacity:0.45;transform:translateY(-5px)}100%{opacity:1;transform:translateY(0)}}
@keyframes ph-menu-in{0%{opacity:0.45;transform:translateY(-4px) scale(0.98)}100%{opacity:1;transform:translateY(0) scale(1)}}

/* Top Floating Dock */
.ph-dock{
  position:relative;
  display:inline-flex;
  align-items:center;
  gap:10px;
  max-width:calc(100vw - 24px);
  padding:3px 10px;
  background:var(--ph-dock-bg);
  border:1px solid var(--ph-line-strong);
  border-radius:3px;
  box-shadow:var(--ph-shadow-dock);
  transition:border-color 200ms var(--ph-kinetic);
}
.ph-dock:hover{border-color:var(--ph-accent-hairline)}
.ph-slash{
  font-family:var(--ph-mono);
  font-size:12px;
  line-height:1;
  color:var(--ph-muted);
  user-select:none;
  flex:none;
  transition:color 180ms ease;
}
.ph-dock-label{display:inline-block}

/* Base Buttons */
button{
  position:relative;
  overflow:hidden;
  isolation:isolate;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  cursor:pointer;
  border:1px solid var(--ph-line-strong);
  border-radius:3px;
  background:transparent;
  color:var(--ph-ink);
  padding:6px 13px;
  font-size:12.5px;
  font-weight:500;
  letter-spacing:-0.01em;
  line-height:1.2;
  transition:border-color 180ms var(--ph-kinetic),color 180ms ease,transform 180ms var(--ph-spring);
}
button::before{
  content:"";
  position:absolute;
  inset:0;
  background:var(--ph-hover-bg);
  transform:scaleX(0);
  transform-origin:left center;
  transition:transform 240ms var(--ph-kinetic);
  z-index:-1;
  pointer-events:none;
}
button:hover:not(:disabled){border-color:var(--ph-accent-hairline)}
button:hover:not(:disabled)::before{transform:scaleX(1)}
button:active:not(:disabled){transform:scale(0.97)}
button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{
  outline:1.5px solid var(--ph-accent);
  outline-offset:2px;
}
button:disabled{opacity:.38;cursor:default}

.ph-dock > button{
  height:28px;
  border:0!important;
  border-radius:0;
  background:transparent!important;
  padding:0 2px;
  gap:4px;
  font-size:12px;
  white-space:nowrap;
}
.ph-dock > button::before,.ph-mode-btn::before,.ph-mode-trigger::before,.ph-mode-option::before{display:none}
.ph-dock > button:hover:not(:disabled),.ph-mode-btn:hover:not(:disabled){color:var(--ph-ink)}
.ph-dock > button:hover:not(:disabled) .ph-slash,.ph-mode-btn:hover:not(:disabled) .ph-slash{color:var(--ph-ink)}

.launch{font-weight:500}
.mini-launch{color:var(--ph-ink)}
.save{border-color:var(--ph-accent);font-weight:600;padding:7px 18px;border-radius:3px}
.save::before{background:var(--ph-accent-wipe)}
.subtle-action{padding:4px 8px;border-color:transparent;color:var(--ph-muted);font-size:12px}
.subtle-action:hover:not(:disabled){color:var(--ph-ink);border-color:var(--ph-line)}
.ph-dock > .subtle-action{
  width:20px;
  height:28px;
  padding:0;
  margin-left:-6px;
  font-size:15px;
  color:var(--ph-accent-soft);
}
.ph-dock > .subtle-action:hover:not(:disabled){color:var(--ph-accent)}
.ph-dock [aria-expanded="true"],.ph-dock [data-active-item="true"]{
  color:var(--ph-accent)!important;
  background:transparent!important;
  border-color:transparent!important;
}
.ph-dock [aria-expanded="true"] .ph-slash,.ph-dock [data-active-item="true"] .ph-slash{
  color:var(--ph-accent)!important;
}

/* Mode Split Control & Custom Listbox Menu */
.ph-mode-group{
  position:relative;
  display:inline-flex;
  align-items:center;
  height:28px;
  padding-left:8px;
  margin-left:2px;
  gap:4px;
  border-left:1px solid var(--ph-line);
}
.ph-mode-btn{
  height:28px!important;
  padding:0 2px!important;
  border:0!important;
  border-radius:0!important;
  background:transparent!important;
  font-size:12px!important;
  color:var(--ph-ink);
  gap:4px;
  white-space:nowrap;
}
.ph-status-dot{
  width:6px;
  height:6px;
  border-radius:50%;
  background:var(--ph-subtle);
  flex:none;
  transition:background-color 200ms ease,transform 220ms var(--ph-spring);
}
.ph-mode-group[data-active="true"] .ph-status-dot{
  background:var(--ph-accent);
  transform:scale(1.1);
}
.ph-mode-divider{width:1px;height:13px;background:var(--ph-line);flex:none}
.ph-mode-trigger{
  width:20px!important;
  height:28px!important;
  padding:0!important;
  border:0!important;
  border-radius:0!important;
  background:transparent!important;
  color:var(--ph-muted);
}
.ph-mode-trigger:hover:not(:disabled){color:var(--ph-ink)!important}
.ph-mode-trigger svg{width:13px;height:13px;transition:transform 240ms var(--ph-spring),color 180ms ease}
.ph-mode-trigger[aria-expanded="true"] svg{transform:rotate(180deg);color:var(--ph-accent)}

.ph-mode-menu{
  position:absolute;
  top:calc(100% + 9px);
  right:-10px;
  width:304px;
  padding:6px;
  background:var(--ph-panel-bg);
  border:1px solid var(--ph-line-strong);
  border-radius:4px;
  box-shadow:var(--ph-shadow-panel);
  z-index:30;
  transform-origin:top right;
  animation:ph-menu-in 200ms var(--ph-kinetic) both;
}
.ph-mode-menu-head{
  display:flex;
  align-items:center;
  justify-content:space-between;
  padding:6px 8px 8px;
  margin-bottom:4px;
  border-bottom:1px solid var(--ph-line);
  font-family:var(--ph-mono);
  font-size:10.5px;
  font-weight:500;
  letter-spacing:0.05em;
  color:var(--ph-subtle);
}
.ph-mode-list{position:relative;display:flex;flex-direction:column;gap:2px}
.ph-mode-tracker{
  position:absolute;
  left:0;
  right:0;
  top:0;
  height:0;
  border-radius:3px;
  background:var(--ph-hover-bg);
  border:1px solid var(--ph-accent-hairline);
  pointer-events:none;
  opacity:0;
  transition:transform 240ms var(--ph-kinetic),height 220ms var(--ph-kinetic),opacity 160ms ease;
  z-index:0;
}
.ph-mode-tracker::before{
  content:"";
  position:absolute;
  left:-1px;
  top:8px;
  bottom:8px;
  width:2px;
  border-radius:2px;
  background:var(--ph-accent);
}
.ph-mode-option{
  position:relative;
  z-index:1;
  display:grid;
  grid-template-columns:26px minmax(0,1fr) 16px;
  align-items:start;
  gap:10px;
  width:100%;
  height:auto;
  white-space:normal;
  padding:9px 10px 9px 12px;
  border-radius:3px;
  border:1px solid transparent;
  background:transparent;
  text-align:left;
  cursor:pointer;
}
.ph-mode-option:hover{border-color:transparent}
.ph-mode-opt-icon{
  width:26px;
  height:26px;
  border-radius:2px;
  border:1px solid var(--ph-line);
  display:grid;
  place-items:center;
  color:var(--ph-muted);
  transition:border-color 180ms ease,color 180ms ease;
}
.ph-mode-option:hover .ph-mode-opt-icon,.ph-mode-option[aria-selected="true"] .ph-mode-opt-icon{
  border-color:var(--ph-accent-hairline);
  color:var(--ph-accent);
}
.ph-mode-opt-icon svg{width:14px;height:14px}
.ph-mode-opt-title{display:block;font-size:12.5px;font-weight:600;color:var(--ph-ink);line-height:1.3}
.ph-mode-opt-desc{display:block;margin-top:2px;font-size:11px;line-height:1.45;color:var(--ph-muted);white-space:normal}
.ph-mode-opt-check{
  width:16px;
  height:16px;
  margin-top:2px;
  display:grid;
  place-items:center;
  color:var(--ph-accent);
  opacity:0;
  transform:scale(0.6);
  transition:opacity 160ms ease,transform 220ms var(--ph-spring);
}
.ph-mode-opt-check svg{width:14px;height:14px}
.ph-mode-option[aria-selected="true"] .ph-mode-opt-check{opacity:1;transform:scale(1)}
.ph-mode-menu-foot{
  display:flex;
  align-items:center;
  justify-content:space-between;
  margin-top:6px;
  padding:6px 8px 2px;
  border-top:1px solid var(--ph-line);
  font-family:var(--ph-mono);
  font-size:10px;
  color:var(--ph-subtle);
}

/* Panels & Interactive Rail */
.panel{
  position:relative;
  width:min(600px,calc(100vw - 36px));
  max-height:calc(100vh - 108px);
  overflow:auto;
  background:var(--ph-panel-bg);
  border:1px solid var(--ph-line-strong);
  border-radius:4px;
  padding:0 24px 22px 28px;
  box-shadow:var(--ph-shadow-panel);
  margin-top:10px;
  animation:ph-panel-in 150ms var(--ph-kinetic) both;
}
.panel-compact{width:min(420px,calc(100vw - 36px))}
.panel::-webkit-scrollbar{width:6px;height:6px}
.panel::-webkit-scrollbar-track{background:transparent}
.panel::-webkit-scrollbar-thumb{background:var(--ph-line-strong);border-radius:999px}

.ph-beam-rail{
  position:absolute;
  top:56px;
  bottom:20px;
  left:11px;
  width:1px;
  background:var(--ph-line);
  pointer-events:none;
}
.ph-beam-cursor{
  position:absolute;
  left:-0.5px;
  top:0;
  width:2px;
  height:32px;
  border-radius:2px;
  background:var(--ph-accent);
  opacity:0;
  transition:transform 240ms var(--ph-kinetic),height 220ms var(--ph-kinetic),opacity 160ms ease;
}

/* Panel Header & Typography */
.bar,.profile-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}
.bar{
  position:sticky;
  top:0;
  z-index:4;
  margin:0 -24px 0 -28px;
  padding:15px 24px 10px 28px;
  background:var(--ph-panel-bg);
  border-bottom:1px solid var(--ph-line);
}
.bar-title{display:flex;align-items:baseline;gap:8px;min-width:0}
.bar-sub{
  font-family:var(--ph-mono);
  font-size:10px;
  letter-spacing:0.06em;
  color:var(--ph-subtle);
  text-transform:uppercase;
}
.bar button{padding:4px 10px;font-size:11.5px;color:var(--ph-muted);border-color:var(--ph-line);flex:none}
h2{font-size:15px;font-weight:600;letter-spacing:-0.02em;margin:0;color:var(--ph-ink)}
h3{font-size:12.5px;font-weight:600;margin:0 0 4px;color:var(--ph-ink)}
p{margin:8px 0 0;color:var(--ph-muted);font-size:12px;line-height:1.55}
.small{font-size:11.5px;line-height:1.5;color:var(--ph-subtle)}

/* Status Line */
.status{
  display:flex;
  align-items:flex-start;
  gap:8px;
  margin-top:12px;
  padding:0;
  font-family:var(--ph-mono);
  font-size:11px;
  line-height:1.45;
  color:var(--ph-muted);
  white-space:pre-wrap;
  overflow-wrap:anywhere;
}
.status:empty{display:none}
.status:not(:empty)::before{
  content:"";
  width:6px;
  height:6px;
  margin-top:5px;
  border-radius:50%;
  background:var(--ph-accent);
  flex:none;
}
.status.error{color:var(--ph-danger-ink)}
.status.error::before{background:var(--ph-danger-ink)}
.error{color:var(--ph-danger-ink)}

/* Sections & Layout */
.ph-section{padding:15px 0 0;margin-top:15px;border-top:1px solid var(--ph-line)}
.ph-section-title{
  display:flex;
  align-items:center;
  justify-content:space-between;
  margin-bottom:10px;
  font-size:11.5px;
  font-weight:600;
  color:var(--ph-subtle);
  letter-spacing:0.01em;
}
.ph-badge{
  display:inline-flex;
  align-items:center;
  padding:1px 6px;
  border:1px solid var(--ph-accent-hairline);
  border-radius:2px;
  font-family:var(--ph-mono);
  font-size:10px;
  font-weight:500;
  color:var(--ph-accent);
  background:var(--ph-accent-whisper);
}
.ph-scope-line{margin-top:8px;font-size:11.5px;line-height:1.5;color:var(--ph-subtle)}
.row{display:flex;gap:8px;align-items:center;margin:8px 0;flex-wrap:wrap}
.ph-row-between{justify-content:space-between}
.ph-section > .row:first-child{margin-top:0}
.ph-section > .row:last-child{margin-bottom:0}
.ph-section > label:first-child{margin-top:0}
.profile-heading{margin:12px 0 5px}
.profile-heading label{margin:0}
.ph-inst-row{margin:10px 0 6px}
.ph-inst-row:first-of-type{margin-top:0}
.ph-inst-row strong{font-size:12px;font-weight:500;color:var(--ph-ink)}

/* Form Controls */
label{display:block;margin:8px 0 5px;font-size:12px;font-weight:500;color:var(--ph-ink)}
.ph-check-row{
  display:flex;
  align-items:center;
  justify-content:space-between;
  flex-direction:row-reverse;
  gap:12px;
  margin:10px 0 0;
  padding:4px 0;
  font-size:12.5px;
  font-weight:500;
  color:var(--ph-ink);
  cursor:pointer;
}
.ph-check-row input[type=checkbox]{
  appearance:none;
  -webkit-appearance:none;
  position:relative;
  width:38px;
  height:20px;
  margin:0;
  border-radius:999px;
  background:transparent;
  border:1px solid var(--ph-line-strong);
  cursor:pointer;
  flex:none;
  transition:border-color 220ms var(--ph-kinetic),background-color 220ms ease;
}
.ph-check-row input[type=checkbox]::after{
  content:"";
  position:absolute;
  top:3px;
  left:3px;
  width:12px;
  height:12px;
  border-radius:50%;
  background:transparent;
  border:1.5px solid var(--ph-muted);
  transition:transform 280ms var(--ph-spring),width 220ms var(--ph-kinetic),background-color 180ms ease,border-color 180ms ease;
}
.ph-check-row input[type=checkbox]:checked{border-color:var(--ph-accent);background:var(--ph-accent-whisper)}
.ph-check-row input[type=checkbox]:checked::after{
  transform:translateX(16px);
  width:14px;
  border-radius:999px;
  background:var(--ph-accent);
  border-color:var(--ph-accent);
}
.ph-check-row input[type=checkbox]:disabled{opacity:.42;cursor:not-allowed}

select,input:not([type=checkbox]),textarea{
  background:var(--ph-input-bg);
  border:1px solid var(--ph-line-strong);
  border-radius:3px;
  padding:7px 11px;
  width:100%;
  font-size:12.5px;
  color:var(--ph-ink);
  transition:border-color 180ms ease,opacity 180ms ease,min-height 240ms var(--ph-kinetic),height 240ms var(--ph-kinetic);
}
select{
  appearance:none;
  -webkit-appearance:none;
  width:auto;
  max-width:100%;
  padding-right:30px;
  background-image:var(--ph-chevron);
  background-repeat:no-repeat;
  background-position:right 9px center;
  background-size:14px 14px;
  cursor:pointer;
}
select:hover:not(:disabled),input:not([type=checkbox]):hover:not(:disabled),textarea:hover:not(:disabled){
  border-color:var(--ph-accent-hairline);
}
select:focus,input:not([type=checkbox]):focus,textarea:focus{border-color:var(--ph-accent);outline:none}
select:disabled,input:not([type=checkbox]):disabled{opacity:.48;cursor:not-allowed}
textarea{min-height:108px;resize:vertical;font:12px/1.65 var(--ph-mono);tab-size:2}
textarea:disabled{
  min-height:38px;
  height:38px;
  padding-top:8px;
  padding-bottom:8px;
  resize:none;
  opacity:.42;
  border-style:dashed;
  cursor:not-allowed;
  overflow:hidden;
}
textarea:read-only:not(:disabled){
  opacity:.82;
  border-style:dashed;
}

.grow{flex:1;min-width:160px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.ph-field{min-width:0}
.ph-field label{margin-top:0}
.ph-field select,.ph-full{width:100%}

.ph-danger-btn{color:var(--ph-muted);border-color:var(--ph-line)}
.ph-danger-btn:hover:not(:disabled){color:var(--ph-danger-ink);border-color:var(--ph-danger-line)}
.ph-danger-btn::before{background:var(--ph-danger-wipe)}

/* Footer */
.ph-footer{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  flex-wrap:wrap;
  margin-top:16px;
  padding-top:14px;
  border-top:1px solid var(--ph-line);
}
.ph-footer-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}

/* Mode Config Lists */
.ph-list-box{
  display:flex;
  flex-direction:column;
  gap:4px;
  max-height:208px;
  overflow:auto;
  margin:10px 0 12px;
  padding-right:2px;
}
.ph-list-box::-webkit-scrollbar{width:5px}
.ph-list-box::-webkit-scrollbar-thumb{background:var(--ph-line-strong);border-radius:999px}
.ph-list-item{
  display:flex;
  align-items:center;
  gap:10px;
  margin:0;
  padding:7px 10px;
  border-radius:3px;
  border:1px solid transparent;
  font-size:12.5px;
  font-weight:400;
  cursor:pointer;
  transition:border-color 160ms ease,background-color 160ms ease;
}
.ph-list-item:hover{border-color:var(--ph-line);background:var(--ph-hover-bg)}
.ph-list-item input[type=checkbox]{width:15px;height:15px;margin:0;accent-color:var(--ph-accent);flex:none}
.ph-dev-row{
  display:grid;
  grid-template-columns:minmax(108px,0.9fr) minmax(0,1.3fr);
  gap:10px;
  align-items:center;
  padding:4px 0;
}
.ph-dev-row label{
  margin:0;
  overflow:hidden;
  text-overflow:ellipsis;
  white-space:nowrap;
  font-size:12px;
}

/* Capture Details */
details{margin-top:14px;padding-top:14px;border-top:1px solid var(--ph-line)}
summary{
  cursor:pointer;
  font-size:12px;
  font-weight:500;
  color:var(--ph-muted);
  list-style:none;
  display:flex;
  align-items:center;
  justify-content:space-between;
}
summary::-webkit-details-marker{display:none}
summary::after{content:"▾";font-size:12px;transition:transform 220ms var(--ph-spring),color 180ms ease}
details[open] summary{color:var(--ph-ink);margin-bottom:8px}
details[open] summary::after{transform:rotate(180deg);color:var(--ph-accent)}
pre{
  white-space:pre-wrap;
  word-break:break-word;
  font:11.5px/1.6 var(--ph-mono);
  max-height:200px;
  overflow:auto;
  background:var(--ph-input-bg);
  border:1px solid var(--ph-line);
  padding:10px 12px;
  border-radius:3px;
  margin:8px 0 10px;
  color:var(--ph-ink);
}

.hidden{display:none!important}

@media(max-width:560px){
  :host{right:10px;top:46px}
  .grid,.ph-dev-row{grid-template-columns:1fr}
  .ph-dock{flex-wrap:wrap;gap:8px;padding:3px 8px;border-radius:4px;justify-content:flex-end}
  .ph-mode-group{border-left:0;padding-left:0;margin-left:0}
  .ph-mode-menu{right:0;width:min(300px,calc(100vw - 24px))}
  .panel{width:calc(100vw - 20px);padding:0 16px 18px 22px}
  .bar{margin:0 -16px 0 -22px;padding:14px 16px 10px 22px}
}
@media(prefers-reduced-motion:reduce){
  *,*::before,*::after{animation:none!important;transition:none!important}
}
`;
