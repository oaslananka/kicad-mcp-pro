import assert from "node:assert/strict";
import {test} from "node:test";
import {spawnSync} from "node:child_process";
import {inspectDirectEgressReview,reviewListeningAddresses,type DirectEgressReview} from "../src/direct-egress-review.js";
import {inspectIngressTopology} from "../src/ingress-topology.js";

const APP="app",PROXY="proxy",DB="db";
const ingressIP="172.30.0.3",peerIP="172.30.0.2";
function fixture():DirectEgressReview{
  const hardened={NetworkMode:"bridge",PortBindings:{},Privileged:false,
    CapDrop:["ALL"],SecurityOpt:["no-new-privileges:true"],ReadonlyRootfs:true};
  return {
    privateNetwork:"ingress",expectedProxyIp:peerIP,expectedAppIp:ingressIP,
    appEgress:"app-out",proxyEgress:"proxy-out",databaseNetwork:"database",
    app:{Id:APP,Name:"/app",HostConfig:{...hardened},
      NetworkSettings:{Networks:{ingress:{IPAddress:ingressIP,IPAMConfig:{IPv4Address:ingressIP}},
        database:{IPAddress:"172.31.0.3"},"app-out":{IPAddress:"172.32.0.3"}}}},
    proxy:{Id:PROXY,Name:"/proxy",HostConfig:{...hardened},
      NetworkSettings:{Networks:{ingress:{IPAddress:peerIP,IPAMConfig:{IPv4Address:peerIP}},
        "proxy-out":{IPAddress:"172.33.0.3"}}}},
    database:{Id:DB,Name:"/db",HostConfig:{NetworkMode:"bridge",PortBindings:{},Privileged:false},
      NetworkSettings:{Networks:{database:{IPAddress:"172.31.0.2"}}}},
    networks:[
      {Name:"ingress",Driver:"bridge",Internal:true,Attachable:false,EnableIPv6:false,
        Options:{"com.docker.network.bridge.gateway_mode_ipv4":"isolated"},
        Containers:{[APP]:{Name:APP},[PROXY]:{Name:PROXY}}},
      {Name:"database",Driver:"bridge",Internal:true,Attachable:false,EnableIPv6:false,
        Containers:{[APP]:{Name:APP},[DB]:{Name:DB}}},
      {Name:"app-out",Driver:"bridge",Internal:false,Attachable:false,EnableIPv6:false,
        Containers:{[APP]:{Name:APP}}},
      {Name:"proxy-out",Driver:"bridge",Internal:false,Attachable:false,EnableIPv6:false,
        Containers:{[PROXY]:{Name:PROXY}}}
    ],
    listeningAddresses:[ingressIP]
  };
}
test("separate direct egress is reviewable but never passes the existing strict deployment gate",()=>{
  const input=fixture();
  assert.deepEqual(inspectDirectEgressReview(input),{
    verdict:"REVIEW_PREREQUISITES_MET",findings:[]
  });
  assert.equal(inspectIngressTopology(input).verdict,"BLOCKED");
});
const cases:Array<[string,(x:DirectEgressReview)=>void]>=[
  ["INVALID_REVIEW_INVENTORY",x=>{x.database.Id=APP;}],
  ["INVALID_REVIEW_INVENTORY",x=>{x.appEgress=x.proxyEgress;}],
  ["INGRESS_GATEWAY_NOT_ISOLATED",x=>{x.networks[0].Options={};}],
  ["INGRESS_GATEWAY_NOT_ISOLATED",x=>{x.networks[0].Attachable=undefined;}],
  ["INGRESS_GATEWAY_NOT_ISOLATED",x=>{x.networks[0].Options!["com.docker.network.bridge.trusted_host_interfaces"]="eth0";}],
  ["NETWORK_NOT_PRIVATE_BRIDGE",x=>{x.networks[0].Internal=false;}],
  ["PRIVATE_NETWORK_MISSING",x=>{x.networks.shift();}],
  ["APP_IP_MISMATCH",x=>{delete x.app.NetworkSettings.Networks.ingress;}],
  ["OTHER_INGRESS_MEMBERS",x=>{x.networks[0].Containers!.extra={Name:"extra"};}],
  ["APP_IP_MISMATCH",x=>{x.expectedAppIp="172.30.0.9";}],
  ["APP_LISTENER_NOT_PRIVATE",x=>{x.listeningAddresses=["0.0.0.0"];}],
  ["APP_LISTENER_NOT_PRIVATE",x=>{x.listeningAddresses=[];}],
  ["APP_LISTENER_NOT_PRIVATE",x=>{x.listeningAddresses.push("::");}],
  ["APP_NETWORK_MEMBERSHIP_MISMATCH",x=>{x.app.NetworkSettings.Networks.extra={};}],
  ["PROXY_NETWORK_MEMBERSHIP_MISMATCH",x=>{x.proxy.NetworkSettings.Networks["app-out"]={};}],
  ["DATABASE_NETWORK_MEMBERSHIP_MISMATCH",x=>{x.database.NetworkSettings.Networks.extra={};}],
  ["DATABASE_BRIDGE_UNSAFE",x=>{x.networks[1].Internal=false;}],
  ["DATABASE_BRIDGE_UNSAFE",x=>{x.networks[1].Containers!.extra={Name:"extra"};}],
  ["APP_EGRESS_BRIDGE_UNSAFE",x=>{x.networks[2].Containers![PROXY]={Name:PROXY};}],
  ["APP_EGRESS_BRIDGE_UNSAFE",x=>{x.networks[2].Options={"com.docker.network.bridge.gateway_mode_ipv4":"nat-unprotected"};}],
  ["APP_EGRESS_BRIDGE_UNSAFE",x=>{x.networks[2].EnableIPv6=true;}],
  ["PROXY_EGRESS_BRIDGE_UNSAFE",x=>{x.networks[3].Attachable=true;}],
  ["PROXY_EGRESS_BRIDGE_UNSAFE",x=>{x.networks.pop();}],
  ["PROXY_HARDENING_UNSAFE",x=>{x.proxy.HostConfig.CapAdd=["NET_ADMIN"];}],
  ["APP_HARDENING_UNSAFE",x=>{x.app.HostConfig.ReadonlyRootfs=false;}],
  ["DATABASE_HARDENING_UNSAFE",x=>{x.database.HostConfig.PortBindings={"5432/tcp":[{}]};}],
  ["DATABASE_HARDENING_UNSAFE",x=>{x.database.HostConfig.NetworkMode="host";}]
];
for(const [expected,mutate] of cases){
  test("direct egress review refuses "+expected,()=>{
    const input=fixture();mutate(input);
    const report=inspectDirectEgressReview(input);
    assert.equal(report.verdict,"BLOCKED");
    assert.ok(report.findings.includes(expected),JSON.stringify(report));
  });
}

test("observed listener inventory distinguishes fixed IPv4, wildcard and IPv6",()=>{
  const header="sl local_address rem_address st";
  const listening=" 0: 03001EAC:2253 00000000:0000 0A";
  const other=" 1: 00000000:2254 00000000:0000 0A";
  const connected=" 2: 00000000:2253 00000000:0000 01";
  const wildcard=" 3: 00000000:2253 00000000:0000 0A";
  const tcp6=" 0: 00000000000000000000000000000000:2253 00000000000000000000000000000000:0000 0A";
  assert.deepEqual(reviewListeningAddresses([header,listening,other,connected].join("\n"),header),[ingressIP]);
  assert.deepEqual(reviewListeningAddresses([header,listening,wildcard].join("\n"),[header,tcp6].join("\n")),
    [ingressIP,"0.0.0.0","ipv6"]);
});

test("review rejects missing or malformed socket inventory",()=>{
  assert.throws(()=>reviewListeningAddresses("",""));
  assert.throws(()=>reviewListeningAddresses("local_address\n0: bogus:2253 0:0 0A","local_address"));
});
test("review CLI refuses missing and duplicate arguments before inventory",()=>{
  const complete=["--app","a","--proxy","b","--db","c","--network","n",
    "--database-network","d","--app-egress","e","--proxy-egress","f",
    "--expected-app",ingressIP,"--expected-peer",peerIP];
  const duplicate=[...complete];
  duplicate[2]="--app";
  const unsafe=[...complete];
  unsafe[1]="a;invalid";
  for(const args of [[],complete.slice(0,-2),duplicate,unsafe]){
    const r=spawnSync(process.execPath,["--import","tsx","src/direct-egress-review-cli.ts",...args],{
      encoding:"utf8",timeout:15_000
    });
    assert.equal(r.status,2,r.stderr);
    assert.match(r.stderr,/Usage:/);
  }
});

test("sanitized Docker inventory feeds the observed review and refuses mismatched identities",async()=>{
  const {collectDirectEgressReview,readIngressContainer,readIngressNetwork,readIngressSockets}
    =await import("../src/ingress-inventory.js");
  const state=fixture();
  state.app.Id="a".repeat(64);
  for(const network of state.networks){
    if(network.Containers?.[APP]){
      network.Containers[state.app.Id]=network.Containers[APP];
      delete network.Containers[APP];
    }
  }
  const calls:string[][]=[];
  const read=<T>(args:string[]):T=>{
    calls.push(args);
    if(args[0]==="exec"){
      assert.equal(args[1],state.app.Id);
      return {tcp:"sl local_address rem_address st\n0: 03001EAC:2253 0:0 0A",
        tcp6:"sl local_address rem_address st"} as T;
    }
    if(args[0]==="network")return state.networks.find(n=>n.Name===args.at(-1)) as T;
    return [state.app,state.proxy,state.database].find(c=>c.Name==="/"+args.at(-1)) as T;
  };
  const selectors={app:"app",proxy:"proxy",database:"db",privateNetwork:"ingress",
    databaseNetwork:"database",appEgress:"app-out",proxyEgress:"proxy-out",
    expectedAppIp:ingressIP,expectedProxyIp:peerIP};
  assert.equal(inspectDirectEgressReview(collectDirectEgressReview(selectors,read)).verdict,
    "REVIEW_PREREQUISITES_MET");
  assert.equal(calls.length,8);
  assert.ok(calls.every(args=>!args.join(" ").includes(".Config.Env")));
  assert.throws(()=>readIngressContainer("wrong",<T>()=>state.app as T),/IDENTITY_MISMATCH/);
  assert.throws(()=>readIngressNetwork("wrong",<T>()=>state.networks[0] as T),/IDENTITY_MISMATCH/);
  for(const invalid of ["invalid","a".repeat(63),"a".repeat(65),"A".repeat(64),"g".repeat(64)]){
    assert.throws(()=>readIngressSockets(invalid,read),/IDENTITY_MISMATCH/);
  }
});
