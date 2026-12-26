import {renderPage} from "./ui-shell.js";
import {Icon,type IconName} from "./ui-icons.js";
export type ConsentProject=Readonly<{id:string;alias:string;enabled:boolean;
  selected:"off"|"readonly"|"write"}>;
export type ConsentView=
  | {kind:"notice";message:string}
  | {kind:"handoff";returnTo:string}
  | {kind:"unsaved";returnTo:string}
  | {kind:"approve";clientName:string;scopes:string[];claims?:string;query:string;csrf:string;
     /** Verified callback origin from the signed OAuth request, shown so the owner knows where they return. */
     returnTo?:string;
     /** Absent when this request cannot use projects; empty when the owner has none yet. */
     projects?:ConsentProject[];canEdit?:boolean};
type ScopeInfo=Readonly<{title:string;detail:string;icon:IconName;elevated?:boolean}>;
// A Map avoids prototype keys ("constructor", "__proto__") ever resolving to a value.
const scopeDetails=new Map<string,ScopeInfo>([
  ["openid",{title:"Know which account is yours",detail:"It gets an ID for your account.",icon:"key"}],
  ["profile",{title:"See your name and email address",detail:"It gets your basic profile.",icon:"overview"}],
  ["offline_access",{title:"Stay connected",detail:"You do not have to sign in every time.",icon:"activity"}],
  ["projects:read",{title:"Read projects",detail:"Only the projects you set to Read or Edit.",icon:"projects"}],
  ["projects:write",{title:"Edit projects",detail:"Only the projects you set to Edit.",icon:"warning",elevated:true}]
]);
const unknownScope:ScopeInfo={title:"Additional permission",
  detail:"Ask the app's provider why it needs this.",icon:"shield"};
function returnHost(returnTo?:string):string|null{
  if(!returnTo)return null;
  try{
    const url=new URL(returnTo);
    return url.protocol==="https:"||url.protocol==="http:"?url.host:null;
  }catch{return null;}
}
const accessModes=[["off","Off"],["readonly","Read"],["write","Edit"]] as const;
function ProjectAccess({projects,canEdit}:Readonly<{projects:ConsentProject[];canEdit:boolean}>){
  if(projects.length===0)return <p className="consent-empty">You have no projects in Cloud yet. When you add one,
    you choose there what this app can do with it.</p>;
  return <>
    <h2>What can it do with your projects?</h2>
    <ul className="access-list">{projects.map(project=><li className="access-row consent-project" key={project.id}>
      <span className="access-app" id={"project-"+project.id}>{project.alias}
        {project.enabled?null:<small>Turned off in Projects</small>}</span>
      {project.enabled?<span className="segmented" role="radiogroup" aria-labelledby={"project-"+project.id}>{accessModes.map(([mode,label])=>
        <label key={mode}><input type="radio" name={"project:"+project.id} value={mode}
          defaultChecked={project.selected===mode} disabled={mode==="write"&&!canEdit}/><span>{label}</span></label>)}</span>:null}
    </li>)}</ul>
    <p className="hint"><strong>Read</strong> lets it look at the schematic and board. <strong>Edit</strong> also lets it change the KiCad files;
      your computer saves a backup before every edit.</p>
    {canEdit?null:<p className="hint">Edit is not available, because this app asked only to read.</p>}
  </>;
}
function ScopeList({scopes,claims}:Readonly<{scopes:string[];claims?:string}>){
  return <details className="disclosure"><summary>Everything this app asks for</summary>
    <ul className="scope-list">{Array.from(new Set(scopes)).map(scope=>{
      const info=scopeDetails.get(scope)??unknownScope;
      return <li key={scope} className={info.elevated?"consent-perm elevated":"consent-perm"}>
        <Icon name={info.icon} size={18}/>
        <div><strong>{info.title}</strong><p>{info.detail}</p></div>
        <code>{scope}</code>
      </li>;
    })}</ul>
    {claims?<p className="hint">Additional claims: {claims}</p>:null}
  </details>;
}
function accountSentence(scopes:string[]):string{
  return scopes.includes("profile")?"It can also see your name and email address.":"It can also recognize your account.";
}
export function renderConsentPage(view:ConsentView):string {
  if(view.kind==="handoff")return renderPage({title:"Returning to the app",kind:"notice",
    refresh:view.returnTo,children:<section className="card consent-card consent-notice">
      <div className="notice-icon"><Icon name="check" size={22}/></div>
      <h2>Your choice was recorded</h2>
      <p>Taking you back to the app. If nothing happens, continue below.</p>
      <a href={view.returnTo} className="text-link">Continue to the app <Icon name="arrow" size={15}/></a></section>});
  if(view.kind==="unsaved")return renderPage({title:"App connected",kind:"notice",
    children:<section className="card consent-card consent-notice">
      <div className="notice-icon"><Icon name="warning" size={22}/></div>
      <h2>Some project permissions could not be saved</h2>
      <p>The app is connected, but the permissions could not be saved for every project you chose.
        Check them in <a href="/projects">Projects</a>.</p>
      <a href={view.returnTo} className="text-link">Continue to the app <Icon name="arrow" size={15}/></a></section>});
  if(view.kind==="notice")return renderPage({title:"Authorization unavailable",kind:"notice",
    children:<section className="card consent-card consent-notice">
      <div className="notice-icon"><Icon name="warning" size={22}/></div>
      <h2>This request could not be verified</h2>
      <p>{view.message}</p><a href="/" className="text-link">Back to overview <Icon name="arrow" size={15}/></a></section>});
  const host=returnHost(view.returnTo);
  const initial=Array.from(view.clientName.trim())[0]??"?";
  const asksToEdit=view.scopes.includes("projects:write");
  return renderPage({title:"Connect "+view.clientName+"?",kind:"consent",
    children:<section className="card consent-card" aria-label="Connection request">
      <div className="consent-hero" aria-hidden="true">
        <span className="consent-app-tile">{initial}</span>
        <span className="consent-trace"/>
        <img src="/assets/icon-64.png" srcSet="/assets/icon-64.png 1x, /assets/icon-192.png 2x" alt="" width={48} height={48}/>
      </div>
      <p className="consent-lede"><strong>{view.clientName}</strong> wants to {asksToEdit?"read and edit":"read"} KiCad projects that you choose.
        {" "}{accountSentence(view.scopes)}</p>
      <form action="/consent" method="post">
        <input type="hidden" name="oauth_query" value={view.query}/><input type="hidden" name="csrf" value={view.csrf}/>
        {view.projects?<ProjectAccess projects={view.projects} canEdit={view.canEdit===true}/>:
          <p className="hint">This does not share any project. You choose projects separately.</p>}
        <div className="form-actions">
          <button className="button secondary" name="decision" value="deny" type="submit">Deny</button>
          <button className="button primary" name="decision" value="approve" type="submit">Connect</button>
        </div>
      </form>
      {host?<p className="consent-return"><Icon name="lock" size={15}/> <span>Then you return to <strong>{host}</strong>. Continue only if you started this.</span></p>:null}
      <ScopeList scopes={view.scopes} claims={view.claims}/>
      <p className="hint">You can remove the app at any time under <a href="/connections">AI apps</a>.</p>
    </section>});
}
