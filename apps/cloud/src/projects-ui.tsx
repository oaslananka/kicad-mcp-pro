import type {ReactNode} from "react";
import {renderPage} from "./ui-shell.js";
import {Icon,type IconName} from "./ui-icons.js";
import {AppSetup,ComputerSetup} from "./connect-ui.js";
import {PolicyNotice} from "./policy-notice.js";
import {activeDevices,clientLabel,deviceState,workspaceView,
  type Device,type Project,type WorkspaceOptions,type WorkspaceView} from "./workspace-view.js";

const NATIVE_DIAGNOSTICS=[{id:"run_drc",label:"Board rule check totals"}] as const;
type Step="computer"|"disabled"|"reconnecting"|"offline"|"project"|"app"|"access"|"ready";

function joined(names:ReadonlyArray<string>):string{
  if(names.length<=2)return names.join(" and ");
  return names.slice(0,2).join(", ")+" and "+(names.length-2)+" more";
}
function hasAccess(view:WorkspaceView,project:Project):boolean{
  return view.savedGrants.some(grant=>grant.projectId===project.id&&view.clients.includes(grant.clientId));
}
/** The first thing that still stands between the person and a working AI app. */
export function nextStep(view:WorkspaceView):Step{
  const devices=activeDevices(view.devices);
  if(devices.length===0)return view.devices.some(device=>!device.revoked)?"disabled":"computer";
  const reachable=devices.some(device=>device.connectionState!=="disconnected");
  if(!reachable)return view.reconnecting?"reconnecting":"offline";
  if(view.projects.length===0)return "project";
  if(view.clients.length===0)return "app";
  return view.projects.some(project=>hasAccess(view,project))?"ready":"access";
}

function computerSummary(view:WorkspaceView):string{
  const devices=activeDevices(view.devices);
  if(devices.length===0)return view.devices.some(device=>!device.revoked)?"Turned off in Cloud":"Not connected yet";
  const online=devices.filter(device=>device.connectionState==="connected");
  if(online.length>0)return joined(online.map(device=>device.alias))+" online";
  if(view.reconnecting)return "Reconnecting\u2026";
  const [first]=devices;
  if(devices.length>1)return devices.length+" computers, none online";
  return first.alias+(first.connectionState?" is offline":": status unknown");
}
function projectSummary(count:number):string{
  if(count===0)return "None added yet";
  return count===1?"1 project":count+" projects";
}

/** The path a request takes, drawn as one trace. It is also the setup checklist. */
function SignalPath({view,step}:Readonly<{view:WorkspaceView;step:Step}>){
  const computerWaits=["computer","disabled","reconnecting","offline"].includes(step);
  const apps=view.clients.map(client=>clientLabel(client,view.clientNames));
  const nodes:ReadonlyArray<Readonly<{id:string;title:string;text:string;icon:IconName;done:boolean;active:boolean}>>=[
    {id:"computer",title:"Your computer",text:computerSummary(view),icon:"devices",
      done:!computerWaits,active:computerWaits},
    {id:"project",title:"KiCad projects",text:projectSummary(view.projects.length),icon:"cpu",
      done:view.projects.length>0,active:step==="project"},
    {id:"app",title:"AI app",text:apps.length?joined(apps):"Not connected yet",icon:"spark",
      done:step==="ready",active:step==="app"||step==="access"}
  ];
  return <ol className="path" aria-label="Connection status" data-next-step={step}>
    {nodes.map(node=><li key={node.id} className={node.active?"path-node active":"path-node"} data-done={node.done}>
      <span className="path-pad"><Icon name={node.icon} size={18}/></span>
      <span className="path-text"><strong>{node.title}</strong><small>{node.text}</small></span>
    </li>)}
  </ol>;
}

function AddProject({view,primary}:Readonly<{view:WorkspaceView;primary:boolean}>){
  const ready=activeDevices(view.devices).filter(device=>device.browseCsrf);
  const button=(device:Device,label:string,className:string)=>
    <form action="/devices/projects/browse" method="post" className="device-native-browse-form" key={device.id}
      data-busy={"Choose the folder on "+device.alias+"\u2026"}>
      <input type="hidden" name="device_id" value={device.id}/>
      <input type="hidden" name="csrf" value={device.browseCsrf}/>
      <button className={className} type="submit">{label}</button>
    </form>;
  const look=primary?"button primary":"button secondary";
  if(ready.length===0)return null;
  if(ready.length===1)return button(ready[0],"Add project",look);
  return <details className="menu"><summary className={look}>Add project</summary>
    <div className="menu-panel"><p className="hint">On which computer?</p>
      {ready.map(device=>button(device,device.alias,"menu-item"))}</div></details>;
}

function SetupCard({title,children,id}:Readonly<{title:string;children:ReactNode;id?:string}>){
  return <section className="card setup" id={id} aria-labelledby="setup-title">
    <h2 id="setup-title">{title}</h2>{children}</section>;
}
function needsUpdate(view:WorkspaceView):boolean{
  return view.devices.some(device=>device.browseNeedsUpgrade);
}
function NextStepCard({view,step}:Readonly<{view:WorkspaceView;step:Step}>){
  switch(step){
    case "computer":return view.enrollmentAvailable?<SetupCard title="Connect the computer where you use KiCad" id="connect-computer">
      <ComputerSetup/></SetupCard>:<p className="output-notice">New computers cannot be connected right now.</p>;
    case "disabled":return <SetupCard title="Your computer is turned off in Cloud">
      <p>AI apps cannot reach it. Turn it on to use your projects again.</p>
      <a className="button primary" href="/devices">Open Computers</a></SetupCard>;
    case "reconnecting":return <p className="output-notice">Your computer is loading the new project.
      This takes a few seconds, and the page continues by itself.</p>;
    case "offline":return <SetupCard title="Your computer is offline">
      <p>Open <strong>KiCad MCP Pro</strong> on it from the Start menu. Your projects and permissions are kept.</p>
      <a className="text-link" href="/devices">Other ways to start it</a></SetupCard>;
    case "project":return <SetupCard title="Add your first KiCad project">
      <p>A folder window opens on your computer. Pick the folder that contains your <code>.kicad_pro</code> file.
        Nothing else on the computer is shared.</p>
      {needsUpdate(view)?<p>Update KiCad MCP Pro on this computer first, then start it again.
        {" "}<a className="text-link" href="/download/windows">Download the latest version</a></p>:null}
      <AddProject view={view} primary={true}/></SetupCard>;
    case "app":return <SetupCard title="Connect your AI app"><AppSetup endpoint={view.endpoint}/></SetupCard>;
    case "access":return <p className="output-notice">Choose what your AI app can do with each project below.</p>;
    case "ready":return null;
  }
}

const MODES=[["off","Off"],["readonly","Read"],["write","Edit"]] as const;
function accessHint(connected:boolean,project:Project,writeConsent:boolean,view:WorkspaceView):ReactNode{
  if(!connected)return "Not connected any more";
  if(!project.enabled)return "This project is turned off";
  if(!view.nativeWriteAvailable)return null;
  if(writeConsent)return null;
  return <>Can only read. <a href="/connections">Allow editing</a></>;
}
function AppAccess({project,client,view}:Readonly<{project:Project;client:string;view:WorkspaceView}>){
  const grant=view.savedGrants.find(item=>item.projectId===project.id&&item.clientId===client);
  const connected=view.clients.includes(client);
  const writeConsent=view.writeClients.includes(client);
  const canRead=project.enabled&&connected;
  const allowed={off:Boolean(grant),readonly:canRead,write:canRead&&writeConsent&&view.nativeWriteAvailable};
  const current=grant?.maxMode??"off";
  const name=clientLabel(client,view.clientNames);
  const hint=accessHint(connected,project,writeConsent,view);
  return <li className="access-row">
    <span className="access-app">{name}{hint?<small>{hint}</small>:null}</span>
    <form method="post" action="/devices/projects/grant" className="project-access-choice segmented"
      aria-label={name+" access to "+project.alias}>
      <input type="hidden" name="project_id" value={project.id}/>
      <input type="hidden" name="client_id" value={client}/>
      <input type="hidden" name="csrf" value={project.grantCsrf}/>
      {MODES.map(([mode,label])=><button type="submit" key={mode} name="access" value={mode}
        aria-pressed={current===mode} disabled={current===mode||!allowed[mode]}>{label}</button>)}
    </form>
  </li>;
}
function ProjectAccess({project,view}:Readonly<{project:Project;view:WorkspaceView}>){
  const granted=view.savedGrants.filter(grant=>grant.projectId===project.id).map(grant=>grant.clientId);
  const apps=[...new Set([...view.clients,...granted])];
  if(!project.grantCsrf||apps.length===0)return null;
  return <ul className="access-list" aria-label={"AI app access to "+project.alias}>
    {apps.map(client=><AppAccess key={client} project={project} client={client} view={view}/>)}</ul>;
}

function PauseControl({project}:Readonly<{project:Project}>){
  if(!project.enabled||!project.managedCsrf)return null;
  const on=!project.paused;
  return <form method="post" action="/devices/projects/managed" className="option">
    <input type="hidden" name="project_id" value={project.id}/>
    <input type="hidden" name="device_id" value={project.deviceId}/>
    <input type="hidden" name="enabled" value={on?"false":"true"}/>
    <input type="hidden" name="csrf" value={project.managedCsrf}/>
    <span><strong>{on?"Shared with your AI apps":"Paused for all AI apps"}</strong>
      <small>Pausing keeps the permissions you chose.</small></span>
    <button className="button secondary" type="submit">{on?"Pause":"Resume"}</button>
  </form>;
}
function DiagnosticControls({project}:Readonly<{project:Project}>){
  if(!project.enabled||!project.managedEnabled||!project.nativeCsrf)return null;
  return <>{NATIVE_DIAGNOSTICS.map(item=>{
    const on=project.nativeEnabled?.includes(item.id)===true;
    return <form action="/devices/projects/native" method="post" className="option" key={item.id}>
      <input type="hidden" name="project_id" value={project.id}/>
      <input type="hidden" name="device_id" value={project.deviceId}/>
      <input type="hidden" name="operation" value={item.id}/>
      <input type="hidden" name="enabled" value={on?"false":"true"}/>
      <input type="hidden" name="csrf" value={project.nativeCsrf}/>
      <span><strong>{item.label}</strong><small>Lets apps that can read ask KiCad for the number of rule errors.</small></span>
      <button className="button secondary" type="submit">{on?"Turn off":"Turn on"}</button>
    </form>;
  })}</>;
}
function RenameControl({project}:Readonly<{project:Project}>){
  if(!project.renameCsrf)return null;
  return <form action="/devices/projects/rename" method="post" className="rename-form">
    <input type="hidden" name="project_id" value={project.id}/>
    <input type="hidden" name="csrf" value={project.renameCsrf}/>
    <label htmlFor={"alias-"+project.id}>Name in Cloud</label>
    <div className="field-row"><input id={"alias-"+project.id} name="alias" required={true} maxLength={64}
      autoComplete="off" defaultValue={project.alias}/>
      <button className="button secondary" type="submit">Save name</button></div>
  </form>;
}
function RemoveControl({project}:Readonly<{project:Project}>){
  if(!project.deleteCsrf)return null;
  return <form action="/devices/projects/delete" method="post" className="option">
    <input type="hidden" name="project_id" value={project.id}/>
    <input type="hidden" name="csrf" value={project.deleteCsrf}/>
    <span><strong>Remove from Cloud</strong>
      <small>AI apps lose access. The KiCad files on your computer are not deleted.</small></span>
    <button className="button danger" type="submit">Remove</button>
  </form>;
}
function ProjectOptions({project}:Readonly<{project:Project}>){
  const id="project-options-"+project.id;
  return <>
    <button type="button" className="icon-button" data-open-project-dialog={id}
      aria-label={"Options for "+project.alias}><Icon name="more" size={18}/></button>
    <dialog className="project-action-dialog" id={id} aria-labelledby={id+"-title"}>
      <div className="dialog-head"><h2 id={id+"-title"}>{project.alias}</h2>
        <button type="button" className="icon-button" data-close-project-dialog={true} aria-label="Close"><Icon name="close" size={18}/></button></div>
      <RenameControl project={project}/>
      <PauseControl project={project}/>
      <DiagnosticControls project={project}/>
      <RemoveControl project={project}/>
    </dialog>
  </>;
}
function ProjectRow({project,view}:Readonly<{project:Project;view:WorkspaceView}>){
  const device=view.devices.find(item=>item.id===project.deviceId);
  const seen=deviceState(device);
  const state=view.reconnecting&&seen.id==="offline"?{id:"unknown",label:"Reconnecting\u2026"}:seen;
  const paused=!project.enabled||project.paused;
  return <li className="project" id={"project-"+project.id} data-computer={state.id}>
    <div className="project-head">
      <div><h3>{project.alias}</h3>
        <p className="project-meta"><span className={"dot "+state.id} aria-hidden="true"/>
          {device?.alias??"Computer removed"} · {state.label}{paused?<span className="tag">Paused</span>:null}</p>
        {view.sandboxMode&&project.localPath?<code className="project-path">{project.localPath}</code>:null}</div>
      <ProjectOptions project={project}/>
    </div>
    <ProjectAccess project={project} view={view}/>
  </li>;
}

export function renderProjectsPage(devices:ReadonlyArray<Device>,notice?:string,enrollmentAvailable=true,
  options:WorkspaceOptions={}):string{
  const view=workspaceView(devices,enrollmentAvailable,options);
  const summary="Choose what each AI app can do with your KiCad projects.";
  // Existing projects stay reachable, so that access can always be taken away.
  if(!enrollmentAvailable&&devices.length===0&&view.projects.length===0)return renderPage({title:"Projects",kind:"projects",userEmail:options.userEmail,summary,
    children:<section className="card"><h2>Projects are not available right now</h2>
      <p>{notice??"Connecting computers is turned off on this server. Your local KiCad projects are not affected."}</p></section>});
  const step=nextStep(view);
  return renderPage({title:"Projects",kind:"projects",userEmail:options.userEmail,summary,
    actions:view.projects.length>0?<AddProject view={view} primary={step==="ready"}/>:null,
    children:<div className="stack">
      {notice?<output className="output-notice">{notice}</output>:null}
      {view.sandboxMode?<output className="output-notice">Local development workspace on this computer only.</output>:<PolicyNotice/>}
      <SignalPath view={view} step={step}/>
      <NextStepCard view={view} step={step}/>
      {view.projects.length>0?<section aria-labelledby="project-list">
        <h2 id="project-list" className="visually-hidden">Your projects</h2>
        <ul className="project-list">{view.projects.map(project=><ProjectRow key={project.id} project={project} view={view}/>)}</ul>
        {view.clients.length>0?<p className="hint">Your computer saves a backup before every edit. Your AI app may also ask you before it uses a tool;
          you decide that in the app's own settings.</p>:null}
      </section>:null}
      <script src="/assets/pairing-login-continuation.js" defer={true}/>
      <script src="/assets/device-projects.js" defer={true}/>
      <script src="/assets/copy-value.js" defer={true}/>
    </div>});
}
