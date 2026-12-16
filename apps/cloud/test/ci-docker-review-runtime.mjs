// Actual three-container lifecycle, only on a disposable CI VM with an
// empty Docker daemon. Real Cloud image and PostgreSQL, synthetic ingress peer;
// no production configuration, real provider credentials or user data.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {generateKeyPairSync,randomBytes,sign} from "node:crypto";
import {pairingStatusProof,redemptionProof} from "../dist/device-pairing.js";
import {isDeepStrictEqual} from "node:util";
import {writeFileSync,realpathSync} from "node:fs";
import {join} from "node:path";
import {withDeploymentLease} from "../dist/app-egress-deployment-lease.js";
import {observeStartupPreflight} from "../dist/app-egress-preflight.js";
import {readStartupRoutes} from "../dist/app-egress-route-state.js";
import {readStartupBridges} from "../dist/app-egress-bridge-state.js";
import {readStartupMembership} from "../dist/app-egress-startup-membership.js";
import {startReviewedWorkloads} from "../dist/app-egress-reviewed-lifecycle.js";
import {readReviewedWorkload,reviewedCreationEnvironment,captureReviewedBindSource} from "../dist/app-egress-workload-attestation.js";
import {createReviewedHostPort} from "../dist/app-egress-host-lifecycle.js";
import {readFirewallInventory} from "../dist/app-egress-firewall-inventory.js";
import {buildAppEgressPolicy} from "../dist/app-egress-policy.js";
import {reviewAppEgressFirewall} from "../dist/app-egress-firewall-review.js";
import {readStartupWorkloadState,readStoppedWorkloadEpochs} from "../dist/app-egress-workload-state.js";
import {readStartupHardening} from "../dist/app-egress-hardening.js";
import {collectDirectEgressReview} from "../dist/ingress-inventory.js";
import {inspectDirectEgressReview} from "../dist/direct-egress-review.js";

assert.equal(process.argv.length,4);
const revision=process.argv[3];
assert.match(revision,/^[a-f0-9]{40}$/);
assert.equal(process.argv[2],"github-hosted-disposable");
assert.equal(process.getuid(),0);
assert.equal(process.env.GITHUB_ACTIONS,"true");
assert.equal(process.env.RUNNER_ENVIRONMENT,"github-hosted");
const image="node:26-trixie-slim@sha256:e6bedef217677b276c591795e169840edd9096dbf13f29df8ef8d1856b8820bc";
const idPattern=/^[a-f0-9]{64}$/;
function docker(...args){
  try{return execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:20_000,maxBuffer:512*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
  }).trim();
  }catch(error){
    console.error("Docker fixture command failed",args[0],"exit",error.status??"unavailable");
    // The inspect format contains only known metadata keys. Report a bounded
    // missing-template-key diagnostic, never raw command arguments or stderr.
    if(args[0]==="inspect"){
      const missing=/map has no entry for key "([A-Za-z]+)"/.exec(String(error.stderr??""));
      if(missing)console.error("Inspect template missing field",missing[1]);
    }
    throw new Error("FIXTURE_DOCKER_COMMAND_FAILED");
  }
}
assert.equal(docker("version","--format","{{.Server.Version}}"),"29.10.1");
assert.equal(docker("ps","-aq"),"","Not an empty test daemon");
assert.deepEqual(docker("network","ls","--format","{{.Name}}").split("\n").sort((a,b)=>a.localeCompare(b,"en")),["bridge","host","none"]);
const imageId=docker("image","inspect","--format","{{.Id}}",image);
const cloudImage=docker("image","inspect","--format","{{.Id}}","kcp-ci-review:local");
const postgresImage=docker("image","inspect","--format","{{.Id}}","postgres:17-alpine");
for(const id of [imageId,cloudImage,postgresImage])assert.match(id,/^sha256:[a-f0-9]{64}$/);
const networkIds=[];
const containers=[];
const names={app:"kcp-review-app",proxy:"kcp-review-proxy",database:"kcp-review-db"};
// Dedicated disposable runner topology: derive all endpoints from their
// declared /24 networks so the host selectors cannot drift independently.
function fixtureSubnet(thirdOctet){
  const prefix=[172,29,thirdOctet].join(".");
  return {cidr:prefix+".0/24",address:lastOctet=>prefix+"."+lastOctet};
}
const ingressSubnet=fixtureSubnet(240);
const databaseSubnet=fixtureSubnet(241);
const appIp=ingressSubnet.address(2);
const peerIp=ingressSubnet.address(3);
const dbIp=databaseSubnet.address(2);
const chain="KCP_CI_REVIEW";
const volume="kcp-review-pgdata";
const fixtureOrigin="https://cloud-review.example.invalid";
const fixturePassword=randomBytes(24).toString("hex");
const identitySecret=randomBytes(48).toString("hex");
const providerFixture=randomBytes(32).toString("hex");
const deviceKeys=generateKeyPairSync("ed25519");
let pendingChallenge;
const expectations=new Map();
let volumeCreated=false;
assert.ok(!docker("volume","ls","--format","{{.Name}}").split("\n").includes(volume),"Fixture volume already exists");
function network(name,...args){
  const id=docker("network","create","--driver","bridge","--ipv6=false",...args,name);
  assert.match(id,idPattern);
  networkIds.push(id);
  return {name,id};
}
// Read execution/environment defaults from the independently selected image ID.
// Container metadata never supplies its own expected command.
function imageExecution(image){
  const config=JSON.parse(docker("image","inspect","--format",
    '{"Entrypoint":{{json (index .Config "Entrypoint")}},"Cmd":{{json (index .Config "Cmd")}},"WorkingDir":{{json (index .Config "WorkingDir")}},"Env":{{json (index .Config "Env")}}}',image));
  const entrypoint=config.Entrypoint??[],command=config.Cmd??[],workingDirectory=config.WorkingDir??"";
  assert.ok(Array.isArray(entrypoint)&&entrypoint.every(value=>typeof value==="string"));
  assert.ok(Array.isArray(command)&&command.every(value=>typeof value==="string"));
  assert.equal(typeof workingDirectory,"string");
  const environment=config.Env??[];
  assert.ok(Array.isArray(environment)&&environment.every(value=>typeof value==="string"));
  return {entrypoint,command,workingDirectory,environment};
}
function create(name,networks,expected,options,{command=[],entrypoint}={}){
  const defaults=imageExecution(expected.image);
  const execution={entrypoint:entrypoint?[entrypoint]:defaults.entrypoint,
    command:command.length?command:defaults.command,workingDirectory:defaults.workingDirectory,environment:reviewedCreationEnvironment(defaults.environment,options)};
  const args=networks.flatMap(value=>["--network",value]);
  const id=docker("create","--name",name,"--pull=never","--restart","no",
    "--security-opt","no-new-privileges:true","--cgroupns","private","--pids-limit","128",...args,...options,...(entrypoint?["--entrypoint",entrypoint]:[]),
    expected.image,...command);
  assert.match(id,idPattern);
  containers.push(id);
  expectations.set(id,{...expected,execution});
  return id;
}
function attest(id,running){
  const expected=expectations.get(id);
  assert.ok(expected);
  assert.equal(readReviewedWorkload(id,expected,running).status,"WORKLOAD_VERIFIED");
}
function workloadExpectations(targets){
  return {app:expectations.get(targets.app),proxy:expectations.get(targets.proxy),
    database:expectations.get(targets.database)};
}
function policyVerified(selectors){
  const inventory=readFirewallInventory(chain);
  const report=reviewAppEgressFirewall(buildAppEgressPolicy(selectors),inventory.snapshot);
  assert.equal(inventory.ownedExists,true);
  assert.deepEqual(report,{verdict:"REVIEW_PREREQUISITES_MET",findings:[]});
}
function databaseReady(id){
  // The init server may briefly accept local sockets before final TCP startup.
  for(let attempt=0;attempt<30;attempt++){
    try{
      const logs=docker("logs",id);
      if(logs.includes("PostgreSQL init process complete; ready for start up")){
        docker("exec",id,"pg_isready","-q","-h","127.0.0.1","-U","fixture","-d","fixture");
        return;
      }
    }catch{ /* bounded readiness observation only */ }
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,500);
  }
  throw new Error("DATABASE_NOT_READY");
}
// The production installer migrates its fresh database BEFORE starting
// the application. Mirror that order inside the owned CI app container,
// with the reviewed firewall already installed. Never migrate production
// automatically or repair a partially applied fixture schema.
const fixtureBootstrap=`import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {migrationFiles} from "./dist/migrations.js";
const check=action=>JSON.parse(execFileSync(process.execPath,
  ["dist/migrations-cli.js",action],{encoding:"utf8",timeout:20000,stdio:["ignore","pipe","pipe"]}));
try{
  const initial=check("--status");
  if(initial.current===0){
    assert.deepEqual(initial.pending,migrationFiles);
    assert.deepEqual(check("--apply").pending,[]);
    console.log("CI fixture schema applied before identity startup");
  }
  const ready=check("--status");
  assert.equal(ready.current,migrationFiles.length);
  assert.deepEqual(ready.pending,[]);
  assert.deepEqual(ready.applied,migrationFiles);
  console.log("CI fixture schema ready before identity startup");
}catch{
  console.error("CI fixture schema preparation blocked");
  process.exit(1);
}
await import("./dist/main.js");`;
function verifyApp(id,proxy){
  // Request the actual private application listener through the synthetic
  // ingress peer, preserving the public Host. No external OAuth calls.
  docker("exec",proxy,"node","-e",
    `const http=require("node:http"),assert=require("node:assert/strict");
const [ip,revision,origin]=process.argv.slice(1);
function get(path){return new Promise((resolve,reject)=>{
  const req=http.get({hostname:ip,port:8787,path,headers:{host:new URL(origin).host},timeout:1000},
  res=>{let body="";res.on("data",c=>body+=c);res.on("end",()=>{try{assert.equal(res.statusCode,200);resolve(JSON.parse(body))}catch(e){reject(e)}})});
  req.on("error",reject);req.on("timeout",()=>req.destroy(new Error("timeout")));
})}
(async()=>{let health;for(let i=0;i<40;i++){try{health=await get("/health");break}catch{}await new Promise(r=>setTimeout(r,200))}
assert.equal(health?.status,"ok");assert.equal(health.revision,revision);assert.equal(health.remoteConnector,"not_implemented");assert.equal(health.nativeWriteReady,false);
const metadata=await get("/.well-known/oauth-protected-resource");
assert.equal(metadata.resource,origin+"/mcp");assert.deepEqual(metadata.scopes_supported,["projects:read"]);
})().catch(e=>{console.error("Cloud private health/discovery check failed",e.message);process.exitCode=1})`,
    appIp,revision,fixtureOrigin);
  const result=JSON.parse(docker("exec",id,"node","dist/migrations-cli.js","--status"));
  const manifest=Number(docker("exec",id,"node","--input-type=module","-e",
    'import {migrationFiles} from "./dist/migrations.js";console.log(migrationFiles.length)'));
  assert.ok(manifest>0);
  assert.equal(result.current,manifest);
  assert.deepEqual(result.pending,[]);
  docker("exec",id,"node","healthcheck.mjs");
  const logs=docker("logs",id).split("\n");
  assert.equal(logs.filter(line=>line==="CI fixture schema applied before identity startup").length,1);
  assert.ok(logs.includes("CI fixture schema ready before identity startup"));
  console.log("PASS: initial schema applied once before identity, subsequent migration checks read-only");
  console.log("PASS: exact Cloud revision, PostgreSQL migrations, image healthcheck and private discovery");
}
// Synthetic trusted TCP peer only. No public route, TLS termination, real
// provider account, session fabrication or owner approval in this fixture.
function peerRequest(id,method,path,headers,body){
  let data="";
  if(body!==undefined)data=typeof body==="string"?body:JSON.stringify(body);
  const response=docker("exec",id,"node","-e",
    `const http=require("node:http");
const [ip,origin,method,path,encoded,body]=process.argv.slice(1);
const headers={host:new URL(origin).host,...JSON.parse(encoded)};
if(body)headers["content-length"]=Buffer.byteLength(body);
const req=http.request({hostname:ip,port:8787,method,path,headers,timeout:3000},res=>{
  let value="";res.on("data",c=>value+=c);res.on("end",()=>{
    process.stdout.write(JSON.stringify({status:res.statusCode,body:value}));
  });
});
req.on("upgrade",(_,socket)=>{socket.destroy();process.exitCode=1});
req.on("error",()=>{process.exitCode=1});req.on("timeout",()=>req.destroy());req.end(body)`,
    appIp,fixtureOrigin,method,path,JSON.stringify(headers??{}),data);
  return JSON.parse(response);
}
// Report only a fixed scenario label and numeric HTTP statuses. Never print
// the response body, proof, challenge, credential, or underlying exception.
function expectHttp(label,response,expected){
  if(response.status!==expected){
    console.error("HTTP fixture mismatch",label,"expected",expected,"actual",response.status);
    throw new Error("FIXTURE_HTTP_STATUS_MISMATCH");
  }
}
function runtimeStep(label,operation){
  try{
    operation();
    console.log("PASS: runtime check",label);
  }catch{
    console.error("BLOCKED: runtime check",label);
    throw new Error("FIXTURE_RUNTIME_CHECK_BLOCKED");
  }
}
function checkPairingResponse(proxy,challenge,signature,expectedStatus){
  const result=peerRequest(proxy,"POST","/api/v1/pairing/device/status",{
    "content-type":"application/json","CF-Connecting-IP":"198.51.100.70"
  },{challengeId:challenge.challengeId,deviceCode:challenge.deviceCode,signature});
  expectHttp("signed status",result,expectedStatus);
  if(expectedStatus===200)assert.deepEqual(JSON.parse(result.body),{approved:false});
}
function verifyPairing(targets,cycle){
  const headers={"content-type":"application/json","CF-Connecting-IP":"198.51.100.70"};
  const path="/api/v1/pairing/device/challenge";
  const issue={alias:"Isolated CI device",publicKeyDer:deviceKeys.publicKey.export({type:"spki",format:"der"}).toString("base64")};
  expectHttp("missing source",peerRequest(targets.proxy,"POST",path,{"content-type":"application/json"},issue),403);
  expectHttp("untrusted app peer",peerRequest(targets.app,"POST",path,headers,issue),403);
  if(cycle===1){
    const response=peerRequest(targets.proxy,"POST",path,headers,issue);
    expectHttp("challenge creation",response,201);
    pendingChallenge=JSON.parse(response.body);
    const link=new URL(pendingChallenge.verificationUriComplete);
    assert.equal(link.origin,fixtureOrigin);
    assert.equal(link.pathname,"/devices/pairing");
    const fragment=new URLSearchParams(link.hash.slice(1));
    assert.equal(fragment.get("challenge"),pendingChallenge.challengeId);
    assert.equal(fragment.get("code"),pendingChallenge.userCode);
  }
  assert.ok(pendingChallenge);
  const challenge=pendingChallenge;
  const statusSignature=sign(null,pairingStatusProof(challenge.challengeId,challenge.deviceCode),deviceKeys.privateKey).toString("base64url");
  checkPairingResponse(targets.proxy,challenge,statusSignature,200);
  checkPairingResponse(targets.proxy,challenge,randomBytes(64).toString("base64url"),400);
  const page=peerRequest(targets.proxy,"GET","/devices/pairing");
  expectHttp("signed-out pairing page",page,200);
  assert.match(page.body,/Continue with GitHub/);
  const approvalBody=new URLSearchParams({challenge_id:challenge.challengeId,user_code:challenge.userCode,decision:"approve",csrf:"fixture-no-session"}).toString();
  // The signed-out request must not create a session or approve a device.
  const rejected=peerRequest(targets.proxy,"POST","/devices/pairing/review",{
    origin:fixtureOrigin,"content-type":"application/x-www-form-urlencoded"
  },approvalBody);
  expectHttp("signed-out approval",rejected,401);
  const upgrade={Connection:"Upgrade",Upgrade:"websocket","Sec-WebSocket-Version":"13",
    "Sec-WebSocket-Key":randomBytes(16).toString("base64")};
  expectHttp("upgrade missing source",peerRequest(targets.proxy,"GET","/api/v1/connector/ws",upgrade),403);
  expectHttp("upgrade untrusted peer",peerRequest(targets.app,"GET","/api/v1/connector/ws",{
    ...upgrade,"CF-Connecting-IP":"198.51.100.70"
  }),403);
  const redeem=peerRequest(targets.proxy,"POST","/api/v1/pairing/device/redeem",headers,{
    challengeId:challenge.challengeId,deviceCode:challenge.deviceCode,
    signature:sign(null,redemptionProof(challenge.challengeId,challenge.deviceCode),deviceKeys.privateKey).toString("base64url"),connectOnApproval:true
  });
  expectHttp("pending redemption",redeem,400);
  checkPairingResponse(targets.proxy,challenge,statusSignature,200);
  assert.equal(docker("exec",targets.database,"psql","-U","fixture","-d","fixture","-Atc","SELECT count(*) FROM device_credentials"),"0");
  console.log("PASS: signed pending pairing, sign-in link, untrusted peer and unsigned/unauthenticated enrollment denied, cycle",cycle);
}
function inspectRuntime(targets,selectors){
  const state=collectDirectEgressReview({...names,privateNetwork:targets.networks.ingress.name,
    databaseNetwork:targets.networks.database.name,appEgress:targets.networks.appEgress.name,
    proxyEgress:targets.networks.proxyEgress.name,expectedAppIp:appIp,expectedProxyIp:peerIp},
    args=>JSON.parse(docker(...args)));
  assert.deepEqual([state.app.Id,state.proxy.Id,state.database.Id],[targets.app,targets.proxy,targets.database]);
  const report=inspectDirectEgressReview(state);
  if(report.verdict!=="REVIEW_PREREQUISITES_MET")console.error("Structural review findings",report.findings);
  assert.deepEqual(report,{verdict:"REVIEW_PREREQUISITES_MET",findings:[]});
  assert.deepEqual(readStartupHardening(targets),{status:"HARDENING_VERIFIED"});
  policyVerified(selectors);
}
// Capture only changed property paths, not arbitrary inventory values.
function changedPaths(first,second,path=""){
  if(isDeepStrictEqual(first,second))return [];
  if(!first||!second||typeof first!=="object"||typeof second!=="object")return [path];
  const keys=new Set([...Object.keys(first),...Object.keys(second)]);
  return [...keys].flatMap(key=>changedPaths(Reflect.get(first,key),Reflect.get(second,key),path+"."+key));
}
function routesWithDiagnostics(bridges){
  const samples=new Map();
  const result=readStartupRoutes(bridges,args=>{
    const value=JSON.parse(execFileSync("/usr/sbin/ip",args,{
      encoding:"utf8",timeout:5_000,maxBuffer:512*1024,
      env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
    }));
    const key=args.join(" ");
    const previous=samples.get(key);
    if(previous!==undefined){
      const differences=changedPaths(previous,value)
        .filter(path=>!path.endsWith(".gc_timer"));
      if(differences.length)console.log("Route inventory change",key,differences.slice(0,24));
    }
    samples.set(key,structuredClone(value));
    return value;
  });
  return result;
}
const readers={workload:readStartupWorkloadState,hardening:readStartupHardening,
  membership:readStartupMembership,bridges:readStartupBridges,routes:routesWithDiagnostics};
function observeAfterStop(targets,lease){
  // A Docker stop can finish before the kernel's route/link observations
  // settle. At most four fresh read-only observations; no retry of writes,
  // no retry for an invalid inventory, and no acceptance of a changed policy.
  for(let attempt=1;attempt<=4;attempt++){
    lease.assertHeld();
    const result=observeStartupPreflight(targets,readers);
    lease.assertHeld();
    if(result.status==="PRECONDITIONS_OBSERVED"||
      result.stage!=="routes"||result.reason!=="DRIFT"||attempt===4)return result;
    console.log("Stopped workload route inventory still changing; observation",attempt);
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,500);
  }
  throw new Error("UNREACHABLE_OBSERVATION");
}
function createFixture(){
  // The wrapper owns this private temporary directory. Synthetic marker only;
  // no provider credential or real token is read or printed.
  const source=join(realpathSync(process.cwd()),"review-bind-fixture");
  const destination="/run/kcp-review-fixture";
  writeFileSync(source,"synthetic fixture\n",{mode:0o400,flag:"wx"});
  const identity=captureReviewedBindSource(source);
  assert.ok(identity);
  const networks={
    ingress:network("kcp-review-ingress","--internal","--subnet",ingressSubnet.cidr,"--opt","com.docker.network.bridge.gateway_mode_ipv4=isolated"),
    database:network("kcp-review-data","--internal","--subnet",databaseSubnet.cidr),
    appEgress:network("kcp-review-egress"),
    proxyEgress:network("kcp-review-peer-egress")
  };
  assert.equal(docker("volume","create","--driver","local",volume),volume);
  volumeCreated=true;
  const volumeInfo=JSON.parse(docker("volume","inspect","--format",
    '{"Name":{{json .Name}},"Driver":{{json .Driver}},"Scope":{{json .Scope}},"Options":{{json .Options}},"Mountpoint":{{json .Mountpoint}}}',volume));
  assert.equal(typeof volumeInfo.Mountpoint,"string");
  assert.ok(volumeInfo.Mountpoint.startsWith("/")&&volumeInfo.Mountpoint.endsWith("/"+volume+"/_data"));
  assert.deepEqual(volumeInfo,{Name:volume,Driver:"local",Scope:"local",Options:null,Mountpoint:volumeInfo.Mountpoint});
  return {
    app:create(names.app,["name="+networks.ingress.name+",ip="+appIp,networks.database.name,
      "name="+networks.appEgress.name+",gw-priority=1"],
      {image:cloudImage,user:"node",mounts:[],tmpfs:{"/tmp":"noexec,nosuid,size=32m"}},
      ["--read-only","--cap-drop","ALL","--tmpfs","/tmp:noexec,nosuid,size=32m","--memory","512m",
        "--env","HOST="+appIp,"--env","PORT=8787","--env","AUTH_MODE=builtin",
        "--env","BETTER_AUTH_SECRET="+identitySecret,
        "--env","GITHUB_CLIENT_ID=isolated-fixture","--env","GITHUB_CLIENT_SECRET="+providerFixture,
        "--env","PUBLIC_ORIGIN="+fixtureOrigin,"--env","OAUTH_ISSUER="+fixtureOrigin+"/api/auth",
        "--env","OAUTH_JWKS_URL="+fixtureOrigin+"/api/auth/jwks","--env","OAUTH_AUDIENCE="+fixtureOrigin+"/mcp",
        "--env","DATABASE_URL=postgresql://fixture:"+fixturePassword+"@"+dbIp+":5432/fixture",
        "--env","PAIRING_DEVICE_API_ENABLED=true","--env","CONNECTOR_WS_ENABLED=true",
        "--env","TRUSTED_CLOUDFLARED_PEERS="+peerIp],
      {command:["node","--input-type=module","-e",fixtureBootstrap]}),
    proxy:create(names.proxy,["name="+networks.ingress.name+",ip="+peerIp,
      "name="+networks.proxyEgress.name+",gw-priority=1"],
      {image:imageId,user:"65534:65534",mounts:[{type:"bind",source,destination,rw:false,identity}],tmpfs:{}},
      ["--read-only","--cap-drop","ALL","--user","65534:65534","--memory","96m",
        "--mount","type=bind,source="+source+",target="+destination+",readonly"],
      {command:["-e","setInterval(()=>{},1000)"],entrypoint:"node"}),
    database:create(names.database,["name="+networks.database.name+",ip="+dbIp],
      {image:postgresImage,user:"",mounts:[{type:"volume",name:volume,source:volumeInfo.Mountpoint,destination:"/var/lib/postgresql/data",rw:true}],tmpfs:{}},
      ["--memory","256m","--mount","type=volume,source="+volume+",target=/var/lib/postgresql/data",
        "--env","POSTGRES_USER=fixture","--env","POSTGRES_DB=fixture","--env","POSTGRES_PASSWORD="+fixturePassword]),
    networks
  };
}
// Never start the rejected candidate. This runner owns every Docker resource.
function verifyRejectedHardening(targets,lease){
  lease.assertHeld();
  const id=docker("create","--name","kcp-review-rejected-namespace","--pull=never",
    "--restart","no","--security-opt","no-new-privileges:true","--read-only",
    "--cap-drop","ALL","--cgroupns","host","--network",targets.networks.proxyEgress.name,
    imageId,"--version");
  assert.match(id,idPattern);
  containers.push(id);
  try{
    assert.equal(docker("inspect","--format","{{.State.Status}}",id),"created");
    assert.equal(docker("inspect","--format","{{.HostConfig.CgroupnsMode}}",id),"host");
    assert.deepEqual(readStartupHardening({...targets,proxy:id}),{status:"BLOCKED"});
    assert.equal(docker("inspect","--format","{{.State.Status}}",id),"created");
    console.log("PASS: unstarted candidate with host cgroup namespace rejected");
  }finally{
    lease.assertHeld();
    docker("rm",id);
    containers.splice(containers.indexOf(id),1);
  }
}
function stopFixture(ids,lease,selectors){
  for(const id of [...ids].reverse()){
    lease.assertHeld();
    docker("stop","--time","2",id);
  }
  assert.deepEqual(readStartupWorkloadState(ids),{stopped:true,restartDisabled:true});
  policyVerified(selectors);
}
function reviewPort(targets,lease,selectors,cycle){
  return createReviewedHostPort(targets,chain,lease,selectors,{
    workloads:workloadExpectations(targets),
    databaseReady:()=>databaseReady(targets.database),
    verifyRuntime:()=>{
      runtimeStep("private application and database",()=>verifyApp(targets.app,targets.proxy));
      runtimeStep("structural topology, hardening and filter",()=>inspectRuntime(targets,selectors));
      runtimeStep("actual environment and mounted-file identity",()=>{
        for(const id of [targets.app,targets.proxy,targets.database])attest(id,true);
        const app=expectations.get(targets.app),proxy=expectations.get(targets.proxy);
        const unexpected={...app,execution:{...app.execution,environment:[...app.execution.environment,"KCP_UNREVIEWED_FIXTURE=1"]}};
        assert.equal(readReviewedWorkload(targets.app,unexpected,true).status,"BLOCKED");
        const mount=proxy.mounts[0];
        const wrongFile={...proxy,mounts:[{...mount,identity:{...mount.identity,inode:"0"}}]};
        assert.equal(readReviewedWorkload(targets.proxy,wrongFile,true).status,"BLOCKED");
      });
      runtimeStep("signed pending device journey",()=>verifyPairing(targets,cycle));
    }
  });
}
function verifyRecovery(targets,lease,startOrder,selectors){
  const rejectingPort=createReviewedHostPort(targets,chain,lease,selectors,{
    workloads:workloadExpectations(targets),databaseReady:()=>databaseReady(targets.database),
    verifyRuntime:()=>{throw new Error("synthetic runtime rejection");}
  });
  const failed=startReviewedWorkloads(targets,lease,rejectingPort);
  assert.deepEqual(failed,{status:"BLOCKED",stage:"runtime",recovery:"STOPPED"});
  assert.deepEqual(readStartupWorkloadState(startOrder),{stopped:true,restartDisabled:true});
  policyVerified(selectors);
  console.log("PASS: actual runtime rejection stops all three workloads and retains firewall");
  const recovered=observeAfterStop(targets,lease);
  assert.equal(recovered.status,"PRECONDITIONS_OBSERVED");
  assert.deepEqual(recovered.selectors,selectors,"Recovery selectors changed");
}
function dockerService(...args){
  return execFileSync("/usr/bin/systemctl",args,{
    encoding:"utf8",timeout:60_000,maxBuffer:32*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},
    stdio:["ignore","pipe","pipe"]
  }).trim();
}
function daemonPid(){
  const pid=Number(dockerService("show","--property=MainPID","--value","docker.service"));
  assert.ok(Number.isSafeInteger(pid)&&pid>1);
  return pid;
}
function assertOwnedDaemonInventory(targets,ids){
  const compare=(a,b)=>a.localeCompare(b,"en");
  assert.deepEqual(docker("ps","-aq","--no-trunc").split("\n").toSorted(compare),ids.toSorted(compare));
  const expectedNetworks=["bridge","host","none",...Object.values(targets.networks).map(network=>network.name)];
  assert.deepEqual(docker("network","ls","--format","{{.Name}}").split("\n").toSorted(compare),expectedNetworks.toSorted(compare));
  for(const network of Object.values(targets.networks)){
    assert.equal(docker("network","inspect","--format","{{.Id}}",network.id),network.id);
  }
}
function restartDisposableDaemon(targets,ids,lease){
  // Only the dedicated hosted runner's daemon, after all three owned
  // workloads have stopped. Never restart a shared/production daemon.
  lease.assertHeld();
  assertOwnedDaemonInventory(targets,ids);
  for(const id of ids)attest(id,false);
  const before=readStoppedWorkloadEpochs(ids);
  const oldPid=daemonPid();
  lease.assertHeld();
  dockerService("restart","docker.service");
  lease.assertHeld();
  assert.equal(docker("version","--format","{{.Server.Version}}"),"29.10.1");
  assert.notEqual(daemonPid(),oldPid,"Docker service did not restart");
  assertOwnedDaemonInventory(targets,ids);
  assert.deepEqual(readStoppedWorkloadEpochs(ids),before,"A workload lifecycle changed during daemon restart");
  for(const id of ids)attest(id,false);
  lease.assertHeld();
  console.log("PASS: actual Docker daemon restart; all owned workloads remained stopped with unchanged lifecycle epochs");
}
function reviewCycle(targets,lease,startOrder,cycle,initialSelectors){
  lease.assertHeld();
  for(const id of startOrder)attest(id,false);
  const preflight=cycle===1?observeStartupPreflight(targets,readers):observeAfterStop(targets,lease);
  console.log("Review cycle",cycle,"preflight",preflight.status,
    preflight.status==="BLOCKED"?JSON.stringify(preflight):"");
  assert.equal(preflight.status,"PRECONDITIONS_OBSERVED");
  const {selectors}=preflight;
  if(initialSelectors)assert.deepEqual(selectors,initialSelectors,"Restart selectors changed");
  const port=reviewPort(targets,lease,selectors,cycle);
  if(cycle===2)verifyRecovery(targets,lease,startOrder,selectors);
  const started=startReviewedWorkloads(targets,lease,port);
  console.log("Review cycle",cycle,"lifecycle",JSON.stringify(started));
  assert.deepEqual(started,{status:"STARTED_REVIEWED"});
  console.log("PASS: cycle",cycle,"actual protected startup and private app/database links");
  stopFixture(startOrder,lease,selectors);
  console.log("PASS: cycle",cycle,"all immutable fixture workloads stopped, firewall retained");
  return structuredClone(selectors);
}
withDeploymentLease(lease=>{
  try{
    const targets=createFixture();
    verifyRejectedHardening(targets,lease);
    const startOrder=[targets.database,targets.proxy,targets.app];
    const initialSelectors=reviewCycle(targets,lease,startOrder,1);
    restartDisposableDaemon(targets,startOrder,lease);
    reviewCycle(targets,lease,startOrder,2,initialSelectors);
  }finally{
    // Only resources created by this fixture; the dedicated VM is discarded
    // after the job. Leave protection in place even if a test fails.
    let cleanupFailed=false;
    for(const id of containers.reverse()){
      try{docker("rm","-f",id);}catch{cleanupFailed=true;}
    }
    for(const id of networkIds.reverse()){
      try{docker("network","rm",id);}catch{cleanupFailed=true;}
    }
    if(volumeCreated){try{docker("volume","rm",volume);}catch{cleanupFailed=true;}}
    assert.equal(cleanupFailed,false,"Fixture cleanup incomplete; disposable VM must be discarded");
    assert.equal(docker("ps","-aq"),"");
    assert.deepEqual(docker("network","ls","--format","{{.Name}}").split("\n").sort((a,b)=>a.localeCompare(b,"en")),["bridge","host","none"]);
    assert.ok(!docker("volume","ls","--format","{{.Name}}").split("\n").includes(volume));
    console.log("PASS: all eight disposable Docker resources removed");
  }
});
