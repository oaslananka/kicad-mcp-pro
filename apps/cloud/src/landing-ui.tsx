import {Icon} from "./ui-icons.js";
import {docsUrl,renderPage} from "./ui-shell.js";

// People who do not need Cloud run the same Python server on their own computer.
const httpGuideUrl=docsUrl+"installation/";
const localHttpCommand="uvx kicad-mcp-pro --transport streamable-http --host 127.0.0.1 --port 3334";
const requests=[
  ["Review","What is wrong in this schematic?"],
  ["Check","Does my board pass the design rules?"],
  ["Find","Which parts have no footprint?"],
  ["Edit","Change R4 to 22k and update the board."]
] as const;
const setupSteps=[
  ["Connect your computer","Install the small Windows app, or run one command on macOS and Linux. It works next to KiCad."],
  ["Add a project","Pick the folder of a KiCad project. Nothing else on your computer is shared."],
  ["Add it to your AI app","Paste one address into Claude, ChatGPT or another app, then choose Read or Edit."]
] as const;

/** A feedback divider in KiCad's drawing style: the edit the example sentence asks for. */
function EditExample(){
  return <figure className="example">
    <figcaption>“Change R4 to 22k.”</figcaption>
    <svg viewBox="0 0 320 250" role="img" aria-label="Schematic of a voltage divider. The value of R4 changes from 10k to 22k.">
      <g className="sch-wire">
        <path d="M110 30v30M110 100v50M110 190v24M110 125h96"/>
        <circle className="sch-dot" cx="110" cy="125" r="4"/>
      </g>
      <g className="sch-part">
        <rect x="100" y="60" width="20" height="40"/><rect className="changed" x="100" y="150" width="20" height="40"/>
        <path d="M94 214h32M100 221h20M106 228h8M98 30h24"/>
      </g>
      <g className="sch-text">
        <text x="110" y="20" textAnchor="middle">+3V3</text>
        <text x="132" y="76">R3</text><text x="132" y="94">10k</text>
        <text x="132" y="166">R4</text>
        <text x="132" y="186" className="old">10k</text><text x="172" y="186" className="new">22k</text>
        <text x="212" y="130" className="net">FB</text>
      </g>
    </svg>
  </figure>;
}
export function Landing({identityEnabled}:Readonly<{identityEnabled:boolean}>){
  return <>
    <section className="hero" aria-label="KiCad MCP Cloud">
      <div>
        <h1>Ask AI about your KiCad project</h1>
        <p>Claude, ChatGPT and other AI apps can check your schematic, review your board and make the edits you ask for.
          KiCad and your files stay on your computer.</p>
        <div className="action-row">
          {identityEnabled?<a className="button primary large" href="/sign-in">Get started</a>
            :<span className="button large" aria-disabled="true">Sign-in is not available yet</span>}
          <a className="button secondary large" href="#how-it-works">How it works</a>
        </div>
        <p className="hint">You choose the projects, and whether an app may only read or also edit.</p>
      </div>
      <EditExample/>
    </section>
    <section className="requests" aria-label="Things you can ask">
      <dl>{requests.map(([kind,text])=><div key={kind}><dt>{kind}</dt><dd>{text}</dd></div>)}</dl>
    </section>
    <section className="how" aria-labelledby="how-it-works">
      <h2 id="how-it-works">Set up once, in three steps</h2>
      <ol>{setupSteps.map(([title,text])=><li key={title}><h3>{title}</h3><p>{text}</p></li>)}</ol>
    </section>
    <section className="questions" aria-labelledby="questions-title">
      <h2 id="questions-title">Common questions</h2>
      <details><summary>Are my design files uploaded?</summary>
        <p>No. Your computer answers each request. The answer passes through Cloud to your AI app and is not stored here.
          The <a href="/privacy">Privacy Policy</a> has the details.</p></details>
      <details><summary>What if an edit is wrong?</summary>
        <p>Your computer saves a backup before every edit made through Cloud. Choose <strong>Undo last edit</strong> in the app,
          or run <code>kicad-mcp-pro cloud undo</code>.</p></details>
      <details><summary>How do I stop sharing?</summary>
        <p>Set the project to Off, remove the AI app, or pause the app on your computer. Each one works on its own.</p></details>
      <details id="http-setup"><summary>Can I use it without an account?</summary>
        <p>Yes, for AI apps that run on the same computer. Start the server in a terminal:</p>
        <code className="command">{localHttpCommand}</code>
        <p>Then add <code>http://127.0.0.1:3334/mcp</code> to your AI app.
          {" "}<a href={httpGuideUrl} target="_blank" rel="noopener noreferrer">Setup guide</a></p></details>
    </section>
  </>;
}
export function renderLanding(identityEnabled:boolean):string{
  return renderPage({title:"KiCad MCP Cloud",kind:"home",navEnabled:identityEnabled,
    children:<Landing identityEnabled={identityEnabled}/>});
}
