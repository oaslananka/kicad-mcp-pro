import assert from "node:assert/strict";
import {test} from "node:test";
import type {AccountPlan} from "../src/account-plans.js";
import type {BillingServices} from "../src/billing-browser.js";
import {browserResponse,type BrowserIdentity} from "../src/browser.js";
import type {OwnerAdminServices} from "../src/owner-admin.js";
import {parseOwnerAllowlist} from "../src/owner-allowlist.js";

const origin="https://cloud.example";
const free:AccountPlan={tier:"free",requestLimit:200,expiresAt:null,cancelled:false,upgradeLimit:3000};
const pro:AccountPlan={tier:"pro",requestLimit:3000,expiresAt:"2027-01-26T10:00:00Z",cancelled:false,upgradeLimit:null};
const email="member@example.com";

function identity(signedIn=true):BrowserIdentity{
  return {handler:async()=>new Response("unused"),
    api:{getSession:async()=>signedIn?{session:{id:"s"},user:{id:"member",email,emailVerified:true}}:null}
  } as unknown as BrowserIdentity;
}
function billing(plan:AccountPlan|undefined,used=1,page:()=>Promise<string>=async()=>"https://sandbox.polar.sh/checkout/x"){
  const calls:string[]=[];
  const services:BillingServices={requestsThisMonth:async()=>used,plans:{
    current:async()=>plan,
    paymentPage:(kind,user)=>{calls.push(kind+":"+user);return page();},
    expectChange:user=>{calls.push("change:"+user);}
  }};
  return {services,calls};
}
function send(path:string,services:BillingServices|undefined,options:{method?:string;headers?:Record<string,string>;body?:string;
  signedIn?:boolean;admin?:OwnerAdminServices}={}){
  const {method="GET",headers={},body,signedIn,admin}=options;
  return browserResponse(new Request(origin+path,{method,body,headers:method==="POST"?
    {Origin:origin,"Content-Type":"application/x-www-form-urlencoded",...headers}:headers}),
  identity(signedIn),origin,undefined,{billing:services,admin});
}
async function settings(services?:BillingServices,path="/settings"){
  const answer=await send(path,services);
  assert.equal(answer?.status,200);
  return {html:(await answer!.text()).replaceAll("<!-- -->",""),policy:answer!.headers.get("content-security-policy")??""};
}

test("without billing there are no plans and no billing pages",async()=>{
  const {html,policy}=await settings();
  assert.doesNotMatch(html,/id="plan"|Upgrade|billing/i);
  assert.doesNotMatch(policy,/polar/);
  for(const path of ["/billing/checkout","/billing/portal"])assert.equal(await send(path,undefined,{method:"POST",body:""}),null);
  const unlimited=await settings(billing(undefined).services);
  assert.doesNotMatch(unlimited.html,/id="plan"/);
});

test("Settings shows the plan, its use and only the actions that are possible",async()=>{
  const {html,policy}=await settings(billing(free).services);
  assert.match(html,/<strong>Free<\/strong>, with 1 of 200 requests used this month/);
  assert.match(html,/Pro includes 3,000 requests a month/);
  assert.match(html,/action="\/billing\/checkout"/);
  assert.doesNotMatch(html,/Manage billing|cannot use KiCad|\$\d/);
  assert.match(policy,/form-action 'self' https:\/\/polar\.sh https:\/\/\*\.polar\.sh/);

  const closed=await settings(billing({...free,upgradeLimit:null},201).services);
  assert.match(closed.html,/201 of 200 requests used/);
  assert.match(closed.html,/cannot use KiCad through Cloud until 1 \w+ \d{4}/);
  assert.doesNotMatch(closed.html,/Upgrade/);

  const paid=await settings(billing(pro).services);
  assert.match(paid.html,/<strong>Pro<\/strong>/);
  assert.match(paid.html,/Manage billing/);
  assert.doesNotMatch(paid.html,/Upgrade|Cancelled/);
  const ending=await settings(billing({...pro,cancelled:true}).services);
  assert.match(ending.html,/stays active until 26 January 2027 and does not renew/);
});

test("coming back from the payment page hides the provider's token and asks for the plan again",async()=>{
  const {services,calls}=billing(free);
  const answer=await send("/settings?customer_session_token=private",services);
  assert.equal(answer?.status,303);
  assert.equal(answer?.headers.get("location"),"/settings?billing=returned");
  assert.deepEqual(calls,["change:member"]);
  assert.match((await settings(services,"/settings?billing=returned")).html,/Your payment is being confirmed/);
  assert.doesNotMatch((await settings(billing(pro).services,"/settings?billing=returned")).html,/being confirmed/);
});

test("a payment page opens only from our own form for the signed-in account",async()=>{
  const {services,calls}=billing(free);
  const post={method:"POST",body:""};
  assert.equal((await send("/billing/checkout",services,{...post,headers:{Origin:"https://attacker.example"}}))?.status,403);
  assert.equal((await send("/billing/checkout",services,{...post,headers:{"Content-Type":"text/plain"}}))?.status,415);
  assert.equal((await send("/billing/checkout",services,{...post,body:"user_id=other"}))?.status,400);
  assert.equal((await send("/billing/checkout",services,{...post,signedIn:false}))?.headers.get("location"),"/sign-in");
  assert.equal((await send("/billing/checkout",services))?.headers.get("location"),"/settings");
  assert.equal(await send("/billing/other",services,post),null);
  assert.deepEqual(calls,[]);
  const opened=await send("/billing/checkout",services,post);
  assert.equal(opened?.status,303);
  assert.equal(opened?.headers.get("location"),"https://sandbox.polar.sh/checkout/x");
  await send("/billing/portal",services,post);
  assert.deepEqual(calls,["checkout:member","portal:member"]);
  const down=billing(free,1,async()=>{throw new Error("down");});
  assert.equal((await send("/billing/checkout",down.services,post))?.status,503);
});

test("an account with a plan that renews is not deleted before the plan is cancelled",async()=>{
  const erased:string[]=[];
  const admin={allowlist:parseOwnerAllowlist("owner@example.com"),
    store:{account:async()=>({email,emailVerified:true})},
    lifecycle:{erase:async(id:string)=>{erased.push(id);return true;}}} as unknown as OwnerAdminServices;
  const request={method:"POST",body:new URLSearchParams({confirm:email}).toString(),admin};
  const page=await send("/account/delete",billing(pro).services,{admin});
  const html=await page!.text();
  assert.match(html,/Cancel your plan first/);
  assert.doesNotMatch(html,/Delete my account/);
  assert.equal((await send("/account/delete",billing(pro).services,request))?.status,409);
  assert.deepEqual(erased,[]);
  // A cancelled plan, a permanent purchase, a free plan and an unknown plan never hold an account.
  for(const plan of [{...pro,cancelled:true},{...pro,expiresAt:null},free,undefined])
    assert.equal((await send("/account/delete",billing(plan).services,request))?.status,200);
  assert.equal(erased.length,4);
});
