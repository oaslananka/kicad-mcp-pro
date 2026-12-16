import assert from "node:assert/strict";
import {test} from "node:test";
import childProcess from "node:child_process";
import {syncBuiltinESMExports} from "node:module";
import {createReviewedHostPort} from "../src/app-egress-host-lifecycle.js";
import type {PreflightTargets} from "../src/app-egress-preflight.js";
import {buildAppEgressPolicy,type AppEgressSelectors} from "../src/app-egress-policy.js";

const targets:PreflightTargets={
  app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64),
  networks:{
    ingress:{id:"1".repeat(64),name:"ingress"},database:{id:"2".repeat(64),name:"db"},
    appEgress:{id:"3".repeat(64),name:"app-out"},proxyEgress:{id:"4".repeat(64),name:"proxy-out"}
  }
};
const selectors:AppEgressSelectors={
  ingressBridge:"kcp-in",databaseBridge:"kcp-db",egressBridge:"kcp-out",
  uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]
};
function fixture(){
  let held=true;
  const observed:string[]=[];
  const lease={assertHeld:()=>{if(!held)throw Error("lease lost");}};
  const expected={image:"sha256:"+"e".repeat(64),user:"node",mounts:[],tmpfs:{},execution:{entrypoint:[],command:["node","dist/main.js"],workingDirectory:"/app",environment:[]}};
  const checks={
    workloads:{app:expected,proxy:expected,database:expected},
    databaseReady:()=>{throw Error("unexpected database access");},
    verifyRuntime:()=>{throw Error("unexpected runtime access");}
  };
  return {lease,checks,observed,loseLease:()=>{held=false;}};
}
test("host port refuses invalid targets and invalid chain before Docker access",()=>{
  const f=fixture();
  assert.throws(()=>createReviewedHostPort({...targets,proxy:targets.app},"KCP_REVIEW",f.lease,selectors,f.checks),/INVALID_REVIEW_TARGETS/);
  assert.throws(()=>createReviewedHostPort({...targets,app:"--help"},"KCP_REVIEW",f.lease,selectors,f.checks),/INVALID_REVIEW_TARGETS/);
  assert.throws(()=>createReviewedHostPort(targets,"--help",f.lease,selectors,f.checks),/INVALID_REVIEW_TARGETS/);
  assert.deepEqual(f.observed,[]);
});
test("host port binds independently selected identities, not mutable caller input",()=>{
  const f=fixture(),selected=structuredClone(targets);
  const port=createReviewedHostPort(selected,"KCP_REVIEW",f.lease,selectors,f.checks);
  const foreign="d".repeat(64);
  selected.app=foreign;
  assert.throws(()=>port.attest(foreign,false),/UNREVIEWED_WORKLOAD/);
  assert.throws(()=>port.start(foreign),/UNREVIEWED_WORKLOAD/);
  assert.throws(()=>port.stop(foreign),/UNREVIEWED_WORKLOAD/);
  assert.deepEqual(f.observed,[]);
});
test("lost lease blocks host operations before Docker access",()=>{
  const f=fixture();
  const port=createReviewedHostPort(targets,"KCP_REVIEW",f.lease,selectors,f.checks);
  f.loseLease();
  assert.equal(port.prepare(),false);
  for(const operation of [()=>port.start(targets.app),()=>port.stop(targets.app),
    ()=>port.attest(targets.app,false),port.verifyPolicy,port.verifyRuntime]){
    assert.throws(operation,/lease lost/);
  }
  assert.deepEqual(f.observed,[]);
});

test("policy rechecks isolation before reading firewall and rejects drift",t=>{
  const f=fixture();
  const port=createReviewedHostPort(targets,"KCP_REVIEW",f.lease,selectors,f.checks);
  const plan=buildAppEgressPolicy(selectors);
  const chain="KCP_REVIEW";
  const base=["-P INPUT ACCEPT","-P FORWARD DROP","-P OUTPUT ACCEPT","-N DOCKER-USER"];
  const rules=(name:string,values:string[][])=>values.map(rule=>["-A",name,...rule].join(" "));
  const v4=[...base,"-N "+chain,"-A FORWARD -j DOCKER-USER",
    ...rules("INPUT",plan.ipv4Input),
    ...rules("DOCKER-USER",[...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]]),
    ...rules(chain,plan.ipv4Egress)].join("\n")+"\n";
  const v6=[...base,"-A FORWARD -j DOCKER-USER",...rules("INPUT",plan.ipv6Input),
    ...rules("DOCKER-USER",plan.ipv6Forward)].join("\n")+"\n";
  let unsafeId="";
  const calls:string[][]=[];
  const mock=t.mock.method(childProcess,"execFileSync",((program:string,args:string[])=>{
    calls.push([program,...args]);
    if(program==="/usr/bin/docker"&&args[2]==="inspect"){
      const id=args.at(-1);
      return JSON.stringify({Id:id,Host:{Privileged:false,PublishAllPorts:false,PortBindings:null,
        ReadonlyRootfs:true,CapAdd:null,CapDrop:["ALL"],SecurityOpt:["no-new-privileges:true"],
        PidMode:"",IpcMode:"private",UTSMode:"",Devices:[],DeviceRequests:null,
        DeviceCgroupRules:null,CgroupnsMode:id===unsafeId?"host":"private",UsernsMode:"",NetworkMode:"candidate"}});
    }
    if(program==="/usr/bin/docker"&&args[2]==="info")return '{"Driver":"iptables"}';
    if(program==="/usr/sbin/iptables")return v4;
    if(program==="/usr/sbin/ip6tables")return v6;
    throw new Error("Unexpected fixture command");
  }) as typeof childProcess.execFileSync);
  syncBuiltinESMExports();
  try{
    port.verifyPolicy();
    assert.equal(calls.length,6);
    for(const id of Object.values(targets).filter(value=>typeof value==="string")){
      calls.length=0;
      unsafeId=id;
      assert.throws(port.verifyPolicy,/REVIEWED_HARDENING_CHANGED/);
      assert.ok(calls.length>0);
      assert.ok(calls.every(call=>call[0]==="/usr/bin/docker"&&call[3]==="inspect"));
      assert.ok(calls.some(call=>call.at(-1)===id));
    }
    unsafeId="";
    port.verifyPolicy();
  }finally{
    mock.mock.restore();
    syncBuiltinESMExports();
  }
});
