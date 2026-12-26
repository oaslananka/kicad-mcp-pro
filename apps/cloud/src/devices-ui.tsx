import {renderPage} from "./ui-shell.js";
import {Icon} from "./ui-icons.js";
import {ComputerSetup} from "./connect-ui.js";
import {deviceState,workspaceView,type Device,type WorkspaceOptions,type WorkspaceView} from "./workspace-view.js";

export type DevicePageOptions=WorkspaceOptions;

function statusText(device:Device,sandboxMode:boolean):string{
  switch(deviceState(device).id){
    case "online":return "Online";
    case "offline":return sandboxMode?"Offline. Start the local development Connector."
      :"Offline. Open KiCad MCP Pro on this computer to reconnect. Your projects and permissions are kept.";
    case "disabled":return "Disabled";
    case "revoked":return "Disconnected. It cannot use your account.";
    case "unknown":return "Status unknown";
  }
}
function EnableForm({device}:Readonly<{device:Device}>){
  return <form action="/devices/enable" method="post">
    <input type="hidden" name="device_id" value={device.id}/>
    <input type="hidden" name="csrf" value={device.enableCsrf}/>
    <button className="button secondary" type="submit">Enable</button>
  </form>;
}
type ConfirmProps=Readonly<{device:Device;action:string;csrf:string;label:string;question:string;confirm:string}>;
function ConfirmForm({device,action,csrf,label,question,confirm}:ConfirmProps){
  return <details className="menu device-confirm"><summary className="button quiet">{label}</summary>
    <div className="menu-panel"><p>{question}</p>
      <form action={action} method="post">
        <input type="hidden" name="device_id" value={device.id}/>
        <input type="hidden" name="csrf" value={csrf}/>
        <button className="button danger" type="submit">{confirm}</button>
      </form></div></details>;
}
function DeviceActions({device,view}:Readonly<{device:Device;view:WorkspaceView}>){
  if(device.revoked)return device.deleteCsrf?<ConfirmForm device={device} action="/devices/delete" csrf={device.deleteCsrf}
    label="Remove" question={"Remove "+device.alias+" and its project list from Cloud? Files on the computer stay."}
    confirm="Remove computer"/>:null;
  return <>
    {view.enrollmentAvailable&&!device.enabled&&device.enableCsrf?<EnableForm device={device}/>:null}
    <ConfirmForm device={device} action="/devices/revoke" csrf={device.csrf} label="Disconnect"
      question={"Disconnect "+device.alias+"? AI apps lose access to its projects, and you have to connect the computer again to use it."}
      confirm="Disconnect computer"/>
  </>;
}
function DeviceRow({device,view}:Readonly<{device:Device;view:WorkspaceView}>){
  const state=deviceState(device);
  const count=view.projects.filter(project=>project.deviceId===device.id).length;
  return <li className="device">
    <span className={"dot "+state.id} aria-hidden="true"/>
    <div className="device-text"><h3>{device.alias}</h3>
      <p>{statusText(device,view.sandboxMode)}</p>
      {count>0&&!device.revoked?<a className="text-link" href="/projects">{count===1?"1 project":count+" projects"}</a>:null}
      {device.browseNeedsUpgrade?<p className="hint">Update KiCad MCP Pro on this computer to add projects from here.
        {" "}<a className="text-link" href="/download/windows">Download the latest version</a></p>:null}</div>
    <div className="device-actions"><DeviceActions device={device} view={view}/></div>
  </li>;
}
function ConnectComputer({view}:Readonly<{view:WorkspaceView}>){
  if(!view.enrollmentAvailable)return <section className="card">
    <h2>New computers cannot be connected here</h2>
    <p>Connecting computers is turned off on this server. Reinstalling the app does not change that.</p></section>;
  if(view.sandboxMode)return <section className="card" id="connect-computer">
    <h2>Connect a computer</h2><p>Local development only: this server accepts connections from this computer.</p></section>;
  if(view.devices.some(device=>!device.revoked))return <details className="card disclosure-card" id="connect-computer">
    <summary><Icon name="plus" size={17}/> Connect another computer, or install the app again</summary>
    <ComputerSetup/></details>;
  return <section className="card setup" id="connect-computer">
    <h2>Connect the computer where you use KiCad</h2><ComputerSetup/></section>;
}
const SAFE_SUBJECT=/^[A-Za-z0-9_.:@-]{1,256}$/;
const UUID=/^[0-9a-f-]{36}$/i;
/** Only for people who run the Connector by hand; the app never needs it. */
function ManualConnector({view}:Readonly<{view:WorkspaceView}>){
  const {enrollmentAvailable,ownerSub,sandboxMode,projects,devices}=view;
  if(!enrollmentAvailable||!ownerSub||sandboxMode||devices.length===0)return null;
  const usable=SAFE_SUBJECT.test(ownerSub)?projects.filter(project=>UUID.test(project.id)&&UUID.test(project.deviceId)&&
    devices.some(device=>device.id===project.deviceId&&device.enabled&&!device.revoked)):[];
  return <details className="disclosure"><summary>Set up the Connector by hand</summary>
    <p>Your account ID: <code>{ownerSub}</code></p>
    {usable.map(project=><div key={project.id}><p>To point <strong>{project.alias}</strong> at another folder, run this on that computer.
      It asks before it changes anything.</p>
      <code className="command">{`kicad-mcp-pro cloud register-project --owner-sub '${ownerSub}' --device-id ${project.deviceId} --project-id ${project.id}`}</code></div>)}
  </details>;
}
export function renderDevicesPage(devices:ReadonlyArray<Device>,notice?:string,enrollmentAvailable=true,
  options:DevicePageOptions={}):string{
  const view=workspaceView(devices,enrollmentAvailable,options);
  return renderPage({title:"Computers",kind:"devices",userEmail:options.userEmail,
    summary:"KiCad and your files stay on these computers. AI apps reach them through Cloud.",
    children:<div className="stack">
      {notice?<output className="output-notice">{notice}</output>:null}
      {devices.length>0?<ul className="device-list" aria-label="Your computers">
        {devices.map(device=><DeviceRow key={device.id} device={device} view={view}/>)}</ul>:null}
      <ConnectComputer view={view}/>
      <ManualConnector view={view}/>
      <script src="/assets/pairing-login-continuation.js" defer={true}/>
      <script src="/assets/device-projects.js" defer={true}/>
      <script src="/assets/copy-value.js" defer={true}/>
    </div>});
}
