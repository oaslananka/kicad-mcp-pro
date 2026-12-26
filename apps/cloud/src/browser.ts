import { verifyOAuthQueryParams } from "@better-auth/oauth-provider";
import type { Identity } from "./identity.js";
import type { UsagePort } from "./usage.js";
import {renderReviewSignIn,renderSignIn,renderNotice,renderSettings} from "./browser-ui.js";
import {clientNames} from "./client-names.js";
import {renderUsagePage} from "./usage-ui.js";
import {readCliReturnCookie,cliReturnCookie} from "./owner-cli-return.js";
import {isProtectedAccount,type OwnerAdminServices} from "./owner-admin.js";
import {accountBrowserResponse} from "./account-browser.js";
import {billingResponse,planPageHeaders,planView,returnFromPayment,type BillingServices} from "./billing-browser.js";
import {pageHeaders as htmlHeaders} from "./page-headers.js";
import {isReviewOpen,reviewEmail,type ReviewSignIn} from "./review-sign-in.js";

export type BrowserIdentity =
  Pick<Identity,"handler"> & Partial<Pick<Identity,"$context"|"api"|"options">> & {localDevSandbox?:true};
type SocialName="google"|"github";
export function availableProviders(identity:BrowserIdentity):SocialName[]{
  const social=identity.options?.socialProviders;
  if(!social)return ["google","github"]; // test-only handler mocks
  return (["google","github"] as const).filter(name=>Boolean(social[name]));
}
export {htmlHeaders};

// Bodies are server-rendered React markup; React escapes every value.
function html(body:string,status=200):Response {
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(body,{status,headers:htmlHeaders});
}
function page(title:string,message:string,status=200):Response {
  return html(renderNotice(title,message),status);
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
async function signInPage(url:URL,identity:BrowserIdentity,review?:ReviewSignIn):Promise<Response> {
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
  if(url.pathname===REVIEW_PATH)return html(renderReviewSignIn(signed));
  const query=signed?"?"+signed:"";
  const reviewLink=isReviewOpen(review)?REVIEW_PATH+query:undefined;
  return html(renderSignIn(signed,availableProviders(identity),false,reviewLink));
}

const REVIEW_PATH="/sign-in/review";
const REVIEW_FIELDS=["oauth_query","email","password"];
/** The temporary form for app-store reviewers. The auth server checks everything again. */
async function submitReviewSignIn(request:Request,identity:BrowserIdentity,publicOrigin:string):Promise<Response>{
  const fields=await signedLoginForm(request,identity,publicOrigin,REVIEW_FIELDS);
  if(fields instanceof Response)return fields;
  const signed=fields.get("oauth_query")??"";
  const reply=await identity.api?.reviewSignIn?.({
    body:{email:fields.get("email")??"",password:fields.get("password")??""},
    headers:request.headers,asResponse:true});
  if(!reply?.ok){
    const busy=reply?.status===429;
    return html(renderReviewSignIn(signed,busy?"Too many attempts. Wait a minute and try again."
      :"These sign-in details do not work."),busy?429:401);
  }
  // The consent page verifies the signed request again before it shows anything.
  const headers=new Headers({Location:signed?"/consent?"+signed:"/projects","Cache-Control":"no-store"});
  for(const cookie of reply.headers.getSetCookie())headers.append("Set-Cookie",cookie);
  return new Response(null,{status:303,headers});
}
/** The sign-in pages. The review address is unknown (null) while that sign-in is closed. */
async function signInResponse(request:Request,url:URL,identity:BrowserIdentity,publicOrigin:string,
  review?:ReviewSignIn):Promise<Response|null>{
  if(url.pathname==="/sign-in"){
    if(request.method!=="GET")return null;
    if(identity.localDevSandbox&&!url.search)
      return new Response(null,{status:303,headers:{"Location":"/projects","Cache-Control":"no-store"}});
    return signInPage(url,identity,review);
  }
  if(!isReviewOpen(review))return null;
  if(request.method==="GET")return signInPage(url,identity,review);
  return request.method==="POST"?submitReviewSignIn(request,identity,publicOrigin):null;
}

/** A first-party form with exactly the expected fields and, if present, a valid signed request. */
async function signedLoginForm(request:Request,identity:BrowserIdentity,publicOrigin:string,
  expected:readonly string[]=["oauth_query"]):Promise<URLSearchParams|Response> {
  if(request.headers.get("origin")!==publicOrigin) return page("Forbidden","Start from the sign-in page.",403);
  if(request.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded"){
    return page("Unsupported request","Invalid sign-in request.",415);
  }
  const raw=await request.text();
  if(raw.length>10_000) return page("Invalid request","Request too large.",413);
  const fields=new URLSearchParams(raw);
  if(Array.from(fields.keys()).length!==expected.length || expected.some(name=>!fields.has(name))){
    return page("Invalid request","Unexpected login fields.",400);
  }
  const signed=fields.get("oauth_query")??"";
  if(signed && !(await checkedOAuthQuery(identity,signed))) {
    return page("Invalid authorization request","Restart the connection from your AI client.",400);
  }
  return fields;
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
  const fields=await signedLoginForm(request,identity,publicOrigin);
  if(fields instanceof Response) return fields;
  const signed=fields.get("oauth_query")??"";
  const authResponse=await identity.handler(new Request(publicOrigin+"/api/auth/sign-in/social",{
    method:"POST",
    headers:{
      "Content-Type":"application/json",
      "Origin":publicOrigin,
      ...(request.headers.get("cookie")?{"Cookie":request.headers.get("cookie")!}:{})
    },
    body:JSON.stringify({provider,callbackURL:publicOrigin+"/projects",...(signed?{oauth_query:signed}:{})})
  }));
  return approvedProviderRedirect(authResponse,provider);
}

/** The former overview address. Saved links and sign-in returns continue to the projects. */
function accountRedirect(request:Request,origin:string):Response {
  const cliRequest=readCliReturnCookie(request,origin);
  const headers=new Headers({"Cache-Control":"no-store",
    Location:cliRequest?"/api/owner/cli/approve?request_id="+cliRequest:"/projects"});
  if(cliRequest)headers.append("Set-Cookie",cliReturnCookie(origin,"",0));
  return new Response(null,{status:303,headers});
}
/** Ends this browser's session. AI apps and computers keep their own access. */
async function signOut(request:Request,identity:BrowserIdentity,origin:string):Promise<Response> {
  if(request.headers.get("origin")!==origin)return page("Forbidden","Sign out from the Settings page.",403);
  const reply=await identity.handler(new Request(origin+"/api/auth/sign-out",{method:"POST",headers:{
    "Content-Type":"application/json","Origin":origin,"Cookie":request.headers.get("cookie")??""},body:"{}"}));
  if(!reply.ok)return page("You are still signed in","Signing out did not work. Try again.",502);
  const headers=new Headers({Location:"/","Cache-Control":"no-store"});
  for(const cookie of reply.headers.getSetCookie())headers.append("Set-Cookie",cookie);
  return new Response(null,{status:303,headers});
}

async function usagePage(request:Request,identity:BrowserIdentity,origin:string,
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
    const names=await clientNames(identity,origin,[...new Set([...summary?.byClient??[],...recent]
      .map(entry=>entry.clientId))],request.headers.get("cookie")??"");
    return new Response(renderUsagePage(summary?{summary,recent,names}:null,email,allTime??undefined,monthly),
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
    return page("Forbidden","Start from the Settings page.",403);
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
    body:JSON.stringify({provider,callbackURL:publicOrigin+"/settings",disableRedirect:true})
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
async function settingsPage(request:Request,identity:BrowserIdentity,origin:string,pages:BrowserPageServices={}):Promise<Response>{
  const {admin,nativeWriteAvailable,billing}=pages;
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user)return new Response(null,{status:303,headers:{"Location":"/sign-in","Cache-Control":"no-store"}});
  const url=new URL(request.url);
  const returned=returnFromPayment(url,session.user.id,billing);
  if(returned)return returned;
  const plan=await planView(url,session.user.id,billing);
  const email=session.user.email??undefined;
  // Offer deletion only where the server can perform it; /account/delete rechecks.
  let deletion:"available"|"protected"|undefined;
  if(admin)deletion=isProtectedAccount(admin.allowlist,email??"")?"protected":"available";
  // The page still works without this list; it only hides which methods are connected.
  const accounts=await identity.api?.listUserAccounts?.({headers:request.headers}).catch(()=>null)??null;
  const linked=accounts?.map(account=>account.providerId)
    .filter((provider):provider is SocialName=>provider==="google"||provider==="github");
  const demo=email===reviewEmail(origin);
  const body=renderSettings({identity:email??session.user.name??undefined,deletion,
    remoteEditing:nativeWriteAvailable,providers:linked&&!demo?availableProviders(identity):[],linked,
    sandbox:identity.localDevSandbox===true,plan});
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(body,{status:200,headers:plan?planPageHeaders:htmlHeaders});
}
export type BrowserPageServices={
  admin?:OwnerAdminServices;
  nativeWriteAvailable?:boolean;
  review?:ReviewSignIn;
  billing?:BillingServices;
};
export async function browserResponse(request:Request,identity:BrowserIdentity,publicOrigin:string,usage?:UsagePort,pages?:BrowserPageServices):Promise<Response|null> {
  const url=new URL(request.url);
  if(url.pathname==="/sign-in"||url.pathname===REVIEW_PATH)
    return signInResponse(request,url,identity,publicOrigin,pages?.review);
  const provider=socialProvider(url.pathname,"/auth/start/");
  if(provider)return socialResponse(request,identity,publicOrigin,provider,startSocialLogin,"/sign-in");
  const linkProvider=socialProvider(url.pathname,"/auth/link/");
  if(linkProvider)return socialResponse(request,identity,publicOrigin,linkProvider,startSocialLink,"/settings");
  if((url.pathname==="/account"||url.pathname==="/overview") && request.method==="GET") return accountRedirect(request,publicOrigin);
  if(url.pathname==="/sign-out" && request.method==="POST") return signOut(request,identity,publicOrigin);
  if(url.pathname==="/usage" && request.method==="GET") return usagePage(request,identity,publicOrigin,usage);
  if(url.pathname==="/settings" && request.method==="GET")return settingsPage(request,identity,publicOrigin,pages);
  if(url.pathname.startsWith("/billing/"))return billingResponse(request,url.pathname,identity,publicOrigin,pages?.billing);
  return accountBrowserResponse(request,identity,publicOrigin,pages?.admin,pages?.billing);
}
