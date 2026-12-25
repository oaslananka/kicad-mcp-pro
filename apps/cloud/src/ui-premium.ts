// Premium design layer for KiCad MCP Cloud. It is appended after the base
// stylesheet and only refines surfaces, depth, motion and typography on top of
// the existing PCB Slate + Copper-Cyan tokens. No font, script or image CDN.
const darkTokens = `
    --ease:cubic-bezier(.2,.8,.2,1);
    --hair:rgba(255,238,210,.075);
    --hl:inset 0 1px 0 rgba(255,255,255,.055);
    --surface-grad:linear-gradient(180deg,rgba(255,255,255,.032),rgba(255,255,255,0) 72%);
    --elev:0 1px 2px rgba(0,0,0,.24),0 18px 38px -24px rgba(0,0,0,.7);
    --elev-hover:0 1px 2px rgba(0,0,0,.28),0 26px 48px -24px rgba(0,0,0,.8);
    --glow:rgba(224,146,74,.17);
    --copper:#f0c36d;
    --dot:rgba(224,196,150,.07);
    --page-wash:radial-gradient(1100px 520px at 82% -12%,rgba(224,146,74,.11),transparent 64%),radial-gradient(780px 420px at -8% 4%,rgba(92,200,192,.055),transparent 62%);
`;
const lightTokens = `
    --hair:rgba(28,23,16,.07);
    --hl:inset 0 1px 0 #ffffff;
    --surface-grad:linear-gradient(180deg,rgba(255,255,255,.95),rgba(255,255,255,0) 72%);
    --elev:0 1px 2px rgba(28,23,16,.06),0 16px 32px -22px rgba(28,23,16,.24);
    --elev-hover:0 1px 2px rgba(28,23,16,.08),0 24px 44px -22px rgba(28,23,16,.3);
    --glow:rgba(168,83,26,.13);
    --copper:#9a6700;
    --dot:rgba(28,23,16,.05);
    --page-wash:radial-gradient(1100px 520px at 82% -12%,rgba(168,83,26,.09),transparent 64%),radial-gradient(780px 420px at -8% 4%,rgba(18,121,90,.05),transparent 62%);
`;

export const premiumCss = `
/* ═══════════ Premium layer · tokens ═══════════ */
:root{${darkTokens}}
:root[data-theme="light"]{${lightTokens}}
@media(prefers-color-scheme:light){
  :root[data-theme="system"]{${lightTokens}}
}

/* ═══════════ Atmosphere · depth, type and scrollbars ═══════════ */
html{scrollbar-color:var(--line-strong) transparent}
body{
  background:var(--page-wash),radial-gradient(var(--dot) 1px,transparent 1.3px) 0 0/24px 24px,var(--bg);
  background-attachment:fixed;
  font-variant-numeric:tabular-nums;text-rendering:optimizeLegibility
}
::selection{background:var(--accent-soft);color:var(--text)}
*{scrollbar-width:thin;scrollbar-color:var(--line-strong) transparent}
.site-main,.workspace-app>.site-main,.workspace-app .site-main{background:transparent}
.site-header{background:color-mix(in srgb,var(--bg) 74%,transparent);backdrop-filter:blur(18px) saturate(1.3);-webkit-backdrop-filter:blur(18px) saturate(1.3);border-bottom-color:var(--hair);box-shadow:0 1px 0 var(--hair)}
.workspace-app .workspace-topbar{position:sticky;top:0;z-index:15;background:color-mix(in srgb,var(--bg) 72%,transparent);backdrop-filter:blur(18px) saturate(1.3);-webkit-backdrop-filter:blur(18px) saturate(1.3);border-bottom-color:var(--hair)}
.main-content{animation:kmc-rise .42s var(--ease) both}
@keyframes kmc-rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.workspace-breadcrumb a{color:var(--muted);transition:color var(--transition)}
.workspace-breadcrumb a:hover{color:var(--accent)}

/* ═══════════ Brand ═══════════ */
.brand-mark{
  background:linear-gradient(150deg,var(--accent-soft),transparent 80%),var(--surface);
  box-shadow:var(--hl),0 0 0 4px color-mix(in srgb,var(--accent) 6%,transparent),0 10px 22px -12px var(--glow)
}
.brand-title{font-weight:720}
.brand-title small{letter-spacing:.02em}

/* ═══════════ Workspace navigation ═══════════ */
.workspace-app .workspace-sidebar{
  background:linear-gradient(180deg,color-mix(in srgb,var(--accent) 5%,transparent),transparent 240px),var(--surface-soft);
  border-right:1px solid var(--hair)
}
.workspace-app .workspace-sidebar .sidebar-links .sidebar-section-label{
  margin:18px 12px 6px;font-size:10px;letter-spacing:.14em;font-weight:760;color:var(--muted-soft);opacity:.9
}
.workspace-app .workspace-sidebar .sidebar-links .sidebar-section-label:first-child{margin-top:2px}
.workspace-app .workspace-sidebar .sidebar-links a{border-radius:10px;transition:background var(--transition),color var(--transition),box-shadow var(--transition),transform var(--transition)}
.workspace-app .workspace-sidebar .sidebar-links a svg{opacity:.85;transition:opacity var(--transition),color var(--transition)}
.workspace-app .workspace-sidebar .sidebar-links a:hover{background:var(--surface-raised);transform:translateX(1px)}
.workspace-app .workspace-sidebar .sidebar-links a:hover svg{opacity:1}
.workspace-app .workspace-sidebar .sidebar-links a[aria-current=page]{
  background:linear-gradient(90deg,var(--accent-soft),transparent 130%);
  border-color:var(--accent-border);box-shadow:inset 3px 0 var(--accent),0 8px 22px -14px var(--glow)
}
.workspace-app .workspace-sidebar .sidebar-links a[aria-current=page] svg{opacity:1;color:var(--accent)}
.sidebar-profile{background:var(--surface-grad),var(--surface);border-color:var(--hair);box-shadow:var(--hl)}
.profile-avatar{background:linear-gradient(145deg,var(--accent-soft),transparent),var(--surface-raised)}

/* ═══════════ Page heading ═══════════ */
.page-heading .eyebrow{display:flex;align-items:center;gap:10px}
.page-heading .eyebrow::before{content:"";width:22px;height:1px;background:linear-gradient(90deg,transparent,var(--accent))}
.workspace-app .eyebrow{display:flex}
h1{font-weight:740}
.page-heading .summary{color:var(--muted)}
.page-sign-in .page-heading{position:absolute;width:1px;height:1px;margin:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}

/* ═══════════ Surfaces ═══════════ */
.card.card{
  background:var(--surface-grad),var(--surface);
  border:1px solid var(--line);border-radius:14px;
  box-shadow:var(--hl),var(--elev);
  transition:border-color var(--transition),box-shadow .28s var(--ease),transform .28s var(--ease)
}
.card.card:hover{border-color:var(--line-strong);box-shadow:var(--hl),var(--elev-hover)}
.card h2{letter-spacing:-.03em}
.card-kicker,.eyebrow{font-weight:760}
.workspace-app .workspace-snapshot-card,.workspace-app .workspace-connection-status{box-shadow:var(--hl),var(--elev)}
.overview-tiles{background:var(--surface-grad),var(--surface);border-color:var(--line);box-shadow:var(--hl),var(--elev);border-radius:14px}
.overview-tile{transition:background var(--transition),padding-left var(--transition)}
.overview-tile:hover{padding-left:22px}
.overview-tile .tile-arrow{transition:transform var(--transition),color var(--transition)}
.overview-tile:hover .tile-arrow{transform:translateX(3px);color:var(--accent)}
.tile-icon,.snapshot-icon{transition:transform .28s var(--ease)}
.overview-tile:hover .tile-icon{transform:scale(1.06)}
.workspace-app .snapshot-card .metric{letter-spacing:-.04em}

/* ═══════════ Buttons ═══════════ */
.button,button:not(.button){
  border-radius:10px;box-shadow:var(--hl);
  transition:background var(--transition),border-color var(--transition),box-shadow .28s var(--ease),transform var(--transition),color var(--transition)
}
.button:hover,button:not(.button):hover{transform:translateY(-1px)}
.button:active,button:not(.button):active{transform:translateY(0)}
.button.primary{
  background:linear-gradient(180deg,color-mix(in srgb,var(--accent) 86%,#ffffff),var(--accent));
  border-color:color-mix(in srgb,var(--accent) 80%,#000000);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.28),0 10px 24px -10px var(--glow),0 2px 6px rgba(0,0,0,.18)
}
.button.primary:hover{
  background:linear-gradient(180deg,color-mix(in srgb,var(--accent-hover) 88%,#ffffff),var(--accent-hover));
  box-shadow:inset 0 1px 0 rgba(255,255,255,.34),0 14px 30px -10px var(--glow),0 2px 6px rgba(0,0,0,.2)
}
.workspace-app .button.primary,.workspace-app .button.primary:hover{box-shadow:inset 0 1px 0 rgba(255,255,255,.28),0 10px 24px -12px var(--glow)}
.button.secondary,.button.reject{background:var(--surface-grad),var(--surface-raised)}
.button.danger{background:var(--danger-bg);box-shadow:none}
.button.disabled{box-shadow:none;transform:none}
.text-link svg,.mini-link svg{transition:transform var(--transition)}
.text-link:hover svg,.mini-link:hover svg{transform:translateX(3px)}

/* ═══════════ Status ═══════════ */
.status-pill{border-radius:999px;padding:5px 12px;letter-spacing:.01em;box-shadow:var(--hl)}
.status-pill:not(:has(svg,.status-dot))::before{
  content:"";width:6px;height:6px;border-radius:50%;background:currentColor;flex:none;
  box-shadow:0 0 0 3px color-mix(in srgb,currentColor 18%,transparent)
}
.status-pill.ready:not(:has(svg,.status-dot))::before{animation:kmc-pulse 2.6s ease-in-out infinite}
@keyframes kmc-pulse{0%,100%{box-shadow:0 0 0 3px color-mix(in srgb,currentColor 18%,transparent)}50%{box-shadow:0 0 0 6px color-mix(in srgb,currentColor 4%,transparent)}}
.status-dot{box-shadow:0 0 0 3px var(--green-soft)}
.device-dot.connected{box-shadow:0 0 0 3px var(--green-soft),0 0 10px var(--green)}

/* ═══════════ Forms ═══════════ */
input:not([type=hidden]),select,textarea{border-radius:10px;border-color:var(--line-strong);transition:border-color var(--transition),box-shadow var(--transition),background var(--transition)}
input:not([type=hidden]):hover,select:hover,textarea:hover{border-color:var(--accent-border)}
input:not([type=hidden]):focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 4px var(--accent-soft)}
summary{transition:color var(--transition)}
details>summary:hover{color:var(--text)}
code.http-command,.http-command,.local-setup-command code{box-shadow:inset 0 1px 3px rgba(0,0,0,.18)}
.copy-value-row{border-radius:10px;background:var(--surface-grad),var(--surface-soft)}

/* ═══════════ Landing ═══════════ */
.landing-panel{
  position:relative;isolation:isolate;
  background:radial-gradient(900px 420px at 100% 0,var(--glow),transparent 62%),var(--surface-grad),var(--surface);
  box-shadow:var(--hl),var(--elev);border-radius:20px
}
.landing-panel::before{
  content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;
  background-image:linear-gradient(var(--hair) 1px,transparent 1px),linear-gradient(90deg,var(--hair) 1px,transparent 1px);
  background-size:44px 44px;
  -webkit-mask-image:radial-gradient(70% 95% at 82% 18%,#000,transparent 78%);
  mask-image:radial-gradient(70% 95% at 82% 18%,#000,transparent 78%)
}
.landing-intro h2{letter-spacing:-.055em}
.landing-accent{background:linear-gradient(95deg,var(--accent),color-mix(in srgb,var(--accent) 55%,var(--copper)));-webkit-background-clip:text;background-clip:text;color:transparent}
.topology-panel{background:color-mix(in srgb,var(--surface-soft) 72%,transparent);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
.topology-node{background:var(--surface-grad),var(--surface);box-shadow:var(--hl),0 10px 24px -18px rgba(0,0,0,.6);transition:transform .28s var(--ease),border-color var(--transition)}
.topology-node:hover{transform:translateX(3px);border-color:var(--accent-border)}
.topology-node-cloud{background:linear-gradient(135deg,var(--accent-soft),transparent 70%),var(--surface)}
.topology-link>span{border-left-color:var(--accent-border)}
.topology-indicator{animation:kmc-pulse 3s ease-in-out infinite;color:var(--accent);background:var(--accent)}
.topology-node-device .topology-indicator{background:var(--copper);color:var(--copper)}
.entry-choice{background:var(--surface-grad),var(--surface);box-shadow:var(--hl),var(--elev);transition:border-color var(--transition),background var(--transition),transform .28s var(--ease),box-shadow .28s var(--ease)}
.entry-choice:hover{transform:translateY(-3px);box-shadow:var(--hl),var(--elev-hover)}
.entry-choice-arrow{transition:transform var(--transition),color var(--transition)}
.entry-choice:hover .entry-choice-arrow{transform:translateX(4px);color:var(--accent)}
.entry-choice.unavailable:hover{transform:none}
.step{background:var(--surface-grad),var(--surface);transition:border-color var(--transition),transform .28s var(--ease)}
.step:hover{transform:translateY(-2px);border-color:var(--accent-border)}

/* ═══════════ Sign in ═══════════ */
.auth-stage{
  border-radius:22px;box-shadow:var(--hl),var(--elev);
  background:radial-gradient(760px 380px at 0 0,var(--glow),transparent 64%),var(--surface)
}
.auth-intro{background:transparent;position:relative}
.auth-journey{position:relative}
.auth-journey-step>span{background:var(--accent-soft);font-weight:700;box-shadow:var(--hl)}
.auth-journey-step:not(:last-child)>span{position:relative}
.auth-journey-step:not(:last-child)>span::after{
  content:"";position:absolute;left:50%;top:calc(100% + 5px);height:calc(100% - 4px);min-height:18px;
  border-left:1px dashed var(--accent-border)
}
.auth-stage .auth-card{background:color-mix(in srgb,var(--surface) 82%,transparent);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px)}
.auth-stage .provider{box-shadow:var(--hl);transition:transform .28s var(--ease),border-color var(--transition),background var(--transition),box-shadow .28s var(--ease)}
.auth-stage .provider:hover{transform:translateY(-1px);box-shadow:var(--hl),0 12px 26px -16px var(--glow)}
.auth-stage .provider:hover .provider-arrow{color:var(--accent);transform:translateX(3px)}
.provider-arrow{transition:transform var(--transition),color var(--transition)}

/* ═══════════ Account focus panel ═══════════ */
.workspace-app .premium-focus-panel{
  position:relative;overflow:hidden;isolation:isolate;
  background:radial-gradient(520px 220px at 100% 0,var(--glow),transparent 70%),linear-gradient(135deg,var(--accent-soft),transparent 80%),var(--surface);
  border-color:var(--accent-border);box-shadow:var(--hl),0 22px 44px -28px var(--glow)
}
.workspace-app .premium-focus-panel::after{
  content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;opacity:.55;
  background-image:linear-gradient(var(--hair) 1px,transparent 1px),linear-gradient(90deg,var(--hair) 1px,transparent 1px);
  background-size:32px 32px;
  -webkit-mask-image:linear-gradient(90deg,transparent 40%,#000);mask-image:linear-gradient(90deg,transparent 40%,#000)
}
.avatar{background:linear-gradient(145deg,var(--accent-soft),transparent),var(--surface-raised);box-shadow:var(--hl)}

/* ═══════════ Consent ═══════════ */
.page-consent .content-wrap,.page-notice .content-wrap{max-width:720px;padding-block:18px 32px}
.page-consent .page-heading{margin-bottom:14px}
.page-consent .page-heading h1{font-size:clamp(24px,2.4vw,28px);margin-bottom:4px}
.page-consent .page-heading,.page-notice .page-heading{text-align:center}
.page-consent .page-heading .eyebrow,.page-notice .page-heading .eyebrow{justify-content:center}
.page-consent .page-heading .eyebrow::before,.page-notice .page-heading .eyebrow::before{display:none}
.page-consent .page-heading .summary{margin-inline:auto}
.consent-card.card{padding:clamp(18px,2.4vw,24px);border-radius:18px;background:radial-gradient(620px 260px at 50% -4%,var(--glow),transparent 70%),var(--surface-grad),var(--surface)}
.consent-hero{display:flex;align-items:center;justify-content:center;gap:0;margin:0 0 12px}
.consent-app-tile,.consent-brand-tile{
  display:grid;place-items:center;width:52px;height:52px;flex:none;border-radius:14px;
  border:1px solid var(--line-strong);background:var(--surface-grad),var(--surface-raised);box-shadow:var(--hl),0 14px 28px -16px rgba(0,0,0,.6)
}
.consent-app-tile{font-size:22px;font-weight:760;color:var(--text);text-transform:uppercase}
.consent-brand-tile{object-fit:contain;border:0;background:none}
.consent-bridge{display:flex;align-items:center;gap:7px;padding:0 18px}
.consent-bridge i{width:6px;height:6px;border-radius:50%;background:var(--accent-border)}
.consent-bridge i:nth-child(2){background:var(--accent);box-shadow:0 0 0 4px var(--accent-soft)}
.consent-kicker{justify-content:center;margin-bottom:0}
.consent-card h2{text-align:center;font-size:clamp(21px,2.4vw,24px);letter-spacing:-.04em;margin:2px 0}
.consent-lede{text-align:center;max-width:46ch;margin:0 auto!important;font-size:14px!important;color:var(--text-secondary)!important}
.consent-return{display:flex;align-items:center;justify-content:center;gap:8px;margin:8px auto 0!important;padding:4px 12px;width:fit-content;max-width:100%;border:1px solid var(--line);border-radius:999px;background:var(--surface-soft);font-size:12px!important}
.consent-return svg{color:var(--green);flex:none}
.consent-return strong{color:var(--text);overflow-wrap:anywhere}
.consent-section-title{margin:16px 0 2px!important;font-size:11px!important;font-weight:760;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)!important}
.consent-perms.scope-list{margin:8px 0 0;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--surface-soft)}
.consent-perm{display:grid;grid-template-columns:34px minmax(0,1fr) auto;align-items:center;gap:12px;padding:9px 14px;border-top:1px solid var(--line)}
.consent-perms.scope-list>.consent-perm{padding:9px 14px}
.consent-perms.scope-list>.consent-perm:first-child{border-top:0}
.consent-project{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin:8px 0 0;padding:8px 12px;border:1px solid var(--line);border-radius:12px;background:var(--surface-soft)}
.consent-project strong{font-size:14px;overflow-wrap:anywhere;min-width:0}
.access-options{display:flex;gap:6px}
.access-options label{display:inline-flex;align-items:center;gap:6px;min-height:38px;padding:0 12px;border:1px solid var(--line);border-radius:10px;font-size:13px;cursor:pointer}
.access-options label:has(input:checked){border-color:var(--accent-border);background:var(--accent-soft);color:var(--text)}
.access-options label:has(input:disabled){opacity:.45;cursor:not-allowed}
.access-options input{width:auto;margin:0;accent-color:var(--accent)}
.consent-empty{margin:12px 0 0!important}
.consent-notice p a{color:var(--accent);text-decoration:underline}
.consent-perm-icon{display:grid;place-items:center;width:34px;height:34px;border-radius:10px;color:var(--accent);background:var(--accent-soft);border:1px solid var(--accent-border)}
.consent-perm.elevated .consent-perm-icon{color:var(--amber);background:var(--amber-soft);border-color:var(--amber-border)}
.consent-perm strong{display:block;font-size:14px;line-height:1.35}
.consent-perm p{margin:1px 0 0!important;font-size:12.5px!important;line-height:1.45!important}
.consent-perm code{padding:3px 8px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--muted);font-size:11px}
.consent-assurance.security-note{margin-top:12px;padding:10px 14px;line-height:1.6;border-radius:12px;background:linear-gradient(135deg,var(--green-soft),transparent 80%),var(--surface-soft);border-color:var(--green-border);color:var(--text-secondary)}
.consent-assurance.security-note svg{color:var(--green)}
.consent-assurance a{color:var(--accent);font-weight:650;text-decoration:underline;text-underline-offset:3px}
.consent-card .form-actions{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);gap:12px;margin-top:14px}
.consent-card .form-actions .button{min-height:44px;font-size:14px;border-radius:12px}
.consent-notice{text-align:center}
.consent-notice .notice-icon{margin:0 auto 14px;color:var(--amber);background:var(--amber-soft);border-color:var(--amber-border)}

/* ═══════════ Settings ═══════════ */
.settings-workspace .appearance-settings{padding:16px 20px}
.settings-workspace .appearance-settings h2{font-size:15px;margin-bottom:2px}
.settings-workspace .appearance-settings p{font-size:12px}
.overview-tiles .tile-body small{color:var(--muted)}

/* ═══════════ Activity ═══════════ */
.usage-stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
.usage-stats-grid:has(>:nth-child(3)){grid-template-columns:repeat(3,minmax(0,1fr))}
.stat-card{position:relative;overflow:hidden}
.stat-card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--accent);opacity:.85}
.stat-card[data-status="success"]::before{background:var(--green)}
.stat-card[data-status="denied"]::before{background:var(--amber)}
.stat-card[data-status="error"]::before{background:var(--danger)}
.stat-card[data-status="success"] .card-kicker{color:var(--green)}
.stat-card[data-status="denied"] .card-kicker{color:var(--amber)}
.stat-card[data-status="error"] .card-kicker{color:var(--danger)}
.stat-value{letter-spacing:-.05em}
.usage-banner.card{background:radial-gradient(520px 220px at 100% 0,var(--glow),transparent 70%),linear-gradient(135deg,var(--accent-soft),transparent 80%),var(--surface)}
.cloud-usage-lifetime{padding:18px 22px}
.cloud-usage-lifetime>strong{letter-spacing:-.05em}
.gridline{border-bottom-style:dashed;opacity:.8}
.bar-fill{border-radius:6px 6px 2px 2px;transition:height .5s var(--ease),filter var(--transition)}
.bar-fill.active{background:linear-gradient(180deg,var(--accent-hover),var(--accent) 55%,color-mix(in srgb,var(--accent) 55%,transparent))}
.bar-fill.active:hover{filter:brightness(1.12)}
.breakdown-bar{height:6px;border-radius:99px}
.breakdown-fill{border-radius:99px;background:linear-gradient(90deg,color-mix(in srgb,var(--accent) 60%,transparent),var(--accent))}
.activity-item{transition:border-color var(--transition),background var(--transition)}
.activity-item:hover{border-color:var(--line-strong);background:var(--surface-raised)}

/* ═══════════ Devices & projects ═══════════ */
.workspace-app .device-list>li{background:var(--surface-grad),var(--surface-soft);box-shadow:var(--hl);transition:border-color var(--transition),box-shadow .28s var(--ease)}
.workspace-app .device-list>li:hover{border-color:var(--line-strong);box-shadow:var(--hl),var(--elev)}
.project-work-card{background:var(--surface-grad),var(--surface);box-shadow:var(--hl),var(--elev);transition:border-color var(--transition),transform .28s var(--ease),box-shadow .28s var(--ease)}
.project-work-card:hover{transform:translateY(-2px);box-shadow:var(--hl),var(--elev-hover)}
.project-emblem{background:linear-gradient(145deg,var(--accent-soft),transparent),var(--surface-raised);box-shadow:var(--hl)}
.workspace-step{box-shadow:var(--hl)}
.client-shortcut-link,.client-guide-card,.device-linked-project{box-shadow:var(--hl);transition:border-color var(--transition),background var(--transition),transform .28s var(--ease)}
.client-guide-card:hover{border-color:var(--accent-border);transform:translateY(-2px)}
.workspace-app .project-empty{background:radial-gradient(420px 220px at 50% 0,var(--glow),transparent 70%),var(--surface)}
.workspace-app .project-action-dialog{border-radius:18px;background:var(--surface-grad),var(--surface-raised);backdrop-filter:blur(14px)}
.project-action-dialog::backdrop{background:rgba(5,9,14,.62);backdrop-filter:blur(5px);-webkit-backdrop-filter:blur(5px)}
.device-confirm-popover{box-shadow:var(--elev)}
.security-note{border-radius:12px}
.output-notice{border-radius:10px;box-shadow:var(--hl)}
.permission-tag::before{background:var(--green-soft)}
.http-setup-callout{background:var(--surface-grad),var(--surface-soft);box-shadow:var(--hl)}
.appearance-picker>form{box-shadow:var(--hl),var(--elev-hover);border-radius:14px}

/* ═══════════ Footer & motion ═══════════ */
.site-footer{background:transparent;border-top-color:var(--hair)}
@media(max-width:860px){.auth-journey-step:not(:last-child)>span::after{display:none}}
@media(max-width:560px){
  .consent-hero{margin-bottom:20px}
  .consent-app-tile,.consent-brand-tile{width:46px;height:46px;border-radius:13px}
  .consent-bridge{padding:0 12px}
  .consent-perm{grid-template-columns:36px minmax(0,1fr);gap:12px;padding:13px}
  .consent-perm code{grid-column:2;justify-self:start}
  .consent-perm-icon{width:36px;height:36px}
  .consent-card .form-actions{grid-template-columns:1fr}
  .consent-card .form-actions .button-approve,.consent-card .form-actions .primary{order:-1}
  .usage-stats-grid:has(>:nth-child(3)){grid-template-columns:1fr}
}
@media(max-width:960px){.usage-stats-grid:has(>:nth-child(3)){grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(prefers-reduced-motion:reduce){
  .main-content{animation:none}
  .status-pill.ready::before,.topology-indicator{animation:none}
  .card.card,.button,.entry-choice,.step,.project-work-card,.topology-node{transition:none}
}
@media(prefers-contrast:more){
  .card.card,.overview-tiles{border-color:var(--line-strong)}
  body{background-image:none}
}

/* ── Monthly activity ── */
.cloud-usage-month{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.4fr);gap:clamp(16px,3vw,32px);align-items:center}
.cloud-usage-month .month-hero{display:grid;gap:4px}
.cloud-usage-month .month-hero h2{margin:0;font-size:12px;font-weight:760;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.cloud-usage-month .month-hero strong{font-size:clamp(34px,5vw,48px);line-height:1.05;letter-spacing:-.045em;font-variant-numeric:tabular-nums;background:linear-gradient(135deg,var(--text),var(--accent));-webkit-background-clip:text;background-clip:text;color:transparent}
.cloud-usage-month .month-hero small{color:var(--muted);font-size:12px}
.month-list{list-style:none;margin:0;padding:0;display:grid;gap:9px}
.month-list li{display:grid;grid-template-columns:62px minmax(0,1fr) auto;align-items:center;gap:12px;font-size:12.5px}
.month-label{color:var(--muted);font-variant-numeric:tabular-nums}
.month-bar{height:8px;border-radius:99px;background:color-mix(in srgb,var(--line) 70%,transparent);overflow:hidden}
.month-bar i{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,var(--accent),var(--copper));transition:width .5s var(--ease)}
.month-count{font-weight:700;font-variant-numeric:tabular-nums;min-width:2ch;text-align:right}
@media(max-width:640px){.cloud-usage-month{grid-template-columns:1fr}}
`;
