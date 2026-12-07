import assert from "node:assert/strict";
import {test} from "node:test";
import {observeStartupPreflight,type PreflightTargets,type PreflightReaders} from "../src/app-egress-preflight.js";

const targets:PreflightTargets={
  app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64),
  networks:{
    ingress:{id:"1".repeat(64),name:"ingress"},
    database:{id:"2".repeat(64),name:"database"},
    appEgress:{id:"3".repeat(64),name:"app-out"},
    proxyEgress:{id:"4".repeat(64),name:"proxy-out"}
  }
};
function fixture(){
  const calls:string[]=[];
  const readers:PreflightReaders={
    workload:ids=>{
      calls.push("workload");
      assert.deepEqual(ids,[targets.app,targets.proxy,targets.database]);
      return {stopped:true,restartDisabled:true};
    },
    hardening:ids=>{
      calls.push("hardening");
      assert.deepEqual(ids,{app:targets.app,proxy:targets.proxy,database:targets.database});
      return {status:"HARDENING_VERIFIED"};
    },
    membership:networks=>{
      calls.push("membership");
      assert.deepEqual(networks,[
        {...targets.networks.ingress,members:[targets.app,targets.proxy]},
        {...targets.networks.database,members:[targets.app,targets.database]},
        {...targets.networks.appEgress,members:[targets.app]},
        {...targets.networks.proxyEgress,members:[targets.proxy]}
      ]);
      return {status:"MEMBERSHIP_VERIFIED"};
    },
    bridges:networks=>{
      calls.push("bridges");assert.deepEqual(networks,targets.networks);
      return {status:"BRIDGES_VERIFIED",bridges:{
        ingress:"br-ingress",database:"br-db",appEgress:"br-app",proxyEgress:"br-proxy"
      }};
    },
    routes:bridges=>{
      calls.push("routes");
      assert.deepEqual(bridges,["br-ingress","br-db","br-app","br-proxy"]);
      return {status:"ROUTES_VERIFIED",uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]};
    }
  };
  return {calls,readers};
}
test("all read-only observations must agree, and selectors are derived from observed roles",()=>{
  const f=fixture();
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{
    status:"PRECONDITIONS_OBSERVED",selectors:{
      ingressBridge:"br-ingress",databaseBridge:"br-db",egressBridge:"br-app",
      uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]
    }
  });
  assert.deepEqual(f.calls,["workload","hardening","membership","bridges","routes","workload","hardening","membership","bridges","routes"]);
});
test("each failed observation stops before further inventory, with no startup permission",()=>{
  const f=fixture();
  f.readers.workload=()=>({stopped:false,restartDisabled:true});
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{status:"BLOCKED",stage:"workload"});
  assert.deepEqual(f.calls,[]);
  const g=fixture();
  g.readers.membership=()=>({status:"BLOCKED"});
  assert.deepEqual(observeStartupPreflight(targets,g.readers),{status:"BLOCKED",stage:"membership"});
  assert.deepEqual(g.calls,["workload","hardening"]);
  const h=fixture();
  h.readers.bridges=()=>({status:"BLOCKED"});
  assert.deepEqual(observeStartupPreflight(targets,h.readers),{status:"BLOCKED",stage:"bridges"});
  assert.deepEqual(h.calls,["workload","hardening","membership"]);
  const j=fixture();
  j.readers.routes=()=>({status:"BLOCKED",reason:"POLICY_ROUTING"});
  assert.deepEqual(observeStartupPreflight(targets,j.readers),{status:"BLOCKED",stage:"routes",reason:"POLICY_ROUTING"});
  assert.deepEqual(j.calls,["workload","hardening","membership","bridges"]);
});
test("drift between complete observations is rejected",()=>{
  const f=fixture();
  let seen=0;
  f.readers.routes=()=>({status:"ROUTES_VERIFIED",uplink:"eth"+(++seen),onLinkIpv4:["192.0.2.0/24"]});
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{status:"BLOCKED",stage:"drift"});
});
test("invalid selectors, exceptions and lost stopped state fail closed",()=>{
  const f=fixture();
  assert.deepEqual(observeStartupPreflight({...targets,app:targets.proxy},f.readers),{status:"BLOCKED",stage:"targets"});
  assert.deepEqual(f.calls,[]);
  f.readers.membership=()=>{throw new Error("sensitive diagnostic");};
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{status:"BLOCKED",stage:"inventory"});
  const g=fixture();
  let seen=0;
  g.readers.workload=()=>({stopped:++seen===1,restartDisabled:true});
  assert.deepEqual(observeStartupPreflight(targets,g.readers),{status:"BLOCKED",stage:"workload"});
});

test("proxy bridge changes cannot be hidden by unchanged app firewall selectors",()=>{
  const f=fixture();
  let seen=0;
  f.readers.bridges=()=>({status:"BRIDGES_VERIFIED",bridges:{
    ingress:"br-ingress",database:"br-db",appEgress:"br-app",proxyEgress:"br-proxy"+(++seen)
  }});
  f.readers.routes=()=>({status:"ROUTES_VERIFIED",uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]});
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{status:"BLOCKED",stage:"drift"});
});

test("unsafe hardening prevents all subsequent network observation",()=>{
  const f=fixture();
  f.readers.hardening=()=>({status:"BLOCKED"});
  assert.deepEqual(observeStartupPreflight(targets,f.readers),{status:"BLOCKED",stage:"hardening"});
  assert.deepEqual(f.calls,["workload"]);
});
