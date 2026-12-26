import {renderPage} from "./ui-shell.js";
import {AppSetup} from "./connect-ui.js";
import {Icon} from "./ui-icons.js";

export type DisplayConnection={id:string;name:string;scopes:string[];clientId:string;csrf:string};

const scopeText:ReadonlyMap<string,string>=new Map([
  ["openid","Know which account is yours"],
  ["profile","See your name and email address"],
  ["offline_access","Stay connected without a new sign-in"],
  ["projects:read","Read the projects you choose"],
  ["projects:write","Edit the projects you choose"]
]);

function ConnectedApp({app,readOnlyHint}:Readonly<{app:DisplayConnection;readOnlyHint:string}>){
  const canEdit=app.scopes.includes("projects:write");
  return <li className="app-row">
    <span className="app-tile" aria-hidden="true">{Array.from(app.name.trim())[0]??"?"}</span>
    <div className="app-text"><h3>{app.name}</h3>
      <p>{canEdit?"Can read and edit the projects you choose.":readOnlyHint}</p>
      <details className="disclosure"><summary>Permissions</summary>
        <ul className="plain-list" aria-label={"Permissions for "+app.name}>
          {app.scopes.map(scope=><li key={scope} title={scope}>{scopeText.get(scope)??scope}</li>)}</ul></details></div>
    <details className="menu"><summary className="button quiet">Remove</summary>
      <div className="menu-panel"><p>Remove {app.name}? It loses access to all your projects at once.</p>
        <form method="post" action="/connections/revoke">
          <input type="hidden" name="id" value={app.id}/>
          <input type="hidden" name="client_id" value={app.clientId}/>
          <input type="hidden" name="csrf" value={app.csrf}/>
          <button className="button danger" type="submit">Remove access</button>
        </form></div></details>
  </li>;
}

export function renderConnectionsPage(connections:DisplayConnection[],notice?:string,publicOrigin?:string,
  editingAvailable=false,userEmail?:string):string{
  const endpoint=publicOrigin?new URL("/mcp",publicOrigin):null;
  const publicEndpoint=endpoint?.protocol==="https:"?endpoint.href:null;
  // An app keeps the permissions it approved; only a new authorization adds editing.
  const readOnlyHint=editingAvailable
    ?"This app can only read. To allow editing, remove it here, add it again in your AI app and approve editing."
    :"This app can only read. Editing is not enabled on this server.";
  const setup=<><AppSetup endpoint={publicEndpoint}/>
    <p className="hint">Your computer has to be online while the app works.</p></>;
  return renderPage({title:"AI apps",kind:"connections",userEmail,
    summary:"The AI apps that can ask for your KiCad projects.",
    children:<div className="stack">
      {notice?<output className="output-notice">{notice}</output>:null}
      {connections.length>0?<section aria-labelledby="connected-clients">
        <h2 id="connected-clients" className="visually-hidden">Connected apps</h2>
        <ul className="app-list">{connections.map(app=><ConnectedApp key={app.id} app={app} readOnlyHint={readOnlyHint}/>)}</ul>
        <p className="hint">You choose what each app can do with each project under <a href="/projects">Projects</a>.</p>
      </section>:null}
      {publicOrigin&&connections.length===0?<section className="card setup" id="mcp-setup" aria-labelledby="mcp-setup-title">
        <h2 id="mcp-setup-title">Connect your first AI app</h2>{setup}</section>:null}
      {publicOrigin&&connections.length>0?<details className="card disclosure-card" id="mcp-setup">
        <summary><Icon name="plus" size={17}/> Connect another app</summary>{setup}</details>:null}
      {!publicOrigin&&connections.length===0?<p className="card">No AI apps are connected.</p>:null}
      <script src="/assets/copy-value.js" defer={true}/>
    </div>});
}
