import {createHash} from "node:crypto";
import type {BillingServices} from "./billing-browser.js";
import type {BrowserIdentity} from "./browser.js";
import {renderNotice} from "./browser-ui.js";
import {isCloudServiceOwner,isProtectedAccount,type OwnerAdminServices} from "./owner-admin.js";
import {
  ADMIN_PAGE_SIZE,renderAccountDeletedPage,renderAccountDeletionPage,
  renderAdminAccountPage,renderAdminPage
} from "./owner-admin-ui.js";
import {pageHeaders} from "./page-headers.js";

/** Account administration and self-service deletion. Every check is server side. */
type Context={
  request:Request;identity:BrowserIdentity;origin:string;url:URL;admin:OwnerAdminServices;
  billing?:BillingServices;
};
type Viewer={id:string;email:string;owner:boolean};

const DONE:ReadonlyMap<string,string>=new Map([
  ["blocked","Account blocked. Its sessions, tokens, devices and permissions were revoked."],
  ["unblocked","Account unblocked. It can sign in again; devices and permissions stay revoked."],
  ["deleted","Account and its data were deleted."]
]);
const ACTIONS=new Set(["block","unblock","delete"]);
const CONFIRM_ERROR="Type the account e-mail exactly to confirm.";

// Bodies are server-rendered React markup; React escapes every account value.
function html(body:string,status=200):Response{
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(body,{status,headers:pageHeaders});
}
function notice(title:string,message:string,status:number):Response{
  return html(renderNotice(title,message),status);
}
function redirect(location:string):Response{
  return new Response(null,{status:303,headers:{Location:location,"Cache-Control":"no-store"}});
}
const notFound=()=>notice("Not found","This page is not available.",404);
const unavailable=()=>notice("Admin unavailable",
  "Account management is not available right now. Nothing was changed.",503);

async function viewer({request,identity,admin}:Context):Promise<Viewer|null>{
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user?.id)return null;
  // The stored account is authoritative over values cached in the session.
  const account=await admin.store.account(session.user.id);
  const email=account?.email??session.user.email??"";
  const verified=account?account.emailVerified:session.user.emailVerified===true;
  return {id:session.user.id,email,owner:isCloudServiceOwner(admin.allowlist,email,verified)};
}

/** A first-party urlencoded form with no unexpected or repeated fields. */
async function formFields({request,origin}:Context,
  allowed:readonly string[]):Promise<URLSearchParams|{status:number;message:string}>{
  if(request.headers.get("origin")!==origin)return {status:403,message:"Start from this site."};
  if(request.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return {status:415,message:"Invalid request."};
  const raw=await request.text();
  if(raw.length>2048)return {status:413,message:"Request too large."};
  const fields=new URLSearchParams(raw);
  const names=[...fields.keys()];
  if(new Set(names).size!==names.length||!names.every(name=>allowed.includes(name)))
    return {status:400,message:"Unexpected form fields."};
  return fields;
}

/** Deleting such an account would leave its owner paying for something they can no longer reach. */
async function planRenews({billing}:Context,userId:string):Promise<boolean>{
  const plan=await billing?.plans.current(userId);
  return plan?.tier==="pro"&&!plan.cancelled&&plan.expiresAt!==null;
}

function confirmed(value:string|null,email:string):boolean{
  return value!==null&&value.trim().toLowerCase()===email.trim().toLowerCase();
}

/** Metadata-only operator log: an opaque reference, never an e-mail address. */
function audit(action:string,userId:string):void{
  const reference=createHash("sha256").update(userId).digest("hex").slice(0,12);
  process.stdout.write("Cloud account "+action+" ref="+reference+"\n");
}

async function accountList(context:Context,me:Viewer):Promise<Response>{
  const {url,admin}=context;
  const query=(url.searchParams.get("q")??"").trim().slice(0,120);
  const requested=Number(url.searchParams.get("page")??"1");
  const page=Number.isSafeInteger(requested)&&requested>0&&requested<=100_000?requested:1;
  const [overview,accounts]=await Promise.all([
    admin.store.overview(),
    admin.store.listUsers({query,offset:(page-1)*ADMIN_PAGE_SIZE,limit:ADMIN_PAGE_SIZE})
  ]);
  return html(renderAdminPage({
    userEmail:me.email,query,page,overview,accounts,
    isOwner:email=>isProtectedAccount(admin.allowlist,email),
    notice:url.searchParams.get("done")==="deleted"?DONE.get("deleted"):undefined
  }));
}

async function accountDetail(context:Context,me:Viewer,id:string,
  extra:{notice?:string;error?:string;status?:number}={}):Promise<Response>{
  const account=await context.admin.store.detail(id);
  if(!account)return notFound();
  const owner=account.id===me.id||isProtectedAccount(context.admin.allowlist,account.email);
  return html(renderAdminAccountPage({
    userEmail:me.email,account,owner,notice:extra.notice,error:extra.error
  }),extra.status??200);
}

async function accountAction(context:Context,me:Viewer,action:string):Promise<Response>{
  const fields=await formFields(context,action==="unblock"?["id"]:["id","confirm"]);
  if(!(fields instanceof URLSearchParams))return notice("Request refused",fields.message,fields.status);
  const id=fields.get("id")??"";
  if(!id||id.length>256)return notFound();
  const {admin}=context;
  const target=await admin.store.account(id);
  if(!target)return notFound();
  if(id===me.id||isProtectedAccount(admin.allowlist,target.email))
    return notice("Not allowed","Service owner accounts cannot be blocked or deleted.",409);
  if(action!=="unblock"&&!confirmed(fields.get("confirm"),target.email))
    return accountDetail(context,me,id,{error:CONFIRM_ERROR,status:400});
  if(action==="delete"&&await planRenews(context,id))
    return accountDetail(context,me,id,{error:"This account pays for a plan that renews. Cancel the plan first.",status:409});
  let done:boolean;
  if(action==="block")done=await admin.lifecycle.block(id);
  else if(action==="unblock")done=await admin.lifecycle.unblock(id);
  else done=await admin.lifecycle.erase(id);
  if(!done)return accountDetail(context,me,id,{error:"Nothing changed. Reload and try again.",status:409});
  audit(action,id);
  if(action==="delete")return redirect("/admin?done=deleted");
  return redirect("/admin/account?id="+encodeURIComponent(id)+"&done="+action+"ed");
}

async function adminRoute(context:Context):Promise<Response|null>{
  const {url,request}=context;
  const action=url.pathname.startsWith("/admin/account/")?url.pathname.slice("/admin/account/".length):"";
  const isAction=request.method==="POST"&&ACTIONS.has(action);
  const isPage=request.method==="GET"&&(url.pathname==="/admin"||url.pathname==="/admin/account");
  if(!isAction&&!isPage)return null;
  const me=await viewer(context);
  if(!me)return redirect("/sign-in");
  if(!me.owner)return notFound();
  if(isAction)return accountAction(context,me,action);
  if(url.pathname==="/admin")return accountList(context,me);
  const done=url.searchParams.get("done")??"";
  return accountDetail(context,me,url.searchParams.get("id")??"",{notice:DONE.get(done)});
}

/** Expire the Better Auth session cookie; the session row is already gone. */
function signedOutHeaders():Headers{
  const answer=new Headers(pageHeaders);
  const expired="=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax";
  answer.append("Set-Cookie","better-auth.session_token"+expired);
  answer.append("Set-Cookie","__Secure-better-auth.session_token"+expired+"; Secure");
  return answer;
}

async function selfDeletion(context:Context):Promise<Response|null>{
  const {request,admin}=context;
  if(request.method!=="GET"&&request.method!=="POST")return null;
  const me=await viewer(context);
  if(!me)return redirect("/sign-in");
  const owner=isProtectedAccount(admin.allowlist,me.email);
  const renewing=!owner&&await planRenews(context,me.id);
  if(request.method==="GET")
    return html(renderAccountDeletionPage({email:me.email,owner,renewing}));
  // No account id is accepted: this form can only delete the signed-in account.
  const fields=await formFields(context,["confirm"]);
  if(!(fields instanceof URLSearchParams))return notice("Request refused",fields.message,fields.status);
  if(owner||renewing)return html(renderAccountDeletionPage({email:me.email,owner,renewing}),409);
  if(!confirmed(fields.get("confirm"),me.email))
    return html(renderAccountDeletionPage({email:me.email,owner,error:CONFIRM_ERROR}),400);
  if(!await admin.lifecycle.erase(me.id))return notFound();
  audit("self-delete",me.id);
  return new Response(renderAccountDeletedPage(),
    {status:200,headers:signedOutHeaders()});
}

export async function accountBrowserResponse(request:Request,identity:BrowserIdentity,origin:string,
  admin?:OwnerAdminServices,billing?:BillingServices):Promise<Response|null>{
  const url=new URL(request.url);
  const selfService=url.pathname==="/account/delete";
  if(!selfService&&url.pathname!=="/admin"&&!url.pathname.startsWith("/admin/"))return null;
  if(!admin){
    const session=await identity.api?.getSession({headers:request.headers});
    return session?.user?notFound():redirect("/sign-in");
  }
  const context={request,identity,origin,url,admin,billing};
  try{
    return selfService?await selfDeletion(context):await adminRoute(context);
  }catch{
    return unavailable();
  }
}
