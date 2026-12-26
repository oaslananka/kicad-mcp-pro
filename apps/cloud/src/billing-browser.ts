import type {AccountPlan,AccountPlans,PaymentPage} from "./account-plans.js";
import type {BrowserIdentity} from "./browser.js";
import {renderNotice} from "./browser-ui.js";
import {pageHeaders} from "./page-headers.js";

/** Present only on a hosted installation that is connected to the billing service. */
export type BillingServices=Readonly<{
  plans:Pick<AccountPlans,"current"|"paymentPage"|"expectChange">;
  connectedProjects:(ownerSub:string)=>Promise<number>;
}>;
export type PlanView=Readonly<{plan:AccountPlan;used:number;confirming:boolean}>;

const PAGES:ReadonlyMap<string,PaymentPage>=new Map([
  ["/billing/checkout","checkout"],["/billing/portal","portal"]]);
/** Chrome applies form-action to the redirect that follows a form, so the payment pages must be named. */
export const planPageHeaders={...pageHeaders,
  "Content-Security-Policy":pageHeaders["Content-Security-Policy"].replace(
    "form-action 'self'","form-action 'self' https://polar.sh https://*.polar.sh")};

function notice(title:string,message:string,status:number):Response{
  // eslint-disable-next-line xss/no-mixed-html
  return new Response(renderNotice(title,message),{status,headers:pageHeaders});
}
function redirect(location:string):Response{
  return new Response(null,{status:303,headers:{Location:location,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}});
}

/** The Upgrade and Manage billing buttons. The answer is a fresh link that is never stored. */
export async function billingResponse(request:Request,path:string,identity:BrowserIdentity,origin:string,
  billing?:BillingServices):Promise<Response|null>{
  const kind=PAGES.get(path);
  if(!billing||!kind)return null;
  if(request.method==="GET")return redirect("/settings");
  if(request.method!=="POST")return null;
  if(request.headers.get("origin")!==origin)return notice("Forbidden","Start from the Settings page.",403);
  if(request.headers.get("content-type")?.split(";")[0].trim()!=="application/x-www-form-urlencoded")
    return notice("Unsupported request","Start from the Settings page.",415);
  if((await request.text()).length)return notice("Invalid request","Start from the Settings page.",400);
  const session=await identity.api?.getSession({headers:request.headers});
  if(!session?.user?.id)return redirect("/sign-in");
  try{return redirect(await billing.plans.paymentPage(kind,session.user.id));}
  catch{return notice("Billing is not available right now","Nothing was charged or changed. Try again later.",503);}
}

/**
 * Coming back from the payment page proves nothing: it only means that a new answer may
 * be on its way. The provider adds a token to the address, which must not stay there.
 */
export function returnFromPayment(url:URL,userId:string,billing?:BillingServices):Response|null{
  if(!billing||!url.searchParams.has("customer_session_token"))return null;
  billing.plans.expectChange(userId);
  return redirect("/settings?billing=returned");
}

/** Undefined hides the plan: no billing here, no plan for this account, or no answer. */
export async function planView(url:URL,userId:string,billing?:BillingServices):Promise<PlanView|undefined>{
  const plan=await billing?.plans.current(userId);
  if(!billing||!plan)return undefined;
  const used=await billing.connectedProjects(userId);
  return {plan,used,confirming:plan.tier==="free"&&url.searchParams.get("billing")==="returned"};
}
