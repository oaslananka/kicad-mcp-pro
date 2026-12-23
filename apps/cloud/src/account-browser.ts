import {createHash} from "node:crypto";
import type {BrowserIdentity} from "./browser.js";
import {renderNotice} from "./browser-ui.js";
import {isCloudServiceOwner,isProtectedAccount,type OwnerAdminServices} from "./owner-admin.js";
import {
  ADMIN_PAGE_SIZE,renderAccountDeletedPage,renderAccountDeletionPage,
  renderAdminAccountPage,renderAdminPage
} from "./owner-admin-ui.js";

/** Account administration and self-service deletion. Every check is server side. */
type Context={
  request:Request;identity:BrowserIdentity;origin:string;url:URL;admin:OwnerAdminServices;
  headers:Record<string,string>;
};
type Viewer={id:string;email:string;owner:boolean};

const DONE:Readonly<Record<string,string>>={
  blocked:"Account blocked. Its sessions, tokens, devices and permissions were revoked.",
  unblocked:"Account unblocked. It can sign in again; devices and permissions stay revoked.",
  deleted:"Account and its data were deleted."
};
const ACTIONS=new Set(["block","unblock","delete"]);
const CONFIRM_ERROR="Type the account e-mail exactly to confirm.";

function html(context:Context,body:string,status=200):Response{
  // Server-rendered React markup; all account values are escaped by React.
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(body,{status,headers:context.headers});
}
function notice(context:Context,title:string,message:string,status:number):Response{
  return html(context,renderNotice(title,message),status);
}
function redirect(location:string):Response{
  return new Response(null,{status:303,headers:{Location:location,"Cache-Control":"no-store"}});
}
const notFound=(context:Context)=>notice(context,"Not found","This page is not available.",404);
const unavailable=(context:Context)=>notice(context,"Admin unavailable",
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
  return html(context,renderAdminPage({
    userEmail:me.email,query,page,overview,accounts,
    isOwner:email=>isProtectedAccount(admin.allowlist,email),
    notice:url.searchParams.get("done")==="deleted"?DONE.deleted:undefined
  }));
}

async function accountDetail(context:Context,me:Viewer,id:string,
  extra:{notice?:string;error?:string;status?:number}={}):Promise<Response>{
  const account=await context.admin.store.detail(id);
  if(!account)return notFound(context);
  const owner=account.id===me.id||isProtectedAccount(context.admin.allowlist,account.email);
  return html(context,renderAdminAccountPage({
    userEmail:me.email,account,owner,notice:extra.notice,error:extra.error
  }),extra.status??200);
}

async function accountAction(context:Context,me:Viewer,action:string):Promise<Response>{
  const fields=await formFields(context,action==="unblock"?["id"]:["id","confirm"]);
  if(!(fields instanceof URLSearchParams))return notice(context,"Request refused",fields.message,fields.status);
  const id=fields.get("id")??"";
  if(!id||id.length>256)return notFound(context);
  const {admin}=context;
  const target=await admin.store.account(id);
  if(!target)return notFound(context);
  if(id===me.id||isProtectedAccount(admin.allowlist,target.email))
    return notice(context,"Not allowed","Service owner accounts cannot be blocked or deleted.",409);
  if(action!=="unblock"&&!confirmed(fields.get("confirm"),target.email))
    return accountDetail(context,me,id,{error:CONFIRM_ERROR,status:400});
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
  if(!me.owner)return notFound(context);
  if(isAction)return accountAction(context,me,action);
  if(url.pathname==="/admin")return accountList(context,me);
  const done=url.searchParams.get("done")??"";
  return accountDetail(context,me,url.searchParams.get("id")??"",
    {notice:Object.hasOwn(DONE,done)?DONE[done]:undefined});
}

/** Expire the Better Auth session cookie; the session row is already gone. */
function signedOutHeaders(headers:Record<string,string>):Headers{
  const answer=new Headers(headers);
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
  if(request.method==="GET")
    return html(context,renderAccountDeletionPage({email:me.email,owner}));
  // No account id is accepted: this form can only delete the signed-in account.
  const fields=await formFields(context,["confirm"]);
  if(!(fields instanceof URLSearchParams))return notice(context,"Request refused",fields.message,fields.status);
  if(owner)return html(context,renderAccountDeletionPage({email:me.email,owner}),409);
  if(!confirmed(fields.get("confirm"),me.email))
    return html(context,renderAccountDeletionPage({email:me.email,owner,error:CONFIRM_ERROR}),400);
  if(!await admin.lifecycle.erase(me.id))return notFound(context);
  audit("self-delete",me.id);
  return new Response(renderAccountDeletedPage(),
    {status:200,headers:signedOutHeaders(context.headers)});
}

export async function accountBrowserResponse(request:Request,identity:BrowserIdentity,origin:string,
  headers:Record<string,string>,admin?:OwnerAdminServices):Promise<Response|null>{
  const url=new URL(request.url);
  const selfService=url.pathname==="/account/delete";
  if(!selfService&&url.pathname!=="/admin"&&!url.pathname.startsWith("/admin/"))return null;
  const context={request,identity,origin,url,headers,admin:admin!};
  if(!admin){
    const session=await identity.api?.getSession({headers:request.headers});
    return session?.user?notFound(context):redirect("/sign-in");
  }
  try{
    return selfService?await selfDeletion(context):await adminRoute(context);
  }catch{
    return unavailable(context);
  }
}
