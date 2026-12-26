import {randomBytes,timingSafeEqual} from "node:crypto";
import {makeSignature} from "better-auth/crypto";
import type {BrowserIdentity} from "./browser.js";
import type {PgDeviceManagement,ManagedDevice} from "./device-management.js";
import {renderDevicesPage,type DevicePageOptions} from "./devices-ui.js";
import {renderProjectsPage} from "./projects-ui.js";
import {readCliReturnCookie,cliReturnCookie} from "./owner-cli-return.js";
import {renderLocalFolderPage,type FolderPageApp} from "./local-folder-page.js";
import {clientNames} from "./client-names.js";
import {validProjectAlias} from "./device-management.js";
import type {LocalFolderPort} from "./connector-ws.js";
import type {GrantManagement,BrowserGrantSummary} from "./grants.js";
import {ProjectLimitReached} from "./project-limit.js";
import type {PgManagedReadAccess} from "./connector-managed-read-access.js";

export type ManagedReadPort=Pick<PgManagedReadAccess,
  "enabledProjectIds"|"pausedProjectIds"|"setEnabled"|"setNativeOperation"|"nativeOperationsByProject"|"isEnabled">;
export type DeviceConnectionLookup=(ownerSub:string,deviceId:string)=>boolean;
export type DeviceManagementPort=Pick<PgDeviceManagement,"list"|"revokeDevice"> &
  Partial<Pick<PgDeviceManagement,"deleteRevokedDevice"|"deleteProject">> &
  Partial<Pick<PgDeviceManagement,"enableDevice"|"hasProjectRoom"|"createProject"|"listProjects"|"renameProject">>;
const FIVE_MINUTES=300_000;
const ACCESS_FIELD="access:";
const MAX_PROJECT_APPS=20;
const DEVICE_ID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
function cookieName(origin:string):string{
  return origin.startsWith("https://")?"__Host-kicad-devices":"kicad-devices";
}
function cookie(value:string,origin:string,age:number):string{
  return cookieName(origin)+"="+value+"; Path=/; HttpOnly; SameSite=Strict; Max-Age="+age+
    (origin.startsWith("https://")?"; Secure":"");
}
function readCookie(req:Request,origin:string):string|null{
  const name=cookieName(origin);
  return (req.headers.get("cookie")??"").split(";").map(x=>x.trim())
    .find(x=>x.startsWith(name+"="))?.slice(name.length+1)??null;
}
type DeviceReply={
  status:number;
  devices?:Parameters<typeof renderDevicesPage>[0];
  message?:string;
  stateCookie?:string;
  enrollmentAvailable?:boolean;
  projects?:NonNullable<DevicePageOptions["projects"]>;
  ownerSub?:string;
  clients?:ReadonlyArray<string>;
  writeClients?:ReadonlyArray<string>;
  nativeWriteAvailable?:boolean;
  savedGrants?:ReadonlyArray<BrowserGrantSummary>;
  sandboxMode?:boolean;
  localFolders?:LocalFolderPort;
  projectView?:boolean;
  userEmail?:string;
  names?:ReadonlyMap<string,string>;
  endpoint?:string|null;
  reconnecting?:boolean;
};
function reply({status,devices=[],message,stateCookie,enrollmentAvailable=true,
  projects=[],ownerSub,clients=[],writeClients=[],nativeWriteAvailable=false,
  savedGrants=[],sandboxMode=false,localFolders,
  projectView=false,userEmail,names,endpoint=null,reconnecting=false}:DeviceReply):Response{
  const options={projects,ownerSub,clients,clientNames:names,savedGrants,sandboxMode,browseEnabled:Boolean(localFolders),
    writeClients,nativeWriteAvailable,userEmail,endpoint,reconnecting};
  const html=(projectView?renderProjectsPage:renderDevicesPage)(devices,message,enrollmentAvailable,options);
  const response=new Response(html,{status,headers:{
    "Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store",
    // Preserve Origin on same-origin form POSTs; Chrome sends Origin: null
    // under no-referrer. Cross-site referrers remain hidden.
    "Referrer-Policy":"same-origin","X-Content-Type-Options":"nosniff",
    "Content-Security-Policy":"default-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; style-src 'self'; font-src 'self'; img-src 'self'; manifest-src 'self'; script-src 'self' https://static.cloudflareinsights.com; connect-src 'self' https://cloudflareinsights.com"
  }});
  if(stateCookie)response.headers.append("Set-Cookie",stateCookie);
  return response;
}
function error(status:number):Response{
  return reply({status,message:"This did not work right now. Nothing was changed. Go back and try again.",enrollmentAvailable:false});
}
function pendingSchema(error:unknown):boolean{
  return Boolean(error && typeof error==="object" && "code" in error &&
    error.code==="42P01" && "message" in error &&
    typeof error.message==="string" && error.message.includes('"device_credentials"'));
}
function userOf(session:Awaited<ReturnType<NonNullable<BrowserIdentity["api"]>["getSession"]>>){
  if(!session?.user?.id||!session.session?.id)return null;
  return {user:session.user.id,session:session.session.id};
}
async function signature(secret:string,user:string,session:string,deviceId:string,stamp:string,nonce:string,
  purpose="device-revoke-v1"){
  const value=JSON.stringify([purpose,user,session,deviceId,stamp,nonce]);
  return Buffer.from(await makeSignature(value,secret),"base64").toString("base64url");
}
async function csrf(secret:string,user:string,session:string,deviceId:string,stamp:string,nonce:string,
  purpose="device-revoke-v1"){
  return stamp+"."+nonce+"."+(await signature(secret,user,session,deviceId,stamp,nonce,purpose));
}
async function checkCsrf(req:Request,origin:string,secret:string,
  owner:{user:string;session:string},id:string,sent:string,
  purpose="device-revoke-v1"):Promise<Response|null>{
  if(sent.length>250)return error(403);
  const [stamp,nonce,sig,...rest]=sent.split(".");
  if(rest.length||!/^\d{13}$/.test(stamp)||
    !/^[a-zA-Z0-9_-]{22}$/.test(nonce)||!/^[a-zA-Z0-9_-]{43}$/.test(sig))
    return error(403);
  const a=Buffer.from(await signature(secret,owner.user,owner.session,id,stamp,nonce,purpose));
  const b=Buffer.from(sig);
  if(a.length!==b.length||!timingSafeEqual(a,b))return error(403);
  const now=Date.now(),created=Number(stamp);
  if(created>now+5000)return error(403);
  // A real owner may leave this page open past cookie expiry. A signed stale
  // form is never executed, but may navigate to a freshly signed form.
  // Forged signatures, wrong sessions and future timestamps still get 403.
  if(now-created>FIVE_MINUTES)
    return new Response(null,{status:303,headers:{
      Location:returnPage(purpose)+"?csrf=expired","Cache-Control":"no-store"
    }});
  if(readCookie(req,origin)!==stamp+"."+nonce)return error(403);
  return null;
}
/** Computers are managed on their own page; everything about a project belongs to Projects. */
function returnPage(purpose:string):"/devices"|"/projects"{
  return purpose.startsWith("project-")?"/projects":"/devices";
}
export type DeviceRequestServices=Readonly<{
  enrollmentAvailable?:boolean;
  grants?:Pick<GrantManagement,"setBrowserGrant"|"listBrowserGrants">;
  deviceConnection?:DeviceConnectionLookup;
  disconnectDevice?:(ownerSub:string,deviceId:string)=>void;
  managedRead?:ManagedReadPort;
  localFolders?:LocalFolderPort;
  nativeReadEnabled?:boolean;
  nativeWriteAvailable?:boolean;
}>;
type FormContext=Readonly<{secret:string;owner:{user:string;session:string};stamp:string;nonce:string}>;
type ProjectRows=NonNullable<DevicePageOptions["projects"]>;
function formToken(context:FormContext,id:string,purpose="device-revoke-v1"){
  return csrf(context.secret,context.owner.user,context.owner.session,id,context.stamp,context.nonce,purpose);
}
function deviceConnectionState(device:ManagedDevice,context:FormContext,services:DeviceRequestServices,sandboxMode:boolean){
  const {deviceConnection,localFolders}=services;
  const active=device.enabled&&!device.revoked;
  const online=active&&Boolean(deviceConnection?.(context.owner.user,device.id));
  let connectionState:"connected"|"disconnected"|undefined;
  if(active&&deviceConnection)connectionState=online?"connected":"disconnected";
  let supported=false;
  if(!sandboxMode&&online)supported=Boolean(localFolders?.supportsBrowse?.(context.owner.user,device.id));
  return {connectionState,
    canBrowse:Boolean(localFolders&&active&&(sandboxMode||supported)),
    browseNeedsUpgrade:!sandboxMode&&Boolean(localFolders)&&active&&online&&!supported};
}
async function deviceRow(device:ManagedDevice,devices:DeviceManagementPort,context:FormContext,
  services:DeviceRequestServices,sandboxMode:boolean){
  const connection=deviceConnectionState(device,context,services,sandboxMode);
  return {...device,
    csrf:await formToken(context,device.id),
    deleteCsrf:device.revoked&&devices.deleteRevokedDevice?await formToken(context,device.id,"device-delete-v1"):undefined,
    enableCsrf:devices.enableDevice?await formToken(context,device.id,"device-enable-v1"):undefined,
    browseCsrf:connection.canBrowse?await formToken(context,device.id,"project-native-picker-open-v1"):undefined,
    browseNeedsUpgrade:connection.browseNeedsUpgrade,connectionState:connection.connectionState};
}
const pickerNotices=new Map([
  ["unavailable","The folder window could not open. Check that your computer is online, then try again."],
  ["cancelled","You closed the folder window. No project was added."],
  ["invalid","That folder has no KiCad project. Pick the folder that contains the .kicad_pro file."]
]);
const actionNotices=new Map([
  ["project-added","Project added."],
  ["renamed","Name saved."],
  ["project-removed","Project removed from Cloud. The KiCad files on your computer were not touched."],
  ["deleted","Computer removed, together with its project list."],
  ["revoked","Computer disconnected. AI apps can no longer reach its projects."]
]);
const accessNotices=new Map([
  ["granted","Saved. The app can read this project."],
  ["write-configured","Saved. The app can read and edit this project."],
  ["incomplete","Project added, but some permissions could not be saved. Set them below."],
  ["removed","Saved. The app can no longer use this project."],
  ["reads-on","The project is shared with your AI apps again."],
  ["reads-off","The project is paused. Your permissions are kept."],
  ["native-on","AI apps that can read may now ask for board rule totals."],
  ["native-off","Board rule totals are turned off."]
]);
const LIMIT_NOTICE="No project was added, because your plan has no room for another one. "+
  "Remove a project you no longer use, or open Settings to see your plan.";
function limitReached():Response{
  return new Response(null,{status:303,headers:{Location:"/projects?limit=reached","Cache-Control":"no-store"}});
}
function deviceNotice(url:URL):string|undefined{
  if(url.searchParams.get("csrf")==="expired")return "The page was open for too long, so nothing was changed. Try again.";
  if(url.searchParams.get("limit")==="reached")return LIMIT_NOTICE;
  const picker=pickerNotices.get(url.searchParams.get("picker")??"");
  if(picker)return picker;
  for(const [key,message] of actionNotices){if(url.searchParams.has(key))return message;}
  return accessNotices.get(url.searchParams.get("access")??"");
}
async function browserAccess(req:Request,identity:BrowserIdentity,owner:string,services:DeviceRequestServices){
  const {enrollmentAvailable=true,grants}=services;
  let clients:string[]=[],writeClients:string[]=[];
  if(enrollmentAvailable&&grants?.setBrowserGrant&&identity.api?.getOAuthConsents){
    const consents=await identity.api.getOAuthConsents({headers:req.headers});
    if(Array.isArray(consents)){
      const readable=consents.filter(consent=>consent.userId===owner&&
        typeof consent.clientId==="string"&&consent.clientId.length<=1024&&
        Array.isArray(consent.scopes)&&consent.scopes.includes("projects:read"));
      clients=[...new Set(readable.map(consent=>consent.clientId))].slice(0,100);
      writeClients=[...new Set(readable.filter(consent=>consent.scopes.includes("projects:write"))
        .map(consent=>consent.clientId))].slice(0,100);
    }
  }
  // A failed policy lookup must never appear as "no saved permissions".
  const savedGrants=enrollmentAvailable&&grants?.listBrowserGrants?await grants.listBrowserGrants(owner):[];
  return {clients,writeClients,savedGrants};
}
async function projectLocalPaths(req:Request,identity:BrowserIdentity,owner:string,projects:ProjectRows,
  localFolders:LocalFolderPort|undefined):Promise<Map<string,string>>{
  const url=new URL(req.url);
  if(url.pathname!=="/projects"||!identity.localDevSandbox||!localFolders||url.searchParams.get("csrf-refresh")==="1")return new Map();
  // One signed Connector socket permits one local RPC at a time.
  return projects.reduce(async(pending,project)=>{
    const paths=await pending;
    const value=await localFolders.getProjectPath(owner,project.deviceId,project.id);
    if(value)paths.set(project.id,value);
    return paths;
  },Promise.resolve(new Map<string,string>()));
}
async function projectReadAccess(owner:string,{managedRead,nativeReadEnabled=false}:DeviceRequestServices){
  const managedIds=new Set(managedRead?await managedRead.enabledProjectIds(owner):[]);
  const pausedIds=new Set(managedRead?await managedRead.pausedProjectIds(owner):[]);
  const nativeRows=managedRead&&nativeReadEnabled?await managedRead.nativeOperationsByProject(owner):[];
  const nativeByProject=new Map(nativeRows.map(row=>[row.projectId,row.operations]));
  return {managedIds,pausedIds,nativeByProject};
}
async function projectRows(projects:ProjectRows,devices:DeviceManagementPort,context:FormContext,
  services:DeviceRequestServices,localPaths:ReadonlyMap<string,string>,readAccess:Awaited<ReturnType<typeof projectReadAccess>>){
  const {managedRead,nativeReadEnabled=false,grants}=services;
  const {managedIds,pausedIds,nativeByProject}=readAccess;
  return Promise.all(projects.map(async project=>({...project,
    localPath:localPaths.get(project.id),
    deleteCsrf:devices.deleteProject?await formToken(context,project.id,"project-delete-v1"):undefined,
    renameCsrf:devices.renameProject?await formToken(context,project.id,"project-rename-v1"):undefined,
    managedEnabled:managedRead?managedIds.has(project.id):undefined,
    paused:pausedIds.has(project.id),
    nativeEnabled:nativeReadEnabled?nativeByProject.get(project.id)??[]:undefined,
    nativeCsrf:nativeReadEnabled&&managedRead?await formToken(context,project.id,"project-managed-native-v1"):undefined,
    managedCsrf:managedRead?await formToken(context,project.id,"project-managed-read-v1"):undefined,
    grantCsrf:grants?.setBrowserGrant?await formToken(context,project.id,"project-browser-grant-v1"):undefined
  })));
}
/** AI apps on the internet need an HTTPS address. */
function publicEndpoint(origin:string):string|null{
  return origin.startsWith("https://")?new URL("/mcp",origin).href:null;
}
async function list(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort|undefined,services:DeviceRequestServices):Promise<Response>{
  if(!identity.api||!identity.$context)return error(503);
  const session=await identity.api.getSession({headers:req.headers});
  const who=userOf(session);
  if(!who)return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  const projectView=new URL(req.url).pathname==="/projects";
  const cliRequest=projectView?readCliReturnCookie(req,origin):null;
  if(cliRequest)return new Response(null,{status:303,headers:{
    Location:"/api/owner/cli/approve?request_id="+cliRequest,
    "Set-Cookie":cliReturnCookie(origin,"",0),"Cache-Control":"no-store"}});
  const userEmail=session?.user?.email;
  if(!devices)return reply({status:503,enrollmentAvailable:false,projectView,userEmail});
  let deviceList:Awaited<ReturnType<DeviceManagementPort["list"]>>;
  try{deviceList=await devices.list(who.user);}
  catch(cause){
    // Missing device-credential migration is unavailable inventory, not an empty workspace.
    if(pendingSchema(cause))return reply({status:200,enrollmentAvailable:false,projectView,userEmail});
    return error(503);
  }
  const {secret}=await identity.$context;
  const context={secret,owner:who,stamp:String(Date.now()),nonce:randomBytes(16).toString("base64url")};
  const rows=await Promise.all(deviceList.map(device=>deviceRow(device,devices,context,services,identity.localDevSandbox===true)));
  const projects=devices.listProjects?await devices.listProjects(who.user):[];
  let access:Awaited<ReturnType<typeof browserAccess>>;
  try{access=await browserAccess(req,identity,who.user,services);}
  catch{return error(503);}
  const readAccess=await projectReadAccess(who.user,services);
  const localPaths=await projectLocalPaths(req,identity,who.user,projects,services.localFolders);
  const scoped=await projectRows(projects,devices,context,services,localPaths,readAccess);
  const names=projectView?await clientNames(identity,origin,
    [...new Set([...access.clients,...access.savedGrants.map(grant=>grant.clientId)])],req.headers.get("cookie")??""):undefined;
  return reply({status:200,devices:rows,message:deviceNotice(new URL(req.url)),
    stateCookie:cookie(context.stamp+"."+context.nonce,origin,300),
    enrollmentAvailable:services.enrollmentAvailable,projects:scoped,ownerSub:who.user,...access,
    sandboxMode:identity.localDevSandbox===true,localFolders:services.localFolders,projectView,
    nativeWriteAvailable:services.nativeWriteAvailable,names,endpoint:publicEndpoint(origin),
    userEmail,reconnecting:new URL(req.url).searchParams.has("project-added")});
}
async function revoke(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort,disconnectDevice:DeviceRequestServices["disconnectDevice"]):Promise<Response>{
  if(!identity.api||!identity.$context)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  if(Array.from(fields.keys()).length!==2||
    fields.getAll("device_id").length!==1||fields.getAll("csrf").length!==1)return error(400);
  const id=fields.get("device_id")??"",proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(id))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,id,proof);
  if(csrfIssue)return csrfIssue;
  let success:boolean;
  try{success=await devices.revokeDevice(who.user,id);}
  catch{return error(503);}
  if(!success)return error(404);
  // Access already ended above. This only lets the app on that computer notice at once.
  disconnectDevice?.(who.user,id);
  return new Response(null,{status:303,headers:{
    "Location":"/devices?revoked=1","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}
async function deleteRevoked(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort):Promise<Response>{
  if(!identity.api||!identity.$context||!devices.deleteRevokedDevice)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  if([...fields.keys()].length!==2||
    fields.getAll("device_id").length!==1||fields.getAll("csrf").length!==1)return error(400);
  const id=fields.get("device_id")??"",proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(id))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,id,proof,"device-delete-v1");
  if(csrfIssue)return csrfIssue;
  let success:boolean;
  try{success=await devices.deleteRevokedDevice(who.user,id);}
  catch{return error(503);}
  if(!success)return error(404);
  return new Response(null,{status:303,headers:{
    Location:"/devices?deleted=1","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}

async function deleteProject(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort):Promise<Response>{
  if(!identity.api||!identity.$context||!devices.deleteProject)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  if([...fields.keys()].length!==2||
    fields.getAll("project_id").length!==1||fields.getAll("csrf").length!==1)return error(400);
  const id=fields.get("project_id")??"",proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(id))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,id,proof,"project-delete-v1");
  if(csrfIssue)return csrfIssue;
  let success:boolean;
  try{success=await devices.deleteProject(who.user,id);}
  catch{return error(503);}
  if(!success)return error(404);
  return new Response(null,{status:303,headers:{
    Location:"/projects?project-removed=1","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}

async function enable(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort):Promise<Response>{
  if(!identity.api||!identity.$context)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  const expected=["device_id","csrf"];
  if([...fields.keys()].length!==expected.length||
    expected.some(name=>fields.getAll(name).length!==1))return error(400);
  const id=fields.get("device_id")??"",proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(id))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,id,proof,"device-enable-v1");
  if(csrfIssue)return csrfIssue;
  let success=false;
  try{
    success=!!await devices.enableDevice?.(who.user,id);
  }catch{return error(503);}
  if(!success)return error(404);
  return new Response(null,{status:303,headers:{
    Location:"/devices","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}

function validGrantFields(fields:URLSearchParams):boolean{
  if(fields.has("access")){
    const expected=["project_id","client_id","csrf","access"];
    return [...fields.keys()].length===expected.length&&
      expected.every(name=>fields.getAll(name).length===1)&&
      ["off","readonly","write"].includes(fields.get("access")??"");
  }
  const required=["project_id","client_id","enabled","csrf"];
  const names=[...fields.keys()];
  const hasMode=fields.has("mode");
  return names.length===required.length+(hasMode?1:0)&&
    required.every(name=>fields.getAll(name).length===1)&&
    (!hasMode||fields.getAll("mode").length===1)&&
    names.every(name=>[...required,"mode"].includes(name));
}
type BrowserGrantChoice=Readonly<{
  project:string;client:string;enabled:boolean;mode:"readonly"|"write";proof:string;
}>;

function parseGrantChoice(fields:URLSearchParams):BrowserGrantChoice|null{
  if(!validGrantFields(fields))return null;
  const project=fields.get("project_id")??"",client=fields.get("client_id")??"";
  if(!DEVICE_ID.test(project)||!client||client.length>1024)return null;
  const proof=fields.get("csrf")??"";
  const access=fields.get("access");
  if(access!==null)return {project,client,proof,enabled:access!=="off",
    mode:access==="write"?"write":"readonly"};
  const enabled=fields.get("enabled"),mode=fields.get("mode")??"readonly";
  if((enabled!=="true"&&enabled!=="false")||(mode!=="readonly"&&mode!=="write"))return null;
  return {project,client,proof,enabled:enabled==="true",mode};
}

async function ownerGrant(req:Request,identity:BrowserIdentity,origin:string,
  grants:Pick<GrantManagement,"setBrowserGrant">):Promise<Response>{
  if(!identity.api||!identity.$context||!grants.setBrowserGrant)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const choice=parseGrantChoice(new URLSearchParams(raw));
  if(!choice)return error(400);
  const {project,client,enabled,mode,proof}=choice;
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,project,proof,"project-browser-grant-v1");
  if(csrfIssue)return csrfIssue;
  let updated=false;
  try{updated=await grants.setBrowserGrant(who.user,project,client,enabled,mode);}
  catch{return error(503);}
  if(!updated)return error(404);
  let notice="removed";
  if(enabled)notice=mode==="write"?"write-configured":"granted";
  return new Response(null,{status:303,headers:{
    Location:"/projects?access="+notice,
    "Cache-Control":"no-store","Set-Cookie":cookie("",origin,0)}});
}


async function ownerManagedRead(req:Request,identity:BrowserIdentity,origin:string,
  managedRead:ManagedReadPort):Promise<Response>{
  if(!identity.api||!identity.$context)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  const names=["project_id","device_id","enabled","csrf"];
  if([...fields.keys()].length!==names.length||
    names.some(name=>fields.getAll(name).length!==1))return error(400);
  const project=fields.get("project_id")??"",device=fields.get("device_id")??"";
  const enabled=fields.get("enabled"),proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(project)||!DEVICE_ID.test(device)||
    (enabled!=="true"&&enabled!=="false"))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,project,proof,"project-managed-read-v1");
  if(csrfIssue)return csrfIssue;
  let updated:boolean;
  try{updated=await managedRead.setEnabled(who.user,device,project,enabled==="true");}
  catch{return error(503);}
  if(!updated)return error(404);
  return new Response(null,{status:303,headers:{
    Location:enabled==="true"?"/projects?access=reads-on":"/projects?access=reads-off",
    "Cache-Control":"no-store","Set-Cookie":cookie("",origin,0)}});
}




/** The apps offered while adding a project. Without them the project starts with no access. */
async function connectedApps(req:Request,identity:BrowserIdentity,origin:string,owner:string,
  services:DeviceRequestServices):Promise<FolderPageApp[]>{
  try{
    const {clients,writeClients}=await browserAccess(req,identity,owner,services);
    const offered=clients.slice(0,MAX_PROJECT_APPS);
    const names=await clientNames(identity,origin,offered,req.headers.get("cookie")??"");
    return offered.map(clientId=>({clientId,name:names.get(clientId)??clientId,
      canEdit:services.nativeWriteAvailable===true&&writeClients.includes(clientId)}));
  }catch{return [];}
}
type AppAccess=Readonly<{clientId:string;mode:"off"|"readonly"|"write"}>;
/** The access chosen for each app in the add-project form, or null when a field is not expected. */
function chosenAccess(fields:URLSearchParams):AppAccess[]|null{
  const chosen:AppAccess[]=[];
  for(const [name,value] of fields){
    if(!name.startsWith(ACCESS_FIELD))continue;
    const clientId=name.slice(ACCESS_FIELD.length);
    if(!clientId||clientId.length>1024||chosen.some(item=>item.clientId===clientId)||
      (value!=="off"&&value!=="readonly"&&value!=="write"))return null;
    chosen.push({clientId,mode:value});
  }
  return chosen.length>MAX_PROJECT_APPS?null:chosen;
}
/** Saves the choices for a project that was just added. Returns false when one could not be saved. */
async function saveChosenAccess(req:Request,identity:BrowserIdentity,owner:string,project:string,
  chosen:ReadonlyArray<AppAccess>,services:DeviceRequestServices):Promise<boolean>{
  const wanted=chosen.filter(item=>item.mode!=="off");
  if(wanted.length===0)return true;
  const {grants}=services;
  if(!grants?.setBrowserGrant)return false;
  try{
    // The form only names apps; the approvals the server holds decide what is allowed.
    const {clients,writeClients}=await browserAccess(req,identity,owner,services);
    let saved=true;
    for(const {clientId,mode} of wanted){
      const allowed=mode==="write"?services.nativeWriteAvailable===true&&writeClients.includes(clientId):clients.includes(clientId);
      if(mode==="off"||!allowed||!await grants.setBrowserGrant(owner,project,clientId,true,mode))saved=false;
    }
    return saved;
  }catch{return false;}
}

function pickerReturn(outcome:"unavailable"|"cancelled"|"invalid"):Response{
  return new Response(null,{status:303,headers:{Location:"/projects?picker="+outcome,"Cache-Control":"no-store"}});
}
/** Signed owner action asks the foreground Connector to open its native folder dialog. */
async function folderBrowse(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort,services:DeviceRequestServices):Promise<Response>{
  const folders=services.localFolders;
  if(!folders||!identity.api||!identity.$context)return error(404);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>750)return error(413);
  const fields=new URLSearchParams(raw);
  if([...fields.keys()].length!==2||
     ["device_id","csrf"].some(x=>fields.getAll(x).length!==1))return error(400);
  const device=fields.get("device_id")??"";
  if(!DEVICE_ID.test(device))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,device,fields.get("csrf")??"",
    "project-native-picker-open-v1");
  if(csrfIssue)return csrfIssue;
  const own=await devices.list(who.user);
  if(!own.some(d=>d.id===device&&d.enabled&&!d.revoked))return error(404);
  if(await devices.hasProjectRoom?.(who.user)===false)return limitReached();

  // A native folder picker runs ONLY on the explicitly connected owner's
  // computer. The server receives opaque tokens, never a local file path or
  // uploaded project files. The device advertises Browse only in an
  // interactive foreground session.
  if(!folders.supportsBrowse?.(who.user,device))return pickerReturn("unavailable");
  const selection=await folders.chooseFolder(who.user,device);
  if(!selection)return pickerReturn("unavailable");
  if(selection.status==="cancelled"||selection.status==="invalid")return pickerReturn(selection.status);
  if(selection.status!=="selected"||!selection.folderId||!selection.name||
     !selection.projects?.length)return error(503);
  const stamp=String(Date.now()),nonce=randomBytes(16).toString("base64url");
  const choices=await Promise.all(selection.projects.map(async project=>({
    ...project,csrf:await csrf(secret,who.user,who.session,
      device+":"+project.id,stamp,nonce,"project-folder-select-v1")
  })));
  return new Response(renderLocalFolderPage(device,selection,choices,await connectedApps(req,identity,origin,who.user,services)),{
    status:200,headers:{
      "Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store",
      "Set-Cookie":cookie(stamp+"."+nonce,origin,300),
      "Referrer-Policy":"same-origin",
      "X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":"default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    }
  });
}

/** Adds the project and returns its id, or the answer for the browser when it was not added. */
function addProject(devices:DeviceManagementPort,owner:string,device:string,alias:string):Promise<string|Response>{
  const added=devices.createProject?.(owner,device,alias)??Promise.resolve(null);
  return added.then(id=>id??error(409),(cause:unknown)=>{
    if(cause instanceof ProjectLimitReached)return limitReached();
    throw cause;
  });
}
/** Local selection is atomic from the user's perspective: persist Cloud label
 * only after a real signed device has confirmed this actual KiCad folder. */
async function folderSelect(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort,services:DeviceRequestServices):Promise<Response>{
  const folders=services.localFolders;
  if(!folders||!identity.api||!identity.$context||
     !devices.createProject||!devices.deleteProject)return error(404);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>32_768)return error(413);
  const fields=new URLSearchParams(raw);
  const chosen=chosenAccess(fields);
  if(!chosen||[...fields.keys()].length!==4+chosen.length||
     ["device_id","folder_id","alias","csrf"].some(x=>fields.getAll(x).length!==1))return error(400);
  const device=fields.get("device_id")??"",folder=fields.get("folder_id")??"";
  const alias=(fields.get("alias")??"").trim();
  if(!DEVICE_ID.test(device)||folder.length<1||folder.length>64||
     !validProjectAlias(alias))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,device+":"+folder,
    fields.get("csrf")??"","project-folder-select-v1");
  if(csrfIssue)return csrfIssue;
  const own=await devices.list(who.user);
  if(!own.some(d=>d.id===device&&d.enabled&&!d.revoked))return error(404);
  const listing=await folders.listFolder(who.user,device,folder);
  if(!listing?.project)return error(422);
  const newId=await addProject(devices,who.user,device,alias);
  if(newId instanceof Response)return newId;
  let accepted=false;
  try{accepted=await folders.bindFolder(who.user,device,folder,newId);}
  catch{accepted=false;}
  if(!accepted){
    await devices.deleteProject(who.user,newId);
    return error(503);
  }
  const saved=await saveChosenAccess(req,identity,who.user,newId,chosen,services);
  return new Response(null,{status:303,headers:{
    Location:saved?"/projects?project-added=1":"/projects?access=incomplete","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}
async function projectRename(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort):Promise<Response>{
  if(!identity.api||!identity.$context||!devices.renameProject)return error(404);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>1024)return error(413);
  const fields=new URLSearchParams(raw);
  if([...fields.keys()].length!==3||
    ["project_id","alias","csrf"].some(x=>fields.getAll(x).length!==1))return error(400);
  const projectId=fields.get("project_id")??"";
  const alias=(fields.get("alias")??"").trim();
  if(!DEVICE_ID.test(projectId)||!validProjectAlias(alias))return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,projectId,fields.get("csrf")??"",
     "project-rename-v1");
  if(csrfIssue)return csrfIssue;
  try{
    if(!await devices.renameProject(who.user,projectId,alias))return error(404);
  }catch{return error(503);}
  return new Response(null,{status:303,headers:{
    Location:"/projects?renamed=1","Cache-Control":"no-store",
    "Set-Cookie":cookie("",origin,0)
  }});
}


// Only native DRC is implemented by the current owner-managed Windows worker.
// Keep other diagnostic grants unavailable until their device-side acceptance passes.
const MANAGED_NATIVE_OPERATIONS=["run_drc"] as const;
type ManagedNativeOperation=(typeof MANAGED_NATIVE_OPERATIONS)[number];
function managedNativeOperation(value:string|null):value is ManagedNativeOperation{
  return value!==null&&(MANAGED_NATIVE_OPERATIONS as readonly string[]).includes(value);
}

/** This form cannot be submitted by AI clients or from a foreign origin. */
async function ownerManagedNativeRead(req:Request,identity:BrowserIdentity,origin:string,
  managedRead:ManagedReadPort):Promise<Response>{
  if(!identity.api||!identity.$context)return error(503);
  if(req.headers.get("origin")!==origin)return error(403);
  if(req.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return error(415);
  const raw=await req.text();
  if(raw.length>2048)return error(413);
  const fields=new URLSearchParams(raw);
  const names=["project_id","device_id","operation","enabled","csrf"];
  if([...fields.keys()].length!==names.length||
    names.some(name=>fields.getAll(name).length!==1))return error(400);
  const project=fields.get("project_id")??"",device=fields.get("device_id")??"";
  const operation=fields.get("operation"),enabled=fields.get("enabled");
  const proof=fields.get("csrf")??"";
  if(!DEVICE_ID.test(project)||!DEVICE_ID.test(device)||
    !managedNativeOperation(operation)||(enabled!=="true"&&enabled!=="false"))
    return error(400);
  const who=userOf(await identity.api.getSession({headers:req.headers}));
  if(!who)return error(401);
  const {secret}=await identity.$context;
  const csrfIssue=await checkCsrf(req,origin,secret,who,project,proof,
    "project-managed-native-v1");
  if(csrfIssue)return csrfIssue;
  let updated:boolean;
  try{updated=await managedRead.setNativeOperation(
    who.user,device,project,operation,enabled==="true");}
  catch{return error(503);}
  if(!updated)return error(404);
  return new Response(null,{status:303,headers:{
    Location:enabled==="true"?"/projects?access=native-on":"/projects?access=native-off",
    "Cache-Control":"no-store","Set-Cookie":cookie("",origin,0)}});
}

function enrollmentPost(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort,services:DeviceRequestServices):Promise<Response>|Response{
  const {enrollmentAvailable=true,grants,managedRead,nativeReadEnabled=false}=services;
  if(!enrollmentAvailable)return error(405);
  switch(new URL(req.url).pathname){
    case "/devices/enable":return enable(req,identity,origin,devices);
    case "/devices/projects/grant":
      if(grants)return ownerGrant(req,identity,origin,grants);
      break;
    case "/devices/projects/managed":
      if(managedRead)return ownerManagedRead(req,identity,origin,managedRead);
      break;
    case "/devices/projects/native":
      if(managedRead&&nativeReadEnabled)return ownerManagedNativeRead(req,identity,origin,managedRead);
      break;
  }
  return error(405);
}
function devicePost(req:Request,identity:BrowserIdentity,origin:string,
  devices:DeviceManagementPort,services:DeviceRequestServices):Promise<Response>|Response{
  switch(new URL(req.url).pathname){
    case "/devices/revoke":return revoke(req,identity,origin,devices,services.disconnectDevice);
    case "/devices/delete":return deleteRevoked(req,identity,origin,devices);
    case "/devices/projects/delete":return deleteProject(req,identity,origin,devices);
    case "/devices/projects/browse":return folderBrowse(req,identity,origin,devices,services);
    case "/devices/projects/select":return folderSelect(req,identity,origin,devices,services);
    case "/devices/projects/rename":return projectRename(req,identity,origin,devices);
    default:return enrollmentPost(req,identity,origin,devices,services);
  }
}
/** Authenticated browser-only management, never usable in external auth mode. */
export async function devicesResponse(req:Request,identity:BrowserIdentity,origin:string,
  devices?:DeviceManagementPort,services:DeviceRequestServices={}):Promise<Response|null>{
  const path=new URL(req.url).pathname;
  if(!["/projects","/devices","/devices/revoke","/devices/delete","/devices/enable",
    "/devices/projects/grant","/devices/projects/managed","/devices/projects/native","/devices/projects/delete",
    "/devices/projects/browse","/devices/projects/select","/devices/projects/rename"].includes(path))return null;
  if(["/devices","/projects"].includes(path)&&req.method==="GET")return list(req,identity,origin,devices,services);
  if(!devices)return error(503);
  // GET navigation never removes a device or opens a local folder picker.
  if(["/devices/delete","/devices/projects/browse"].includes(path)&&req.method==="GET")
    return new Response(null,{status:303,headers:{Location:path==="/devices/delete"?"/devices":"/projects","Cache-Control":"no-store"}});
  if(req.method!=="POST")return error(405);
  return devicePost(req,identity,origin,devices,services);
}
