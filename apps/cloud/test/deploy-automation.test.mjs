import assert from "node:assert/strict";
import {test} from "node:test";
import {
  planDopplerConfig,applyDopplerPlan,pickFreeSubnet,provisionTunnel,runProcess,safeLine,
  dopplerTokenStore,initDopplerCli,provisionCli
} from "../scripts/deploy-automation-lib.mjs";

const HOST={hostname:"kicad-vps",machineId:"0123456789abcdef0123456789abcdef"};
const ORIGIN="https://cloud.example.com";

function fakeRunner(names=[],subnets=[]){
  const calls=[];
  const run=async(command,args,options={})=>{
    calls.push({command,args,input:options.input,env:options.env});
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
  const byName=new Map(plan.entries.map(e=>[e.name,e]));
  const value=name=>byName.get(name).value;
  assert.equal(value("PUBLIC_ORIGIN"),ORIGIN);
  assert.equal(value("OAUTH_ISSUER"),ORIGIN+"/api/auth");
  assert.equal(value("OAUTH_JWKS_URL"),ORIGIN+"/api/auth/jwks");
  assert.equal(value("OAUTH_AUDIENCE"),ORIGIN+"/mcp");
  assert.equal(value("AUTH_MODE"),"builtin");
  assert.equal(value("KICAD_DEPLOY_TARGET_HOST"),"kicad-vps");
  assert.match(value("KICAD_DEPLOY_TARGET_ID"),/^[a-f0-9]{64}$/);
  assert.equal(value("KICAD_TUNNEL_SUBNET"),"172.29.0.0/29");
  assert.equal(value("KICAD_TUNNEL_APP_IP"),"172.29.0.2");
  assert.equal(value("TRUSTED_CLOUDFLARED_PEERS"),"172.29.0.3");
  for(const flag of ["PAIRING_DEVICE_API_ENABLED","CONNECTOR_WS_ENABLED",
    "CONNECTOR_OPERATOR_ONESHOT_ENABLED","CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED"])
    assert.equal(value(flag),"false","device rollout stays off");
  assert.ok(value("BETTER_AUTH_SECRET").length>=32);
  assert.ok(value("KICAD_DB_PASSWORD").length>=32);
  assert.deepEqual(plan.operatorMustProvide.sort(),
    ["GITHUB_CLIENT_ID","GITHUB_CLIENT_SECRET","KICAD_CLOUDFLARE_TUNNEL_TOKEN"]);
  assert.equal(plan.githubCallback,ORIGIN+"/api/auth/callback/github");
});

test("existing Doppler values are never overwritten, rotated or re-generated",async()=>{
  const {run}=fakeRunner(["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD","KICAD_TUNNEL_SUBNET","PUBLIC_ORIGIN"]);
  const plan=await planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run,
    random:size=>Buffer.alloc(size,1)});
  const names=new Set(plan.entries.map(e=>e.name));
  for(const kept of ["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD","KICAD_TUNNEL_SUBNET","PUBLIC_ORIGIN"]){
    assert.ok(!names.has(kept),kept+" must be left untouched");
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
  const writer=async(command,args,options={})=>{writes.push({command,args,input:options.input,env:options.env});return {code:0,stdout:""};};
  await applyDopplerPlan(plan,{run:writer});
  assert.equal(writes.length,plan.entries.length);
  for(const w of writes){
    assert.equal(w.command,"doppler");
    assert.deepEqual(w.args.slice(0,3),["secrets","set",w.args[2]]);
    assert.ok(w.args.includes("--no-interactive"));
    assert.ok(!w.args.includes("--project")&&!w.args.includes("--config"),"selectors are not arguments");
    assert.deepEqual(w.env,{DOPPLER_PROJECT:"p",DOPPLER_CONFIG:"c"});
    assert.ok(!w.args.some(a=>String(a).includes(w.input)||String(a).includes("=")),"value is never an argument");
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
    {hostname:"cloud.example.com",service:"http://172.29.0.2:8787"}, // NOSONAR: private ingress network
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

// ------------------------------------------------------- hardening and CLIs
test("runProcess only starts allow-listed tools with printable arguments",async()=>{
  assert.deepEqual(await runProcess("rm",["-rf","/"]),{code:127,stdout:""});
  assert.deepEqual(await runProcess("doppler",["secrets\nset"]),{code:127,stdout:""});
  assert.deepEqual(await runProcess("doppler","not-an-array"),{code:127,stdout:""});
  const missing=await runProcess("docker",["--version"]);
  assert.ok(Number.isInteger(missing.code),"a missing binary yields an exit code, never an exception");
});

test("log lines never carry control characters",()=>{
  assert.equal(safeLine("a\nb\u001b[31mc"),"a?b?[31mc");
});

test("planning surfaces a Doppler read failure and an unusable Docker with stable codes",async()=>{
  const failing=async()=>({code:1,stdout:""});
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run:failing}),/DOPPLER_READ_FAILED/);
  const garbage=async()=>({code:0,stdout:"not json"});
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run:garbage}),/DOPPLER_READ_FAILED/);
  const noDocker=async(command,args)=>command==="doppler"?{code:0,stdout:"{}"}:{code:1,stdout:""};
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run:noDocker}),/DOCKER_REQUIRED/);
  const noInspect=async(command,args)=>command==="doppler"?{code:0,stdout:"{}"}
    :args[1]==="ls"?{code:0,stdout:"abc"}:{code:1,stdout:""};
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run:noInspect}),/DOCKER_REQUIRED/);
  await assert.rejects(planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:{hostname:"h",machineId:"x"},
    run:failing}),/INVALID_DEPLOY_TARGET/);
});

test("an object-shaped Doppler listing is understood and a partly set ingress group is left alone",async()=>{
  const run=async command=>command==="doppler"?{code:0,stdout:JSON.stringify({KICAD_TUNNEL_APP_IP:{}})}:{code:0,stdout:""};
  const plan=await planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run});
  assert.ok(plan.skipped.includes("KICAD_TUNNEL_APP_IP"));
  assert.ok(!plan.entries.some(e=>e.name==="KICAD_TUNNEL_SUBNET"),"never mix a new subnet with an old address");
});

test("a failed or throwing Doppler write is reported without the value",async()=>{
  const {run}=fakeRunner([]);
  const plan=await planDopplerConfig({origin:ORIGIN,project:"p",config:"c",host:HOST,run});
  await assert.rejects(applyDopplerPlan(plan,{run:async()=>({code:1,stdout:""})}),/DOPPLER_WRITE_FAILED name=/);
  await assert.rejects(applyDopplerPlan(plan,{run:async()=>{throw new Error("boom "+plan.entries[0].value);}}),
    error=>/DOPPLER_WRITE_FAILED/.test(error.message)&&!error.message.includes(plan.entries[0].value));
  const store=dopplerTokenStore({project:"p",config:"c",run:async()=>({code:1,stdout:""})});
  await assert.rejects(store("TOKEN"),/DOPPLER_WRITE_FAILED name=KICAD_CLOUDFLARE_TUNNEL_TOKEN/);
  assert.throws(()=>dopplerTokenStore({project:"bad project",config:"c"}),/INVALID_DOPPLER_SELECTOR/);
});

function collect(){
  const lines=[];
  return {lines,log:(line,level)=>lines.push({line,level})};
}
const LINUX_HOST=()=>HOST;

test("init CLI: usage, platform and service-token guards run before any Doppler access",async()=>{
  const out=collect();const {run,calls}=fakeRunner([]);
  const base={platform:"linux",env:{},readHost:LINUX_HOST,run,log:out.log};
  assert.equal(await initDopplerCli({...base,argv:[]}),2);
  assert.equal(await initDopplerCli({...base,argv:["--bogus"]}),1);
  const args=["--origin",ORIGIN,"--project","p","--config","c"];
  assert.equal(await initDopplerCli({...base,platform:"win32",argv:args}),1);
  assert.equal(await initDopplerCli({...base,env:{DOPPLER_TOKEN:"dp.st.x"},argv:args}),1);
  assert.equal(calls.length,0);
  assert.ok(out.lines.some(l=>/LINUX_DEPLOY_TARGET_REQUIRED/.test(l.line)));
  assert.ok(out.lines.some(l=>/UNSET_DOPPLER_TOKEN/.test(l.line)));
});

test("init CLI: dry run writes nothing, --apply writes every planned value",async()=>{
  const args=["--origin",ORIGIN,"--project","p","--config","c","--network","kicad_edge"];
  const dry=collect();const first=fakeRunner([]);
  assert.equal(await initDopplerCli({argv:args,platform:"linux",env:{},readHost:LINUX_HOST,run:first.run,log:dry.log}),0);
  assert.equal(first.calls.filter(c=>c.args[1]==="set").length,0);
  assert.ok(dry.lines.some(l=>/Dry run/.test(l.line)));
  const applied=collect();const second=fakeRunner([]);
  assert.equal(await initDopplerCli({argv:[...args,"--apply"],platform:"linux",env:{},readHost:LINUX_HOST,
    run:second.run,log:applied.log}),0);
  assert.ok(second.calls.filter(c=>c.args[1]==="set").length>5);
  assert.ok(applied.lines.some(l=>/Stored \d+ value/.test(l.line)));
});

test("provision CLI: usage, dry run, apply and error reporting",async()=>{
  const env={PUBLIC_ORIGIN:ORIGIN,KICAD_TUNNEL_APP_IP:"172.29.0.2",CLOUDFLARE_API_TOKEN:"CF-API-TOKEN"};
  const args=["--account-id","acct1","--zone-id","zone1","--doppler-project","p","--doppler-config","c"];
  const usage=collect();
  assert.equal(await provisionCli({argv:[],env,log:usage.log}),2);
  const dry=collect();const cfDry=fakeCloudflare();
  assert.equal(await provisionCli({argv:args,env,fetchImpl:cfDry.fetchImpl,log:dry.log}),0);
  assert.ok(cfDry.calls.every(c=>c.method==="GET"));
  assert.ok(dry.lines.some(l=>/Dry run/.test(l.line)));
  const applied=collect();const cfApply=fakeCloudflare();const stores=[];
  const run=async(command,argv,options)=>{stores.push({argv,input:options.input});return {code:0,stdout:""};};
  assert.equal(await provisionCli({argv:[...args,"--apply"],env,fetchImpl:cfApply.fetchImpl,run,log:applied.log}),0);
  assert.equal(stores.length,1);
  assert.equal(stores[0].input,"TUNNEL-TOKEN-VALUE");
  assert.ok(!applied.lines.some(l=>l.line.includes("TUNNEL-TOKEN-VALUE")));
  const failed=collect();
  assert.equal(await provisionCli({argv:args,env:{...env,CLOUDFLARE_API_TOKEN:""},log:failed.log}),1);
  assert.ok(failed.lines.some(l=>/CLOUDFLARE_API_TOKEN_REQUIRED/.test(l.line)&&l.level==="error"));
});

test("ID values are percent-encoded in request paths and a malformed API reply is an error",async()=>{
  const cf=fakeCloudflare({failOn:"never"});
  await provisionTunnel({...BASE,apply:false,fetchImpl:cf.fetchImpl});
  assert.ok(cf.calls.every(c=>/^\/client\/v4\/(zones|accounts)\/[A-Za-z0-9]+/.test(c.path)));
  const broken=async()=>({ok:true,status:200,json:async()=>{throw new Error("not json");}});
  await assert.rejects(provisionTunnel({...BASE,apply:false,fetchImpl:broken}),/CLOUDFLARE_API_ERROR status=200 codes=none/);
  const noToken=fakeCloudflare();
  const original=noToken.fetchImpl;
  const blank=async(url,init)=>String(url).endsWith("/token")?{ok:true,status:200,json:async()=>({success:true,errors:[],result:""})}:original(url,init);
  await assert.rejects(provisionTunnel({...BASE,apply:true,fetchImpl:blank,store:async()=>{}}),/TUNNEL_TOKEN_UNAVAILABLE/);
});
