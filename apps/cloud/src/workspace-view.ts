import type {ManagedDevice} from "./device-management.js";
import type {BrowserGrantSummary} from "./grants.js";

/** What the workspace pages show. Every value is already limited to the signed-in account. */
export type Device=ManagedDevice & {csrf:string;deleteCsrf?:string;enableCsrf?:string;browseCsrf?:string;
  connectionState?:"connected"|"disconnected";browseNeedsUpgrade?:boolean};
export type Project={id:string;deviceId:string;alias:string;enabled:boolean;localPath?:string;deleteCsrf?:string;renameCsrf?:string;grantCsrf?:string;
  managedEnabled?:boolean;paused?:boolean;managedCsrf?:string;nativeEnabled?:ReadonlyArray<string>;nativeCsrf?:string};
export type WorkspaceOptions=Readonly<{
  projects?:ReadonlyArray<Project>;ownerSub?:string;clients?:ReadonlyArray<string>;
  clientNames?:ReadonlyMap<string,string>;
  savedGrants?:ReadonlyArray<BrowserGrantSummary>;sandboxMode?:boolean;browseEnabled?:boolean;
  writeClients?:ReadonlyArray<string>;nativeWriteAvailable?:boolean;userEmail?:string;
  /** Public HTTPS address an AI app connects to; null when this server has none. */
  endpoint?:string|null;
  /** The computer drops its connection for a moment to pick up a project that was just added. */
  reconnecting?:boolean;
}>;
export type WorkspaceView=Readonly<{
  devices:ReadonlyArray<Device>;projects:ReadonlyArray<Project>;enrollmentAvailable:boolean;
  ownerSub?:string;clients:ReadonlyArray<string>;clientNames:ReadonlyMap<string,string>;
  savedGrants:ReadonlyArray<BrowserGrantSummary>;
  sandboxMode:boolean;browseEnabled:boolean;writeClients:ReadonlyArray<string>;
  nativeWriteAvailable:boolean;endpoint:string|null;reconnecting:boolean;
}>;

export function workspaceView(devices:ReadonlyArray<Device>,enrollmentAvailable:boolean,
  options:WorkspaceOptions):WorkspaceView{
  const {projects=[],ownerSub,clients=[],clientNames=new Map<string,string>(),savedGrants=[],
    sandboxMode=false,browseEnabled=false,writeClients=[],nativeWriteAvailable=false,endpoint=null,reconnecting=false}=options;
  return {devices,projects,enrollmentAvailable,ownerSub,clients,clientNames,savedGrants,sandboxMode,
    browseEnabled,writeClients,nativeWriteAvailable,endpoint,reconnecting};
}

const KNOWN_HOSTS:ReadonlyMap<string,string>=new Map([
  ["chatgpt.com","ChatGPT"],["claude.ai","Claude"],["claude.com","Claude"],
  ["accountlinking.google.com","Google Gemini"]
]);
/** A readable name for an AI app when it did not register one. */
export function clientHostName(clientId:string):string{
  try{
    const host=new URL(clientId).hostname.toLowerCase();
    return KNOWN_HOSTS.get(host)??host;
  }catch{
    return clientId;
  }
}
export function clientLabel(clientId:string,names:ReadonlyMap<string,string>):string{
  return names.get(clientId)??clientHostName(clientId);
}

export type DeviceState=Readonly<{id:"online"|"offline"|"unknown"|"disabled"|"revoked";label:string}>;
export function deviceState(device:Device|undefined):DeviceState{
  if(!device||device.revoked)return {id:"revoked",label:"Disconnected"};
  if(!device.enabled)return {id:"disabled",label:"Disabled"};
  if(device.connectionState==="connected")return {id:"online",label:"Online"};
  if(device.connectionState==="disconnected")return {id:"offline",label:"Offline"};
  return {id:"unknown",label:"Status unknown"};
}
export function activeDevices(devices:ReadonlyArray<Device>):Device[]{
  return devices.filter(device=>device.enabled&&!device.revoked);
}
