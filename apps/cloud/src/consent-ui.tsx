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
  ["openid",{title:"Identify your account",detail:"The app can confirm which account approved access.",icon:"key"}],
  ["profile",{title:"Basic account profile",detail:"The app can view basic profile information.",icon:"overview"}],
  ["offline_access",{title:"Stay connected",detail:"The app can request refreshed access without a new sign-in each time.",icon:"activity"}],
  ["projects:read",{title:"Read approved projects",detail:"The app can list only projects you grant access to separately.",icon:"projects"}],
  ["projects:write",{title:"Edit approved projects",detail:"The app can request changes only to projects where you choose editing. This does not grant access to other projects.",icon:"warning",elevated:true}]
]);
const unknownScope:ScopeInfo={title:"Additional permission",
  detail:"Review this requested permission with the app provider.",icon:"shield"};
function returnHost(returnTo?:string):string|null{
  if(!returnTo)return null;
  try{
    const url=new URL(returnTo);
    return url.protocol==="https:"||url.protocol==="http:"?url.host:null;
  }catch{return null;}
}
const accessModes=[["off","Off"],["readonly","Read"],["write","Edit"]] as const;
function ProjectAccess({projects,canEdit}:Readonly<{projects:ConsentProject[];canEdit:boolean}>){
  if(projects.length===0)return <p className="consent-empty">You have not added a project yet.
    {" "}<a href="/devices">Add one in Devices</a>, then choose what this app can do in AI connections.</p>;
  return <>
    <p className="consent-section-title">Projects this app can use</p>
    <p className="field-help">Read lets the app look at a project. Edit also lets it change the KiCad files,
      and your computer backs them up before each change.</p>
    {projects.map(project=>project.enabled?
      <div key={project.id} className="consent-project" role="radiogroup" aria-labelledby={"project-"+project.id}>
        <strong id={"project-"+project.id}>{project.alias}</strong>
        <span className="access-options">{accessModes.map(([mode,label])=>
          <label key={mode}><input type="radio" name={"project:"+project.id} value={mode}
            defaultChecked={project.selected===mode} disabled={mode==="write"&&!canEdit}/> {label}</label>)}
        </span>
      </div>:
      <div key={project.id} className="consent-project"><strong>{project.alias}</strong>
        <span className="field-help">Turned off. Turn it on in <a href="/devices">Devices</a> to share it.</span></div>)}
    {canEdit?null:<p className="field-help">Edit is unavailable: this app asked only to read.
      Reconnect it and request edit access to change that.</p>}
  </>;
}
export function renderConsentPage(view:ConsentView):string {
  if(view.kind==="handoff")return renderPage({title:"Returning to the app",kind:"notice",
    eyebrow:"Connection request",refresh:view.returnTo,children:<section className="card detail-card consent-card consent-notice">
      <div className="notice-icon"><Icon name="check" size={22}/></div>
      <h2>Your choice was recorded</h2>
      <p>Taking you back to the app. If nothing happens, continue below.</p>
      <a href={view.returnTo} className="mini-link">Continue to the app <Icon name="arrow" size={15}/></a></section>});
  if(view.kind==="unsaved")return renderPage({title:"App connected",kind:"notice",
    eyebrow:"Connection request",children:<section className="card detail-card consent-card consent-notice">
      <div className="notice-icon"><Icon name="warning" size={22}/></div>
      <h2>Some project permissions could not be saved</h2>
      <p>The app is connected, but the permissions could not be saved for every project you chose.
        Check them in <a href="/connections">AI connections</a>.</p>
      <a href={view.returnTo} className="mini-link">Continue to the app <Icon name="arrow" size={15}/></a></section>});
  if(view.kind==="notice")return renderPage({title:"Authorization unavailable",kind:"notice",
    eyebrow:"Connection request",children:<section className="card detail-card consent-card consent-notice">
      <div className="notice-icon"><Icon name="warning" size={22}/></div>
      <h2>This request could not be verified</h2>
      <p>{view.message}</p><a href="/" className="mini-link">Back to overview <Icon name="arrow" size={15}/></a></section>});
  const host=returnHost(view.returnTo);
  const initial=Array.from(view.clientName.trim())[0]??"?";
  return renderPage({title:"Review app access",kind:"consent",eyebrow:"Connection request",
    summary:"Check the app and permissions before deciding. No access is granted until you approve.",
    children:<section className="card detail-card consent-card" aria-labelledby="consent-app">
      <div className="consent-hero" aria-hidden="true">
        <span className="consent-app-tile">{initial}</span>
        <span className="consent-bridge"><i/><i/><i/></span>
        <img className="consent-brand-tile" src="/assets/icon-64.png" srcSet="/assets/icon-64.png 1x, /assets/icon-192.png 2x" alt="" width={52} height={52}/>
      </div>
      <div className="card-kicker consent-kicker"><Icon name="shield" size={15}/> APPLICATION REQUESTING ACCESS</div>
      <h2 id="consent-app">{view.clientName}</h2>
      <p className="consent-lede">wants to connect to your KiCad MCP Cloud account.</p>
      {host?<p className="consent-return"><Icon name="lock" size={14}/>
        <span>After you decide, you return to <strong>{host}</strong></span></p>:null}
      <p className="consent-section-title">This app is requesting permission to</p>
      <ul className="scope-list consent-perms">{Array.from(new Set(view.scopes)).map(scope=>{
        const info=scopeDetails.get(scope)??unknownScope;
        return <li key={scope} className={info.elevated?"consent-perm elevated":"consent-perm"}>
          <span className="consent-perm-icon"><Icon name={info.icon} size={19}/></span>
          <div><strong>{info.title}</strong><p>{info.detail}</p></div>
          <code>{scope}</code>
        </li>;
      })}</ul>
      {view.claims?<p className="field-help">Additional claims requested: {view.claims}</p>:null}
      <form action="/consent" method="post">
        <input type="hidden" name="oauth_query" value={view.query}/><input type="hidden" name="csrf" value={view.csrf}/>
        {view.projects?<ProjectAccess projects={view.projects} canEdit={view.canEdit===true}/>:null}
        <div className="security-note consent-assurance"><Icon name="lock" size={17}/>
          <span>{view.projects?.length?"Only projects you set to Read or Edit are shared with this app.":
            "Approving account access does not automatically grant access to your KiCad projects. Project grants are separate."}
            {" "}You can remove this connection at any time in <a href="/connections">AI connections</a>.</span></div>
        <div className="form-actions">
          <button className="button reject" name="decision" value="deny" type="submit">Deny</button>
          <button className="button primary" name="decision" value="approve" type="submit">Approve access <Icon name="arrow" size={16}/></button>
        </div>
      </form>
    </section>});
}
