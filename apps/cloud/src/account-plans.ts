/** What the billing service says about one account. The numbers are managed there, never here. */
export type AccountPlan=Readonly<{
  tier:"free"|"pro";
  /** Requests in one calendar month. */
  requestLimit:number;
  expiresAt:string|null;
  /** The buyer cancelled: the plan ends at expiresAt instead of renewing. */
  cancelled:boolean;
  /** Request limit after an upgrade; null while no upgrade can be bought. */
  upgradeLimit:number|null;
}>;
export type BillingSettings=Readonly<{url:string;token:string}>;
export type PaymentPage="checkout"|"portal";
type CachedPlan=Readonly<{
  plan:AccountPlan|undefined;
  refreshAfter:number;
  /** When the service last confirmed this plan. */
  confirmedAt:number;
  /** Until then a purchase or cancellation may arrive, so answers are kept only briefly. */
  changingUntil:number;
}>;

const PRODUCT="kicad-mcp-pro";
const FRESH_MS=60_000;
const RETRY_MS=15_000;
const CHANGING_MS=15*60_000;
const CHANGING_FRESH_MS=5_000;
/** Keep the last confirmed plan this long while the billing service cannot be reached. */
const STALE_MS=72*3_600_000;
const TIMEOUT_MS=4_000;
const MAX_CACHED_PLANS=5_000;

/** Undefined when not configured, as in every self-hosted installation. A partial setting stops startup. */
export function billingFromEnvironment(env:NodeJS.ProcessEnv):BillingSettings|undefined{
  const address=(env.BILLING_SERVICE_URL??"").trim(),token=(env.BILLING_SERVICE_TOKEN??"").trim();
  if(!address&&!token)return undefined;
  if(!address||!token)throw new Error("BILLING_SERVICE_URL and BILLING_SERVICE_TOKEN belong together");
  const url=URL.canParse(address)?new URL(address):null;
  if(url?.protocol!=="https:"||url.username||url.password||url.search||url.hash)
    throw new Error("BILLING_SERVICE_URL must be a plain https address");
  return {url:url.href.endsWith("/")?url.href.slice(0,-1):url.href,token};
}

function positiveInteger(value:unknown):number|null{
  return typeof value==="number"&&Number.isSafeInteger(value)&&value>0?value:null;
}
/** A limit of zero means the product is not set up yet, so no plan applies. */
function parsePlan(body:Record<string,unknown>):AccountPlan|undefined{
  const {tier}=body;
  if(tier!=="free"&&tier!=="pro")throw new Error("Unexpected billing answer");
  const requestLimit=positiveInteger(body.limit);
  if(requestLimit===null)return undefined;
  const upgrade=tier==="free"?positiveInteger(body.upgrade_limit):null;
  return {tier,requestLimit,
    expiresAt:typeof body.expires_at==="string"?body.expires_at:null,
    cancelled:tier==="pro"&&body.cancelled===true,
    upgradeLimit:upgrade!==null&&upgrade>requestLimit?upgrade:null};
}
/** Only the payment provider's own pages may be opened from a billing answer. */
function paymentPageUrl(value:unknown):string{
  const url=typeof value==="string"&&URL.canParse(value)?new URL(value):null;
  const trusted=url!==null&&(url.hostname==="polar.sh"||url.hostname.endsWith(".polar.sh"));
  if(!trusted||url.protocol!=="https:"||url.port||url.username||url.password)
    throw new Error("Unexpected payment page address");
  return url.href;
}

/** Client for the central billing service. An unreachable service never blocks an account. */
export class AccountPlans {
  private readonly cache=new Map<string,CachedPlan>();
  constructor(private readonly settings:BillingSettings,
    private readonly request:typeof fetch=fetch,private readonly now:()=>number=Date.now){}

  /** Undefined means that no plan and no limit apply to this account right now. */
  async current(userId:string):Promise<AccountPlan|undefined>{
    const cached=this.cache.get(userId);
    if(cached&&this.now()<cached.refreshAfter)return cached.plan;
    let plan:AccountPlan|undefined;
    try{plan=parsePlan(await this.call("entitlement",userId));}
    catch{return this.lastKnown(userId);}
    const now=this.now(),changingUntil=this.cache.get(userId)?.changingUntil??0;
    this.remember(userId,{plan,confirmedAt:now,changingUntil,
      refreshAfter:now+(now<changingUntil?CHANGING_FRESH_MS:FRESH_MS)});
    return plan;
  }

  /** Address of the provider's page where this account buys, changes or cancels a plan. */
  async paymentPage(kind:PaymentPage,userId:string):Promise<string>{
    this.expectChange(userId);
    return paymentPageUrl((await this.call(kind,userId)).url);
  }

  /** What is bought or cancelled reaches the billing service a little later, so ask again soon. */
  expectChange(userId:string):void{
    const cached=this.cache.get(userId),confirmedAt=cached?.confirmedAt??0;
    this.remember(userId,{plan:cached?.plan,confirmedAt,
      refreshAfter:Math.min(cached?.refreshAfter??0,confirmedAt+CHANGING_FRESH_MS),
      changingUntil:this.now()+CHANGING_MS});
  }

  private lastKnown(userId:string):AccountPlan|undefined{
    process.stderr.write("Billing service did not answer; keeping the last known plan\n");
    const now=this.now(),cached=this.cache.get(userId);
    const usable=cached&&now-cached.confirmedAt<STALE_MS?cached:undefined;
    this.remember(userId,{plan:usable?.plan,confirmedAt:usable?.confirmedAt??0,
      refreshAfter:now+RETRY_MS,changingUntil:cached?.changingUntil??0});
    return usable?.plan;
  }

  private async call(operation:"entitlement"|PaymentPage,userId:string):Promise<Record<string,unknown>>{
    const response=await this.request(this.settings.url+"/v1/products/"+PRODUCT+"/"+operation,{
      method:"POST",redirect:"error",
      headers:{"Authorization":"Bearer "+this.settings.token,"Content-Type":"application/json"},
      // The buyer picks the billing period on the payment page, which shows the prices.
      body:JSON.stringify({user_id:userId,...(operation==="checkout"?{all_plans:true}:{})}),
      signal:AbortSignal.timeout(operation==="entitlement"?TIMEOUT_MS:TIMEOUT_MS*3)
    });
    if(!response.ok)throw new Error("Billing service answered "+response.status);
    const body:unknown=await response.json();
    if(!body||typeof body!=="object")throw new Error("Unexpected billing answer");
    return body as Record<string,unknown>;
  }

  private remember(userId:string,entry:CachedPlan):void{
    this.cache.delete(userId);
    this.cache.set(userId,entry);
    if(this.cache.size<=MAX_CACHED_PLANS)return;
    const oldest=this.cache.keys().next().value;
    if(oldest!==undefined)this.cache.delete(oldest);
  }
}
