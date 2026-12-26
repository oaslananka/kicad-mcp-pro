import assert from "node:assert/strict";
import {test} from "node:test";
import {AccountPlans,billingFromEnvironment} from "../src/account-plans.js";

const settings={url:"https://billing.example/sandbox",token:"test-service-key"};
const free={tier:"free",limit:2,expires_at:null,cancelled:false,upgrade_limit:50};
const pro={tier:"pro",limit:50,expires_at:"2027-01-26T00:00:00Z",cancelled:false,upgrade_limit:null};
const MINUTE=60_000,HOUR=60*MINUTE;

/** A fake billing server and a clock that only the test moves. */
function service(...first:unknown[]){
  const answers=[...first];
  const calls:Array<{url:string;init:RequestInit}>=[];
  let time=Date.UTC(2026,11,26);
  const plans=new AccountPlans(settings,async(url,init)=>{
    calls.push({url:String(url),init:init!});
    const answer=answers.length>1?answers.shift():answers[0];
    if(answer instanceof Error)throw answer;
    if(typeof answer==="number")return new Response("{}",{status:answer});
    return Response.json(answer);
  },()=>time);
  return {plans,calls,wait:(ms:number)=>{time+=ms;},answer:(value:unknown)=>{answers.splice(0,answers.length,value);}};
}

test("billing is off without its settings and refuses half or unsafe ones",()=>{
  assert.equal(billingFromEnvironment({}),undefined);
  assert.equal(billingFromEnvironment({BILLING_SERVICE_URL:" ",BILLING_SERVICE_TOKEN:""}),undefined);
  assert.deepEqual(billingFromEnvironment({BILLING_SERVICE_URL:" https://billing.example/sandbox/ ",BILLING_SERVICE_TOKEN:" key\n"}),
    {url:"https://billing.example/sandbox",token:"key"});
  for(const url of ["","http://billing.example","not an address","https://user@billing.example","https://billing.example/?a=1"])
    assert.throws(()=>billingFromEnvironment({BILLING_SERVICE_URL:url,BILLING_SERVICE_TOKEN:"private-key"}),
      (error:Error)=>/BILLING_SERVICE_URL/.test(error.message)&&!error.message.includes("private-key"));
  assert.throws(()=>billingFromEnvironment({BILLING_SERVICE_URL:"https://billing.example"}),/belong together/);
});

test("a plan is read with the internal account id and kept for a minute",async()=>{
  const {plans,calls,wait}=service(free);
  assert.deepEqual(await plans.current("user-1"),{tier:"free",requestLimit:2,expiresAt:null,cancelled:false,upgradeLimit:50});
  wait(MINUTE-1);
  await plans.current("user-1");
  assert.equal(calls.length,1);
  wait(1);
  await plans.current("user-1");
  assert.equal(calls.length,2);
  const [{url,init}]=calls;
  assert.equal(url,"https://billing.example/sandbox/v1/products/kicad-mcp-pro/entitlement");
  assert.equal(init.body,'{"user_id":"user-1"}');
  assert.equal(new Headers(init.headers).get("authorization"),"Bearer test-service-key");
  assert.equal(init.redirect,"error");
});

test("a product that is not set up gives no plan, and an upgrade is offered only when it can be bought",async()=>{
  assert.equal(await service({...free,limit:0}).plans.current("u"),undefined);
  assert.equal((await service({...free,upgrade_limit:null}).plans.current("u"))?.upgradeLimit,null);
  assert.equal((await service({...free,upgrade_limit:2}).plans.current("u"))?.upgradeLimit,null);
  assert.equal((await service({...pro,cancelled:true}).plans.current("u"))?.cancelled,true);
});

test("an outage keeps the last known plan for 72 hours and then lifts the limit",async()=>{
  const {plans,calls,wait,answer}=service(pro);
  await plans.current("u");
  for(const failure of [new Error("offline"),503,{tier:"gold",limit:9}]){
    answer(failure);
    wait(MINUTE);
    assert.equal((await plans.current("u"))?.requestLimit,50);
  }
  const asked=calls.length;
  await plans.current("u");
  assert.equal(calls.length,asked,"a service that is down is not asked on every page");
  wait(72*HOUR);
  assert.equal(await plans.current("u"),undefined);
  assert.equal(await service(new Error("offline")).plans.current("u"),undefined,"no earlier answer, no limit");
});

test("after a payment page was opened, the change shows up within seconds",async()=>{
  const {plans,calls,wait,answer}=service(free);
  await plans.current("u");
  answer({url:"https://sandbox.polar.sh/checkout/polar_c_1"});
  assert.equal(await plans.paymentPage("checkout","u"),"https://sandbox.polar.sh/checkout/polar_c_1");
  assert.equal(calls.at(-1)?.init.body,'{"user_id":"u","all_plans":true}');
  answer(pro);
  wait(5_000);
  assert.equal((await plans.current("u"))?.tier,"pro");
  answer(free);
  wait(5_000);
  assert.equal((await plans.current("u"))?.tier,"free");
  wait(HOUR);
  await plans.current("u");
  const asked=calls.length;
  wait(30_000);
  await plans.current("u");
  assert.equal(calls.length,asked,"later the usual minute applies again");
});

test("only pages of the payment provider are opened",async()=>{
  for(const url of ["https://polar.sh.attacker.example/","https://notpolar.sh/","http://polar.sh/","https://a@polar.sh/",
    "https://polar.sh:8443/","javascript:alert(1)",undefined])
    await assert.rejects(service({url}).plans.paymentPage("portal","u"),/Unexpected payment page address/);
  assert.equal(await service({url:"https://polar.sh/x"}).plans.paymentPage("portal","u"),"https://polar.sh/x");
});
