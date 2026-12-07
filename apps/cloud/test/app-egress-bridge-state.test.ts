import assert from "node:assert/strict";
import {test} from "node:test";
import {readStartupBridges,type BridgeRead,type BridgeTargets} from "../src/app-egress-bridge-state.js";

const targets:BridgeTargets={
  ingress:{id:"1".repeat(64),name:"ingress"},database:{id:"2".repeat(64),name:"database"},
  appEgress:{id:"3".repeat(64),name:"app-out"},proxyEgress:{id:"4".repeat(64),name:"proxy-out"}
};
const prefix="com.docker.network.bridge.";
function fixture(){
  const networks=Object.entries(targets).map(([role,ref])=>({
    Id:ref.id,Name:ref.name,Driver:"bridge",Scope:"local",
    Internal:role==="ingress"||role==="database",Attachable:false,EnableIPv4:true,EnableIPv6:false,
    Ingress:false,ConfigOnly:false,Containers:{},
    Options:role==="ingress"?{[prefix+"gateway_mode_ipv4"]:"isolated"}:{} as Record<string,string>
  }));
  const links=networks.map((n,i)=>({ifname:"br-"+n.Id.slice(0,12),ifindex:i+1,linkinfo:{info_kind:"bridge"}}));
  const calls:string[][]=[];
  const read:BridgeRead=(program,args)=>{
    calls.push([program,...args]);
    return program==="ip"?links:networks.find(n=>n.Id===args.at(-1));
  };
  return {networks,links,calls,read};
}
test("four immutable network identities match distinct actual Linux bridges",()=>{
  const f=fixture();
  assert.deepEqual(readStartupBridges(targets,f.read),{status:"BRIDGES_VERIFIED",bridges:{
    ingress:"br-"+"1".repeat(12),database:"br-"+"2".repeat(12),
    appEgress:"br-"+"3".repeat(12),proxyEgress:"br-"+"4".repeat(12)}});
  assert.equal(f.calls.length,9);
});
test("explicit Docker bridge name must resolve to the actual kernel bridge",()=>{
  const f=fixture();
  f.networks[0].Options[prefix+"name"]="kcp-in";
  assert.equal(readStartupBridges(targets,f.read).status,"BLOCKED");
  f.links[0].ifname="kcp-in";
  assert.equal(readStartupBridges(targets,f.read).status,"BRIDGES_VERIFIED");
});
test("unsafe network configuration blocks rather than deriving selectors",()=>{
  const variants:Array<Partial<ReturnType<typeof fixture>["networks"][number]>>=[
    {Driver:"host"},{Scope:"swarm"},{Internal:false},{EnableIPv6:true},{EnableIPv4:false},
    {Attachable:true},{Ingress:true},{ConfigOnly:true},{Containers:{extra:{}}},
    {Options:{}},{Options:{[prefix+"gateway_mode_ipv4"]:"nat-unprotected"}},
    {Options:{[prefix+"gateway_mode_ipv4"]:"isolated",[prefix+"trusted_host_interfaces"]:"eth0"}},
    {Options:{[prefix+"gateway_mode_ipv4"]:"isolated",[prefix+"name"]:"docker0"}}
  ];
  for(const change of variants){
    const f=fixture();Object.assign(f.networks[0],change);
    assert.equal(readStartupBridges(targets,f.read).status,"BLOCKED");
  }
});
test("missing, non-bridge, duplicate-index or enslaved kernel interfaces block",()=>{
  for(const mutate of [
    (f:ReturnType<typeof fixture>)=>{f.links.shift();},
    (f:ReturnType<typeof fixture>)=>{f.links[0].linkinfo.info_kind="dummy";},
    (f:ReturnType<typeof fixture>)=>{f.links[1].ifindex=f.links[0].ifindex;},
    (f:ReturnType<typeof fixture>)=>{Object.assign(f.links[0],{master:"foreign"});},
    (f:ReturnType<typeof fixture>)=>{Object.assign(f.links[1],{master:f.links[0].ifname});}
  ]){
    const f=fixture();mutate(f);
    assert.equal(readStartupBridges(targets,f.read).status,"BLOCKED");
  }
});
test("inventory replacement, invalid selectors and unavailable inventory block",()=>{
  const f=fixture();
  let scans=0;
  const read:BridgeRead=(program,args)=>{
    if(program==="docker"&&++scans===5)return {...f.networks[0],Name:"replacement"};
    return f.read(program,args);
  };
  assert.equal(readStartupBridges(targets,read).status,"BLOCKED");
  assert.equal(readStartupBridges({...targets,proxyEgress:targets.appEgress},()=>{throw new Error("must not read");}).status,"BLOCKED");
  assert.equal(readStartupBridges(targets,()=>{throw new Error("unavailable");}).status,"BLOCKED");
});
