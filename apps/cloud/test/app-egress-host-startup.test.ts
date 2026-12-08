import assert from "node:assert/strict";
import {test} from "node:test";
import {mkdtempSync,rmSync,chmodSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {spawnSync} from "node:child_process";
import {withDeploymentLease} from "../src/app-egress-deployment-lease.js";
import {prepareCoordinatedHostFirewall,prepareHostStartupFirewall,type HostStartupIO} from "../src/app-egress-host-startup.js";
import {buildAppEgressPolicy,type AppEgressSelectors} from "../src/app-egress-policy.js";
import type {FirewallSnapshot} from "../src/app-egress-firewall-review.js";
import type {PreflightTargets} from "../src/app-egress-preflight.js";
const targets:PreflightTargets={app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64),networks:{
  ingress:{id:"1".repeat(64),name:"ingress"},database:{id:"2".repeat(64),name:"db"},
  appEgress:{id:"3".repeat(64),name:"app-out"},proxyEgress:{id:"4".repeat(64),name:"proxy-out"}
}};
const chain="KCP_REVIEW";
const selectors:AppEgressSelectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",
  egressBridge:"kcp-out",uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]};
function fixture(){
  const plan=buildAppEgressPolicy(selectors);
  const snapshot:FirewallSnapshot={backend:"iptables",chain,
    ipv4:{forward:[["-j","DOCKER-USER"]],dockerUser:[],input:[],owned:[]},
    ipv6:{forward:[["-j","DOCKER-USER"]],dockerUser:[],input:[]}};
  let held=true,ownedExists=false;
  const calls:{program:string;args:string[];input:string}[]=[];
  const lease={assertHeld:()=>{if(!held)throw new Error("private lease error");}};
  const io:HostStartupIO={
    preflight:actual=>{
      assert.deepEqual(actual,targets);
      return {status:"PRECONDITIONS_OBSERVED",selectors};
    },
    inventory:actual=>{
      assert.equal(actual,chain);
      return {snapshot:structuredClone(snapshot),ownedExists};
    },
    restore:(program,args,input)=>{
      calls.push({program,args,input});
      if(args.includes("--test"))return;
      if(program==="/usr/sbin/iptables-restore"){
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
  return {io,lease,calls,loseLease:()=>{held=false;}};
}
test("host adapter runs generated scoped transactions with fixed executable and flags",()=>{
  const f=fixture();
  assert.deepEqual(prepareHostStartupFirewall(targets,chain,f.lease,f.io),{status:"POLICY_VERIFIED"});
  assert.deepEqual(f.calls.map(({program,args})=>({program,args})),[
    {program:"/usr/sbin/iptables-restore",args:["--wait","5","--noflush","--test"]},
    {program:"/usr/sbin/ip6tables-restore",args:["--wait","5","--noflush","--test"]},
    {program:"/usr/sbin/iptables-restore",args:["--wait","5","--noflush"]},
    {program:"/usr/sbin/ip6tables-restore",args:["--wait","5","--noflush"]}
  ]);
  assert.equal(f.calls[0].input,f.calls[2].input);
  assert.equal(f.calls[1].input,f.calls[3].input);
  for(const {input} of f.calls){
    assert.match(input,/^\*filter\n/);
    assert.match(input,/\nCOMMIT\n$/);
    assert.doesNotMatch(input,/^-F |^-X |^-P /m);
  }
  f.calls.length=0;
  assert.equal(prepareHostStartupFirewall(targets,chain,f.lease,f.io).status,"POLICY_VERIFIED");
  assert.deepEqual(f.calls,[]);
});
test("blocked preflight or invalid chain cannot reach a restore operation",()=>{
  const f=fixture();
  f.io.preflight=()=>({status:"BLOCKED",stage:"hardening"});
  assert.equal(prepareHostStartupFirewall(targets,chain,f.lease,f.io).status,"BLOCKED");
  assert.equal(prepareHostStartupFirewall(targets,"--help",f.lease,f.io).status,"BLOCKED");
  assert.deepEqual(f.calls,[]);
});
test("lease loss before inventory or during dry run prevents commits",()=>{
  const f=fixture();f.loseLease();
  assert.equal(prepareHostStartupFirewall(targets,chain,f.lease,f.io).status,"BLOCKED");
  assert.deepEqual(f.calls,[]);
  const g=fixture();
  const restore=g.io.restore;
  g.io.restore=(...args)=>{restore(...args);g.loseLease();};
  assert.equal(prepareHostStartupFirewall(targets,chain,g.lease,g.io).status,"BLOCKED");
  assert.equal(g.calls.length,1);
  assert.ok(g.calls[0].args.includes("--test"));
});
test("lease loss after IPv4 commit leaves protection intact and prevents IPv6 commit",()=>{
  const f=fixture();
  const restore=f.io.restore;
  f.io.restore=(...args)=>{
    restore(...args);
    if(!args[1].includes("--test"))f.loseLease();
  };
  assert.equal(prepareHostStartupFirewall(targets,chain,f.lease,f.io).status,"BLOCKED");
  assert.equal(f.calls.length,3);
  assert.ok(f.calls[2].input.includes("-N "+chain));
});
test("preflight drift or unavailable firewall inventory refuses writes",()=>{
  const f=fixture();
  f.io.inventory=()=>{throw new Error("private diagnostic");};
  assert.deepEqual(prepareHostStartupFirewall(targets,chain,f.lease,f.io),{status:"BLOCKED",stage:"inventory"});
  assert.deepEqual(f.calls,[]);
  const g=fixture();
  const restore=g.io.restore;
  g.io.restore=(...args)=>{
    restore(...args);
    g.io.preflight=()=>({status:"BLOCKED",stage:"drift"});
  };
  assert.equal(prepareHostStartupFirewall(targets,chain,g.lease,g.io).status,"BLOCKED");
  assert.ok(g.calls.every(call=>call.args.includes("--test")));
});

test("coordinated preparation keeps the kernel lease throughout both restore families",{skip:process.platform!=="linux"},()=>{
  const directory=mkdtempSync(join(tmpdir(),"kcp-startup-lease-"));
  chmodSync(directory,0o700);
  const previous=process.cwd();
  try{
    process.chdir(directory);
    const f=fixture();
    withDeploymentLease(()=>{
      assert.deepEqual(prepareCoordinatedHostFirewall(targets,chain,f.io),
        {status:"BLOCKED",stage:"inventory"});
      assert.deepEqual(f.calls,[]);
    });
    const restore=f.io.restore;
    f.io.restore=(...args)=>{
      assert.equal(spawnSync("/usr/bin/flock",["--exclusive","--nonblock",
        join(directory,"kicad-cloud-production.lock"),"/usr/bin/true"],{stdio:"ignore",timeout:2000}).status,1);
      restore(...args);
    };
    assert.deepEqual(prepareCoordinatedHostFirewall(targets,chain,f.io),{status:"POLICY_VERIFIED"});
    assert.equal(f.calls.length,4);
  }finally{process.chdir(previous);rmSync(directory,{recursive:true,force:true});}
});

test("independently reviewed selectors must match before any firewall writes",()=>{
  const f=fixture();
  assert.deepEqual(prepareHostStartupFirewall(targets,chain,f.lease,f.io,
    {...selectors,uplink:"eth1"}),{status:"BLOCKED",stage:"inventory"});
  assert.deepEqual(f.calls,[]);
  assert.equal(prepareHostStartupFirewall(targets,chain,f.lease,f.io,selectors).status,"POLICY_VERIFIED");
});
