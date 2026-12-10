import assert from "node:assert/strict";
import {test} from "node:test";
import {buildAppEgressPolicy,type AppEgressSelectors} from "../src/app-egress-policy.js";
import type {FirewallSnapshot} from "../src/app-egress-firewall-review.js";
import {prepareStartupFirewall,type StartupFirewallPort} from "../src/app-egress-startup.js";

const selectors:AppEgressSelectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",
  egressBridge:"kcp-out",uplink:"eno1",onLinkIpv4:["192.168.10.0/24"]};
const chain="KCP_REVIEW";
const plan=buildAppEgressPolicy(selectors);
function fixture(){
  const snapshot:FirewallSnapshot={backend:"iptables",chain,
    ipv4:{forward:[["-j","DOCKER-USER"]],dockerUser:[["-j","RETURN"]],input:[],owned:[]},
    ipv6:{forward:[["-j","DOCKER-USER"]],dockerUser:[],input:[]}};
  let ownedExists=false;
  let stopped=true;
  let restartDisabled=true;
  const calls:string[]=[];
  const port:StartupFirewallPort={
    observe:()=>({selectors:structuredClone(selectors),snapshot:structuredClone(snapshot),
      ownedExists,stopped,restartDisabled}),
    testRestore:(family)=>{calls.push("test-"+family);},
    commitRestore:(family)=>{
      calls.push("commit-"+family);
      if(family==="ipv4"){
        snapshot.ipv4.owned=structuredClone(plan.ipv4Egress);
        snapshot.ipv4.dockerUser.unshift(...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]);
        snapshot.ipv4.input.unshift(...plan.ipv4Input);
        ownedExists=true;
      }else{
        snapshot.ipv6.dockerUser.unshift(...plan.ipv6Forward);
        snapshot.ipv6.input.unshift(...plan.ipv6Input);
      }
    }
  };
  return {port,calls,snapshot,stop:()=>{stopped=false;},restart:()=>{restartDisabled=false;}};
}
test("both families are tested before either commit; exact policy then needs no writes",()=>{
  const f=fixture();
  assert.equal(prepareStartupFirewall(f.port).status,"POLICY_VERIFIED");
  assert.deepEqual(f.calls,["test-ipv4","test-ipv6","commit-ipv4","commit-ipv6"]);
  f.calls.length=0;
  assert.equal(prepareStartupFirewall(f.port).status,"POLICY_VERIFIED");
  assert.deepEqual(f.calls,[]);
});
test("running or automatically restarting workloads refuse all writes",()=>{
  for(const change of ["stop","restart"] as const){
    const f=fixture();
    f[change]();
    assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
    assert.deepEqual(f.calls,[]);
  }
});
test("second family dry-run failure cannot commit first family",()=>{
  const f=fixture();
  const original=f.port.testRestore;
  f.port.testRestore=(family,payload)=>{
    original(family,payload);
    if(family==="ipv6")throw new Error("fixture failure");
  };
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
  assert.deepEqual(f.calls,["test-ipv4","test-ipv6"]);
});
test("inventory drift after dry runs prevents either commit",()=>{
  const f=fixture();
  const original=f.port.testRestore;
  f.port.testRestore=(family,payload)=>{
    original(family,payload);
    if(family==="ipv6")f.snapshot.ipv6.input.push(["-j","DROP"]);
  };
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
  assert.deepEqual(f.calls,["test-ipv4","test-ipv6"]);
});
test("lost stopped-workload condition after first commit prevents second commit",()=>{
  const f=fixture();
  const original=f.port.commitRestore;
  f.port.commitRestore=(family,payload)=>{original(family,payload);f.stop();};
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
  assert.deepEqual(f.calls,["test-ipv4","test-ipv6","commit-ipv4"]);
});
test("partial family commit fails closed and is not automatically repaired or removed",()=>{
  const f=fixture();
  const original=f.port.commitRestore;
  f.port.commitRestore=(family,payload)=>{
    if(family==="ipv6"){f.calls.push("commit-ipv6");throw new Error("fixture failure");}
    original(family,payload);
  };
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
  assert.deepEqual(f.calls,["test-ipv4","test-ipv6","commit-ipv4","commit-ipv6"]);
  f.calls.length=0;
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
  assert.deepEqual(f.calls,[]);
});
test("successful restore command alone is insufficient without exact observed policy",()=>{
  const f=fixture();
  const original=f.port.commitRestore;
  f.port.commitRestore=(family,payload)=>{
    original(family,payload);
    if(family==="ipv6")f.snapshot.ipv6.input.pop();
  };
  assert.equal(prepareStartupFirewall(f.port).status,"BLOCKED");
});
test("unavailable inventory is blocked without exposing host errors",()=>{
  const f=fixture();
  f.port.observe=()=>{throw new Error("private fixture error");};
  assert.deepEqual(prepareStartupFirewall(f.port),{status:"BLOCKED",stage:"inventory"});
  assert.deepEqual(f.calls,[]);
});
