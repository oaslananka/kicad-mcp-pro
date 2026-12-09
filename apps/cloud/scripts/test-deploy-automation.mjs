import assert from "node:assert/strict";
import {test} from "node:test";
import {
  planDopplerConfig,applyDopplerPlan,pickFreeSubnet,provisionTunnel
} from "./deploy-automation-lib.mjs";

const HOST={hostname:"kicad-vps",machineId:"0123456789abcdef0123456789abcdef"};
const ORIGIN="https://cloud.example.com";

function fakeRunner(names=[],subnets=[]){
  const calls=[];
  const run=async(command,args,options={})=>{
    calls.push({command,args,input:options.input});
    if(command==="doppler"&&args[0]==="secrets"&&args.includes("--only-names"))
      return {code:0,stdout:JSON.stringify(names)};
    if(command==="docker"&&args[0]==="network"&&args[1]==="ls")
      return {code:0,stdout:subnets.length?"abc\n":""};
    if(command==="docker"&&args[0]==="network"&&args[1]==="inspect")
      return {code:0,stdout:subnets.join(" ")+" "};
    return {code:0,stdout:""};
  };
  return {run,calls};
}

test("a free private /29 is chosen and Docker's existing networks are avoided",()=>{
  assert.equal(pickFreeSubnet([]),"172.29.0.0/29");
  assert.equal(pickFreeSubnet(["172.29.0.0/16"]),"172.30.0.0/29");
  assert.equal(pickFreeSubnet(["172.29.0.0/29","172.29.0.8/29"]),"172.29.0.16/29");
  assert.throws(()=>pickFreeSubnet(["172.0.0.0/8"].concat(Array.from({length:4},(_,i)=>`172.${29+i}.0.0/16`)),
    {candidateOctets:[29,30,31,32]}),/NO_FREE_INGRESS_SUBNET/);
});

test("the Doppler plan derives every OAuth value from the origin and never invents provider credentials",async()=>{
  const {run}=fakeRunner([]);
  const plan=await planDopplerConfig({origin:ORIGIN,project:"kicad-mcp-pro",config:"prd_cloud",
    host:HOST,run,random:size=>Buffer.alloc(size,7)});
  const byName=Object.fromEntries(plan.entries.map(e=>[e.name,e]));
  assert.equal(byName.PUBLIC_ORIGIN.value,ORIGIN);
  assert.equal(byName.OAUTH_ISSUER.value,ORIGIN+"/api/auth");
  assert.equal(byName.OAUTH_JWKS_URL.value,ORIGIN+"/api/auth/jwks");
  assert.equal(byName.OAUTH_AUDIENCE.value,ORIGIN+"/mcp");
  assert.equal(byName.AUTH_MODE.value,"builtin");
  assert.equal(byName.KICAD_DEPLOY_TARGET_HOST.value,"kicad-vps");
  assert.match(byName.KICAD_DEPLOY_TARGET_ID.value,/^[a-f0-9]{64}$/);
  assert.equal(byName.KICAD_TUNNEL_SUBNET.value,"172.29.0.0/29");
  assert.equal(byName.KICAD_TUNNEL_APP_IP.value,"172.29.0.2");
  assert.equal(byName.TRUSTED_CLOUDFLARED_PEERS.value,"172.29.0.3");
  for(const flag of ["PAIRING_DEVICE_API_ENABLED","CONNECTOR_WS_ENABLED",
    "CONNECTOR_OPERATOR_ONESHOT_ENABLED","CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED"])
    assert.equal(byName[flag].value,"false","device rollout stays off");
  assert.ok(byName.BETTER_AUTH_SECRET.value.length>=32);
  assert.ok(byName.KICAD_DB_PASSWORD.value.length>=32);
  assert.deepEqual(plan.operatorMustProvide.sort(),
    ["GITHUB_CLIENT_ID","GITHUB_CLIENT_SECRET","KICAD_CLOUDFLARE_TUNNEL_TOKEN"]);
  assert.equal(plan.githubCallback,ORIGIN+"/api/auth/callback/github");
});

test("existing Doppler values are never overwritten, rotated or re-generated",async()=>{
  const {run}=fakeRunner(["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD","KICAD_TUNNEL_SUBNET","PUBLIC_ORIGIN"]);
  const plan=await planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run,
    random:size=>Buffer.alloc(size,1)});
  const names=plan.entries.map(e=>e.name);
  for(const kept of ["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD","KICAD_TUNNEL_SUBNET","PUBLIC_ORIGIN"]){
    assert.ok(!names.includes(kept),kept+" must be left untouched");
    assert.ok(plan.skipped.includes(kept));
  }
});

test("the report redacts secrets and the apply step sends values only on stdin",async()=>{
  const {run,calls}=fakeRunner([]);
  const plan=await planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run,
    random:size=>Buffer.alloc(size,9)});
  const text=plan.describe();
  for(const entry of plan.entries.filter(e=>e.secret))
    assert.ok(!text.includes(entry.value),entry.name+" must not be printed");
  assert.match(text,/BETTER_AUTH_SECRET.*generated/);
  const writes=[];
  const writer=async(command,args,options={})=>{writes.push({command,args,input:options.input});return {code:0,stdout:""};};
  await applyDopplerPlan(plan,{run:writer});
  assert.equal(writes.length,plan.entries.length);
  for(const w of writes){
    assert.equal(w.command,"doppler");
    assert.deepEqual(w.args.slice(0,3),["secrets","set",w.args[2]]);
    assert.ok(w.args.includes("--no-interactive"));
    assert.ok(!w.args.some(a=>String(a).includes(w.input)||/[=]/.test(String(a))),"value is never an argument");
    assert.ok(w.input.length>0);
  }
  assert.equal(calls.filter(c=>c.args[1]==="set").length,0,"planning is read-only");
});

test("planning refuses a non-HTTPS or path-bearing origin and a non-Linux target",async()=>{
  const {run}=fakeRunner([]);
  for(const bad of ["http://cloud.example.com","https://cloud.example.com/app","https://u:p@cloud.example.com","cloud.example.com"])
    await assert.rejects(planDopplerConfig({origin:bad,project:"p",config:"c",host:HOST,run}),/INVALID_PUBLIC_ORIGIN/);
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p;rm",config:"c",host:HOST,run}),/INVALID_DOPPLER_SELECTOR/);
});

// ---------------------------------------------------------------- Cloudflare

function fakeCloudflare({tunnels=[],dns=[],zoneName="example.com",failOn=null}={}){
  const calls=[];
  const fetchImpl=async(url,init={})=>{
    const u=new URL(url);const method=init.method??"GET";
    calls.push({method,path:u.pathname+u.search,body:init.body?JSON.parse(init.body):undefined,
      auth:init.headers?.Authorization});
    const ok=result=>({ok:true,status:200,json:async()=>({success:true,errors:[],result})});
    if(failOn&&u.pathname.includes(failOn))
      return {ok:false,status:403,json:async()=>({success:false,errors:[{code:9109,message:"SECRET-BODY-TEXT"}]})};
    if(u.pathname==="/client/v4/zones/zone1"&&method==="GET")return ok({id:"zone1",name:zoneName});
    if(u.pathname==="/client/v4/accounts/acct1/cfd_tunnel"&&method==="GET")return ok(tunnels);
    if(u.pathname==="/client/v4/accounts/acct1/cfd_tunnel"&&method==="POST")
      return ok({id:"11111111-2222-3333-4444-555555555555",name:JSON.parse(init.body).name});
    if(u.pathname.endsWith("/configurations")&&method==="PUT")return ok({});
    if(u.pathname.endsWith("/token")&&method==="GET")return ok("TUNNEL-TOKEN-VALUE");
    if(u.pathname==="/client/v4/zones/zone1/dns_records"&&method==="GET")return ok(dns);
    if(u.pathname==="/client/v4/zones/zone1/dns_records"&&method==="POST")return ok({id:"dns1"});
    return {ok:false,status:404,json:async()=>({success:false,errors:[]})};
  };
  return {fetchImpl,calls};
}
const BASE={origin:ORIGIN,appIp:"172.29.0.2",accountId:"acct1",zoneId:"zone1",apiToken:"CF-API-TOKEN",
  dopplerProject:"p",dopplerConfig:"c"};

test("dry run only reads from Cloudflare and never stores or prints the tunnel token",async()=>{
  const cf=fakeCloudflare();const stored=[];
  const report=await provisionTunnel({...BASE,apply:false,fetchImpl:cf.fetchImpl,
    store:async()=>stored.push(1)});
  assert.ok(cf.calls.every(c=>c.method==="GET"),"no mutation without --apply");
  assert.equal(stored.length,0);
  assert.ok(!JSON.stringify(report).includes("TUNNEL-TOKEN-VALUE"));
  assert.match(report.plan.join("\n"),/create tunnel kicad-cloud-cloud-example-com/);
  assert.match(report.plan.join("\n"),/CNAME cloud\.example\.com/);
});

test("apply creates the tunnel, routes the hostname to the pinned app IP and stores only the token",async()=>{
  const cf=fakeCloudflare();let storedValue;
  const report=await provisionTunnel({...BASE,apply:true,fetchImpl:cf.fetchImpl,
    store:async value=>{storedValue=value;}});
  assert.equal(storedValue,"TUNNEL-TOKEN-VALUE");
  const create=cf.calls.find(c=>c.method==="POST"&&c.path.endsWith("/cfd_tunnel"));
  assert.deepEqual(create.body,{name:"kicad-cloud-cloud-example-com",config_src:"cloudflare"});
  const put=cf.calls.find(c=>c.method==="PUT");
  assert.deepEqual(put.body.config.ingress,[
    {hostname:"cloud.example.com",service:"http://172.29.0.2:8787"},
    {service:"http_status:404"}]);
  const dns=cf.calls.find(c=>c.method==="POST"&&c.path.endsWith("/dns_records"));
  assert.deepEqual(dns.body,{type:"CNAME",name:"cloud.example.com",
    content:"11111111-2222-3333-4444-555555555555.cfargotunnel.com",proxied:true,
    comment:"KiCad MCP Pro Cloud tunnel"});
  assert.ok(cf.calls.every(c=>c.auth==="Bearer CF-API-TOKEN"));
  assert.ok(!JSON.stringify(report).includes("TUNNEL-TOKEN-VALUE"));
  assert.ok(!JSON.stringify(report).includes("CF-API-TOKEN"));
});

test("re-running reuses the tunnel and an identical DNS record without creating duplicates",async()=>{
  const id="11111111-2222-3333-4444-555555555555";
  const cf=fakeCloudflare({tunnels:[{id,name:"kicad-cloud-cloud-example-com",config_src:"cloudflare"}],
    dns:[{id:"d",type:"CNAME",name:"cloud.example.com",content:id+".cfargotunnel.com"}]});
  await provisionTunnel({...BASE,apply:true,fetchImpl:cf.fetchImpl,store:async()=>{}});
  assert.ok(!cf.calls.some(c=>c.method==="POST"),"nothing is created twice");
});

test("an existing DNS record pointing elsewhere is refused, never overwritten",async()=>{
  const cf=fakeCloudflare({dns:[{id:"d",type:"CNAME",name:"cloud.example.com",content:"other.example.net"}]});
  await assert.rejects(provisionTunnel({...BASE,apply:true,fetchImpl:cf.fetchImpl,store:async()=>{}}),
    /DNS_RECORD_CONFLICT/);
  assert.ok(!cf.calls.some(c=>c.method==="PUT"||c.method==="DELETE"),"no route change after a conflict is detected");
});

test("the hostname must belong to the selected zone and a locally managed tunnel is never reused",async()=>{
  await assert.rejects(provisionTunnel({...BASE,apply:true,fetchImpl:fakeCloudflare({zoneName:"other.org"}).fetchImpl,
    store:async()=>{}}),/HOSTNAME_NOT_IN_ZONE/);
  const local=fakeCloudflare({tunnels:[{id:"x",name:"kicad-cloud-cloud-example-com",config_src:"local"}]});
  await assert.rejects(provisionTunnel({...BASE,apply:true,fetchImpl:local.fetchImpl,store:async()=>{}}),
    /TUNNEL_NOT_REMOTELY_MANAGED/);
});

test("API failures surface only status and error codes, never response text or the token",async()=>{
  const cf=fakeCloudflare({failOn:"cfd_tunnel"});
  try{
    await provisionTunnel({...BASE,apply:true,fetchImpl:cf.fetchImpl,store:async()=>{}});
    assert.fail("expected rejection");
  }catch(error){
    assert.match(error.message,/CLOUDFLARE_API_ERROR status=403 codes=9109/);
    assert.ok(!error.message.includes("SECRET-BODY-TEXT"));
    assert.ok(!error.message.includes("CF-API-TOKEN"));
  }
});

test("inputs are validated before any network request",async()=>{
  const cf=fakeCloudflare();
  for(const patch of [{origin:"http://cloud.example.com"},{appIp:"999.1.1.1"},{accountId:"../x"},
      {zoneId:"a/b"},{apiToken:""},{tunnelName:"bad name!"}])
    await assert.rejects(provisionTunnel({...BASE,...patch,apply:false,fetchImpl:cf.fetchImpl}),/INVALID_|REQUIRED/);
  assert.equal(cf.calls.length,0);
});
