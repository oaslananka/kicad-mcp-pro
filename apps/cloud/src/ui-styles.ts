/** The one style sheet of the Cloud pages. Colors are named by role, each with a light and a dark value. */
export const uiCss=`
@font-face{font-family:"Plex Sans";src:url(/assets/plex-sans-ext.woff2) format("woff2");font-weight:100 700;font-display:swap;unicode-range:U+100-130,U+132-151,U+154-17F,U+18F,U+192,U+1A0-1A1,U+1AF-1B0,U+1CD-1DC,U+1FA-1FF,U+218-21B,U+237,U+259,U+2BC,U+2C7,U+2DD,U+1E80-1E85,U+1E9E,U+1EF2-1EF9,U+20A0-20AB,U+20AD-20C0,U+2113}
@font-face{font-family:"Plex Sans";src:url(/assets/plex-sans.woff2) format("woff2");font-weight:100 700;font-display:swap;unicode-range:U+0-FF,U+131,U+152-153,U+2BB-2BC,U+2C6,U+2DA,U+2DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
:root{
  color-scheme:light dark;
  --bg:light-dark(#f6f7f7,#101315);
  --surface:light-dark(#ffffff,#181c1f);
  --raised:light-dark(#eef0f1,#22282c);
  --line:light-dark(#dce0e2,#2c3338);
  --control:light-dark(#858f95,#6a757c);
  --text:light-dark(#14191c,#eef1f2);
  --muted:light-dark(#566067,#a0abb1);
  --accent:light-dark(#9a4a16,#eba86c);
  --accent-fill:light-dark(#9a4a16,#e39a5b);
  --on-accent:light-dark(#ffffff,#1d1005);
  --accent-soft:light-dark(#f8ece3,#2f241b);
  --good:light-dark(#1d7044,#6fce98);
  --warn:light-dark(#8a5a00,#e5bb5c);
  --bad:light-dark(#b3261e,#ff9c92);
  --shadow:0 8px 28px light-dark(rgb(20 25 28/.14),rgb(0 0 0/.5));
  --radius:10px;
  --radius-small:7px;
  --mono:ui-monospace,"Cascadia Code","SF Mono",Menlo,Consolas,monospace;
}
[data-theme="light"]{color-scheme:light}
[data-theme="dark"]{color-scheme:dark}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-padding-top:24px}
body{margin:0;min-height:100vh;background:var(--bg);color:var(--text);font:400 16px/1.55 "Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif}
h1,h2,h3,p,ul,ol,dl,dd,figure,fieldset{margin:0;padding:0}
h1{font-size:28px;line-height:1.2;font-weight:600;letter-spacing:-.015em;text-wrap:balance}
h2{font-size:18px;line-height:1.35;font-weight:600}
h3{font-size:16px;line-height:1.4;font-weight:600;overflow-wrap:anywhere}
ul,ol{list-style:none}
strong{font-weight:600}
code{font-family:var(--mono);font-size:.875em;overflow-wrap:anywhere}
svg{flex:none}
a{color:var(--accent);text-underline-offset:3px;text-decoration-thickness:1px}
a:hover{text-decoration-thickness:2px}
[hidden]{display:none!important}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.skip-link{position:fixed;top:-60px;left:12px;z-index:20;padding:10px 14px;background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-small)}
.skip-link:focus{top:12px}
.hint{color:var(--muted);font-size:14px;line-height:1.5}
.text-link{font-weight:500}
.num,td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}

/* Buttons and fields */
.button,.menu-item{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:40px;padding:8px 16px;border:1px solid transparent;border-radius:var(--radius-small);background:none;color:var(--text);font-family:inherit;font-weight:500;font-size:15px;line-height:1.4;text-decoration:none;cursor:pointer;white-space:nowrap}
.button.primary{background:var(--accent-fill);color:var(--on-accent)}
.button.primary:hover{background:color-mix(in srgb,var(--accent-fill) 88%,var(--text))}
.button.secondary,.button.provider{border-color:var(--control);background:var(--surface)}
.button.secondary:hover,.button.provider:hover,.button.quiet:hover,.menu-item:hover{background:var(--raised)}
.button.quiet{color:var(--muted)}
.button.quiet:hover{color:var(--text)}
.button.danger{border-color:var(--bad);color:var(--bad);background:var(--surface)}
.button.danger:hover{background:var(--bad);color:var(--surface)}
.button.large{min-height:48px;padding:11px 22px;font-size:16px}
.button:disabled,.button[aria-disabled="true"]{opacity:.55;cursor:default}
.icon-button{display:inline-grid;place-items:center;width:40px;height:40px;border:0;border-radius:var(--radius-small);background:none;color:var(--muted);cursor:pointer}
.icon-button:hover{background:var(--raised);color:var(--text)}
.action-row{display:flex;flex-wrap:wrap;gap:12px}
.form-actions{display:flex;justify-content:flex-end;flex-wrap:wrap;gap:12px;margin-top:20px}
label{font-weight:500}
input[type="text"],input[type="search"],input[type="password"],input:not([type]){width:100%;min-height:42px;padding:8px 12px;border:1px solid var(--control);border-radius:var(--radius-small);background:var(--surface);color:var(--text);font:inherit}
.field-row{display:flex;gap:10px}
.project-form-refresh-error{color:var(--bad);font-size:14px;flex-basis:100%}
.form-status{display:block;margin-top:8px;color:var(--muted);font-size:14px}

/* One choice out of a few */
.segmented{display:inline-flex;gap:2px;padding:3px;border-radius:9px;background:var(--raised)}
.segmented button,.segmented label span{display:inline-grid;place-items:center;min-height:32px;padding:4px 14px;border:0;border-radius:6px;background:none;color:var(--muted);font-family:inherit;font-weight:500;font-size:14px;line-height:1.4;cursor:pointer}
.segmented label{position:relative;font-weight:500}
.segmented input{position:absolute;inset:0;opacity:0;margin:0;cursor:pointer}
.segmented button:hover:not(:disabled),.segmented label:hover input:not(:disabled)+span{color:var(--text)}
.segmented button[aria-pressed="true"],.segmented input:checked+span{background:var(--surface);color:var(--text);box-shadow:0 0 0 1px var(--control)}
.segmented button[value="write"][aria-pressed="true"],.segmented input[value="write"]:checked+span{background:var(--accent-fill);color:var(--on-accent);box-shadow:none}
.segmented button:disabled:not([aria-pressed="true"]),.segmented input:disabled+span{opacity:.45;cursor:not-allowed}
.segmented input:focus-visible+span{outline:2px solid var(--accent);outline-offset:2px}

/* Page frame */
.workspace-app{display:grid;grid-template-columns:232px minmax(0,1fr)}
.sidebar{position:sticky;top:0;height:100vh;display:flex;flex-direction:column;padding:22px 14px 18px;border-right:1px solid var(--line)}
.brand{display:inline-flex;align-items:center;gap:10px;padding:0 10px;color:var(--text);font-weight:600;text-decoration:none}
.brand small{font-size:inherit;font-weight:400;color:var(--muted)}
.sidebar-links{display:grid;gap:2px;margin-top:26px}
.sidebar-links a{display:flex;align-items:center;gap:12px;min-height:40px;padding:8px 10px;border-radius:var(--radius-small);color:var(--muted);font-weight:500;font-size:15px;text-decoration:none}
.sidebar-links a:hover{background:var(--raised);color:var(--text)}
.sidebar-links a[aria-current]{background:var(--raised);color:var(--text)}
.sidebar-links a[aria-current] svg{color:var(--accent)}
.sidebar-foot{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:auto;padding:0 10px;font-size:13px}
.sidebar-foot a,.public-nav a:not(.button),.footer-inner a,.inline-links a{color:var(--muted);text-decoration:none}
.sidebar-foot a:hover,.public-nav a:not(.button):hover,.footer-inner a:hover,.inline-links a:hover{color:var(--text);text-decoration:underline}
.sidebar-account{flex-basis:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted)}
.workspace-app main{width:100%;max-width:920px;margin:0 auto;padding:44px 32px 72px}
.page-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:28px}
.page-heading p{margin-top:6px;color:var(--muted);max-width:62ch}
.page-actions{flex:none}
.stack{display:grid;gap:20px}
.stack>*{min-width:0}
.columns{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.columns>*{min-width:0}
.card{padding:24px;border:1px solid var(--line);border-radius:var(--radius);background:var(--surface)}
.card>*+*{margin-top:14px}
.card>h2+p{margin-top:6px}
.output-notice,.admin-notice{display:block;padding:12px 16px;border-radius:var(--radius-small);background:var(--accent-soft)}
.admin-notice.error{color:var(--bad)}
.phone-only{display:none}
.inline-links{display:flex;flex-wrap:wrap;gap:8px 20px;font-size:14px}

/* The way of a request, drawn like a trace between pads */
.path{display:grid;grid-template-columns:repeat(3,1fr)}
.path-node{position:relative;display:grid;gap:10px;padding-right:16px}
.path-node:not(:last-child)::after{content:"";position:absolute;top:20px;left:42px;right:0;height:3px;background:var(--line)}
.path-node[data-done="true"]:not(:last-child)::after{background:var(--accent-fill)}
.path-pad{position:relative;z-index:1;display:grid;place-items:center;width:42px;height:42px;border:2px solid var(--control);border-radius:50%;background:var(--bg);color:var(--muted)}
.path-node[data-done="true"] .path-pad{border-color:var(--accent-fill);background:var(--accent-fill);color:var(--on-accent)}
.path-node.active .path-pad{border-color:var(--accent);color:var(--accent)}
.path-text strong,.path-text small{display:block}
.path-text small{color:var(--muted);font-size:14px;line-height:1.45;overflow-wrap:anywhere}
.path-node.active .path-text small{color:var(--text)}

/* Setup steps */
.tabs{display:flex;flex-wrap:wrap;gap:0 4px;min-width:0;border:0}
.tab{position:relative}
.tab input{position:absolute;inset:0;margin:0;opacity:0;cursor:pointer}
.tab span{display:block;padding:8px 12px;border-bottom:2px solid transparent;color:var(--muted);font-size:15px}
.tab:hover span{color:var(--text)}
.tab input:checked+span{border-color:var(--accent);color:var(--text)}
.tab input:focus-visible+span{outline:2px solid var(--accent);outline-offset:-2px}
.tab-panel{flex:1 0 100%;min-width:0;max-width:100%;margin-top:-1px;padding-top:20px;border-top:1px solid var(--line)}
.tab-panel>*+*{margin-top:14px}
@supports selector(:has(*)){
  .tab-panel{display:none}
  .tabs:has(.tab:nth-of-type(1) input:checked) .tab-panel:nth-of-type(1),
  .tabs:has(.tab:nth-of-type(2) input:checked) .tab-panel:nth-of-type(2),
  .tabs:has(.tab:nth-of-type(3) input:checked) .tab-panel:nth-of-type(3),
  .tabs:has(.tab:nth-of-type(4) input:checked) .tab-panel:nth-of-type(4){display:block}
}
.steps{display:grid;gap:10px;counter-reset:step}
.steps li{position:relative;padding-left:34px;counter-increment:step;max-width:66ch}
.steps li::before{content:counter(step);position:absolute;left:0;top:1px;display:grid;place-items:center;width:23px;height:23px;border:1px solid var(--control);border-radius:50%;font-size:13px;font-weight:500;color:var(--muted)}
.copy-value-row{display:flex;align-items:center;gap:10px;padding:6px 6px 6px 14px;border:1px solid var(--line);border-radius:var(--radius-small);background:var(--bg)}
.copy-value-row code{flex:1;min-width:0;padding:6px 0}
.copy-value-status{color:var(--muted);font-size:14px}
.command{display:block;margin-top:8px;padding:12px 14px;border:1px solid var(--line);border-radius:var(--radius-small);background:var(--bg)}
.disclosure summary,.disclosure-card>summary{cursor:pointer;font-weight:500}
.disclosure>summary{color:var(--muted);font-size:14px}
.disclosure>summary:hover{color:var(--text)}
.disclosure[open]>*+*{margin-top:12px}
.disclosure-card>summary{display:flex;align-items:center;gap:10px;margin:-24px;padding:18px 24px;list-style:none}
.disclosure-card>summary::-webkit-details-marker{display:none}
.disclosure-card[open]>summary{margin-bottom:0}
.plain-list{display:grid;gap:4px;padding-left:18px;list-style:disc;font-size:14px;color:var(--muted)}

/* Lists of projects, computers and apps */
.project-list,.device-list,.app-list{display:grid;gap:14px}
.project,.device,.app-row{border:1px solid var(--line);border-radius:var(--radius);background:var(--surface)}
.project-list+.hint,.app-list+.hint{margin-top:14px}
.project-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:16px 12px 16px 20px}
.project-head h3{font-size:18px}
.project-meta{display:flex;flex-wrap:wrap;align-items:center;gap:6px;color:var(--muted);font-size:14px}
.project-path{color:var(--muted)}
.dot{display:inline-block;flex:none;width:9px;height:9px;border-radius:50%;background:var(--control)}
.dot.online{background:var(--good)}
.dot.revoked,.dot.disabled{background:none;box-shadow:inset 0 0 0 2px var(--control)}
.tag{margin-left:4px;padding:1px 8px;border-radius:4px;background:var(--raised);color:var(--text);font-size:13px}
.access-list{border-top:1px solid var(--line)}
.access-row{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:58px;padding:9px 16px 9px 20px;flex-wrap:wrap}
.access-row+.access-row{border-top:1px solid var(--line)}
.access-app{font-weight:500;overflow-wrap:anywhere;min-width:0}
.access-app small{display:block;color:var(--muted);font-weight:400;font-size:14px}
.card .access-list{border:1px solid var(--line);border-radius:var(--radius-small)}
.card .access-row{padding:9px 12px 9px 16px}
.device{display:flex;align-items:flex-start;gap:14px;padding:18px 16px 18px 20px}
.device>.dot{margin-top:8px}
.device-text,.app-text{flex:1;min-width:0}
.device-text p,.app-text p{color:var(--muted);font-size:15px}
.device-actions{display:flex;gap:8px;flex:none}
.app-row{display:flex;align-items:flex-start;gap:16px;padding:18px 16px 18px 20px}
.app-tile,.consent-app-tile{display:grid;place-items:center;flex:none;width:40px;height:40px;border-radius:var(--radius-small);background:var(--raised);font-weight:600}
.app-text .disclosure{margin-top:6px}

/* Menus and the project window */
.menu{position:relative;flex:none}
.menu>summary{list-style:none}
.menu>summary::-webkit-details-marker{display:none}
.menu-panel{position:absolute;right:0;top:calc(100% + 6px);z-index:5;display:grid;gap:12px;width:min(320px,80vw);padding:16px;border:1px solid var(--line);border-radius:var(--radius);background:var(--surface);box-shadow:var(--shadow)}
.menu-panel .button,.menu-item{width:100%}
.menu-item{justify-content:flex-start;padding-inline:10px}
.project-action-dialog{width:min(520px,calc(100vw - 32px));padding:22px 24px 24px;border:1px solid var(--line);border-radius:14px;background:var(--surface);color:var(--text);box-shadow:var(--shadow)}
.project-action-dialog::backdrop{background:rgb(10 13 15/.55)}
.dialog-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 -10px 10px 0}
.dialog-head h2{overflow-wrap:anywhere}
.rename-form{display:grid;gap:6px;padding-bottom:20px}
.option{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 16px;padding:16px 0;border-top:1px solid var(--line)}
.option:last-child{padding-bottom:0}
.option>span{flex:1 1 240px}
.option strong,.option small{display:block}
.option small{color:var(--muted);font-size:14px;line-height:1.45}

/* Approving an app or a computer */
.page-consent,.page-notice,.page-sign-in{width:100%;max-width:560px;margin:0 auto;padding:56px 20px 72px}
.page-consent .page-heading,.page-notice .page-heading,.page-sign-in .page-heading{margin-bottom:20px}
.consent-card form>*+*,.folder-select-form>*+*{margin-top:12px}
.consent-card form>h2,.folder-select-form>h2{margin-top:22px;font-size:16px}
.folder-select-form>input[type="hidden"]+label{margin-top:16px}
.folder-select-form label{display:block}
.folder-select-form>label+input{margin-top:6px}
.folder-select-form .button{margin-top:20px}
.consent-hero{display:flex;align-items:center}
.consent-app-tile{width:48px;height:48px;font-size:20px;border-radius:var(--radius)}
.consent-hero img{border-radius:var(--radius)}
.consent-trace{width:52px;height:3px;background:var(--accent-fill)}
.consent-empty{padding:14px 16px;border-radius:var(--radius-small);background:var(--raised)}
.consent-return{display:flex;align-items:flex-start;gap:8px;color:var(--muted);font-size:14px}
.consent-return svg{margin-top:3px}
.consent-return strong{color:var(--text)}
.scope-list{display:grid;gap:12px}
.consent-perm{display:grid;grid-template-columns:18px 1fr auto;gap:12px;font-size:14px}
.consent-perm svg{margin-top:2px;color:var(--muted)}
.consent-perm.elevated svg{color:var(--accent)}
.consent-perm p,.consent-perm code{color:var(--muted)}
.consent-notice .button{display:flex;width:fit-content}
.notice-icon{display:grid;place-items:center;width:44px;height:44px;border-radius:50%;background:var(--raised)}
.notice-icon.good{color:var(--good)}
.pairing-code{display:inline-block;margin-top:4px;font:600 clamp(24px,7vw,34px)/1.2 var(--mono);letter-spacing:.06em}
#pairing-manual label{display:block;margin:12px 0 6px}
.auth-card form+form{margin-top:12px}
.review-form{display:grid;gap:16px}
.review-form label{display:grid;gap:6px;font-weight:600}
.review-form .button{justify-self:start}
.button.provider{width:100%;min-height:50px;gap:12px;font-size:16px}

/* Settings and activity */
.setting-list li{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:56px;padding:8px 0;border-top:1px solid var(--line)}
.setting-list li:last-child{border-bottom:1px solid var(--line)}
.setting-name{display:flex;align-items:center;gap:12px;font-weight:500}
.status{display:inline-flex;align-items:center;gap:7px;font-size:14px;font-weight:500}
.status::before{content:"";width:8px;height:8px;border-radius:50%;background:currentColor}
.status.success{color:var(--good)}
.status.denied{color:var(--warn)}
.status.error{color:var(--bad)}
.totals{display:flex;flex-wrap:wrap;gap:16px 48px}
.totals dt{color:var(--muted);font-size:14px}
.totals dd{font-size:26px;font-weight:600;line-height:1.3;font-variant-numeric:tabular-nums}
.status-line{display:flex;gap:24px;font-size:14px}
.chart{display:block;width:100%;height:140px;border-bottom:1px solid var(--line)}
.bar-value{fill:var(--accent-fill)}
.bar-rail{fill:var(--raised)}
.chart-axis{display:flex;justify-content:space-between;margin-top:6px;color:var(--muted);font-size:13px}
.breakdown{display:grid;gap:14px}
.breakdown li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;font-size:14px}
.breakdown li>:first-child{overflow-wrap:anywhere}
.bar{grid-column:1/-1;width:100%;height:5px;border-radius:3px}
.table,.admin-table,.policy-table table{width:100%;border-collapse:collapse;font-size:14px}
.table th,.table td,.admin-table th,.admin-table td{padding:10px 12px 10px 0;border-top:1px solid var(--line);text-align:left;vertical-align:top}
.table thead th,.admin-table thead th{border-top:0;color:var(--muted);font-weight:500}

/* Service owner pages */
.admin-stats{display:flex;flex-wrap:wrap;gap:18px 44px}
.admin-stat>*{display:block}
.admin-stat small,.admin-stat span{color:var(--muted);font-size:14px}
.admin-stat strong{font-size:26px;line-height:1.3;font-variant-numeric:tabular-nums}
.admin-card-head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:14px}
.admin-search{display:flex;gap:10px}
.admin-account a{color:inherit;text-decoration:none}
.admin-account a:hover strong{text-decoration:underline}
.admin-account small{display:block;color:var(--muted);overflow-wrap:anywhere}
.admin-badges{display:flex;flex-wrap:wrap;gap:6px}
.status-pill{display:inline-block;padding:1px 8px;border-radius:4px;background:var(--raised);font-size:13px;font-weight:500}
.status-pill.ready{color:var(--good)}
.status-pill.pending{color:var(--warn)}
.status-pill.danger{color:var(--bad)}
.admin-empty,.admin-identity p,.when{color:var(--muted)}
.admin-pager{display:flex;align-items:center;justify-content:space-between;color:var(--muted);font-size:14px}
.admin-pager .button{margin-left:8px}
.admin-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:16px}
.admin-facts dt{color:var(--muted);font-size:14px}
.admin-action-block+.admin-action-block{padding-top:18px;border-top:1px solid var(--line)}
.admin-action{display:grid;justify-items:start;gap:12px;margin-top:12px}
.admin-confirm{display:grid;gap:6px;width:min(420px,100%)}
.danger-zone ul{display:grid;gap:4px;padding-left:20px;list-style:disc}

/* Public pages */
.header-inner,.footer-inner,.page-home{width:min(1120px,100%);margin:0 auto;padding-inline:28px}
.header-inner{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:72px}
.header-inner .brand{padding:0}
.public-nav{display:flex;align-items:center;gap:22px;font-size:15px}
.site-footer{border-top:1px solid var(--line)}
.footer-inner{display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px 28px;padding-block:26px;color:var(--muted);font-size:14px}
.footer-inner nav{display:flex;gap:20px}
.public-app{display:flex;flex-direction:column}
.public-app main{flex:1}
.hero{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);align-items:center;gap:64px;padding:56px 0 64px}
.hero h1{font-size:clamp(34px,5vw,54px);line-height:1.06;letter-spacing:-.03em}
.hero p{max-width:54ch}
.hero h1+p{margin-top:20px;font-size:18px;color:var(--muted)}
.hero .action-row{margin:28px 0 16px}
.example{padding:22px 24px 14px;border:1px solid var(--line);border-radius:14px;background:var(--surface)}
.example figcaption{font-size:18px;font-weight:500}
.example svg{display:block;width:100%;max-height:320px;margin-top:10px}
.sch-wire path{fill:none;stroke:var(--good);stroke-width:2.5}
.sch-dot{fill:var(--good)}
.sch-part rect,.sch-part path{fill:none;stroke:var(--text);stroke-width:2.5}
.sch-part .changed{stroke:var(--accent);stroke-width:3.5}
.sch-text text{fill:var(--text);font:500 15px var(--mono)}
.sch-text .old{fill:var(--muted);text-decoration:line-through}
.sch-text .new{fill:var(--accent);font-weight:700}
.sch-text .net{fill:var(--good)}
.requests dl{display:grid;grid-template-columns:repeat(4,1fr);border-block:1px solid var(--line)}
.requests dl>div{padding:22px 22px 24px 0}
.requests dl>div+div{padding-left:22px;border-left:1px solid var(--line)}
.requests dt{color:var(--muted);font-size:14px}
.requests dd{margin-top:4px;font-size:17px;line-height:1.4;font-weight:500}
.how,.questions{padding-top:72px}
.how h2,.questions h2{font-size:26px;letter-spacing:-.015em}
.how ol{display:grid;grid-template-columns:repeat(3,1fr);gap:36px;margin-top:26px;counter-reset:how}
.how li{counter-increment:how}
.how li::before{content:counter(how);display:grid;place-items:center;width:36px;height:36px;margin-bottom:14px;border-radius:50%;background:var(--accent-fill);color:var(--on-accent);font-weight:600}
.how li p{margin-top:6px;color:var(--muted)}
.questions{max-width:760px;padding-bottom:88px}
.questions h2{margin-bottom:14px}
.questions details{border-top:1px solid var(--line)}
.questions details:last-child{border-bottom:1px solid var(--line)}
.questions summary{padding:15px 0;font-weight:500;cursor:pointer}
.questions details>:last-child{margin-bottom:18px}
.questions details>*+p,.questions details>p+*{margin-top:8px}
.questions details p{color:var(--muted)}
.page-policy{width:100%;max-width:780px;margin:0 auto;padding:48px 24px 80px}
.policy{padding:0;border:0;background:none}
.policy h2{margin-top:36px}
.policy ul{display:grid;gap:6px;padding-left:20px;list-style:disc}
.policy-table{overflow-x:auto}
.policy-table th,.policy-table td{padding:10px 14px 10px 0;border-top:1px solid var(--line);text-align:left;vertical-align:top}

@media(max-width:860px){
  .workspace-app{display:block}
  .sidebar{position:static;height:auto;padding:16px 10px 0;border:0}
  .sidebar-links{position:fixed;inset:auto 0 0;z-index:10;display:flex;gap:0;margin:0;padding:6px 6px calc(6px + env(safe-area-inset-bottom));border-top:1px solid var(--line);background:var(--surface)}
  .sidebar-links a{flex:1;flex-direction:column;gap:3px;min-width:0;min-height:50px;padding:6px 2px;font-size:12px;line-height:1.2}
  .sidebar-links a[aria-current]{background:none}
  .nav-admin,.sidebar-foot{display:none!important}
  .phone-only{display:block}
  .workspace-app main{padding:22px 18px 110px}
  .hero{grid-template-columns:minmax(0,1fr);gap:36px;padding:28px 0 44px}
  .requests dl{grid-template-columns:1fr 1fr}
  .requests dl>div:nth-child(3){padding-left:0;border-left:0}
  .requests dl>div:nth-child(n+3){border-top:1px solid var(--line)}
  .how ol{grid-template-columns:minmax(0,1fr);gap:28px}
  .how,.questions{padding-top:52px}
}
@media(max-width:600px){
  h1{font-size:25px}
  .page-heading{margin-bottom:22px}
  .columns{grid-template-columns:minmax(0,1fr)}
  .card{padding:18px}
  .disclosure-card>summary{margin:-18px;padding:16px 18px}
  .path{grid-template-columns:minmax(0,1fr);gap:18px}
  .path-node{grid-template-columns:42px minmax(0,1fr);gap:14px;padding:0}
  .path-node:not(:last-child)::after{top:42px;bottom:-18px;left:20px;right:auto;width:3px;height:auto}
  .path-text{align-self:center}
  .project-head{padding-left:16px}
  .access-row{padding:11px 16px;gap:8px 16px}
  .device,.app-row{flex-wrap:wrap;padding:16px}
  .device-text,.app-text{flex-basis:200px}
  .device-actions,.app-row>.menu{flex-basis:100%}
  .device-actions .button,.app-row>.menu>.button{border-color:var(--control)}
  .menu-panel{left:0;right:auto}
  .page-actions .menu-panel{left:auto;right:0}
  .copy-value-row{flex-wrap:wrap;padding:8px 12px}
  .copy-value-row code{flex-basis:100%}
  .field-row{flex-wrap:wrap}
  .form-actions .button{flex:1 1 140px}
  .page-consent,.page-notice,.page-sign-in{padding-top:28px}
  .header-inner,.footer-inner,.page-home{padding-inline:18px}
  .public-nav a:not(.button){display:none}
  .requests dl>div{padding:16px 14px 18px 0}
  .requests dl>div:nth-child(2n){padding-left:14px}
  .table,.admin-table{display:block}
  .table thead,.admin-table thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  .table tbody,.table tr,.admin-table tbody,.admin-table tr{display:block}
  .table tr,.admin-table tr{padding:10px 0;border-top:1px solid var(--line)}
  .table td,.admin-table td{display:flex;justify-content:space-between;gap:16px;padding:3px 0;border:0;text-align:right;overflow-wrap:anywhere}
  .admin-table td.admin-account{display:block;text-align:left}
  .table td::before,.admin-table td[data-label]::before{content:attr(data-label);color:var(--muted);text-align:left}
}
@media(prefers-reduced-motion:no-preference){.button,.sidebar-links a,.segmented button{transition:background-color .12s,color .12s}}
@media(forced-colors:active){.segmented button[aria-pressed="true"],.segmented input:checked+span,.tab input:checked+span{outline:2px solid Highlight}}
`;
