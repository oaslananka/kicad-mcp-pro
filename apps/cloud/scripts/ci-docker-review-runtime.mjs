// Actual three-container lifecycle, only on a disposable CI VM with an
// empty Docker daemon. Synthetic app/peer/db, no production service or data.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {isDeepStrictEqual} from "node:util";
import {withDeploymentLease} from "../dist/app-egress-deployment-lease.js";
import {observeStartupPreflight} from "../dist/app-egress-preflight.js";
import {readStartupRoutes} from "../dist/app-egress-route-state.js";
import {readStartupBridges} from "../dist/app-egress-bridge-state.js";
import {readStartupMembership} from "../dist/app-egress-startup-membership.js";
import {startReviewedWorkloads} from "../dist/app-egress-reviewed-lifecycle.js";
import {prepareHostStartupFirewall} from "../dist/app-egress-host-startup.js";
import {readFirewallInventory} from "../dist/app-egress-firewall-inventory.js";
import {buildAppEgressPolicy} from "../dist/app-egress-policy.js";
import {reviewAppEgressFirewall} from "../dist/app-egress-firewall-review.js";
import {readStartupWorkloadState} from "../dist/app-egress-workload-state.js";
import {readStartupHardening} from "../dist/app-egress-hardening.js";
import {collectDirectEgressReview} from "../dist/ingress-inventory.js";
import {inspectDirectEgressReview} from "../dist/direct-egress-review.js";

assert.equal(process.argv.length,3);
assert.equal(process.argv[2],"github-hosted-disposable");
assert.equal(process.getuid(),0);
const image="node:26-trixie-slim@sha256:e6bedef217677b276c591795e169840edd9096dbf13f29df8ef8d1856b8820bc";
const idPattern=/^[a-f0-9]{64}$/;
function docker(...args){
  return execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:20_000,maxBuffer:512*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
  }).trim();
}
assert.equal(docker("version","--format","{{.Server.Version}}"),"29.10.1");
assert.equal(docker("ps","-aq"),"","Not an empty test daemon");
assert.deepEqual(docker("network","ls","--format","{{.Name}}").split("\n").sort(),["bridge","host","none"]);
const imageId=docker("image","inspect","--format","{{.Id}}",image);
assert.match(imageId,/^sha256:[a-f0-9]{64}$/);
const networkIds=[];
const containers=[];
const names={app:"kcp-review-app",proxy:"kcp-review-proxy",database:"kcp-review-db"};
const appIp="172.29.240.2";
const peerIp="172.29.240.3";
const dbIp="172.29.241.2";
const chain="KCP_CI_REVIEW";
function network(name,...args){
  const id=docker("network","create","--driver","bridge","--ipv6=false",...args,name);
  assert.match(id,idPattern);
  networkIds.push(id);
  return {name,id};
}
function create(name,networks,code){
  const args=networks.flatMap(value=>["--network",value]);
  const id=docker("create","--name",name,"--pull=never","--restart","no","--read-only",
    "--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","65534:65534",
    "--pids-limit","32","--memory","96m",...args,"--entrypoint","node",imageId,"-e",code);
  assert.match(id,idPattern);
  containers.push(id);
  return id;
}
function attest(id,running){
  const state=JSON.parse(docker("inspect","--type","container","--format",
    '{"Id":{{json .Id}},"Image":{{json .Image}},"Mounts":{{json .Mounts}},"User":{{json .Config.User}},"Running":{{json .State.Running}},"Restart":{{json .HostConfig.RestartPolicy}}}',id));
  assert.equal(state.Id,id);
  assert.equal(state.Image,imageId);
  assert.equal(state.User,"65534:65534");
  assert.equal(state.Mounts?.length,0);
  assert.equal(state.Running,running);
  assert.deepEqual(state.Restart,{Name:"no",MaximumRetryCount:0});
}
function policyVerified(selectors){
  const inventory=readFirewallInventory(chain);
  const report=reviewAppEgressFirewall(buildAppEgressPolicy(selectors),inventory.snapshot);
  assert.equal(inventory.ownedExists,true);
  assert.deepEqual(report,{verdict:"REVIEW_PREREQUISITES_MET",findings:[]});
}
function ready(id,host,port){
  docker("exec",id,"node","-e",
    "const [host,port]=process.argv.slice(1);(async()=>{for(let i=0;i<20;i++){try{const r=await fetch('http://'+host+':'+port,{signal:AbortSignal.timeout(500)});if(await r.text()==='fixture')return}catch{}await new Promise(r=>setTimeout(r,100))}process.exitCode=1})()",
    host,String(port));
}
function inspectRuntime(targets,selectors){
  const state=collectDirectEgressReview({...names,privateNetwork:targets.networks.ingress.name,
    databaseNetwork:targets.networks.database.name,appEgress:targets.networks.appEgress.name,
    proxyEgress:targets.networks.proxyEgress.name,expectedAppIp:appIp,expectedProxyIp:peerIp},
    args=>JSON.parse(docker(...args)));
  assert.deepEqual([state.app.Id,state.proxy.Id,state.database.Id],[targets.app,targets.proxy,targets.database]);
  assert.deepEqual(inspectDirectEgressReview(state),{verdict:"REVIEW_PREREQUISITES_MET",findings:[]});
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
function listen(ip,port){
  return "require('node:http').createServer((_,r)=>r.end('fixture')).listen("+port+","+JSON.stringify(ip)+")";
}
withDeploymentLease(lease=>{
  try{
    const networks={
      ingress:network("kcp-review-ingress","--internal","--subnet","172.29.240.0/24","--opt","com.docker.network.bridge.gateway_mode_ipv4=isolated"),
      database:network("kcp-review-data","--internal","--subnet","172.29.241.0/24"),
      appEgress:network("kcp-review-egress"),
      proxyEgress:network("kcp-review-peer-egress")
    };
    const targets={
      app:create(names.app,["name="+networks.ingress.name+",ip="+appIp,networks.database.name,
        "name="+networks.appEgress.name+",gw-priority=1"],listen(appIp,8787)),
      proxy:create(names.proxy,["name="+networks.ingress.name+",ip="+peerIp,
        "name="+networks.proxyEgress.name+",gw-priority=1"],"setInterval(()=>{},1000)"),
      database:create(names.database,["name="+networks.database.name+",ip="+dbIp],listen(dbIp,5432)),
      networks
    };
    const startOrder=[targets.database,targets.proxy,targets.app];
    let initialSelectors;
    for(let cycle=1;cycle<=2;cycle++){
      lease.assertHeld();
      for(const id of startOrder)attest(id,false);
      const preflight=cycle===1?observeStartupPreflight(targets,readers):observeAfterStop(targets,lease);
      console.log("Review cycle",cycle,"preflight",preflight.status,
        preflight.status==="BLOCKED"?JSON.stringify(preflight):"");
      assert.equal(preflight.status,"PRECONDITIONS_OBSERVED");
      const {selectors}=preflight;
      if(cycle===1)initialSelectors=structuredClone(selectors);
      else assert.deepEqual(selectors,initialSelectors,"Restart selectors changed");
      const port={
        prepare:()=>{
          const preparation=prepareHostStartupFirewall(targets,chain,lease);
          console.log("Review cycle",cycle,"firewall",JSON.stringify(preparation));
          return preparation.status==="POLICY_VERIFIED";
        },
        verifyPolicy:()=>{policyVerified(selectors);},
        attest,
        start:id=>{docker("start",id);},
        stop:id=>{docker("stop","--time","2",id);},
        verifyRuntime:()=>{
          ready(targets.proxy,appIp,8787);
          ready(targets.app,dbIp,5432);
          inspectRuntime(targets,selectors);
        }
      };
      if(cycle===2){
        // Exercise actual failure recovery before a normal restart, without
        // changing the firewall or injecting unsafe network configuration.
        const failed=startReviewedWorkloads(targets,lease,{
          ...port,verifyRuntime:()=>{throw new Error("synthetic runtime rejection");}
        });
        assert.deepEqual(failed,{status:"BLOCKED",stage:"runtime",recovery:"STOPPED"});
        assert.deepEqual(readStartupWorkloadState(startOrder),{stopped:true,restartDisabled:true});
        policyVerified(selectors);
        console.log("PASS: actual runtime rejection stops all three workloads and retains firewall");
        const recovered=observeAfterStop(targets,lease);
        assert.equal(recovered.status,"PRECONDITIONS_OBSERVED");
        assert.deepEqual(recovered.selectors,initialSelectors,"Recovery selectors changed");
      }
      const started=startReviewedWorkloads(targets,lease,port);
      console.log("Review cycle",cycle,"lifecycle",JSON.stringify(started));
      assert.deepEqual(started,{status:"STARTED_REVIEWED"});
      console.log("PASS: cycle",cycle,"actual protected startup and private app/database links");
      for(const id of [...startOrder].reverse()){
        lease.assertHeld();
        docker("stop","--time","2",id);
      }
      assert.deepEqual(readStartupWorkloadState(startOrder),{stopped:true,restartDisabled:true});
      policyVerified(selectors);
      console.log("PASS: cycle",cycle,"all immutable fixture workloads stopped, firewall retained");
    }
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
    assert.equal(cleanupFailed,false,"Fixture cleanup incomplete; disposable VM must be discarded");
  }
  assert.equal(docker("ps","-aq"),"");
  assert.deepEqual(docker("network","ls","--format","{{.Name}}").split("\n").sort(),["bridge","host","none"]);
  console.log("PASS: all seven disposable Docker resources removed");
});
