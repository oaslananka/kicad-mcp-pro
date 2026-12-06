import assert from "node:assert/strict";
import {test} from "node:test";
import candidate,{handleCandidate} from "../infra/edge-worker/candidate.mjs";
import {auditCloudflareEdge} from "../scripts/cloudflare-edge-contract.mjs";

const origin="https://kicad-mcp-pro.oaslananka.dev";
const host=new URL(origin).hostname;
const visitor=[192,0,2,4].join(".");
const routes=[
  ["challenge","POST","/api/v1/pairing/device/challenge","CHALLENGE_EDGE_RULE_MISSING"],
  ["status","POST","/api/v1/pairing/device/status","STATUS_EDGE_RULE_MISSING"],
  ["redeem","POST","/api/v1/pairing/device/redeem","REDEEM_EDGE_RULE_MISSING"],
  ["project","POST","/api/v1/pairing/device/project","PROJECT_EDGE_RULE_MISSING"],
  ["inventory","POST","/api/v1/pairing/device/inventory","INVENTORY_EDGE_RULE_MISSING"],
  ["wss","GET","/api/v1/connector/ws","WSS_EDGE_RULE_MISSING"]
];
function request(method,path){
  const headers={"CF-Connecting-IP":visitor};
  if(method==="GET")headers.Upgrade="websocket";
  return new Request(origin+path,{method,headers});
}
function rules(){
  return routes.map(([,method,path])=>({
    enabled:true,action:"block",
    expression:'http.host eq "'+host+'" and http.request.uri.path eq "'+path+'" and http.request.method eq "'+method+'"',
    characteristics:["ip.src","cf.colo.id"],period:10,requestsPerPeriod:5
  }));
}
for(const [name,method,path,missing] of routes){
  test("offline candidate protects "+name+" with both quotas",async()=>{
    const calls=[];
    const allow={limit:async({key})=>{calls.push(key);return {success:true}}};
    const prefix=name.toUpperCase();
    const env={[prefix+"_IP"]:allow,[prefix+"_GLOBAL"]:allow};
    const incoming=request(method,path);
    const ok=await handleCandidate(incoming,env,async forwarded=>{
      assert.equal(forwarded,incoming);
      return new Response(null,{status:204});
    });
    assert.equal(ok.status,204);
    assert.deepEqual(calls,[name+":"+visitor,name+":all"]);
    let blockedForwards=0;
    const fail=async()=>{blockedForwards++;return new Response(null,{status:204});};
    for(const suffix of ["_IP","_GLOBAL"]){
      const denied={...env,[prefix+suffix]:{limit:async()=>({success:false})}};
      assert.equal((await handleCandidate(incoming,denied,fail)).status,429);
      const absent={...env};
      delete absent[prefix+suffix];
      assert.equal((await handleCandidate(incoming,absent,fail)).status,503);
    }
    const wrong=request(method==="POST"?"GET":"POST",path);
    assert.equal((await handleCandidate(wrong,env,fail)).status,405);
    assert.equal(blockedForwards,0);
  });
  test("edge inventory reports missing "+name+" protection",()=>{
    const snapshot={hostname:host,rateLimiting:{inventoryStatus:"verified",plan:"enterprise",
      capacityVerified:true,rules:rules().filter(x=>!x.expression.includes('"'+path+'"'))}};
    const report=auditCloudflareEdge(snapshot);
    assert.equal(report.verdict,"BLOCKED");
    assert.ok(report.findings.includes(missing));
  });
}

test("default Worker forwarding preserves every exact method, route and request",async t=>{
  const forwarded=[];
  t.mock.method(globalThis,"fetch",async incoming=>{
    forwarded.push(incoming);
    return new Response(null,{status:204});
  });
  for(const [name,method,path] of routes){
    const allow={limit:async()=>({success:true})};
    const prefix=name.toUpperCase();
    const env={[prefix+"_IP"]:allow,[prefix+"_GLOBAL"]:allow};
    assert.equal((await candidate.fetch(request(method,path),env)).status,204);
    const actual=forwarded.at(-1);
    assert.equal(actual.url,origin+path);
    assert.equal(actual.method,method);
    assert.equal(actual.headers.get("CF-Connecting-IP"),visitor);
    if(method==="GET")assert.equal(actual.headers.get("Upgrade"),"websocket");
  }
  assert.equal(forwarded.length,routes.length);
});
