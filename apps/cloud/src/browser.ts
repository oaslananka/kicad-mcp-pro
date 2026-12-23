import { verifyOAuthQueryParams } from "@better-auth/oauth-provider";
import type { Identity } from "./identity.js";
import type { DeviceManagementPort,DeviceConnectionLookup } from "./devices.js";
import type { GrantManagement } from "./grants.js";
import type { UsagePort } from "./usage.js";
import {renderSignIn,renderAccount,renderNotice,renderSettings} from "./browser-ui.js";
import {renderUsagePage} from "./usage-ui.js";
import {readCliReturnCookie,cliReturnCookie} from "./owner-cli-return.js";
import {isCloudServiceOwner,type OwnerAdminServices} from "./owner-admin.js";
import {renderAdminPage} from "./owner-admin-ui.js";

export type BrowserIdentity =
  Pick<Identity,"handler"> & Partial<Pick<Identity,"$context"|"api"|"options">> & {localDevSandbox?:true};
type SocialName="google"|"github";
export function availableProviders(identity:BrowserIdentity):SocialName[]{
  const social=identity.options?.socialProviders;
  if(!social)return ["google","github"]; // test-only handler mocks
  return (["google","github"] as const).filter(name=>Boolean(social[name]));
}
export const htmlHeaders = {
  "Content-Type":"text/html; charset=utf-8",
  "Cache-Control":"no-store",
  "X-Content-Type-Options":"nosniff",
  // HTML form navigations with no-referrer transmit Origin: null in Chrome;
  // same-origin preserves the verified Origin for first-party OAuth POSTs.
  "Referrer-Policy":"same-origin",
  "Content-Security-Policy":"default-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self' https://github.com https://accounts.google.com; style-src 'self'; img-src 'self'; manifest-src 'self'; script-src 'self' https://static.cloudflareinsights.com; connect-src 'self' https://cloudflareinsights.com"
};

function page(title:string,message:string,status=200):Response {
  return new Response(renderNotice(title,message),{status,headers:htmlHeaders});
}
function renderAdminHtml(html:string,status=200):Response {
  // Same HTML Response pattern as the other browser pages; Codacy flags only new lines.
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(html,{status,headers:htmlHeaders});
}
async function checkedOAuthQuery(identity:BrowserIdentity,signed:string):Promise<boolean> {
  if (!identity.$context || signed.length>8192) return false;
  const {secret}=await identity.$context;
  return verifyOAuthQueryParams(signed,secret);
}
const trackingParams=new Set([
  "utm_source","utm_medium","utm_campaign","utm_term","utm_content"
]);
function trackingOnlySignInQuery(url:URL):boolean {
  if(!url.search || url.search.length>1024)return false;
  const keys=Array.from(url.searchParams.keys());
  return keys.length>0 && keys.length<=5 && keys.every(key=>trackingParams.has(key));
}
async function signInPage(url:URL,identity:BrowserIdentity):Promise<Response> {
  // Links from chat clients may append UTM metadata. Strip only an
  // exclusively-marketing query, never a mixed or signed OAuth request.
  if(trackingOnlySignInQuery(url)){
    return new Response(null,{
      status:303,
      headers:{"Location":"/sign-in","Cache-Control":"no-store"}
    });
  }
  const signed=url.search.slice(1);
  if(signed && !(await checkedOAuthQuery(identity,signed))) {
    return page("Invalid or expired authorization request","Restart the connection from your AI client.",400);
  }
  return new Response(renderSignIn(signed,availableProviders(identity)),{status:200,headers:htmlHeaders});
}

async function signedLoginForm(request:Request,identity:BrowserIdentity,publicOrigin:string):Promise<string|Response> {
  if(request.headers.get("origin")!==publicOrigin) return page("Forbidden","Start from the sign-in page.",403);
  if(request.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded"){
    return page("Unsupported request","Invalid sign-in request.",415);
  }
  const raw=await request.text();
  if(raw.length>8192) return page("Invalid request","Request too large.",413);
  const fields=new URLSearchParams(raw);
  if(Array.from(fields.keys()).length!==1 || !fields.has("oauth_query")){
    return page("Invalid request","Unexpected login fields.",400);
  }
  const signed=fields.get("oauth_query")??"";
  if(signed && !(await checkedOAuthQuery(identity,signed))) {
    return page("Invalid authorization request","Restart the connection from your AI client.",400);
  }
  return signed;
}

async function approvedProviderRedirect(reply:Response,provider:"google"|"github"):Promise<Response> {
  if(!reply.ok) return page("Sign-in unavailable","Unable to start provider authentication.",502);
  const payload:unknown=await reply.json();
  if(!payload || typeof payload!=="object" || !("url" in payload) || typeof payload.url!=="string"){
    return page("Sign-in unavailable","Missing provider authorization URL.",502);
  }
  let next:URL;
  try {next=new URL(payload.url);}
  catch {return page("Sign-in unavailable","Invalid provider URL.",502);}
  const expected=provider==="google"?"accounts.google.com":"github.com";
  if(next.protocol!=="https:" || next.hostname!==expected) {
    return page("Sign-in unavailable","Unapproved provider destination.",502);
  }
  const headers=new Headers({"Location":next.href,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"});
  for(const cookie of reply.headers.getSetCookie()) headers.append("Set-Cookie",cookie);
  return new Response(null,{status:303,headers});
}

async function startSocialLogin(request:Request,identity:BrowserIdentity,
  publicOrigin:string,provider:"google"|"github"):Promise<Response> {
  const signed=await signedLoginForm(request,identity,publicOrigin);
  if(signed instanceof Response) return signed;
  const authResponse=await identity.handler(new Request(publicOrigin+"/api/auth/sign-in/social",{
    method:"POST",
    headers:{
      "Content-Type":"application/json",
      "Origin":publicOrigin,
      ...(request.headers.get("cookie")?{"Cookie":request.headers.get("cookie")!}:{})
    },
    body:JSON.stringify({provider,callbackURL:publicOrigin+"/devices",...(signed?{oauth_query:signed}:{})})
  }));
  return approvedProviderRedirect(authResponse,provider);
}

async function accountPage(request:Request,identity:BrowserIdentity,origin:string,
  devices?:DeviceManagementPort,grants?:GrantManagement,usage?:UsagePort,deviceConnection?:DeviceConnectionLookup):Promise<Response> {
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user) return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  const cliRequest=readCliReturnCookie(request,origin);
  if(cliRequest)return new Response(null,{status:303,headers:{
    "Location":"/api/owner/cli/approve?request_id="+cliRequest,
    "Set-Cookie":cliReturnCookie(origin,"",0),"Cache-Control":"no-store"}});
  const linked=await identity.api?.listUserAccounts?.({headers:request.headers});
  const names=(linked??[]).map(account=>account.providerId)
    .filter((provider):provider is SocialName=>provider==="google"||provider==="github");
  let snapshot: {devices:number;projects:number;clients:number;grants:number;onlineDevices?:number;projectsOnConnectedDevices?:number}|undefined;
  if(devices?.listProjects && grants?.listBrowserGrants && identity.api?.getOAuthConsents){
    try{
      const [deviceRows,projectRows,consents,saved]=await Promise.all([
        devices.list(session.user.id),devices.listProjects(session.user.id),
        identity.api.getOAuthConsents({headers:request.headers}),grants.listBrowserGrants(session.user.id)
      ]);
      if(Array.isArray(consents)){
        const clients=new Set(consents.filter(c=>c.userId===session.user.id && Array.isArray(c.scopes) && c.scopes.includes("projects:read")).map(c=>c.clientId));
        const projects=projectRows.filter(p=>p.enabled);
        const activeDevices=deviceRows.filter(d=>d.enabled&&!d.revoked);
        const connectedIds=deviceConnection?new Set(activeDevices
          .filter(d=>deviceConnection(session.user.id,d.id)).map(d=>d.id)):undefined;
        snapshot={devices:activeDevices.length,projects:projects.length,clients:clients.size,
          grants:saved.filter(g=>clients.has(g.clientId)&&projects.some(p=>p.id===g.projectId)).length,
          ...(connectedIds===undefined?{}:{
            onlineDevices:connectedIds.size,
            projectsOnConnectedDevices:projects.filter(p=>connectedIds.has(p.deviceId)).length
          })};
      }
    }catch{ /* State is unavailable, not an empty workspace. */ }
  }
  let observedTotal:number|undefined;
  if(usage?.allTime){
    try{
      const count=await usage.allTime(session.user.id);
      if(count!==null&&Number.isSafeInteger(count)&&count>=0)observedTotal=count;
    }catch{ /* A failed telemetry lookup must never pretend that calls were zero. */ }
  }
  return new Response(renderAccount(session.user.name??"User",availableProviders(identity),names,
    snapshot,session.user.email,identity.localDevSandbox===true,observedTotal),{
    status:200,headers:htmlHeaders
  });
}

async function usagePage(request:Request,identity:BrowserIdentity,
  usage?:UsagePort):Promise<Response>{
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user) return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  const email=session.user.email??session.user.name??undefined;
  if(!usage)return new Response(renderUsagePage(null,email),{status:200,headers:htmlHeaders});
  // A failed lookup means state is unavailable, never an empty workspace.
  try{
    const [summary,allTime,monthly]=await Promise.all([
      usage.summary(session.user.id),usage.allTime?.(session.user.id),
      usage.monthly?.(session.user.id,6).catch(()=>undefined)
    ]);
    const recent=summary?await usage.recent(session.user.id,20):[];
    return new Response(renderUsagePage(summary?{summary,recent}:null,email,allTime??undefined,monthly),
      {status:200,headers:htmlHeaders});
  }catch{
    return new Response(renderUsagePage(null,email),{status:200,headers:htmlHeaders});
  }
}

async function startSocialLink(request:Request,identity:BrowserIdentity,
  publicOrigin:string,provider:SocialName):Promise<Response> {
  // A link modifies authentication authority and must be a first-party action
  // from an already authenticated account, never an implicit email match.
  if(request.headers.get("origin")!==publicOrigin)
    return page("Forbidden","Start from your account page.",403);
  if(request.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return page("Unsupported request","Invalid account link request.",415);
  if((await request.text()).length)
    return page("Invalid request","Unexpected account link fields.",400);
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user) return page("Sign in required","Sign in before connecting another provider.",401);
  const reply=await identity.handler(new Request(publicOrigin+"/api/auth/link-social",{
    method:"POST",
    headers:{
      "Content-Type":"application/json","Origin":publicOrigin,
      ...(request.headers.get("cookie")?{"Cookie":request.headers.get("cookie")!}:{})
    },
    body:JSON.stringify({provider,callbackURL:publicOrigin+"/account",disableRedirect:true})
  }));
  return approvedProviderRedirect(reply,provider);
}

function socialProvider(path:string,prefix:string):SocialName|null{
  if(path===prefix+"google")return "google";
  if(path===prefix+"github")return "github";
  return null;
}
async function socialResponse(request:Request,identity:BrowserIdentity,publicOrigin:string,
  provider:SocialName,start:typeof startSocialLogin,returnTo:string):Promise<Response|null>{
  // The OAuth start endpoint requires the CSRF-checked first-party POST.
  // A direct browser GET must never begin OAuth; guide the visitor to the form.
  if(request.method==="GET")return new Response(null,{status:303,headers:{
    Location:returnTo,"Cache-Control":"no-store"}});
  if(request.method!=="POST")return null;
  if(!availableProviders(identity).includes(provider))
    return page("Sign-in unavailable","This provider is not enabled.",404);
  return start(request,identity,publicOrigin,provider);
}
async function settingsPage(request:Request,identity:BrowserIdentity):Promise<Response>{
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user)return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  return new Response(renderSettings(session.user.email??session.user.name??undefined),{
    status:200,headers:htmlHeaders
  });
}
async function adminPage(request:Request,identity:BrowserIdentity,admin?:OwnerAdminServices):Promise<Response>{
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user)return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  let email=session.user.email??undefined;
  let verified=session.user.emailVerified===true;
  if(admin&&session.user.id){
    try{
      const account=await admin.store.account(session.user.id);
      if(account){
        email=account.email;
        verified=account.emailVerified;
      }
    }catch{
      return page("Admin unavailable","Registered accounts cannot be listed right now.",503);
    }
  }
  if(!admin||!isCloudServiceOwner(admin.allowlist,email,verified))
    return page("Not found","This page is not available.",404);
  const query=new URL(request.url).searchParams.get("q")??"";
  try{
    const [overview,users]=await Promise.all([admin.store.overview(),admin.store.listUsers(query)]);
    return renderAdminHtml(renderAdminPage({userEmail:email,query,overview,users}));
  }catch{
    return page("Admin unavailable","Registered accounts cannot be listed right now.",503);
  }
}
export type BrowserPageServices={
  deviceConnection?:DeviceConnectionLookup;
  admin?:OwnerAdminServices;
};
export async function browserResponse(request:Request,identity:BrowserIdentity,publicOrigin:string,devices?:DeviceManagementPort,grants?:GrantManagement,usage?:UsagePort,pages?:BrowserPageServices):Promise<Response|null> {
  const url=new URL(request.url);
  if(url.pathname==="/sign-in" && request.method==="GET") {
    if(identity.localDevSandbox && !url.search)return new Response(null,{status:303,headers:{"Location":"/account","Cache-Control":"no-store"}});
    return signInPage(url,identity);
  }
  const provider=socialProvider(url.pathname,"/auth/start/");
  if(provider)return socialResponse(request,identity,publicOrigin,provider,startSocialLogin,"/sign-in");
  const linkProvider=socialProvider(url.pathname,"/auth/link/");
  if(linkProvider)return socialResponse(request,identity,publicOrigin,linkProvider,startSocialLink,"/account");
  if((url.pathname==="/account"||url.pathname==="/overview") && request.method==="GET") return accountPage(request,identity,publicOrigin,devices,grants,usage,pages?.deviceConnection);
  if(url.pathname==="/usage" && request.method==="GET") return usagePage(request,identity,usage);
  if(url.pathname==="/settings" && request.method==="GET")return settingsPage(request,identity);
  if(url.pathname==="/admin" && request.method==="GET")return adminPage(request,identity,pages?.admin);
  return null;
}
