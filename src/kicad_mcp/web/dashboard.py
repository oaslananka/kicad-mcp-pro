"""Embedded SPA dashboard HTML for KiCad MCP Pro.

Single-file single-page application with hash-routed views:
- #dashboard - Server status, health, quick actions
- #log-viewer - SSE live log viewer with filter/clear
- #tools-catalog - MCP tools browser with search
- #preview - Schematic live render gallery
- #settings - Config viewer/editor
- #setup-wizard - 5-step setup wizard
"""

from .. import __version__

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark light">
<script>try{var t=localStorage.getItem("kmcp-theme");if(t==="light"||t==="system"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}</script>
<title>KiCad MCP Pro Dashboard</title>
<style>
  :root {
    color-scheme: dark;
    --bg-canvas: #0e0d0b;
    --bg: #0e0d0b;
    --surface: #171510;
    --surface-2: #211e17;
    --surface-hover: #26221a;
    --surface-active: #2e291f;
    --border: #2c2820;
    --border-strong: #7a725f;
    --text: #f5f0e6;
    --text-muted: #cfc6b4;
    --text-dim: #a0977f;
    --accent: #e0924a;
    --accent-hover: #eca862;
    --accent-subtle: rgba(224,146,74, 0.12);
    --accent-border: rgba(224,146,74, 0.34);
    --on-accent: #1c1004;
    --success: #4cc38a;
    --success-subtle: rgba(76,195,138, 0.14);
    --warning: #e9c24f;
    --warning-subtle: rgba(233,194,79, 0.14);
    --error: #f2706a;
    --error-subtle: rgba(242,112,106, 0.14);
    --error-strong: #b3261e;
    --info: #9adcd6;
    --on-success: #1c1004;
    --sidebar-w: 232px;
    --radius-sm: 6px;
    --radius-md: 10px;
    --radius-lg: 14px;
    --font-sans: 'IBM Plex Sans', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    --font-mono: 'JetBrains Mono', 'Cascadia Code', 'Fira Code', Menlo, Consolas, monospace;
  }
  :root[data-theme="light"] {
    color-scheme: light;
    --bg-canvas: #faf6ef;
    --bg: #faf6ef;
    --surface: #ffffff;
    --surface-2: #f3ede2;
    --surface-hover: #ece4d5;
    --surface-active: #e2d8c6;
    --border: #e2d8c6;
    --border-strong: #8a7d66;
    --text: #1c1710;
    --text-muted: #3f372a;
    --text-dim: #6a5f4b;
    --accent: #a8531a;
    --accent-hover: #8a4213;
    --accent-subtle: rgba(168,83,26, 0.10);
    --accent-border: rgba(168,83,26, 0.32);
    --on-accent: #ffffff;
    --success: #12795a;
    --success-subtle: rgba(18,121,90, 0.10);
    --warning: #9a6700;
    --warning-subtle: rgba(154,103,0, 0.10);
    --error: #b3261e;
    --error-subtle: rgba(179,38,30, 0.10);
    --error-strong: #991b1b;
    --info: #0f766e;
    --on-success: #ffffff;
  }
  @media (prefers-color-scheme: light) {
    :root[data-theme="system"] {
      color-scheme: light;
      --bg-canvas: #faf6ef;
      --bg: #faf6ef;
      --surface: #ffffff;
      --surface-2: #f3ede2;
      --surface-hover: #ece4d5;
      --surface-active: #e2d8c6;
      --border: #e2d8c6;
      --border-strong: #8a7d66;
      --text: #1c1710;
      --text-muted: #3f372a;
      --text-dim: #6a5f4b;
      --accent: #a8531a;
      --accent-hover: #8a4213;
      --accent-subtle: rgba(168,83,26, 0.10);
      --accent-border: rgba(168,83,26, 0.32);
      --on-accent: #ffffff;
      --success: #12795a;
      --success-subtle: rgba(18,121,90, 0.10);
      --warning: #9a6700;
      --warning-subtle: rgba(154,103,0, 0.10);
      --error: #b3261e;
      --error-subtle: rgba(179,38,30, 0.10);
      --error-strong: #991b1b;
      --info: #0f766e;
      --on-success: #ffffff;
    }
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  ::selection { background: var(--accent-subtle); color: var(--text); }
  .skip-link {
    position: fixed; left: 16px; top: -80px; z-index: 1000;
    background: var(--accent); color: var(--on-accent); font-weight: 700;
    padding: 10px 16px; border-radius: var(--radius-sm); transition: top 0.15s ease;
  }
  .skip-link:focus { top: 12px; text-decoration: none; }
  body {
    font-family: var(--font-sans);
    background: var(--bg-canvas); color: var(--text); min-height: 100vh;
    display: flex; text-rendering: optimizeLegibility; -webkit-font-smoothing: antialiased;
  }
  a { color: var(--accent); text-decoration: none; transition: color 0.15s ease; }
  a:hover { color: var(--accent-hover); text-decoration: underline; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  * { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
  *::-webkit-scrollbar { width: 6px; height: 6px; }
  *::-webkit-scrollbar-track { background: transparent; }
  *::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 3px; }
  *::-webkit-scrollbar-thumb:hover { background: var(--text-dim); }

  /* Sidebar */
  .sidebar {
    width: var(--sidebar-w); background: var(--surface);
    border-right: 1px solid var(--border); padding: 18px 0;
    display: flex; flex-direction: column; flex-shrink: 0;
    height: 100vh; max-height: 100vh; min-height: 0;
    overflow-y: auto; overscroll-behavior: contain;
  }
  .sidebar .brand {
    padding: 0 16px 14px; border-bottom: 1px solid var(--border);
    display: flex; align-items: center; gap: 10px; margin-bottom: 10px;
  }
  .sidebar .brand-icon {
    width: 28px; height: 28px; flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    border-radius: var(--radius-sm); background: var(--accent-subtle);
    border: 1px solid var(--accent-border);
  }
  .sidebar .brand-icon svg { width: 18px; height: 18px; }
  .sidebar .brand-title { display: flex; flex-direction: column; gap: 2px; }
  .sidebar .brand h1 { font-size: 14px; font-weight: 700; letter-spacing: -0.01em; color: var(--text); }
  .sidebar .brand .badge {
    align-self: flex-start; font-size: 10px; padding: 1px 6px; border-radius: 10px;
    background: var(--accent-subtle); color: var(--accent); border: 1px solid var(--accent-border);
    font-weight: 600; font-family: var(--font-mono);
  }
  .sidebar .status-row {
    padding: 6px 16px 12px; font-size: 12px; color: var(--text-muted);
    display: flex; align-items: center; gap: 8px; border-bottom: 1px solid var(--border);
    margin-bottom: 10px;
  }
  .status-dot {
    width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex-shrink: 0;
    box-shadow: 0 0 0 2px var(--surface);
  }
  .status-dot.ok { background: var(--success); }
  .status-dot.degraded, .status-dot.warn { background: var(--warning); }
  .status-dot.error { background: var(--error); }

  .nav-items-container { display: flex; flex-direction: column; width: 100%; }
  .nav-item {
    display: flex; align-items: center; gap: 10px; width: 100%; text-align: left;
    padding: 9px 16px; font: inherit; font-size: 13px; cursor: pointer;
    color: var(--text-muted); background: transparent;
    transition: all 0.15s ease; border: 0; border-left: 3px solid transparent;
  }
  .nav-item svg {
    width: 16px; height: 16px; flex-shrink: 0; stroke: currentColor; fill: none;
    stroke-width: 2; stroke-linecap: round; stroke-linejoin: round;
  }
  .nav-item:hover { background: var(--surface-hover); color: var(--text); }
  .nav-item.active {
    background: var(--surface-2); color: var(--accent);
    border-left-color: var(--accent); font-weight: 600;
  }
  a.nav-item { text-decoration: none; }
  a.nav-item:hover { text-decoration: none; }
  .nav-sep { height: 1px; background: var(--border); margin: 10px 14px; }
  .nav-label {
    padding: 6px 16px 4px; font-size: 10px; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--text-dim); font-weight: 700;
  }
  .nav-support-group { margin-top: auto; padding-top: 10px; }
  .nav-support {
    margin: 4px 12px; padding: 7px 11px; border: 1px solid var(--border);
    border-radius: var(--radius-sm); color: var(--text); font-weight: 600; font-size: 12px;
    display: flex; align-items: center; gap: 8px; transition: transform 0.15s ease, background 0.15s ease;
  }
  .nav-support:hover { text-decoration: none; transform: translateY(-1px); }
  .nav-support.github { border-color: rgba(224, 146, 74, 0.35); color: #eca862; background: rgba(224, 146, 74, 0.08); }
  .nav-support.github:hover { background: rgba(224, 146, 74, 0.16); }
  .nav-support.coffee { border-color: #d1b700; color: #171717; background: #e1c678; }
  .nav-support.coffee:hover { background: #ead38c; }

  .local-workspace-intro { padding: 26px 27px 20px; margin-bottom: 25px; border: 1px solid var(--accent-border); border-radius: 12px; background: radial-gradient(ellipse 67% 90% at 12% 2%,var(--accent-subtle),transparent),var(--surface); }
  .local-workspace-kicker { display: block; margin-bottom: 8px; color:var(--accent);font-size:10px;font-weight:700;letter-spacing:.11em; }
  .local-workspace-intro h2 { font-size:clamp(22px,2.2vw,30px);margin-bottom:9px;letter-spacing:-.035em; }
  .local-workspace-intro p { font-size:13px;line-height:1.6;color:var(--text-muted);max-width:750px; }
  .local-workspace-actions { display:flex;gap:10px;flex-wrap:wrap;margin:17px 0 13px; }
  .local-workspace-actions .btn { margin-top:0;min-height:41px;padding:10px 15px;font-size:13px; }
  .local-workspace-actions .local-cloud-link { background:var(--surface-2);border:1px solid var(--border-strong);color:var(--text); }
  .local-workspace-actions .local-cloud-link:hover { background:var(--surface-hover); }
  .local-workspace-intro .local-workspace-safety { margin-top:12px;padding-top:12px;border-top:1px solid var(--border);font-size:11px; }
  @media (max-width:480px) { .local-workspace-intro{padding:20px 17px}.local-workspace-actions .btn{flex:1 1 100%;} }


  /* Guided local-first entry. Advanced server details are present but opt-in. */
  .nav-label-strong{color:var(--accent)}
  .local-get-started{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:0 0 28px}
  .local-choice{display:flex;align-items:flex-start;gap:12px;min-width:0;padding:18px 16px;border:1px solid var(--border-strong);border-radius:var(--radius-md);background:var(--surface);color:var(--text);text-align:left;cursor:pointer;transition:border-color .15s,background .15s,transform .15s}
  .local-choice:hover{background:var(--surface-2);border-color:var(--accent);transform:translateY(-2px);text-decoration:none;color:var(--text)}
  .local-choice-number{display:grid;place-items:center;width:30px;height:30px;flex:none;border-radius:8px;color:var(--accent);background:var(--accent-subtle);font-size:11px;font-weight:750}
  .local-choice-content{display:grid;gap:8px;min-width:0;flex:1}
  .local-choice-content strong{font-size:14px;line-height:1.3}
  .local-choice-content small{font-size:12px;line-height:1.55;color:var(--text-muted)}
  .local-choice-arrow{margin-left:auto;color:var(--accent);font-size:16px}
  .advanced-note{font-size:12px;color:var(--text-muted);margin-bottom:12px}
  .advanced-controls{border:1px solid var(--border);border-radius:8px;background:var(--surface-2)}
  .advanced-controls summary{cursor:pointer;padding:12px 15px;font-size:12px;font-weight:650;color:var(--text);list-style:none}
  .advanced-controls summary::after{content:'+';float:right;color:var(--accent);font-size:17px;font-weight:700}
  .advanced-controls[open] summary::after{content:'\2212'}
  .advanced-controls .actions{padding:0 14px 14px}
  @media(max-width:1100px){.local-get-started{grid-template-columns:1fr}}
  @media(max-width:768px){.local-choice{padding:14px 15px}.nav-label-strong{display:none}}
  @media(prefers-reduced-motion:reduce){.local-choice{transition:none}.local-choice:hover{transform:none}}

  /* Main content */
  .main { flex: 1; min-width: 0; padding: 32px 36px; overflow-y: auto; max-height: 100vh; }
  .view { display: none; }
  .view.active { display: block; animation: fadeIn 0.2s ease-out; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: translateY(0); } }
  .view h2 {
    font-size: 18px; font-weight: 700; margin-bottom: 20px; letter-spacing: -0.01em; color: var(--text);
  }

  /* Cards & Grid */
  .grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 16px; margin-bottom: 20px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius-md); padding: 20px; min-width: 0;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  .card:hover { border-color: var(--border-strong); }
  .card h3 {
    font-size: 11px; font-weight: 700; text-transform: uppercase;
    color: var(--text-dim); margin-bottom: 12px; letter-spacing: 0.06em;
  }
  .card .row {
    display: flex; justify-content: space-between; align-items: flex-start;
    gap: 12px; padding: 7px 0; font-size: 13px; line-height: 1.5; border-bottom: 1px solid rgba(255,255,255,0.03);
  }
  .card .row:last-child { border-bottom: none; }
  .card .row .label { color: var(--text-muted); flex-shrink: 0; }
  .card .row .value {
    font-weight: 500; min-width: 0; overflow-wrap: anywhere; text-align: right;
    font-family: var(--font-mono); font-size: 12px; color: var(--text);
  }
  #health-checks .row { display: block; padding: 10px 0; }
  #health-checks .row + .row { border-top: 1px solid var(--border); }
  #health-checks .row .label {
    display: block; margin-bottom: 5px; font-size: 11px; letter-spacing: 0.02em; font-family: var(--font-sans); font-weight: 600;
  }
  #health-checks .row .value {
    display: block; text-align: left; font-size: 12px; line-height: 1.6;
  }
  .card .row .value.ok, .badge-status.ok { color: var(--success); }
  .card .row .value.warn, .badge-status.warn { color: var(--warning); }
  .card .row .value.err, .badge-status.err { color: var(--error); }

  /* Buttons */
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    background: var(--surface-2); border: 1px solid var(--border-strong);
    color: var(--text); padding: 7px 14px; border-radius: var(--radius-sm);
    cursor: pointer; font-size: 13px; font-weight: 500; line-height: 1.4;
    transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease, transform 0.1s ease;
  }
  .btn:hover { background: var(--surface-hover); border-color: var(--accent); color: var(--text); }
  .btn:active { transform: translateY(1px); }
  .btn-primary {
    background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 600;
  }
  .btn-primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); color: var(--on-accent); }
  .btn-danger { background: var(--error-subtle); border-color: var(--error); color: var(--error); }
  .btn-danger:hover { background: var(--error-strong); border-color: var(--error-strong); color: #ffffff; }
  .btn-success { background: var(--success); border-color: var(--success); color: var(--on-success); font-weight: 600; }
  .btn-success:hover { filter: brightness(1.06); color: var(--on-success); }
  .btn-sm { padding: 6px 12px; font-size: 12px; min-height: 36px; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }

  /* Forms */
  label { display: block; font-size: 12px; font-weight: 600; color: var(--text-muted); margin-bottom: 6px; }
  input, textarea, select {
    width: 100%; padding: 8px 12px; background: var(--bg-canvas);
    border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
    color: var(--text); font-size: 13px; font-family: inherit;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }
  input:focus-visible, textarea:focus-visible, select:focus-visible {
    outline: 2px solid var(--accent); outline-offset: 1px; border-color: var(--accent);
  }
  textarea { font-family: var(--font-mono); font-size: 12px; }
  .form-group { margin-bottom: 16px; }
  .form-row { display: flex; gap: 14px; }
  .form-row .form-group { flex: 1; }

  /* Log viewer */
  .log-section { margin-top: 10px; }
  .log-controls { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; align-items: center; }
  .log-controls button {
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text-muted);
    padding: 5px 12px; border-radius: var(--radius-sm); cursor: pointer; font-size: 12px; font-weight: 500;
    transition: all 0.12s ease; min-height: 32px;
  }
  .log-controls button:hover { background: var(--surface-hover); color: var(--text); border-color: var(--border-strong); }
  .log-controls button.active {
    background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600;
  }
  .live-badge {
    color: var(--success); font-size: 12px; font-weight: 600; margin-left: auto;
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
    background: var(--success-subtle); border: 1px solid rgba(34, 197, 94, 0.25); border-radius: 12px;
  }
  .live-badge::before {
    content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--success);
    box-shadow: 0 0 6px var(--success);
  }
  .recent-list { display: grid; gap: 6px; }
  .recent-call {
    display: grid; grid-template-columns: 82px 1fr 70px 70px; gap: 10px;
    align-items: center; font-size: 12px; padding: 8px 10px; border-radius: var(--radius-sm);
    background: var(--bg-canvas); border: 1px solid var(--border); font-family: var(--font-mono);
  }
  .recent-call .ok { color: var(--success); font-weight: 600; }
  .recent-call .error { color: var(--error); font-weight: 600; }
  #log-container {
    background: var(--bg-canvas); border: 1px solid var(--border); border-radius: var(--radius-md);
    height: 480px; overflow-y: auto; font-family: var(--font-mono);
    font-size: 12px; padding: 14px; line-height: 1.6;
  }
  #log-container .line {
    padding: 4px 8px; border-radius: 4px; white-space: pre-wrap; word-break: break-all; cursor: pointer;
    transition: background 0.1s ease;
  }
  #log-container .line:hover { background: var(--surface-hover); }
  #log-container .line.hidden { display: none; }
  #log-container .line .detail {
    display: none; color: var(--text-muted); padding: 8px 0 8px 24px;
    border-left: 2px solid var(--border-strong); margin: 4px 0 4px 10px;
  }
  #log-container .line.expanded .detail { display: block; }
  #log-container .line.debug { color: var(--text-dim); }
  #log-container .line.info { color: var(--info); }
  #log-container .line.warning { color: var(--warning); }
  #log-container .line.error { color: var(--error); }
  #log-container .line.critical { color: var(--error); font-weight: bold; }

  /* Tools catalog */
  .tool-search { margin-bottom: 14px; }
  .tool-layout {
    display: grid; grid-template-columns: minmax(320px, 1.1fr) minmax(320px, 0.9fr);
    gap: 16px; align-items: start;
  }
  .tool-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 12px;
  }
  .tool-card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius-md); padding: 16px; cursor: pointer;
    transition: border-color 0.15s ease, transform 0.1s ease, box-shadow 0.15s ease;
  }
  .tool-card:hover { border-color: var(--border-strong); transform: translateY(-1px); }
  .tool-card.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); background: var(--surface-2); }
  .tool-card h4 { font-size: 13px; font-family: var(--font-mono); margin-bottom: 6px; color: var(--text); }
  .tool-card .tool-desc { font-size: 12px; color: var(--text-muted); margin-bottom: 8px; line-height: 1.5; }
  .tool-card .tool-meta { font-size: 11px; color: var(--text-dim); display: flex; gap: 8px; flex-wrap: wrap; }
  .tool-badge {
    padding: 2px 7px; border-radius: 4px; background: var(--bg-canvas);
    border: 1px solid var(--border); color: var(--accent); font-weight: 500;
  }
  .tool-card .tool-params {
    margin-top: 10px; font-size: 11px; background: var(--bg-canvas);
    padding: 8px 10px; border-radius: var(--radius-sm); max-height: 120px; overflow-y: auto;
    border: 1px solid rgba(255,255,255,0.04);
  }
  .tool-card .tool-params code { color: var(--accent); font-family: var(--font-mono); font-weight: 600; }
  .tool-detail { position: sticky; top: 16px; }
  .tool-detail pre {
    background: var(--bg-canvas); border: 1px solid var(--border); border-radius: var(--radius-sm);
    padding: 12px; font-size: 11px; font-family: var(--font-mono); overflow: auto; max-height: 280px;
    color: var(--text); line-height: 1.5;
  }
  @media (max-width: 960px) {
    .tool-layout { grid-template-columns: 1fr; }
    .tool-detail { position: static; }
  }

  /* Setup wizard */
  .wizard-steps {
    display: flex; gap: 0; margin-bottom: 28px;
    border-bottom: 1px solid var(--border); padding-bottom: 16px; position: relative;
  }
  .wizard-step {
    flex: 1; text-align: center; font-size: 12px; color: var(--text-muted);
    padding: 8px 4px; position: relative;
  }
  .wizard-step .step-num {
    display: inline-flex; width: 26px; height: 26px; border-radius: 50%;
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text-muted);
    align-items: center; justify-content: center; font-size: 11px; font-weight: 700; margin-bottom: 6px;
    transition: all 0.2s ease;
  }
  .wizard-step.active .step-num {
    background: var(--accent); color: var(--on-accent); border-color: var(--accent);
    box-shadow: 0 0 10px var(--glow);
  }
  .wizard-step.completed .step-num {
    background: var(--success); color: var(--on-success); border-color: var(--success);
  }
  .wizard-step.active { color: var(--text); font-weight: 600; }
  .wizard-step.completed { color: var(--success); font-weight: 500; }
  .wizard-body { min-height: 220px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); padding: 24px; }
  .wizard-nav { display: flex; gap: 10px; justify-content: flex-end; margin-top: 20px; }
  .wizard-result {
    background: var(--bg-canvas); border: 1px solid var(--border);
    border-radius: var(--radius-sm); padding: 14px; margin-top: 14px;
    font-size: 12px; white-space: pre-wrap; max-height: 240px; overflow-y: auto;
    font-family: var(--font-mono); line-height: 1.55;
  }
  .wizard-result.success { border-color: var(--success); color: var(--text); background: var(--success-subtle); }
  .wizard-result.warn { border-color: var(--warning); color: var(--text); background: var(--warning-subtle); }
  .wizard-result.error { border-color: var(--error); color: var(--text); background: var(--error-subtle); }
  .live-badge.warn { background: var(--warning-subtle); border-color: var(--warning); color: var(--warning); }
  .live-badge.warn::before { background: var(--warning); box-shadow: none; }

  /* Messages */
  .msg {
    padding: 10px 14px; border-radius: var(--radius-sm); margin-bottom: 12px;
    font-size: 13px; line-height: 1.5; display: flex; align-items: center; gap: 8px;
  }
  .msg.info { background: var(--accent-subtle); border: 1px solid var(--accent-border); color: var(--text); }
  .msg.success { background: var(--success-subtle); border: 1px solid rgba(34,197,94,0.3); color: var(--text); }
  .msg.warn { background: var(--warning-subtle); border: 1px solid rgba(245,158,11,0.3); color: var(--text); }
  .msg.error { background: var(--error-subtle); border: 1px solid rgba(239,68,68,0.3); color: var(--text); }
  /* Open-browser errors are actionable and dismissible, never a full-width banner. */
  #externalLinkMessage { position: fixed; bottom: 14px; right: 14px; z-index: 500;
    max-width: min(420px, calc(100vw - 28px)); max-height: 35vh; overflow: auto;
    margin: 0; box-shadow: 0 12px 36px rgba(0,0,0,.48); overflow-wrap: anywhere; }
  #externalLinkMessage .btn { flex: none; }

  /* Spinner */
  .spinner {
    display: inline-block; width: 18px; height: 18px;
    border: 2px solid var(--border); border-top-color: var(--accent);
    border-radius: 50%; animation: spin 0.6s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  .loading { text-align: center; padding: 48px; color: var(--text-muted); font-size: 13px; }

  /* Reduced Motion */
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      animation-duration: 0.01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important;
      scroll-behavior: auto !important;
    }
  }

  /* Responsive Mobile / Tablet Layout */
  @media (max-width: 768px) {
    body { flex-direction: column; }
    .sidebar {
      width: 100%; padding: 12px 14px 8px; border-right: none;
      border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 100;
      background: rgba(19, 25, 38, 0.96); backdrop-filter: blur(10px);
    }
    .sidebar .brand { border-bottom: none; margin-bottom: 6px; padding: 0; justify-content: space-between; }
    .sidebar .status-row { display: none; }
    .nav-items-container {
      display: flex; flex-direction: row; gap: 6px; overflow-x: auto;
      width: 100%; padding: 4px 0; -webkit-overflow-scrolling: touch;
    }
    .nav-items-container::-webkit-scrollbar { display: none; }
    .nav-item {
      padding: 7px 12px; border-left: none; border-bottom: 2px solid transparent;
      border-radius: var(--radius-sm); white-space: nowrap; flex-shrink: 0; width: auto; font-size: 12px;
    }
    .nav-item.active { border-left-color: transparent; border-bottom-color: var(--accent); background: var(--surface-2); }
    .nav-sep, .nav-label { display: none; }
    /* Support must not disappear on compact browsers or desktop webviews. */
    .nav-support-group { display: flex; align-items: center; gap: 5px; padding: 7px 0 0; margin: 5px 0 0; border-top: 1px solid var(--border); }
    .nav-support-group .nav-support { flex: 1 1 auto; justify-content: center; min-height: 36px; margin: 0; padding: 8px 10px; white-space: nowrap; }
    .nav-support-group .nav-support svg:last-child { display: none; }
    .sidebar { height: auto; max-height: none; overflow: visible; }
    @media (max-width: 430px) {
      .nav-support-group .nav-support { font-size: 11px; padding: 8px 6px; }
      .nav-support-group .nav-support svg:first-child { width: 13px; height: 13px; }
    }
    .main { padding: 18px 16px; max-height: none; }
    .grid { grid-template-columns: minmax(0, 1fr); }
    .form-row { flex-wrap: wrap; }
    .form-row .form-group { min-width: 100%; }
    .wizard-steps { overflow-x: auto; justify-content: flex-start; gap: 8px; padding-bottom: 10px; }
    .wizard-step { flex-shrink: 0; min-width: 80px; }
  }
  /* Golden Path: progressive disclosure without another service or dependency. */
  .gp-steps { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; margin:18px 0 28px; }
  .gp-card { background:var(--surface); border:1px solid var(--border-strong); border-radius:var(--radius-lg); padding:19px; min-width:0; }
  .gp-card.gp-project { grid-column:1/-1; }
  .gp-heading { display:flex; gap:11px; align-items:flex-start; margin-bottom:15px; }
  .gp-heading h3 { font-size:16px; margin:1px 0 4px; font-weight:650; }
  .gp-heading p, .gp-hint { font-size:12px; color:var(--text-muted); line-height:1.55; }
  .gp-number { width:28px; height:28px; flex:none; border-radius:9px; background:var(--accent-subtle);
    border:1px solid var(--accent-border); color:var(--accent); display:grid; place-items:center; font-weight:700; }
  .gp-card label { display:block; font-size:12px; color:var(--text-muted); margin-bottom:7px; }
  .gp-field { display:flex; gap:8px; flex-wrap:wrap; align-items:stretch; margin-bottom:10px; }
  .gp-field input, .gp-field select { flex:1 1 200px; min-width:0; background:var(--bg-canvas); color:var(--text);
    border:1px solid var(--border-strong); border-radius:var(--radius-sm); padding:9px 11px; font-size:13px; }
  .gp-field .btn { min-height:38px; }
  .gp-state { color:var(--text-muted); font-size:12px; line-height:1.5; margin:0; overflow-wrap:anywhere; }
  .gp-state.gp-ok { color:var(--success); }
  .gp-state.gp-error { color:#fca5a5; }
  .gp-review { border-radius:var(--radius-sm); padding:10px 12px; background:var(--surface-2);
    color:var(--text-muted); font-size:12px; line-height:1.55; overflow-wrap:anywhere; margin-bottom:10px; }
  .gp-review.gp-ok { border:1px solid rgba(34,197,94,.32); color:var(--text); }
  .gp-review.gp-error { border:1px solid rgba(239,68,68,.35); color:var(--text); }
  .gp-hidden { display:none !important; }
  .gp-hint { margin-top:10px; }
  .gp-cloud-devices { font-size:12px; display:inline-block; margin-top:3px; }
  .gp-cloud-actions { margin-top:12px; }
  @media(max-width:900px) { .gp-steps { grid-template-columns:minmax(0,1fr); } }
  @media(max-width:560px) { .gp-card { padding:14px; } .gp-field .btn { flex:1 1 auto; } }

  /* Compact, actionable local HTTP workspace using the unified PCB Slate + Cyan contract. */
  .sidebar{background:var(--surface);border-right-color:var(--border)}
  .sidebar .brand{padding-bottom:12px}
  .nav-item{min-height:40px;padding:9px 14px;border-left:0;border-radius:var(--radius-sm);margin:1px 8px;width:calc(100% - 16px)}
  .nav-item.active{background:var(--accent-subtle);color:var(--accent);border-left:0}
  .main{padding:28px clamp(18px,3vw,42px)}
  .card{padding:18px;border-radius:var(--radius-md);box-shadow:0 2px 8px rgba(0,0,0,.08)}
  .card:hover{border-color:var(--border-strong)}
  .local-workspace-intro{padding:20px 22px;margin-bottom:18px;border-color:var(--accent-border);background:var(--surface)}
  .gp-steps{gap:12px;margin:12px 0 22px}
  .gp-card{padding:17px 18px;border:1px solid var(--border);border-radius:var(--radius-md);box-shadow:0 2px 8px rgba(0,0,0,.06)}
  .gp-card.gp-project{background:var(--surface)}
  .gp-heading{margin-bottom:11px}
  .gp-heading h3{font-size:14px;line-height:1.3}
  .gp-heading p{font-size:12px}
  .gp-field{margin-bottom:8px}
  .gp-review{padding:9px 11px}
  .gp-hint{font-size:11px}
  .gp-number{width:26px;height:26px;border-radius:var(--radius-sm)}
  .gp-field .btn{min-height:40px}
  .btn-primary,.btn-primary:hover{color:var(--on-accent)}
  .nav-support.github{background:var(--surface-2);border-color:var(--border-strong);color:var(--text-muted)}
  .nav-support.github:hover{background:var(--surface-hover);color:var(--text);border-color:var(--accent-border)}
  .nav-support.coffee{background:var(--warning-subtle);border-color:var(--warning);color:var(--text)}
  .nav-support.coffee:hover{filter:brightness(1.06)}
  .recent-call{min-width:0}
  .recent-call>span{min-width:0;overflow-wrap:anywhere}
  .tool-card h3{font-size:13px;font-weight:700;text-transform:none;letter-spacing:0;color:var(--accent);font-family:var(--font-mono);margin-bottom:6px}
  .gp-cloud-devices{display:inline-flex;align-items:center;min-height:36px;padding:4px 0}
  @media(max-width:1100px){.gp-steps{grid-template-columns:minmax(0,1fr)}}
  @media(max-width:768px){
    .sidebar{background:var(--surface)}
    .nav-item{width:auto;margin:0;padding:8px 12px;min-height:44px}
    .main{padding:18px 16px 36px}
    .local-workspace-intro{padding:18px}
  }
  @media(max-width:560px){
    .recent-call{grid-template-columns:1fr auto;gap:4px 8px}
  }
  @media(prefers-reduced-motion:reduce){.gp-card,.nav-item,.card{transition:none}}

  /* Premium layer: same depth, glow and motion language as KiCad MCP Cloud. */
  :root {
    --ease: cubic-bezier(.2,.8,.2,1);
    --hair: rgba(255,238,210,.075);
    --hl: inset 0 1px 0 rgba(255,255,255,.055);
    --surface-grad: linear-gradient(180deg, rgba(255,255,255,.032), rgba(255,255,255,0) 72%);
    --elev: 0 1px 2px rgba(0,0,0,.24), 0 18px 38px -24px rgba(0,0,0,.7);
    --elev-hover: 0 1px 2px rgba(0,0,0,.28), 0 26px 48px -24px rgba(0,0,0,.8);
    --glow: rgba(224,146,74,.17);
    --dot: rgba(224,196,150,.07);
    --page-wash: radial-gradient(1100px 520px at 82% -12%, rgba(224,146,74,.11), transparent 64%), radial-gradient(780px 420px at -8% 4%, rgba(92,200,192,.055), transparent 62%);
  }
  :root[data-theme="light"] {
    color-scheme: light;
    --hair: rgba(28,23,16,.07);
    --hl: inset 0 1px 0 #ffffff;
    --surface-grad: linear-gradient(180deg, rgba(255,255,255,.95), rgba(255,255,255,0) 72%);
    --elev: 0 1px 2px rgba(28,23,16,.06), 0 16px 32px -22px rgba(28,23,16,.24);
    --elev-hover: 0 1px 2px rgba(28,23,16,.08), 0 24px 44px -22px rgba(28,23,16,.3);
    --glow: rgba(168,83,26,.13);
    --dot: rgba(28,23,16,.05);
    --page-wash: radial-gradient(1100px 520px at 82% -12%, rgba(168,83,26,.09), transparent 64%), radial-gradient(780px 420px at -8% 4%, rgba(18,121,90,.05), transparent 62%);
  }
  @media (prefers-color-scheme: light) {
    :root[data-theme="system"] {
      --hair: rgba(28,23,16,.07);
      --hl: inset 0 1px 0 #ffffff;
      --surface-grad: linear-gradient(180deg, rgba(255,255,255,.95), rgba(255,255,255,0) 72%);
      --elev: 0 1px 2px rgba(28,23,16,.06), 0 16px 32px -22px rgba(28,23,16,.24);
      --elev-hover: 0 1px 2px rgba(28,23,16,.08), 0 24px 44px -22px rgba(28,23,16,.3);
      --glow: rgba(168,83,26,.13);
      --dot: rgba(28,23,16,.05);
      --page-wash: radial-gradient(1100px 520px at 82% -12%, rgba(168,83,26,.09), transparent 64%), radial-gradient(780px 420px at -8% 4%, rgba(18,121,90,.05), transparent 62%);
    }
  }
  body {
    background: var(--page-wash), radial-gradient(var(--dot) 1px, transparent 1.3px) 0 0/24px 24px, var(--bg-canvas);
    background-attachment: fixed; font-variant-numeric: tabular-nums;
  }
  .sidebar {
    background: linear-gradient(180deg, color-mix(in srgb, var(--accent) 5%, transparent), transparent 240px), var(--surface);
    border-right-color: var(--hair);
  }
  .sidebar .brand-icon {
    width: 34px; height: 34px; border-radius: 10px; border-color: var(--accent-border);
    background: linear-gradient(150deg, var(--accent-subtle), transparent 80%), var(--surface);
    box-shadow: var(--hl), 0 0 0 4px color-mix(in srgb, var(--accent) 6%, transparent), 0 10px 22px -12px var(--glow);
  }
  .nav-label { letter-spacing: .14em; font-weight: 760; }
  .nav-item { transition: background .15s ease, color .15s ease, box-shadow .15s ease, transform .15s ease; }
  .nav-item:hover { transform: translateX(1px); }
  .nav-item.active {
    background: linear-gradient(90deg, var(--accent-subtle), transparent 130%);
    box-shadow: inset 3px 0 var(--accent), 0 8px 22px -14px var(--glow);
  }
  .main { animation: kmc-rise .42s var(--ease) both; }
  @keyframes kmc-rise { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
  .view h2 { font-size: 22px; letter-spacing: -.03em; }
  .card, .gp-card, .wizard-body {
    background: var(--surface-grad), var(--surface); border-radius: 14px;
    box-shadow: var(--hl), var(--elev);
    transition: border-color .15s ease, box-shadow .28s var(--ease), transform .28s var(--ease);
  }
  .card:hover, .gp-card:hover { box-shadow: var(--hl), var(--elev-hover); }
  .tool-card { background: var(--surface-grad), var(--surface); box-shadow: var(--hl); border-radius: 12px; }
  .tool-card:hover { box-shadow: var(--hl), var(--elev); }
  .btn { border-radius: 10px; box-shadow: var(--hl); }
  .btn:hover { transform: translateY(-1px); }
  .btn-primary {
    background: linear-gradient(180deg, var(--accent), var(--accent-hover));
    box-shadow: inset 0 1px 0 rgba(255,255,255,.28), 0 10px 24px -12px var(--glow);
  }
  .btn-primary:hover {
    background: var(--accent-hover);
  }
  input, textarea, select { border-radius: 10px; }
  input:focus-visible, textarea:focus-visible, select:focus-visible { box-shadow: 0 0 0 4px var(--accent-subtle); }
  .local-workspace-intro {
    position: relative; overflow: hidden; isolation: isolate; border-radius: 18px;
    background: radial-gradient(760px 320px at 100% 0, var(--glow), transparent 64%), var(--surface-grad), var(--surface);
    box-shadow: var(--hl), var(--elev);
  }
  .local-workspace-intro::before {
    content: ""; position: absolute; inset: 0; z-index: -1; pointer-events: none;
    background-image: linear-gradient(var(--hair) 1px, transparent 1px), linear-gradient(90deg, var(--hair) 1px, transparent 1px);
    background-size: 40px 40px;
    -webkit-mask-image: linear-gradient(110deg, transparent 38%, #000); mask-image: linear-gradient(110deg, transparent 38%, #000);
  }
  .local-workspace-intro h2 { font-size: clamp(24px, 2.6vw, 34px); letter-spacing: -.045em; }
  .gp-number { background: linear-gradient(145deg, var(--accent-subtle), transparent), var(--surface-2); box-shadow: var(--hl); }
  .local-choice { background: var(--surface-grad), var(--surface); box-shadow: var(--hl); }
  .status-dot { box-shadow: 0 0 0 3px var(--surface), 0 0 10px currentColor; }
  .status-dot.ok { color: var(--success); }
  .status-dot.degraded, .status-dot.warn { color: var(--warning); }
  .status-dot.error { color: var(--error); }
  .live-badge { border-radius: 999px; }
  .live-badge::before { animation: kmc-pulse 2.4s ease-in-out infinite; }
  @keyframes kmc-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .4; } }
  #log-container {
    background: var(--bg-canvas);
    border-radius: 14px; box-shadow: var(--hl);
  }
  .tool-detail pre, .wizard-result, .card .row .value { font-variant-ligatures: none; }
  .msg { border-radius: 10px; box-shadow: var(--hl); }
  #externalLinkMessage { border-radius: 14px; backdrop-filter: blur(10px); }
  /* Visible workspace controls, consistent with the Cloud shell. */
  .workspace-bar { display:flex; align-items:center; justify-content:space-between;
    gap:16px; margin-bottom:24px; padding:0 0 16px; border-bottom:1px solid var(--border); }
  .workspace-context { display:grid; gap:4px; min-width:0; }
  .workspace-eyebrow { color:var(--text-dim); font-size:11px; font-weight:650;
    letter-spacing:.08em; text-transform:uppercase; }
  .workspace-name { font-size:20px; font-weight:700; letter-spacing:-.035em; color:var(--text); }
  .theme-switch { display:flex; flex-wrap:wrap; justify-content:flex-end; align-items:center; gap:10px; }
  .theme-label { font-size:12px; color:var(--text-muted); font-weight:600; }
  .theme-options { min-width:174px; }
  .local-workspace-intro { padding:28px; margin-bottom:24px; }
  .local-workspace-intro h2 { max-width:820px; line-height:1.16; margin-bottom:12px; }
  .local-workspace-intro p { font-size:14px; line-height:1.65; }
  .local-workspace-kicker { display:inline-flex; gap:8px; align-items:center; }
  .local-workspace-kicker::before { content:""; width:22px; height:1px; background:var(--accent); }
  .local-workspace-intro .local-workspace-safety { font-size:12px; }
  .gp-steps { gap:16px; }
  .gp-card { padding:22px; }
  .gp-heading h3 { font-size:16px; }
  .gp-number { width:34px; height:34px; border-radius:10px; }
  .gp-review { border:1px solid var(--border); }
  .gp-hint { font-size:12px; }
  .card .row { border-bottom-color:var(--hair); }
  @media(max-width:768px) {
    .workspace-bar { margin-bottom:16px; padding-bottom:12px; gap:8px; }
    .workspace-eyebrow { font-size:10px; }
    .workspace-name { font-size:16px; }
    .theme-label { display:none; }
    .theme-options { min-width:150px; }
    .local-workspace-intro { padding:20px; margin-bottom:18px; }
    .gp-card { padding:16px; }
  }
  @media(max-width:360px) {
    .workspace-bar { flex-wrap:wrap; }
    .theme-switch { justify-content:flex-start; }
  }
  .theme-options { display: grid; grid-template-columns: repeat(3, 1fr); gap: 2px; padding: 3px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface-2); }
  .theme-opt { min-height: 36px; padding: 0 9px; border: 0; border-radius: 7px; background: transparent; color: var(--text-dim); font: 600 11px var(--font-sans); cursor: pointer; transition: background .15s ease, color .15s ease; }
  .theme-opt:hover { color: var(--text); }
  .theme-opt[aria-pressed="true"] { background: var(--accent-subtle); color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent-border); }
  @media (prefers-reduced-motion: reduce) {
    .main, .live-badge::before { animation: none; }
    .nav-item:hover, .btn:hover { transform: none; }
  }
  @media (prefers-contrast: more) { body { background-image: none; } }

</style>
</head>
<body>
<a href="#mainContent" class="skip-link">Skip to main content</a>

<!-- Sidebar -->
<nav class="sidebar" aria-label="Main Navigation">
  <div class="brand">
    <div style="display:flex;align-items:center;gap:10px;">
      <div class="brand-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M5 5h5l4 4h5M5 19h5l4-4h5M5 5v14"/>
          <circle cx="19" cy="9" r="1.5"/>
          <circle cx="19" cy="15" r="1.5"/>
        </svg>
      </div>
      <div class="brand-title">
        <h1>KiCad MCP Pro</h1>
        <span class="badge" id="navVersion">v{{version}}</span>
      </div>
    </div>
  </div>
  <div class="status-row" id="navStatusRow">
    <span class="status-dot ok" id="navStatusDot" aria-hidden="true"></span>
    <span id="navStatusText">Checking...</span>
  </div>
  <div class="nav-items-container" role="tablist" aria-label="Dashboard views" aria-orientation="vertical">
    <div class="nav-label nav-label-strong">GET STARTED</div>
    <button type="button" class="nav-item" data-view="setup-wizard" id="tab-setup-wizard" role="tab" aria-selected="false" tabindex="-1" aria-controls="view-setup-wizard" aria-label="Connect an AI client setup wizard">
      <svg viewBox="0 0 24 24" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
      <span>Connect an AI</span>
    </button>
    <div class="nav-sep"></div>
    <div class="nav-label">MY WORKSPACE</div>
    <button type="button" class="nav-item active" data-view="dashboard" id="tab-dashboard" role="tab" aria-selected="true" tabindex="0" aria-controls="view-dashboard" aria-label="Workspace overview dashboard">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>
      <span>Overview</span>
    </button>
    <button type="button" class="nav-item" data-view="tools-catalog" id="tab-tools-catalog" role="tab" aria-selected="false" tabindex="-1" aria-controls="view-tools-catalog" aria-label="MCP tools catalog and schemas">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>
      <span>Tools</span>
    </button>
    <button type="button" class="nav-item" data-view="preview" id="tab-preview" role="tab" aria-selected="false" tabindex="-1" aria-controls="view-preview" aria-label="Schematic live preview gallery">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
      <span>Preview</span>
    </button>
    <div class="nav-sep"></div>
    <div class="nav-label">DIAGNOSTICS</div>
    <button type="button" class="nav-item" data-view="log-viewer" id="tab-log-viewer" role="tab" aria-selected="false" tabindex="-1" aria-controls="view-log-viewer" aria-label="Activity and diagnostic log viewer">
      <svg viewBox="0 0 24 24" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
      <span>Activity log</span>
    </button>
    <button type="button" class="nav-item" data-view="settings" id="tab-settings" role="tab" aria-selected="false" tabindex="-1" aria-controls="view-settings" aria-label="Configuration settings and maintenance">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
      <span>Settings &amp; repair</span>
    </button>
    <div class="nav-sep"></div>
    <div class="nav-label">HELP</div>
    <a class="nav-item" href="https://oaslananka.github.io/kicad-mcp-pro/agents/" target="_blank" rel="noopener noreferrer">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4M8 16h.01M16 16h.01"/></svg>
      <span>Agent Setup</span>
      <svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" style="margin-left:auto;"><path d="M6 3h7v7M13 3 7 9"/></svg>
    </a>
  </div>
  <div class="nav-support-group">
    <div class="nav-label">Support</div>
    <a class="nav-item nav-support github" href="https://github.com/sponsors/oaslananka" target="_blank" rel="noopener noreferrer" aria-label="Support KiCad MCP Pro through GitHub Sponsors">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>
      <span>GitHub Sponsors</span>
      <svg viewBox="0 0 16 16" width="10" height="10" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" style="margin-left:auto;"><path d="M6 3h7v7M13 3 7 9"/></svg>
    </a>
    <a class="nav-item nav-support coffee" href="https://www.buymeacoffee.com/oaslananka" target="_blank" rel="noopener noreferrer" aria-label="Support KiCad MCP Pro through Buy me a coffee">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M18 8h1a4 4 0 0 1 0 8h-1M2 8h16v9a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V8zM6 1v3M10 1v3M14 1v3"/></svg>
      <span>Buy me a coffee</span>
      <svg viewBox="0 0 16 16" width="10" height="10" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" style="margin-left:auto;"><path d="M6 3h7v7M13 3 7 9"/></svg>
    </a>
  </div>
</nav>

<!-- Main content -->
<main class="main" id="mainContent">
  <header class="workspace-bar">
    <div class="workspace-context">
      <span class="workspace-eyebrow">KiCad MCP Pro</span>
      <span class="workspace-name">Local workspace</span>
    </div>
  <div class="theme-switch" role="group" aria-label="Theme">
    <span class="theme-label">Appearance</span>
    <div class="theme-options">
      <button type="button" class="theme-opt" data-theme-choice="dark">Dark</button>
      <button type="button" class="theme-opt" data-theme-choice="light">Light</button>
      <button type="button" class="theme-opt" data-theme-choice="system">Auto</button>
    </div>
  </div>
  </header>
  <div class="msg warn" role="status" aria-live="polite" id="externalLinkMessage" style="display:none">
    <span id="externalLinkText"></span>
    <button type="button" class="btn btn-sm" id="externalLinkCopy">Copy link</button>
    <button type="button" class="btn btn-sm" id="externalLinkDismiss" aria-label="Dismiss external link notice">Dismiss</button>
  </div>

  <!-- Dashboard -->
  <div class="view active" id="view-dashboard" role="tabpanel" aria-labelledby="tab-dashboard">
    <section class="local-workspace-intro" aria-label="Start using KiCad MCP Pro">
      <div>
        <span class="local-workspace-kicker">GET STARTED</span>
        <h2>From KiCad project to working AI, without terminal setup.</h2>
        <p>Work locally without an account. Select a project, then connect an AI client or optionally link Cloud.</p>
      </div>
      <div class="local-workspace-actions">
        <button type="button" class="btn btn-primary" id="gpFocusProject" aria-label="Focus project selection field">Choose project</button>
        <button type="button" class="btn" aria-label="Open advanced local AI setup wizard" onclick="window.location.hash='#setup-wizard'">Connect local AI (advanced)</button>
      </div>
      <p class="local-workspace-safety">Signing in never shares local files. Cloud device pairing and project/client permission need separate approval.</p>
    </section>

    <section class="gp-steps" aria-label="Three-step getting started">
      <article class="gp-card gp-project" aria-labelledby="gpProjectTitle">
        <div class="gp-heading"><span class="gp-number">1</span><div><h3 id="gpProjectTitle">Choose a KiCad project</h3><p>Project files stay on this computer.</p></div></div>
        <label for="gpProjectPath">Project folder</label>
        <div class="gp-field">
          <input type="text" id="gpProjectPath" autocomplete="off" placeholder="Choose a folder containing a KiCad project">
          <button type="button" class="btn" id="gpBrowse" aria-label="Browse local filesystem for KiCad project">Browse</button>
          <button type="button" class="btn btn-primary" id="gpSaveProject" aria-label="Set chosen folder as active KiCad project">Use project</button>
        </div>
        <p id="gpProjectState" class="gp-state" role="status" aria-live="polite">Checking your local project...</p>
      </article>

      <article class="gp-card" aria-labelledby="gpAiTitle">
        <div class="gp-heading"><span class="gp-number">2</span><div><h3 id="gpAiTitle">Connect an AI</h3><p>No Cloud account is required.</p></div></div>
        <label for="gpAiClient">AI application</label>
        <div class="gp-field">
          <select id="gpAiClient">
            <option value="claude-desktop">Claude Desktop</option>
            <option value="cursor">Cursor</option>
            <option value="vscode">VS Code</option>
            <option value="windsurf">Windsurf</option>
          </select>
          <button type="button" class="btn btn-primary" id="gpAiPreview" aria-label="Preview configuration for selected AI application">Connect</button>
        </div>
        <div id="gpAiReview" class="gp-review" role="status" aria-live="polite">Choose an AI client to preview the settings change.</div>
        <button type="button" class="btn gp-hidden" id="gpAiApply" aria-label="Apply reviewed AI client configuration">Apply reviewed settings</button>
        <p class="gp-hint">Your existing AI settings are preserved and backed up. Confirm the connection inside your AI app.</p>
      </article>

      <article class="gp-card" aria-labelledby="gpCloudTitle">
        <div class="gp-heading"><span class="gp-number">3</span><div><h3 id="gpCloudTitle">Cloud, only if you want it</h3><p>Local KiCad works without Cloud.</p></div></div>
        <div class="gp-field gp-cloud-actions">
          <a class="btn" href="https://kicad-mcp-pro.oaslananka.dev/sign-in" target="_blank" rel="noopener noreferrer">Sign in</a>
          <button type="button" class="btn btn-primary" id="gpCloudPair" disabled aria-label="Pair this computer and project with Cloud">Pair device and project</button>
        </div>
        <div id="gpCloudState" class="gp-review" role="status" aria-live="polite">Cloud access has not been verified in this session. Pair only if needed.</div>
        <a id="gpApprovalLink" class="btn gp-hidden" target="_blank" rel="noopener noreferrer">Approve device in browser</a>
        <div class="gp-field">
          <button type="button" class="btn gp-hidden" id="gpCheckPair" aria-label="Check Cloud pairing status">Check pairing</button>
          <button type="button" class="btn gp-hidden" id="gpCancelPair" aria-label="Cancel in-progress Cloud pairing">Cancel pairing</button>
          <button type="button" class="btn gp-hidden" id="gpEnableConnector" aria-label="Enable local background Connector">Enable local Connector</button>
          <button type="button" class="btn gp-hidden" id="gpDisableConnector">Stop local Connector</button>
          <button type="button" class="btn" id="gpRefreshConnector">Check connection</button>
        </div>
        <a class="gp-cloud-devices" href="https://kicad-mcp-pro.oaslananka.dev/devices" target="_blank" rel="noopener noreferrer">Review device and project permissions</a>
        <p class="gp-hint">Pairing does not automatically grant an AI client access. Review each permission in Cloud Projects.</p>
      </article>
    </section>
    <h2>Local status</h2>
    <div class="grid" id="statusGrid">
      <div class="card" id="exp-card" style="grid-column: 1 / -1; background: var(--surface-2); border-color: var(--border-strong);">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
          <div>
            <h3 style="margin: 0;">Readiness: <span id="exp-readiness" class="badge-status ok">Ready</span></h3>
            <p id="exp-next-desc" style="margin: 4px 0 0; font-size: 13px; color: var(--text-muted);">Local workspace active. No account required.</p>
          </div>
          <div>
            <span class="badge" id="exp-mode">local</span>
          </div>
        </div>
      </div>
      <div class="card">
        <h3>Server</h3>
        <div class="row"><span class="label">Profile</span><span class="value" id="s-profile">-</span></div>
        <div class="row"><span class="label">Mode</span><span class="value" id="s-mode">-</span></div>
        <div class="row"><span class="label">Transport</span><span class="value" id="s-transport">-</span></div>
        <div class="row"><span class="label">Host</span><span class="value" id="s-host">-</span></div>
        <div class="row"><span class="label">Port</span><span class="value" id="s-port">-</span></div>
        <div class="row"><span class="label">Uptime</span><span class="value" id="s-uptime">-</span></div>
      </div>
      <div class="card">
        <h3>KiCad</h3>
        <div class="row"><span class="label">CLI</span><span class="value" id="k-cli">-</span></div>
        <div class="row"><span class="label">Version</span><span class="value" id="k-version">-</span></div>
        <div class="row"><span class="label">IPC</span><span class="value" id="k-ipc">-</span></div>
      </div>
      <div class="card">
        <h3>Project</h3>
        <div class="row"><span class="label">Directory</span><span class="value" id="p-dir">-</span></div>
        <div class="row"><span class="label">PCB</span><span class="value" id="p-pcb">-</span></div>
        <div class="row"><span class="label">SCH</span><span class="value" id="p-sch">-</span></div>
      </div>
      <div class="card">
        <h3>Health</h3>
        <div id="health-checks"></div>
        <div class="row" style="margin-top:10px; padding-top:8px; border-top:1px solid var(--border);">
          <span class="label">Overall</span><span class="value" id="health-overall">-</span>
        </div>
      </div>
    </div>
    <div class="card">
      <h3>Quick Actions</h3>
      <p class="advanced-note">Normal setup does not need these manual controls.</p>
      <details class="advanced-controls"><summary>Show server controls &amp; diagnostics</summary>
      <div class="actions">
        <button type="button" class="btn btn-sm btn-primary" aria-label="Start local server" onclick="serverAction('start')">Start</button>
        <button type="button" class="btn btn-sm btn-danger" aria-label="Stop local server" onclick="serverAction('stop')">Stop</button>
        <button type="button" class="btn btn-sm" aria-label="Restart local server" onclick="serverAction('restart')">Restart</button>
        <button type="button" class="btn btn-sm" aria-label="Refresh server status" onclick="refreshStatus()">Refresh Status</button>
        <button type="button" class="btn btn-sm" aria-label="View server status JSON" onclick="window.open('/api/status','_blank','noopener,noreferrer')">Status JSON</button>
        <button type="button" class="btn btn-sm" aria-label="View server metrics JSON" onclick="window.open('/api/metrics','_blank','noopener,noreferrer')">Metrics JSON</button>
        <button type="button" class="btn btn-sm" aria-label="View server health JSON" onclick="window.open('/api/health','_blank','noopener,noreferrer')">Health JSON</button>
        <button type="button" class="btn btn-sm" aria-label="Open full log viewer" onclick="window.location.hash='#/logs'">All Logs</button>
      </div></details>
      <div id="action-msg" role="status" aria-live="polite" style="margin-top:10px;font-size:13px;"></div>
    </div>
    <div class="card" style="margin-top:16px;">
      <h3>Recent Tool Calls</h3>
      <div class="recent-list" id="recent-calls">
        <div class="row"><span class="label">No tool calls yet.</span><span class="value">Live</span></div>
      </div>
    </div>
  </div>

  <!-- Log Viewer -->
  <div class="view" id="view-log-viewer" role="tabpanel" aria-labelledby="tab-log-viewer">
    <h2>Log Viewer</h2>
    <div class="log-controls" role="toolbar" aria-label="Log viewer controls">
      <input type="text" id="logSearch" placeholder="Search logs or /regex/" aria-label="Search logs or regular expression" oninput="applyLogFilters()" style="max-width:240px;">
      <button type="button" class="active" data-level="all" aria-pressed="true" aria-label="Show all log levels" onclick="setLogFilter('all',this)">All</button>
      <button type="button" data-level="debug" aria-pressed="false" aria-label="Filter debug log level" onclick="setLogFilter('debug',this)">Debug</button>
      <button type="button" data-level="info" aria-pressed="false" aria-label="Filter info log level" onclick="setLogFilter('info',this)">Info</button>
      <button type="button" data-level="warning" aria-pressed="false" aria-label="Filter warning log level" onclick="setLogFilter('warning',this)">Warn</button>
      <button type="button" data-level="error" aria-pressed="false" aria-label="Filter error log level" onclick="setLogFilter('error',this)">Error</button>
      <button type="button" aria-label="Download log export" onclick="downloadLogs()">Download</button>
      <button type="button" aria-label="Clear log viewer" onclick="clearLog()">Clear</button>
      <button type="button" id="jumpBottom" aria-label="Scroll to newest log entries" onclick="jumpToBottom()" style="display:none;">Go Bottom</button>
      <span class="live-badge" id="live-badge" data-testid="live-badge" role="status" aria-live="polite">Connecting</span>
    </div>
    <div id="log-container" tabindex="0" aria-label="Live log stream"><div class="line" style="color:var(--text-muted)">Connecting to log stream...</div></div>
  </div>

  <!-- Tools Catalog -->
  <div class="view" id="view-tools-catalog" role="tabpanel" aria-labelledby="tab-tools-catalog">
    <h2>Tools Catalog</h2>
    <div class="tool-search form-row">
      <input type="text" id="toolSearch" placeholder="Search tools by name or keyword..." aria-label="Search MCP tools by name or keyword" oninput="filterTools()">
      <select id="toolCategory" aria-label="Filter tools by category" onchange="filterTools()" style="max-width:200px;">
        <option value="all">All categories</option>
      </select>
    </div>
    <div id="tools-loading" class="loading"><div class="spinner"></div> Loading tools...</div>
    <div id="tools-count" style="font-size:12px;color:var(--text-muted);margin-bottom:12px;font-weight:500;display:none;"></div>
    <div class="tool-layout">
      <div class="tool-grid" id="toolGrid"></div>
      <div class="card tool-detail" id="toolDetail">
        <h3>Tool Detail</h3>
        <div class="msg info">Select a tool to inspect its schema.</div>
      </div>
    </div>
  </div>

  <!-- Preview -->
  <div class="view" id="view-preview" role="tabpanel" aria-labelledby="tab-preview">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:20px;flex-wrap:wrap;">
      <h2 style="margin-bottom:0;">Preview</h2>
      <button type="button" class="btn btn-sm" aria-label="Refresh schematic previews" onclick="loadPreview()">Refresh</button>
    </div>
    <div id="preview-loading" class="loading"><div class="spinner"></div> Loading previews...</div>
    <div id="preview-empty" class="msg info" style="display:none;">
      No schematic renders yet — run <code>sch_live_preview</code> to generate one.
    </div>
    <div id="previewGrid" class="tool-grid"></div>
  </div>

  <!-- Settings -->
  <div class="view" id="view-settings" role="tabpanel" aria-labelledby="tab-settings">
    <h2>Settings</h2>
    <div id="settings-msg" role="status" aria-live="polite"></div>
    <form id="settingsForm" onsubmit="saveSettings(event)">
      <div class="card" style="margin-bottom:16px;">
        <h3>KiCad &amp; Server Runtime</h3>
        <div class="form-row">
          <div class="form-group">
            <label for="cfg-kicad_path">KiCad CLI Path (detected)</label>
            <input type="text" id="cfg-kicad_path" name="kicad_path" placeholder="auto-detected from system" readonly aria-describedby="cfg-kicad-help">
            <div id="cfg-kicad-help" style="font-size:11px;color:var(--text-dim);margin-top:4px;">Detected automatically; override with KICAD_CLI_PATH environment variable if needed.</div>
          </div>
          <div class="form-group">
            <label for="cfg-transport">Transport</label>
            <select id="cfg-transport" name="transport">
              <option value="streamable-http">streamable-http</option>
              <option value="stdio">stdio</option>
              <option value="http">http</option>
            </select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label for="cfg-host">Host</label>
            <input type="text" id="cfg-host" name="host" placeholder="127.0.0.1">
          </div>
          <div class="form-group">
            <label for="cfg-port">Port</label>
            <input type="number" id="cfg-port" name="port" placeholder="3334" min="1" max="65535">
          </div>
        </div>
      </div>
      <div class="card" style="margin-bottom:16px;">
        <h3>Profile &amp; Governance</h3>
        <div class="form-row">
          <div class="form-group">
            <label for="cfg-profile">Profile</label>
            <input type="text" id="cfg-profile" name="profile" placeholder="default">
          </div>
          <div class="form-group">
            <label for="cfg-log_level">Log Level</label>
            <select id="cfg-log_level" name="log_level">
              <option value="DEBUG">DEBUG</option>
              <option value="INFO" selected>INFO</option>
              <option value="WARNING">WARNING</option>
              <option value="ERROR">ERROR</option>
            </select>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label for="cfg-operating_mode">Operating Mode</label>
            <select id="cfg-operating_mode" name="operating_mode">
              <option value="readonly">readonly</option>
              <option value="write">write</option>
              <option value="manufacturing">manufacturing</option>
              <option value="experimental">experimental</option>
            </select>
            <div style="font-size:11px;color:var(--text-dim);margin-top:4px;">Takes effect after server restart.</div>
          </div>
        </div>
      </div>
      <div class="actions">
        <button type="submit" class="btn btn-primary" aria-label="Save server runtime and profile settings">Save Settings</button>
        <button type="button" class="btn" aria-label="Discard changes and reload saved settings" onclick="loadSettings()">Discard Changes</button>
      </div>
    </form>
    <div class="card" style="margin-top:20px;">
      <h3>Export Client Config</h3>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
        <button type="button" class="btn btn-sm" aria-label="Export Claude Desktop configuration" onclick="exportClientConfig('claude')">Claude Desktop</button>
        <button type="button" class="btn btn-sm" aria-label="Export Cursor configuration" onclick="exportClientConfig('cursor')">Cursor</button>
        <button type="button" class="btn btn-sm" aria-label="Export VS Code configuration" onclick="exportClientConfig('vscode')">VS Code</button>
        <button type="button" class="btn btn-sm" aria-label="Export Windsurf configuration" onclick="exportClientConfig('windsurf')">Windsurf</button>
        <button type="button" class="btn btn-sm" aria-label="Export Zed configuration" onclick="exportClientConfig('zed')">Zed</button>
        <button type="button" class="btn btn-sm" aria-label="Export Codex configuration" onclick="exportClientConfig('codex')">Codex</button>
      </div>
      <div id="export-actions" class="actions" style="display:none;margin-top:0;margin-bottom:8px;">
        <button type="button" class="btn btn-sm" id="exportCopyBtn" onclick="copyExportedConfig()">Copy snippet</button>
        <span id="export-copy-status" role="status" aria-live="polite" style="font-size:12px;color:var(--text-muted);align-self:center;"></span>
      </div>
      <pre id="export-result" style="display:none;margin-top:10px;background:var(--bg-canvas);border:1px solid var(--border);border-radius:var(--radius-sm);padding:14px;font-size:12px;font-family:var(--font-mono);overflow-x:auto;"></pre>
    </div>
    <div class="card" style="margin-top:20px;">
      <h3>Application Maintenance &amp; Repair</h3>
      <p style="font-size:12px;color:var(--text-muted);margin-bottom:12px;">Run non-destructive diagnostics, fix stale locks, or inspect cleanup impact without touching your KiCad projects.</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
        <button type="button" class="btn btn-sm btn-primary" aria-label="Run diagnostic repair on server" onclick="runMaintenanceRepair()">Diagnostic Repair</button>
        <button type="button" class="btn btn-sm" aria-label="Preview cleanup impact on server" onclick="previewCleanup()">Preview Cleanup</button>
      </div>
      <pre id="maintenance-result" style="display:none;margin-top:10px;background:var(--bg-canvas);border:1px solid var(--border);border-radius:var(--radius-sm);padding:14px;font-size:12px;font-family:var(--font-mono);overflow-x:auto;"></pre>
    </div>
  </div>

  <!-- Setup Wizard -->
  <div class="view" id="view-setup-wizard" role="tabpanel" aria-labelledby="tab-setup-wizard">
    <h2>Setup Wizard</h2>
    <ol class="wizard-steps" id="wizardSteps" aria-label="Setup steps" style="list-style:none;">
      <li class="wizard-step active" data-step="0" aria-current="step"><div class="step-num">1</div><span>KiCad Detection</span></li>
      <li class="wizard-step" data-step="1"><div class="step-num">2</div><span>Project</span></li>
      <li class="wizard-step" data-step="2"><div class="step-num">3</div><span>Transport</span></li>
      <li class="wizard-step" data-step="3"><div class="step-num">4</div><span>Client Config</span></li>
      <li class="wizard-step" data-step="4"><div class="step-num">5</div><span>Test &amp; Finish</span></li>
    </ol>
    <div id="wizardMsg" role="status" aria-live="polite"></div>
    <div class="wizard-body" id="wizardBody"></div>
    <div class="wizard-nav" id="wizardNav"></div>
  </div>

</main>

<script>
(function() {
  const urlParams = new URLSearchParams(window.location.search);
  let token = urlParams.get('token');
  if (!token) {
    const hashQuery = window.location.hash.split('?')[1];
    if (hashQuery) {
      const hashParams = new URLSearchParams(hashQuery);
      token = hashParams.get('token');
    }
  }
  if (token) {
    sessionStorage.setItem('kicad_mcp_token', token);
  }
  const savedToken = sessionStorage.getItem('kicad_mcp_token');
  if (savedToken) {
    const originalFetch = window.fetch;
    window.fetch = function(input, init) {
      let url = typeof input === 'string' ? input : input.url;
      const separator = url.includes('?') ? '&' : '?';
      url = url + separator + 'token=' + encodeURIComponent(savedToken);
      init = init || {};
      init.headers = init.headers || {};
      if (init.headers instanceof Headers) {
        init.headers.set('Authorization', 'Bearer ' + savedToken);
      } else if (Array.isArray(init.headers)) {
        init.headers.push(['Authorization', 'Bearer ' + savedToken]);
      } else {
        init.headers['Authorization'] = 'Bearer ' + savedToken;
      }
      if (typeof input === 'string') {
        return originalFetch(url, init);
      } else {
        const newRequest = new Request(url, input);
        return originalFetch(newRequest, init);
      }
    };
    const originalEventSource = window.EventSource;
    window.EventSource = function(url, configuration) {
      const separator = url.includes('?') ? '&' : '?';
      const newUrl = url + separator + 'token=' + encodeURIComponent(savedToken);
      return new originalEventSource(newUrl, configuration);
    };
    window.EventSource.prototype = originalEventSource.prototype;
  }
})();

/* ── State ── */
const WEB_VERSION = '{{version}}';
let statusInterval = null;
let eventSource = null;
let logFilter = 'all';
let logEl = document.getElementById('log-container');
let wizardStep = 0;
let logBuffer = [];
let recentCalls = [];
let sseReconnectMs = 1000;
let autoScroll = true;
let selectedTool = null;

/* ── Router ── */
function navigate(view) {
  const aliases = {
    '': 'dashboard',
    '/': 'dashboard',
    'dashboard': 'dashboard',
    '/dashboard': 'dashboard',
    'logs': 'log-viewer',
    '/logs': 'log-viewer',
    'log-viewer': 'log-viewer',
    'tools': 'tools-catalog',
    '/tools': 'tools-catalog',
    'tools-catalog': 'tools-catalog',
    'preview': 'preview',
    '/preview': 'preview',
    'settings': 'settings',
    '/settings': 'settings',
    'setup': 'setup-wizard',
    '/setup': 'setup-wizard',
    'setup-wizard': 'setup-wizard',
  };
  const rawHash = view || window.location.hash.replace('#','') || 'dashboard';
  const hash = aliases[rawHash] || aliases[rawHash.replace(/^\/+/, '')] || 'dashboard';
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item[data-view]').forEach(v => {
    v.classList.remove('active');
    v.setAttribute('aria-selected', 'false');
    v.tabIndex = -1;
  });
  const targetView = document.getElementById('view-' + hash);
  const targetNav = document.querySelector('[data-view="' + hash + '"]');
  if (targetView) targetView.classList.add('active');
  if (targetNav) {
    targetNav.classList.add('active');
    targetNav.setAttribute('aria-selected', 'true');
    targetNav.tabIndex = 0;
  }
  if (hash === 'tools-catalog' && !document.getElementById('toolGrid').children.length) {
    loadTools();
  }
  if (hash === 'preview') loadPreview();
  if (hash === 'settings') loadSettings();
  if (hash === 'setup-wizard') initWizard();
}

document.querySelectorAll('.nav-item').forEach(el => {
  el.addEventListener('click', () => {
    const view = el.dataset.view;
    if (view) window.location.hash = view;
  });
});
const dashboardTablist = document.querySelector('.nav-items-container[role="tablist"]');
const compactDashboardNav = window.matchMedia('(max-width: 768px)');
function updateDashboardTabOrientation() {
  dashboardTablist.setAttribute('aria-orientation', compactDashboardNav.matches ? 'horizontal' : 'vertical');
}
updateDashboardTabOrientation();
compactDashboardNav.addEventListener('change', updateDashboardTabOrientation);
dashboardTablist.addEventListener('keydown', event => {
  const tab = event.target.closest('[role="tab"]');
  if (!tab || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const tabs = Array.from(dashboardTablist.querySelectorAll('[role="tab"]'));
  const index = tabs.indexOf(tab);
  if (index < 0) return;
  const previous = compactDashboardNav.matches ? 'ArrowLeft' : 'ArrowUp';
  const next = compactDashboardNav.matches ? 'ArrowRight' : 'ArrowDown';
  let targetIndex;
  if (event.key === 'Home') targetIndex = 0;
  else if (event.key === 'End') targetIndex = tabs.length - 1;
  else if (event.key === previous) targetIndex = (index + tabs.length - 1) % tabs.length;
  else if (event.key === next) targetIndex = (index + 1) % tabs.length;
  else return;
  event.preventDefault();
  const target = tabs[targetIndex];
  target.focus();
  window.location.hash = target.dataset.view;
});
window.addEventListener('hashchange', () => navigate());
window.addEventListener('DOMContentLoaded', () => navigate());
logEl.addEventListener('scroll', () => {
  autoScroll = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 24;
  byId('jumpBottom').style.display = autoScroll ? 'none' : 'inline-block';
});

/* ── Status / Health ── */
function refreshStatus() {
  fetch('/api/status').then(r => r.json()).then(d => {
    const s = d.server || {}, kc = d.kicad || {}, pr = d.project || {}, hl = d.health || {};
    setText('s-profile', s.profile || '-');
    setText('s-mode', s.operating_mode || '-');
    setText('s-transport', s.transport || '-');
    setText('s-host', s.host || '-');
    setText('s-port', String(s.port ?? '-'));
    setText('k-cli', kc.cli_path || 'Not found');
    setText('k-version', kc.version || 'Unknown');
    const ipcEl = byId('k-ipc');
    ipcEl.textContent = kc.ipc_status || 'disconnected';
    ipcEl.className = 'value ' + (kc.ipc_status === 'connected' ? 'ok' : 'warn');
    setText('p-dir', pr.dir || 'Not set');
    setText('p-pcb', pr.pcb || '-');
    setText('p-sch', pr.sch || '-');

    // Uptime from metrics or fallback
    fetch('/api/metrics').then(r => r.json()).then(m => {
      setText('s-uptime', m.uptime_human || '-');
    }).catch(() => setText('s-uptime', '-'));

    // Experience snapshot
    fetch('/api/owner/session').then(r => {
      if (!r.ok) return null;
      return fetch('/api/experience').then(exp => exp.ok ? exp.json() : null);
    }).then(exp => {
      if (!exp) return;
      const readinessMap = {
        ready: ['Ready', 'ok'],
        project_selection_required: ['Project folder required', 'warn'],
        kicad_not_detected: ['KiCad CLI not detected', 'warn'],
        engine_capability_unavailable: ['Engine capability unavailable', 'warn'],
        degraded: ['Degraded', 'warn'],
      };
      const rawReadiness = String(exp.readiness || '');
      const [label, cls] = readinessMap[rawReadiness] || [rawReadiness ? rawReadiness.replace(/_/g, ' ') : '-', rawReadiness === 'ready' ? 'ok' : 'warn'];
      const readinessEl = byId('exp-readiness');
      if (readinessEl) {
        readinessEl.textContent = label;
        readinessEl.className = 'badge-status ' + cls;
      }
      setText('exp-mode', exp.mode || 'local');
      if (exp.next_action && exp.next_action.description) {
        setText('exp-next-desc', exp.next_action.description);
      } else {
        setText('exp-next-desc', 'Local workspace active. No account required.');
      }
    }).catch(() => {});

    // Health checks
    const hc = byId('health-checks');
    hc.innerHTML = '';
    if (hl.checks) {
      hl.checks.forEach(c => {
        const row = doc('div', 'row');
        const cls = c.status === 'ok' ? 'ok' : c.status === 'warn' ? 'warn' : 'err';
        row.innerHTML = '<span class="label">' + esc(c.name) + '</span><span class="value ' + cls + '">' + esc(c.message) + '</span>';
        hc.appendChild(row);
      });
    }
    const overall = byId('health-overall');
    overall.textContent = hl.status || '-';
    overall.className = 'value ' + (hl.ok ? 'ok' : hl.status === 'degraded' ? 'warn' : 'err');

    // Nav status
    const sd = byId('navStatusDot');
    sd.className = 'status-dot ' + (hl.ok ? 'ok' : hl.status === 'degraded' ? 'warn' : 'error');
    byId('navStatusText').textContent = hl.status || 'Unknown';
  }).catch(() => {
    byId('navStatusDot').className = 'status-dot error';
    byId('navStatusText').textContent = 'Disconnected';
  });
}

/* ── Log Viewer ── */
function setLogFilter(level, btn) {
  logFilter = level;
  document.querySelectorAll('.log-controls button[data-level]').forEach(b => {
    b.classList.remove('active');
    b.setAttribute('aria-pressed', 'false');
  });
  if (btn) {
    btn.classList.add('active');
    btn.setAttribute('aria-pressed', 'true');
  }
  applyLogFilters();
}

function clearLog() {
  logBuffer = [];
  logEl.innerHTML = '';
  renderRecentCalls();
}

function addLogLine(data) {
  try {
    let entry;
    if (typeof data === 'string') {
      try { entry = JSON.parse(data); } catch(_) { entry = { message: data, level: 'INFO' }; }
    } else {
      entry = data || {};
    }
    const level = (entry.level || 'INFO').toLowerCase();
    logBuffer.push(entry);
    if (logBuffer.length > 500) logBuffer.shift();
    trackRecentCall(entry);
    const line = doc('div', 'line ' + level);
    line.dataset.level = level;
    line.dataset.search = JSON.stringify(entry).toLowerCase();
    line.setAttribute('tabindex', '0');
    line.setAttribute('role', 'button');
    line.setAttribute('aria-expanded', 'false');
    const ts = (entry.timestamp || '').slice(11,19) || new Date().toTimeString().slice(0,8);
    line.innerHTML =
      '<span>[' + esc(ts) + '] [' + esc(level.toUpperCase()) + '] ' +
      esc(entry.event || entry.message || '') + '</span>' +
      '<div class="detail">' + esc(JSON.stringify(entry, null, 2)) + '</div>';
    const toggleLine = () => {
      const expanded = line.classList.toggle('expanded');
      line.setAttribute('aria-expanded', String(expanded));
    };
    line.addEventListener('click', toggleLine);
    line.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleLine(); }
    });
    const placeholder = logEl.querySelector('.line:not([data-level])');
    if (placeholder) placeholder.remove();
    logEl.appendChild(line);
    while (logEl.children.length > 500) logEl.removeChild(logEl.firstElementChild);
    applyLogFilters();
    if (autoScroll) jumpToBottom();
  } catch(e) {}
}

function connectSSE() {
  if (eventSource) {
    eventSource.close();
    eventSource = null;
  }
  eventSource = new EventSource('/api/logs/stream');
  eventSource.onopen = function() {
    sseReconnectMs = 1000;
    const badge = byId('live-badge');
    badge.textContent = 'Live';
    badge.className = 'live-badge';
    badge.style.color = '';
  };
  eventSource.onmessage = function(e) { addLogLine(e.data); };
  eventSource.addEventListener('log', function(e) { addLogLine(e.data); });
  eventSource.onerror = function() {
    const badge = byId('live-badge');
    badge.textContent = 'Retrying in ' + Math.round(sseReconnectMs / 1000) + 's';
    badge.className = 'live-badge warn';
    badge.style.color = '';
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    setTimeout(connectSSE, sseReconnectMs);
    sseReconnectMs = Math.min(sseReconnectMs * 2, 30000);
  };
}

function applyLogFilters() {
  const raw = (byId('logSearch')?.value || '').trim();
  let matcher = null;
  if (raw) {
    try {
      matcher = raw.startsWith('/') && raw.endsWith('/')
        ? new RegExp(raw.slice(1, -1), 'i')
        : new RegExp(raw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i');
    } catch(e) {
      matcher = null;
    }
  }
  document.querySelectorAll('#log-container .line').forEach(line => {
    const levelOk = logFilter === 'all' || line.dataset.level === logFilter;
    const searchOk = !matcher || matcher.test(line.dataset.search || line.textContent || '');
    line.classList.toggle('hidden', !(levelOk && searchOk));
  });
}

function jumpToBottom() {
  logEl.scrollTop = logEl.scrollHeight;
  autoScroll = true;
  byId('jumpBottom').style.display = 'none';
}

function downloadLogs() {
  const body = logBuffer.map(e => JSON.stringify(e)).join('\n');
  const url = URL.createObjectURL(new Blob([body], {type: 'text/plain'}));
  const a = document.createElement('a');
  a.href = url;
  a.download = 'kicad-mcp-pro.log';
  a.click();
  URL.revokeObjectURL(url);
}

function trackRecentCall(entry) {
  const text = String(entry.event || entry.message || '');
  const tool = entry.tool || entry.tool_name || (text.match(/tool[_ ]call[^:]*:?\s*([a-z0-9_]+)/i) || [])[1];
  if (!tool) return;
  const status = entry.status || (String(entry.level || '').toLowerCase() === 'error' ? 'error' : 'ok');
  const latency = entry.latency_ms ? Math.round(entry.latency_ms) + 'ms' : '';
  recentCalls.unshift({time: (entry.timestamp || '').slice(11,19) || new Date().toTimeString().slice(0,8), tool, status, latency});
  recentCalls = recentCalls.slice(0, 10);
  renderRecentCalls();
}

function renderRecentCalls() {
  const el = byId('recent-calls');
  if (!el) return;
  if (!recentCalls.length) {
    el.innerHTML = '<div class="row"><span class="label">No tool calls yet.</span><span class="value">Live</span></div>';
    return;
  }
  el.innerHTML = recentCalls.map(c =>
    '<div class="recent-call"><span>' + esc(c.time) + '</span><span style="font-weight:600;">' +
    esc(c.tool) + '</span><span class="' + esc(c.status) + '">' +
    esc(c.status.toUpperCase()) + '</span><span style="text-align:right;color:var(--text-muted);">' + esc(c.latency || '') + '</span></div>'
  ).join('');
}

/* ── Tools Catalog ── */
function loadTools() {
  byId('tools-loading').style.display = 'block';
  byId('tools-count').style.display = 'none';
  byId('toolGrid').innerHTML = '';
  fetch('/api/tools').then(r => r.json()).then(d => {
    byId('tools-loading').style.display = 'none';
    const tools = d.tools || [];
    const countEl = byId('tools-count');
    countEl.textContent = tools.length + ' tools loaded';
    countEl.style.display = 'block';
    window._allTools = tools.map(t => ({...t, category: toolCategory(t)}));
    populateToolCategories(window._allTools);
    renderTools(window._allTools);
  }).catch(() => {
    byId('tools-loading').innerHTML = 'Failed to load tools.';
  });
}

function renderTools(tools) {
  const grid = byId('toolGrid');
  grid.innerHTML = '';
  if (!tools.length) {
    grid.innerHTML = '<div class="card" style="text-align:center;color:var(--text-muted)">No tools match your search.</div>';
    return;
  }
  tools.forEach(t => {
    const card = doc('div', 'tool-card');
    card.dataset.toolName = t.name;
    card.setAttribute('tabindex', '0');
    card.setAttribute('role', 'button');
    if (selectedTool && selectedTool.name === t.name) card.classList.add('selected');
    const params = t.inputSchema && t.inputSchema.properties ? t.inputSchema.properties : {};
    const paramKeys = Object.keys(params);
    card.innerHTML =
      '<h3>' + esc(t.name) + '</h3>' +
      '<div class="tool-desc">' + esc(t.description || 'No description') + '</div>' +
      '<div class="tool-meta">' +
        '<span class="tool-badge">' + esc(t.category || toolCategory(t)) + '</span>' +
        '<span>Params: ' + paramKeys.length + '</span>' +
        (t.annotations && t.annotations.length ? '<span>Tags: ' + esc(t.annotations.join(', ')) + '</span>' : '') +
      '</div>' +
      (paramKeys.length ? '<div class="tool-params"><strong>Parameters:</strong> ' +
        paramKeys.map(k => '<code>' + esc(k) + '</code>' + (params[k].description ? ': ' + esc(params[k].description) : '')).join(', ') +
      '</div>' : '');
    card.addEventListener('click', () => selectTool(t));
    card.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectTool(t); }
    });
    grid.appendChild(card);
  });
  if (!selectedTool && tools.length) selectTool(tools[0]);
}

function filterTools() {
  const q = byId('toolSearch').value.toLowerCase();
  const category = byId('toolCategory').value;
  const all = window._allTools || [];
  const filtered = all.filter(t => {
    const matchesText = !q || t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q);
    const matchesCategory = category === 'all' || t.category === category;
    return matchesText && matchesCategory;
  });
  renderTools(filtered);
}

function populateToolCategories(tools) {
  const select = byId('toolCategory');
  const categories = Array.from(new Set(tools.map(t => t.category))).sort();
  select.innerHTML = '<option value="all">All categories</option>' +
    categories.map(c => '<option value="' + esc(c) + '">' + esc(c) + '</option>').join('');
}

function toolCategory(tool) {
  const name = String(tool.name || '');
  if (name.startsWith('sch_') || name.includes('schematic')) return 'Schematic';
  if (name.startsWith('pcb_') || name.includes('footprint') || name.includes('route')) return 'PCB';
  if (name.includes('drc') || name.includes('erc') || name.includes('validate')) return 'Validation';
  if (name.includes('bom')) return 'BOM';
  if (name.includes('export') || name.includes('gerber') || name.includes('drill')) return 'Export';
  if (name.includes('dfm') || name.includes('manufacturing')) return 'Manufacturing';
  return 'General';
}

function selectTool(tool) {
  selectedTool = tool;
  const params = tool.inputSchema && tool.inputSchema.properties ? tool.inputSchema.properties : {};
  const required = tool.inputSchema && tool.inputSchema.required ? tool.inputSchema.required : [];
  byId('toolDetail').innerHTML =
    '<h3>' + esc(tool.name) + '</h3>' +
    '<p style="font-size:13px;color:var(--text-muted);margin-bottom:12px;line-height:1.5;">' + esc(tool.description || 'No description') + '</p>' +
    '<div class="row"><span class="label">Category</span><span class="value">' + esc(tool.category || toolCategory(tool)) + '</span></div>' +
    '<div class="row"><span class="label">Parameters</span><span class="value">' + Object.keys(params).length + '</span></div>' +
    '<pre style="margin-top:10px;">' + esc(JSON.stringify({required, properties: params}, null, 2)) + '</pre>' +
    '<label for="tool-test-arguments" style="display:block;margin-top:12px;">Arguments (JSON)</label>' +
    '<textarea id="tool-test-arguments" rows="4" style="width:100%;margin-top:6px;">{}</textarea>' +
    '<div class="actions" style="margin-top:12px;"><button type="button" class="btn btn-sm btn-primary" aria-label="Validate selected tool arguments without executing" onclick="testSelectedTool()">Validate arguments</button>' +
    '<button type="button" class="btn btn-sm" aria-label="Copy input schema to clipboard" onclick="copySelectedSchema()">Copy Schema</button></div>' +
    '<div id="tool-test-result" style="margin-top:12px;"></div>';
  document.querySelectorAll('#toolGrid .tool-card').forEach(el => {
    el.classList.toggle('selected', el.dataset.toolName === tool.name);
  });
}

function copySelectedSchema() {
  if (!selectedTool) return;
  const res = byId('tool-test-result');
  navigator.clipboard.writeText(JSON.stringify(selectedTool.inputSchema || {}, null, 2)).then(() => {
    if (res) res.innerHTML = '<div class="msg success">Schema copied to clipboard!</div>';
  }).catch(() => {
    if (res) res.innerHTML = '<div class="msg warn">Could not access clipboard. Select and copy the JSON above.</div>';
  });
}

function testSelectedTool() {
  if (!selectedTool) return;
  const result = byId('tool-test-result');
  let args;
  try {
    args = JSON.parse(byId('tool-test-arguments').value);
    if (!args || Array.isArray(args) || typeof args !== 'object') throw new Error();
  } catch {
    result.textContent = 'Enter a valid JSON object.';
    return;
  }
  result.innerHTML = '<div class="msg info">Validating arguments without execution...</div>';
  fetch('/api/tools/' + encodeURIComponent(selectedTool.name) + '/test', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({dry_run: true, arguments: args}),
  }).then(r => r.json()).then(d => {
    result.innerHTML = '<pre>' + esc(JSON.stringify(d, null, 2)) + '</pre>';
  }).catch(() => {
    result.innerHTML = '<div class="msg error">Tool test failed.</div>';
  });
}

/* ── Preview ── */
function loadPreview() {
  byId('preview-loading').style.display = 'block';
  byId('preview-empty').style.display = 'none';
  byId('previewGrid').innerHTML = '';
  fetch('/api/artifacts/schematic').then(r => r.json()).then(d => {
    byId('preview-loading').style.display = 'none';
    const artifacts = d.artifacts || [];
    if (!artifacts.length) {
      byId('preview-empty').style.display = 'block';
      return;
    }
    const grid = byId('previewGrid');
    artifacts.forEach(a => {
      const imgPath = a.svg_path || a.png_path;
      if (!imgPath) return;
      const url = '/api/artifacts/file?path=' + encodeURIComponent(imgPath);
      const ts = a.timestamp ? new Date(a.timestamp * 1000).toLocaleString() : 'unknown time';
      const name = a.sheet_path || a.target_path || a.session_id;
      const card = doc('div', 'tool-card');
      card.innerHTML =
        '<div style="background:#fff;border-radius:var(--radius-sm);padding:8px;margin-bottom:10px;">' +
        '<img src="' + esc(url) + '" alt="Schematic preview" style="width:100%;display:block;border-radius:4px;">' +
        '</div>' +
        '<div style="font-size:13px;font-weight:600;margin-bottom:4px;word-break:break-all;">' + esc(name) + '</div>' +
        '<div style="font-size:11px;color:var(--text-muted);font-family:var(--font-mono);">' + esc(ts) + '</div>';
      grid.appendChild(card);
    });
  }).catch(() => {
    byId('preview-loading').innerHTML = 'Failed to load previews.';
  });
}

/* ── Settings ── */
function loadSettings() {
  byId('settings-msg').innerHTML = '';
  fetch('/api/config').then(r => r.json()).then(payload => {
    const cfg = payload.config || payload;
    setField('cfg-kicad_path', cfg.kicad_path || '');
    setField('cfg-transport', cfg.transport || 'streamable-http');
    setField('cfg-host', cfg.host || '127.0.0.1');
    setField('cfg-port', String(cfg.port || '3334'));
    setField('cfg-profile', cfg.profile || '');
    setField('cfg-log_level', cfg.log_level || 'INFO');
    setField('cfg-operating_mode', cfg.operating_mode || 'readonly');
  }).catch(() => {
    showMsg('settings-msg', 'Failed to load config', 'error');
  });
}

function saveSettings(e) {
  e.preventDefault();
  const form = byId('settingsForm');
  const data = {};
  new FormData(form).forEach((v, k) => { data[k.replace('cfg-','')] = v; });
  data.port = parseInt(data.port, 10) || 3334;
  byId('settings-msg').innerHTML = '';
  gpPostOwner('/api/config', data).then(res => {
    showMsg('settings-msg', res.message || res.status || 'Settings saved. Some changes require a restart.', res.error ? 'error' : 'success');
  }).catch(error => {
    showMsg('settings-msg', error.message || 'Failed to save settings', 'error');
  });
}

function exportClientConfig(client) {
  fetch('/api/config/export/' + encodeURIComponent(client))
    .then(r => r.json()).then(d => {
      const el = byId('export-result');
      const actions = byId('export-actions');
      el.textContent = d.config || d.error || 'No config returned';
      el.style.display = 'block';
      if (actions) actions.style.display = d.config ? 'flex' : 'none';
      const status = byId('export-copy-status');
      if (status) status.textContent = '';
    }).catch(() => {
      byId('export-result').textContent = 'Error fetching config.';
      byId('export-result').style.display = 'block';
    });
}

function copyExportedConfig() {
  const el = byId('export-result');
  const status = byId('export-copy-status');
  if (!el || !el.textContent) return;
  navigator.clipboard.writeText(el.textContent).then(() => {
    if (status) status.textContent = 'Copied to clipboard.';
  }).catch(() => {
    if (status) status.textContent = 'Could not copy automatically. Select the text below.';
  });
}

async function runMaintenanceRepair() {
  const el = byId('maintenance-result');
  el.style.display = 'block';
  el.textContent = 'Inspecting available repair actions...';
  try {
    const sessionResponse = await fetch('/api/owner/session', {cache: 'no-store'});
    if (!sessionResponse.ok) throw new Error('Local owner session unavailable');
    const session = await sessionResponse.json();
    const previewResponse = await fetch('/api/maintenance/repair/preview', {cache: 'no-store'});
    if (!previewResponse.ok) throw new Error('Repair preview unavailable');
    const preview = await previewResponse.json();
    el.textContent = JSON.stringify({healthy: preview.healthy, items: preview.items}, null, 2);
    if (!window.confirm('Apply the reviewed application-only repair?')) return;
    const response = await fetch('/api/maintenance/repair/apply', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-KiCad-Owner-CSRF': session.csrf_token},
      body: JSON.stringify({confirmation: preview.confirmation})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Repair rejected');
    el.textContent = JSON.stringify(result, null, 2);
  } catch (err) {
    el.textContent = 'Repair failed: ' + err.message;
  }
}

function previewCleanup() {
  const el = byId('maintenance-result');
  el.style.display = 'block';
  el.textContent = 'Inspecting app-owned local settings...';
  fetch('/api/owner/session', {cache: 'no-store'})
    .then(r => {
      if (!r.ok) throw new Error('Local owner session unavailable');
      return fetch('/api/maintenance/cleanup/preview', {cache: 'no-store'});
    })
    .then(r => {
      if (!r.ok) throw new Error('Cleanup preview unavailable');
      return r.json();
    })
    .then(data => {
      el.replaceChildren();
      const summary = document.createElement('p');
      summary.textContent = 'Local connector settings: ' +
        (data.targets_to_remove || []).length + ' items. AI client entries: ' +
        (data.client_entries_to_remove || []).length + '.';
      el.appendChild(summary);
      const note = document.createElement('p');
      note.textContent = 'KiCad projects are preserved. This does not revoke Cloud device or AI access, remove credentials, or uninstall the application. Revoke Cloud access in your account separately.';
      el.appendChild(note);
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'btn btn-sm btn-primary';
      action.textContent = 'Clean reviewed local settings';
      action.addEventListener('click', () => applyCleanup(data.confirmation, action));
      el.appendChild(action);
    })
    .catch(err => {
      el.textContent = 'Could not preview cleanup: ' + err.message;
    });
}

async function applyCleanup(confirmation, button) {
  const el = byId('maintenance-result');
  button.disabled = true;
  button.textContent = 'Cleaning reviewed settings...';
  try {
    const session = await fetch('/api/owner/session', {cache: 'no-store'});
    if (!session.ok) throw new Error('Owner session unavailable');
    const owner = await session.json();
    if (!owner.csrf_token) throw new Error('Owner confirmation unavailable');
    const response = await fetch('/api/maintenance/cleanup/apply', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-KiCad-Owner-CSRF': owner.csrf_token},
      body: JSON.stringify({confirmation})
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      throw new Error(data.error || data.message || 'Cleanup was incomplete; review the remaining items.');
    }
    el.textContent = data.message || 'Reviewed local connector settings cleaned; Cloud access remains unchanged.';
  } catch (error) {
    el.textContent = 'Cleanup not completed: ' + error.message + '. Preview again before retrying.';
  }
}

/* ── Setup Wizard ── */
function initWizard() {
  wizardStep = 0;
  document.querySelectorAll('.wizard-step').forEach(s => {
    const i = parseInt(s.dataset.step, 10);
    s.className = 'wizard-step' + (i === 0 ? ' active' : '');
  });
  byId('wizardMsg').innerHTML = '';
  renderWizardStep(0);
}

function renderWizardStep(step) {
  const body = byId('wizardBody');
  const nav = byId('wizardNav');
  body.innerHTML = '';
  nav.innerHTML = '';

  switch(step) {
    case 0:
      body.innerHTML =
        '<div class="msg info">Detecting KiCad installation...</div>' +
        '<div class="loading"><div class="spinner"></div></div>';
      fetch('/api/status').then(r => r.json()).then(d => {
        const kc = d.kicad || {};
        body.innerHTML =
          (kc.cli_path ? '<div class="msg success">KiCad CLI found: ' + esc(kc.cli_path) + '</div>' :
            '<div class="msg warn">KiCad CLI not found. You can set it manually in Settings.</div>') +
          (kc.version ? '<div class="row"><span class="label">Version</span><span class="value">' + esc(kc.version) + '</span></div>' : '') +
          '<div class="row" style="margin-top:8px"><span class="label">IPC Status</span><span class="value ' + (kc.ipc_status === 'connected' ? 'ok' : 'warn') + '">' + esc(kc.ipc_status || 'disconnected') + '</span></div>';
      }).catch(() => {
        body.innerHTML = '<div class="msg error">Could not connect to server.</div>';
      });
      nav.innerHTML = '<button type="button" class="btn" aria-label="Cancel setup wizard" onclick="cancelWizard()">Cancel</button><button type="button" class="btn btn-primary" aria-label="Go to next setup step" onclick="wizardNext()">Next</button>';
      break;

    case 1:
      body.innerHTML =
        '<div class="form-group"><label for="wizProjectDir">Default KiCad Project Directory</label>' +
        '<div style="display:flex;gap:8px;">' +
        '<input type="text" id="wizProjectDir" value="" placeholder="Full local project folder path" style="flex:1;">' +
        '<button type="button" class="btn btn-sm" aria-label="Browse for project folder" onclick="browseProjectDir()" style="white-space:nowrap;flex-shrink:0;">Browse</button>' +
        '</div></div>' +
        '<div class="msg info">PCB and schematic files in this directory can be offered to tools automatically.</div>';
      // Keep the already-selected local project, without asking the user to
      // retype it whenever the wizard is reopened.
      fetch('/api/config').then(r => r.json()).then(d => {
        const field = document.getElementById('wizProjectDir');
        if (field && !field.value && d.project_dir) field.value = d.project_dir;
      }).catch(() => {});
      nav.innerHTML = '<button type="button" class="btn" aria-label="Go to previous setup step" onclick="wizardPrev()">Back</button><button type="button" class="btn btn-primary" aria-label="Go to next setup step" onclick="wizardNext()">Next</button>';
      break;

    case 2:
      body.innerHTML =
        '<div class="form-group"><label for="wizTransport">Transport Mode</label>' +
        '<select id="wizTransport"><option value="streamable-http" selected>streamable-http (recommended)</option><option value="stdio">stdio (stdin/stdout)</option></select></div>' +
        '<div class="form-group" id="wizPortGroup"><label for="wizPort">Port (HTTP only)</label><input type="number" id="wizPort" value="3334" min="1" max="65535"></div>' +
        '<div class="form-group" id="wizHostGroup"><label for="wizHost">Host (HTTP only)</label><input type="text" id="wizHost" value="127.0.0.1"></div>';
      const toggleHttpFields = (mode) => {
        const display = mode !== 'stdio' ? 'block' : 'none';
        document.getElementById('wizPortGroup').style.display = display;
        document.getElementById('wizHostGroup').style.display = display;
      };
      document.getElementById('wizTransport').addEventListener('change', function() {
        toggleHttpFields(this.value);
      });
      fetch('/api/config').then(r => r.json()).then(d => {
        const cfg = d.config || d;
        const tr = document.getElementById('wizTransport');
        if (tr && cfg.transport && (cfg.transport === 'streamable-http' || cfg.transport === 'stdio')) {
          tr.value = cfg.transport;
          toggleHttpFields(cfg.transport);
        }
        const pt = document.getElementById('wizPort');
        if (pt && cfg.port) pt.value = String(cfg.port);
        const hs = document.getElementById('wizHost');
        if (hs && cfg.host) hs.value = String(cfg.host);
      }).catch(() => {});
      nav.innerHTML = '<button type="button" class="btn" aria-label="Go to previous setup step" onclick="wizardPrev()">Back</button><button type="button" class="btn btn-primary" aria-label="Go to next setup step" onclick="wizardNext()">Next</button>';
      break;

    case 3:
      body.innerHTML =
        '<div class="form-group"><label for="wizClient">Select MCP Client</label>' +
        '<select id="wizClient"><option value="claude-desktop">Claude Desktop</option><option value="cursor">Cursor</option><option value="vscode">VS Code</option><option value="windsurf">Windsurf</option><option value="zed">Zed</option></select></div>' +
        '<div id="wizConfigPreview" class="wizard-result" style="display:none;"></div>' +
        '<div class="actions" style="margin-top:12px;">' +
        '<button type="button" class="btn btn-sm" aria-label="Preview configuration for selected client" onclick="previewClientConfig()">Preview Config</button>' +
        '<button type="button" class="btn btn-sm" aria-label="Copy configuration to clipboard" onclick="copyClientConfig()">Copy to Clipboard</button>' +
        '<button type="button" class="btn btn-sm btn-primary" aria-label="Configure selected AI client on this computer" onclick="previewClientInstall()">Configure selected AI client</button>' +
        '<button type="button" class="btn btn-sm" aria-label="Download configuration snippet file" onclick="downloadClientConfig()">Download config snippet</button></div>' +
        '<p class="advanced-note">Review the exact local changes before configuring a supported client. Your other MCP servers are preserved; connection must still be tested in the AI client. Manual config export remains available.</p>';
      nav.innerHTML = '<button type="button" class="btn" aria-label="Go to previous setup step" onclick="wizardPrev()">Back</button><button type="button" class="btn btn-primary" aria-label="Go to next setup step" onclick="wizardNext()">Next</button>';
      break;

    case 4:
      body.innerHTML =
        '<div class="msg info">Setup prepared. Check local server health here, then make a real MCP request in your AI client. A healthy local server alone does not verify the AI client is connected.</div>' +
        '<div id="testResult" class="wizard-result" role="status" aria-live="polite" style="display:none;"></div>' +
        '<div class="actions" style="margin-top:14px;">' +
        '<button type="button" class="btn btn-sm btn-primary" aria-label="Check local server health only" onclick="testConnection()">Check server health</button></div>';
      nav.innerHTML = '<button type="button" class="btn" aria-label="Go to previous setup step" onclick="wizardPrev()">Back</button><button type="button" class="btn btn-success" aria-label="Finish setup wizard and return to overview" onclick="finishWizard()">Finish</button>';
      break;
  }
}

let lastExportedClientConfig = '';

function previewClientConfig() {
  const client = document.getElementById('wizClient').value;
  return fetch('/api/config/export/' + encodeURIComponent(client))
    .then(r => r.json()).then(d => {
      const el = document.getElementById('wizConfigPreview');
      lastExportedClientConfig = d.config || '';
      el.textContent = d.config || d.error || 'No config';
      el.style.display = 'block';
      el.className = 'wizard-result ' + (d.config ? 'success' : 'error');
      return lastExportedClientConfig;
    })
    .catch(() => {
      const el = document.getElementById('wizConfigPreview');
      lastExportedClientConfig = '';
      el.textContent = 'Error fetching config';
      el.style.display = 'block';
      el.className = 'wizard-result error';
      return '';
    });
}

async function copyClientConfig() {
  let text = lastExportedClientConfig;
  if (!text) text = await previewClientConfig();
  if (!text) {
    showMsg('wizardMsg', 'No configuration snippet available to copy.', 'warn');
    return;
  }
  navigator.clipboard.writeText(text).then(() => {
    showMsg('wizardMsg', 'Config copied to clipboard!', 'success');
  }).catch(() => {
    showMsg('wizardMsg', 'Could not copy. Select text manually.', 'warn');
  });
}

function reviewedClientScope(data) {
  const scope = data.reviewed_scope;
  if (!scope) return '';
  return ' Project: ' + (scope.project_dir || 'Not selected') +
    '. Mode: ' + (scope.operating_mode || 'Unknown') +
    '. Profile: ' + (scope.profile || 'Unknown') + '.';
}

async function previewClientInstall() {
  const client = document.getElementById('wizClient')?.value || '';
  const supported = ['claude-desktop', 'cursor', 'vscode', 'windsurf'];
  if (!supported.includes(client)) {
    showMsg('wizardMsg', 'Guided setup is not yet available for this client; use the config download.', 'warn');
    return;
  }
  const preview = document.getElementById('wizConfigPreview');
  preview.replaceChildren();
  preview.className = 'wizard-result';
  preview.style.display = 'block';
  preview.textContent = 'Inspecting client settings...';
  try {
    const session = await fetch('/api/owner/session', {cache: 'no-store'});
    if (!session.ok) throw new Error('Owner session unavailable');
    const response = await fetch(
      '/api/owner/client-config/preview/' + encodeURIComponent(client), {cache: 'no-store'}
    );
    const data = await response.json();
    if (!response.ok || !data.confirmation) {
      throw new Error(data.error || 'Client settings could not be inspected');
    }
    preview.replaceChildren();
    const summary = document.createElement('p');
    summary.textContent = (data.action === 'update_existing' ? 'Replace' : 'Add') +
      ' the KiCad MCP Pro entry in ' + data.config_path + '. ' +
      data.other_entries + ' unrelated MCP entries will be kept. ' +
      'A backup is created when a config file already exists.' + reviewedClientScope(data);
    preview.appendChild(summary);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-sm btn-primary';
    button.textContent = 'Apply reviewed client settings';
    button.addEventListener('click', () => applyClientInstall(client, data.confirmation, button));
    preview.appendChild(button);
  } catch (error) {
    preview.textContent = 'Guided setup unavailable: ' + error.message;
  }
}

async function applyClientInstall(client, confirmation, button) {
  const preview = document.getElementById('wizConfigPreview');
  button.disabled = true;
  button.textContent = 'Applying...';
  try {
    const session = await fetch('/api/owner/session', {cache: 'no-store'});
    if (!session.ok) throw new Error('Owner session unavailable');
    const owner = await session.json();
    if (!owner.csrf_token) throw new Error('Owner confirmation unavailable');
    const response = await fetch(
      '/api/owner/client-config/apply/' + encodeURIComponent(client), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-KiCad-Owner-CSRF': owner.csrf_token
        },
        body: JSON.stringify({confirmation})
      }
    );
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || 'Client configuration was not saved');
    preview.textContent = data.message;
    showMsg('wizardMsg', 'Settings written. Verify the connection from the selected AI client.', 'success');
  } catch (error) {
    preview.textContent = 'Client setup failed: ' + error.message + '. Preview again before retrying.';
  }
}

async function downloadClientConfig() {
  // Download-only. Never attempt silent edits to an AI client's config.
  const client = document.getElementById('wizClient')?.value || '';
  const allowed = ['claude-desktop', 'cursor', 'vscode', 'windsurf', 'zed'];
  if (!allowed.includes(client)) {
    showMsg('wizardMsg', 'Choose an AI client before downloading.', 'error');
    return;
  }
  try {
    const response = await fetch('/api/config/export/' + encodeURIComponent(client));
    if (!response.ok) throw new Error('Could not generate this client configuration');
    const data = await response.json();
    if (typeof data.config !== 'string' || !data.config.trim()) {
      throw new Error('No configuration was returned');
    }
    // Client is an allowlisted local value; API controls the actual contents.
    const suffix = data.format === 'yaml' ? '.yaml' : '.json';
    const url = URL.createObjectURL(new Blob([data.config], {type: 'text/plain;charset=utf-8'}));
    try {
      const link = document.createElement('a');
      link.href = url;
      link.download = 'kicad-mcp-pro-' + client + '-snippet' + suffix;
      link.style.display = 'none';
      document.body.appendChild(link);
      link.click();
      link.remove();
      showMsg('wizardMsg', 'Config snippet downloaded. Review and merge it into your AI client settings.', 'success');
    } finally {
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  } catch (error) {
    showMsg('wizardMsg', error.message || 'Could not download configuration', 'error');
  }
}

function testConnection() {
  const el = document.getElementById('testResult');
  el.style.display = 'block';
  el.textContent = 'Checking local server health...';
  el.className = 'wizard-result';
  fetch('/api/health').then(async r => {
    if (!r.ok) {
      const errData = await r.json().catch(() => ({}));
      el.textContent = 'Local server health check failed (HTTP ' + r.status + '): ' + (errData.status || errData.error || 'Server error');
      el.className = 'wizard-result error';
      return;
    }
    const d = await r.json().catch(() => null);
    if (!d || typeof d !== 'object' || typeof d.ok !== 'boolean') {
      el.textContent = 'Invalid health response received from server.';
      el.className = 'wizard-result error';
      return;
    }
    const serverState = d.ok ? 'online' : (d.status || 'degraded');
    const version = d.version || '?';
    const uptime = d.uptime != null ? Math.round(d.uptime) : '?';
    if (!d.ok) {
      el.textContent = 'Local server: ' + serverState + ' (degraded) | Version: ' + version + ' | Uptime: ' + uptime + 's. Check diagnostics. This verifies the local server only, not your AI client.';
      el.className = 'wizard-result warn';
      return;
    }
    el.textContent = 'Local server: ' + serverState + ' | Version: ' + version + ' | Uptime: ' + uptime + 's. This verifies the local server only. Open your AI client and make a real MCP request to verify its connection.';
    el.className = 'wizard-result success';
  }).catch(() => {
    el.textContent = 'Local server health unavailable. Check that the local server is running; this has not tested the AI client.';
    el.className = 'wizard-result error';
  });
}

async function chooseOwnerProjectFolder() {
  // The owner-only same-origin HTTP API opens the native OS folder picker.
  const result = await gpPostOwner('/api/owner/project/browse');
  return typeof result.project_dir === 'string' ? result.project_dir : '';
}
async function browseProjectDir() {
  const input = document.getElementById('wizProjectDir');
  if (!input) return;
  try {
    const path = await chooseOwnerProjectFolder();
    if (path) {
      input.value = path;
      showMsg('wizardMsg', 'Folder selected. Choose Next to use it.', 'success');
    }
  } catch (error) {
    // Keep the previous typed folder and make cancellation recoverable.
    input.focus();
    showMsg('wizardMsg', 'Folder selection canceled or unavailable. Click Browse to try again.', 'warn');
  }
}

function wizardAdvance() {
  const steps = document.querySelectorAll('.wizard-step');
  if (wizardStep < steps.length - 1) {
    steps[wizardStep].classList.remove('active');
    steps[wizardStep].removeAttribute('aria-current');
    steps[wizardStep].classList.add('completed');
    wizardStep++;
    steps[wizardStep].classList.add('active');
    steps[wizardStep].setAttribute('aria-current', 'step');
    renderWizardStep(wizardStep);
  }
}

function wizardNext() {
  if (wizardStep === 1) {
    const field = document.getElementById('wizProjectDir');
    const project = field ? field.value.trim() : '';
    if (!project) { wizardAdvance(); return; }
    // Explicitly save before exporting client configuration.
    gpPostOwner('/api/config', {project_dir: project}).then(result => {
      if (!Array.isArray(result.applied) ||
          !result.applied.includes('project_dir')) {
        throw new Error(result.error || 'Cannot select this project folder.');
      }
      wizardAdvance();
    }).catch(error => {
      showMsg('wizardMsg', error.message || 'Cannot select this project folder.', 'error');
    });
    return;
  }
  if (wizardStep === 2) {
    const transport = document.getElementById('wizTransport')?.value || 'streamable-http';
    const payload = {transport};
    if (transport !== 'stdio') {
      const port = parseInt(document.getElementById('wizPort')?.value || '3334', 10);
      const host = (document.getElementById('wizHost')?.value || '127.0.0.1').trim();
      if (Number.isInteger(port) && port >= 1 && port <= 65535) payload.port = port;
      if (host) payload.host = host;
    }
    gpPostOwner('/api/config', payload).then(() => {
      wizardAdvance();
    }).catch(error => {
      showMsg('wizardMsg', error.message || 'Could not save transport settings.', 'error');
    });
    return;
  }
  wizardAdvance();
}

function wizardPrev() {
  const steps = document.querySelectorAll('.wizard-step');
  if (wizardStep > 0) {
    steps[wizardStep].classList.remove('active');
    steps[wizardStep].removeAttribute('aria-current');
    steps[wizardStep - 1].classList.remove('completed');
    wizardStep--;
    steps[wizardStep].classList.remove('completed');
    steps[wizardStep].classList.add('active');
    steps[wizardStep].setAttribute('aria-current', 'step');
    renderWizardStep(wizardStep);
  }
}

function cancelWizard() { window.location.hash = '#dashboard'; }
function finishWizard() { window.location.hash = '#dashboard'; }

/* ── Server Control ── */
/* User-first guided setup. Local-first, explicit changes, no implied Cloud grants. */
let gpProject = '';
let gpPairingNeedsProject = false;
let gpClientPreview = null;
let gpPairing = '';
let gpPollCount = 0;
let gpPollTimer = null;
let gpConnectorTimer = null;
let gpConnectorEpoch = 0;
let gpConnectorBusy = false;

function gpSay(id, message, state = '') {
  const el = document.getElementById(id);
  if (el.textContent !== message) el.textContent = message;
  el.classList.remove('gp-ok', 'gp-error');
  if (state) el.classList.add('gp-' + state);
}
async function gpFetch(url, options = {}) {
  const response = await fetch(url, {cache: 'no-store', ...options});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'Request failed. Please try again.');
  return data;
}
async function gpPostOwner(url, body = {}) {
  const owner = await gpFetch('/api/owner/session');
  if (!owner.csrf_token) throw new Error('Local owner authorization unavailable.');
  return gpFetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-KiCad-Owner-CSRF': owner.csrf_token},
    body: JSON.stringify(body)
  });
}
function gpOfferRecentProject(path) {
  const input = byId('gpProjectPath');
  if (document.activeElement !== input && !input.value.trim()) {
    input.value = path;
    input.title = path;
  }
  gpSay('gpProjectState', 'Previous project remembered. Choose Use project to open it, or Browse for another.');
}
async function gpLoadProject() {
  gpProject = '';
  try {
    await gpFetch('/api/owner/session');
    const experience = await gpFetch('/api/experience');
    const project = experience.project;
    const path = typeof project?.path === 'string' ? project.path : '';
    if (path && document.activeElement !== byId('gpProjectPath')) {
      byId('gpProjectPath').value = path;
      byId('gpProjectPath').title = path;
    }
    if (path && project.valid === true) {
      gpProject = path;
      if (gpPairingNeedsProject) {
        gpPairingNeedsProject = false;
        gpSay('gpCloudState', 'Cloud access has not been verified in this session. Pair only if needed.');
      }
      gpSay('gpProjectState', 'Selected locally: ' + gpProject + '. Your files stay here.', 'ok');
    } else if (path) {
      gpSay('gpProjectState', 'No KiCad project (.kicad_pro) found in this folder. Choose an existing project.');
    } else if (typeof experience.recent_project === 'string' && experience.recent_project) {
      gpOfferRecentProject(experience.recent_project);
    } else {
      gpSay('gpProjectState', 'Choose a project folder. Cloud is optional.');
    }
  } catch (error) { gpSay('gpProjectState', 'Cannot read local status: ' + error.message, 'error'); }
  await gpRefreshConnector();
}
async function gpChooseProject() {
  const button = byId('gpBrowse');
  button.disabled = true;
  try {
    const path = await chooseOwnerProjectFolder();
    if (path) {
      byId('gpProjectPath').value = path;
      byId('gpProjectPath').title = path;
      gpSay('gpProjectState', 'Folder selected. Choose "Use project" to apply it.');
    }
  } catch (error) {
    gpSay('gpProjectState', 'No folder selected. Click Browse to try again.');
  } finally { button.disabled = false; }
}
async function gpSaveProject() {
  const folder = byId('gpProjectPath').value.trim();
  if (!folder) {
    gpSay('gpProjectState', 'Select a project folder first.', 'error');
    byId('gpProjectPath').focus();
    return;
  }
  const button = byId('gpSaveProject');
  button.disabled = true;
  gpSay('gpProjectState', 'Saving the local project selection...');
  try {
    const result = await gpPostOwner('/api/owner/project/select', {project_dir: folder});
    if (!Array.isArray(result.applied) || !result.applied.includes('project_dir')) {
      throw new Error(result.error || 'The project selection could not be applied.');
    }
    await gpLoadProject();
    if (gpProject && result.recent_project_saved === false) {
      gpSay('gpProjectState', 'Selected locally, but this folder could not be remembered for next time.');
    }
  } catch (error) {
    gpSay('gpProjectState', error.message + ' Your previous project is unchanged.', 'error');
  } finally { button.disabled = false; }
}
async function gpPreviewClient() {
  const client = byId('gpAiClient').value;
  gpClientPreview = null;
  byId('gpAiApply').classList.add('gp-hidden');
  gpSay('gpAiReview', 'Reviewing your AI settings...');
  try {
    await gpFetch('/api/owner/session');
    const data = await gpFetch('/api/owner/client-config/preview/' + encodeURIComponent(client));
    if (data.client !== client || !data.confirmation) throw new Error('Invalid preview.');
    gpClientPreview = {client, confirmation: data.confirmation};
    gpSay('gpAiReview',
      (data.action === 'update_existing' ? 'Update' : 'Add') + ' KiCad MCP Pro in ' +
      data.config_path + '. Preserving ' + data.other_entries +
      ' other MCP entries. Existing files are backed up.' + reviewedClientScope(data));
    byId('gpAiApply').classList.remove('gp-hidden');
  } catch (error) {
    gpSay('gpAiReview', error.message + ' Use advanced setup if this client is not supported.', 'error');
  }
}
async function gpApplyClient() {
  const preview = gpClientPreview;
  if (!preview || preview.client !== byId('gpAiClient').value) return;
  const button = byId('gpAiApply');
  button.disabled = true;
  try {
    const data = await gpPostOwner(
      '/api/owner/client-config/apply/' + encodeURIComponent(preview.client),
      {confirmation: preview.confirmation}
    );
    if (!data.ok) throw new Error(data.error || 'Client settings not saved.');
    gpSay('gpAiReview', 'Settings saved. Open your AI app and verify its actual MCP connection.', 'ok');
  } catch (error) {
    gpSay('gpAiReview', error.message + ' Preview again before retrying.', 'error');
  } finally {
    gpClientPreview = null;
    button.disabled = false;
    button.classList.add('gp-hidden');
  }
}
function gpTrustedCloudPairLink(address) {
  try {
    const parsed = new URL(address);
    return parsed.origin === 'https://kicad-mcp-pro.oaslananka.dev' &&
      parsed.pathname === '/devices/pairing' && !parsed.search &&
      parsed.hash.startsWith('#challenge=') && parsed.hash.includes('&code=');
  } catch (_) { return false; }
}
function gpStopPolling() {
  if (gpPollTimer !== null) clearTimeout(gpPollTimer);
  gpPollTimer = null;
}
async function gpStartPairing() {
  if (gpConnectorBusy || byId('gpCloudPair').disabled) return;
  if (!gpProject) {
    gpPairingNeedsProject = true;
    gpSay('gpCloudState', 'Choose a valid local KiCad project before pairing.', 'error');
    byId('gpProjectPath').focus();
    return;
  }
  if (byId('gpProjectPath').value.trim() !== gpProject) {
    gpPairingNeedsProject = true;
    gpSay('gpCloudState', 'Save the selected local project before pairing.', 'error');
    byId('gpProjectPath').focus();
    return;
  }
  gpPairingNeedsProject = false;
  if (gpPairing) { gpSay('gpCloudState', 'A pairing is already in progress. Check or cancel it.'); return; }
  ++gpConnectorEpoch;
  clearTimeout(gpConnectorTimer);
  const button = byId('gpCloudPair');
  button.disabled = true;
  gpConnectorBusy = true;
  gpSay('gpCloudState', 'Preparing owner-approved Cloud pairing...');
  try {
    const data = await gpPostOwner('/api/cloud/setup/start', {project_path: gpProject});
    if (!data.ok || !data.session_id) {
      throw new Error('Cloud did not return a valid owner approval link.');
    }
    gpPairing = data.session_id;
    gpPollCount = 0;
    byId('gpCheckPair').classList.remove('gp-hidden');
    byId('gpCancelPair').classList.remove('gp-hidden');
    if (gpTrustedCloudPairLink(data.approval_url)) {
      byId('gpApprovalLink').href = data.approval_url;
      byId('gpApprovalLink').classList.remove('gp-hidden');
    }
    gpSay('gpCloudState', 'Preparing secure device authorization. ' +
      'No Cloud project or AI-client grant has been enabled.');
    gpConnectorBusy = false;
    await gpCheckPairing();
  } catch (error) {
    gpSay('gpCloudState', 'Pairing unavailable: ' + error.message +
      '. Local KiCad remains ready.', 'error');
  } finally { gpConnectorBusy = false; }
}
async function gpCheckPairing() {
  gpStopPolling();
  const session = gpPairing;
  if (!session) return;
  try {
    const data = await gpPostOwner('/api/cloud/setup/status', {session_id: session});
    if (gpPairing !== session) return;
    if (gpTrustedCloudPairLink(data.approval_url)) {
      byId('gpApprovalLink').href = data.approval_url;
      byId('gpApprovalLink').classList.remove('gp-hidden');
    }
    if (data.status === 'ready' || data.status === 'project_registered') {
      gpPairing = '';
      byId('gpApprovalLink').classList.add('gp-hidden');
      byId('gpCheckPair').classList.add('gp-hidden');
      byId('gpCancelPair').classList.add('gp-hidden');
      await gpRefreshConnector();
      return;
    }
    if (data.status === 'failed' || data.status === 'cancelled') {
      gpSay('gpCloudState', 'Pairing did not complete. ' +
        (data.error || 'Check Cloud Computers before retrying.'), 'error');
      gpPairing = '';
      byId('gpApprovalLink').classList.add('gp-hidden');
      byId('gpCheckPair').classList.add('gp-hidden');
      byId('gpCancelPair').classList.add('gp-hidden');
      return;
    }
    gpSay('gpCloudState', (data.approval_url ? 'Approve this device in your browser. ' :
      'Preparing the browser approval link. ') + 'Step: ' +
      (data.step || data.status) + '. Your project files remain local.');
    if (++gpPollCount < 90) gpPollTimer = setTimeout(gpCheckPairing, 3000);
    else gpSay('gpCloudState', 'Approval is taking longer than expected. ' +
      'Choose "Check pairing" after approving in your browser.');
  } catch (error) {
    gpSay('gpCloudState', 'Could not check pairing: ' + error.message +
      '. Do not create another device until you check Devices.', 'error');
  }
}
async function gpCancelPairing() {
  gpStopPolling();
  if (!gpPairing) return;
  try {
    await gpPostOwner('/api/cloud/setup/cancel', {session_id: gpPairing});
    gpPairing = '';
    byId('gpApprovalLink').classList.add('gp-hidden');
    byId('gpCheckPair').classList.add('gp-hidden');
    byId('gpCancelPair').classList.add('gp-hidden');
    await gpRefreshConnector();
    gpSay('gpCloudState', 'Pairing paused. Review Cloud Computers if approval was already completed.');
  } catch (error) {
    gpSay('gpCloudState', 'Could not cancel pairing: ' + error.message, 'error');
  }
}
async function gpRefreshConnector() {
  if (gpPairing || gpConnectorBusy) return;
  clearTimeout(gpConnectorTimer);
  const epoch = ++gpConnectorEpoch;
  const pair = byId('gpCloudPair');
  const start = byId('gpEnableConnector');
  const stop = byId('gpDisableConnector');
  let monitor = false;
  try {
    await gpFetch('/api/owner/session');
    const data = await gpFetch('/api/cloud/connector/status');
    if (epoch !== gpConnectorEpoch || gpPairing || gpConnectorBusy) return;
    const registration = data.registration;
    const state = data.state;
    monitor = registration === 'registered' || state === 'external' || data.can_stop === true;
    pair.classList.toggle('gp-hidden', registration !== 'not_registered' || state !== 'off');
    pair.disabled = registration !== 'not_registered' || state !== 'off';
    start.classList.toggle('gp-hidden', data.can_start !== true);
    stop.classList.toggle('gp-hidden', data.can_stop !== true);
    start.textContent = state === 'unavailable' ? 'Retry connection' : 'Enable local Connector';
    start.setAttribute('aria-label', start.textContent);
    const messages = {
      off: 'Device and project registered. Start the local Connector when ready.',
      connecting: 'Connecting to Cloud. Waiting for a verified connection.',
      connected: 'Local Connector connected.',
      unavailable: data.can_stop ? 'Connection needs attention. The Connector may be reconnecting. Stop it before retrying.' : 'Connection needs attention. Retry when ready.',
      external: 'A Connector is already configured or running outside this panel. Use its original controls; no new connection was started.',
      scheduled: 'Windows Connector scheduled (connection unverified). Check its availability in Cloud Computers.'
    };
    let message = messages[state] || 'Connection status unavailable. Check again.';
    if (registration === 'different_project') {
      message = 'A different Cloud project is registered locally. Select that project to connect; existing access is unchanged.';
    } else if (registration === 'needs_attention') {
      message = 'Existing Cloud registration needs attention. Review Cloud Computers before reconnecting; do not pair again.';
    } else if (registration === 'not_registered' && state === 'off') {
      message = 'Cloud access has not been verified in this session. Pair only if needed.';
    } else if (registration === 'registered') {
      message += ' Cloud access is NOT verified until project and AI-client grants are approved in Cloud Projects.';
    }
    gpSay('gpCloudState', message, state === 'connected' && registration === 'registered' ? 'ok' : '');
  } catch (error) {
    if (epoch !== gpConnectorEpoch || gpPairing || gpConnectorBusy) return;
    pair.disabled = true;
    start.classList.add('gp-hidden');
    stop.classList.add('gp-hidden');
    gpSay('gpCloudState', 'Cannot verify local Connector status. Choose Check connection before retrying.', 'error');
  } finally {
    if (monitor && epoch === gpConnectorEpoch && !gpPairing && !gpConnectorBusy) {
      gpConnectorTimer = setTimeout(gpRefreshConnector, 5000);
    }
  }
}
async function gpChangeConnector(action) {
  if (gpConnectorBusy || gpPairing) return;
  if (action === 'enable' && (!gpProject || byId('gpProjectPath').value.trim() !== gpProject)) {
    gpSay('gpCloudState', 'Save the selected local project before connecting.', 'error');
    return;
  }
  ++gpConnectorEpoch;
  clearTimeout(gpConnectorTimer);
  gpConnectorBusy = true;
  const start = byId('gpEnableConnector');
  const stop = byId('gpDisableConnector');
  start.disabled = stop.disabled = true;
  let failure = '';
  try {
    const data = await gpPostOwner('/api/cloud/connector/' + action);
    if (!data.ok) throw new Error(data.error || 'Connector operation was not verified.');
  } catch (error) { failure = error.message; }
  finally {
    gpConnectorBusy = false;
    start.disabled = stop.disabled = false;
    await gpRefreshConnector();
    if (failure) gpSay('gpCloudState', failure, 'error');
  }
}
async function gpEnableConnector() { await gpChangeConnector('enable'); }
byId('gpFocusProject').addEventListener('click', () => {
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  byId('gpProjectPath').scrollIntoView({block: 'center', behavior: reduced ? 'auto' : 'smooth'});
  byId('gpProjectPath').focus();
});
byId('gpBrowse').addEventListener('click', gpChooseProject);
byId('gpSaveProject').addEventListener('click', gpSaveProject);
byId('gpAiClient').addEventListener('change', () => {
  gpClientPreview = null;
  byId('gpAiApply').classList.add('gp-hidden');
  gpSay('gpAiReview', 'Choose Connect to review the selected AI client.');
});
byId('gpAiPreview').addEventListener('click', gpPreviewClient);
byId('gpAiApply').addEventListener('click', gpApplyClient);
byId('gpCloudPair').addEventListener('click', gpStartPairing);
byId('gpCheckPair').addEventListener('click', gpCheckPairing);
byId('gpCancelPair').addEventListener('click', gpCancelPairing);
byId('gpEnableConnector').addEventListener('click', gpEnableConnector);
byId('gpDisableConnector').addEventListener('click', () => gpChangeConnector('disable'));
byId('gpRefreshConnector').addEventListener('click', gpRefreshConnector);
gpLoadProject();

function serverAction(action) {
  const dangerous = action === 'stop' || action === 'restart';
  if (dangerous && !confirm('Server action: ' + action + '. Continue?')) return;
  showMsg('action-msg', 'Sending ' + action + ' request...', 'info');
  gpPostOwner('/api/server/' + action).then(d => {
    const msg = d.message || d.status || (action + ' requested');
    showMsg('action-msg', msg, d.error ? 'error' : 'info');
    setTimeout(refreshStatus, 1500);
  }).catch(err => {
    console.error('serverAction error:', err);
    showMsg('action-msg', 'Action failed: ' + err.message, 'error');
  });
}

function confirmRestart() {
  if (confirm('Are you sure you want to restart the server?')) {
    showMsg('action-msg', 'Restart initiated...', 'info');
    gpPostOwner('/api/server/restart').then(d => {
      showMsg('action-msg', d.message || d.status || 'Restart initiated...', 'info');
      setTimeout(refreshStatus, 3000);
    }).catch(err => {
      console.error('confirmRestart error:', err);
      showMsg('action-msg', 'Restart failed: ' + err.message, 'error');
    });
  }
}

/* ── Helpers ── */
function byId(id) { return document.getElementById(id); }
function setText(id, val) { const e = byId(id); if (e) e.textContent = val; }
function setField(id, val) { const e = byId(id); if (e) e.value = val; }
function esc(s) {
  const d = document.createElement('div'); d.textContent = String(s); return d.innerHTML;
}
function doc(tag, cls) {
  const e = document.createElement(tag); if (cls) e.className = cls; return e;
}
function showMsg(containerId, text, type) {
  const el = byId(containerId);
  if (!el) return;
  el.innerHTML = '<div class="msg ' + (type || 'info') + '" role="status" aria-live="polite">' + esc(text) + '</div>';
}

/* ── Init ── */
refreshStatus();
statusInterval = setInterval(() => { if (!document.hidden) refreshStatus(); }, 5000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshStatus(); });
connectSSE();
</script>
<script>
(function () {
  var root = document.documentElement;
  function sync() {
    var cur = root.getAttribute("data-theme") || "dark";
    document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-theme-choice") === cur ? "true" : "false");
    });
  }
  document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
    b.addEventListener("click", function () {
      var v = b.getAttribute("data-theme-choice");
      root.setAttribute("data-theme", v);
      try { localStorage.setItem("kmcp-theme", v); } catch (e) {}
      sync();
    });
  });
  sync();
})();
</script>
</body>
</html>"""

# Replace version template on import (derived from the package version, not hardcoded)
DASHBOARD_HTML = DASHBOARD_HTML.replace("{{version}}", __version__)
