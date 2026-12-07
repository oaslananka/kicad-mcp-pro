import assert from "node:assert/strict";
import {test} from "node:test";
import {reviewStartupRoutes,readStartupRoutes,type RouteInventory} from "../src/app-egress-route-state.js";

function fixture():RouteInventory{
  return {
    rules:[{priority:0,src:"all",table:"local"},
      {priority:32766,src:"all",table:"main"},
      {priority:32767,src:"all",table:"default"}],
    routes:[{dst:"default",dev:"eth0",gateway:"192.0.2.1",flags:[]},
      {dst:"192.0.2.0/24",dev:"eth0",scope:"link",flags:[]},
      {dst:"198.51.100.0/24",dev:"eth0",gateway:"192.0.2.2",flags:[]},
      {dst:"203.0.113.1",dev:"eth0",scope:"host",table:"local",type:"local",flags:[]}],
    links:[{ifname:"eth0",link_type:"ether",flags:["UP","LOWER_UP"]}]
  };
}
const bridges=["kcp-in","kcp-db","kcp-out","kcp-proxy"];
test("one ordinary uplink and every explicit destination are observed conservatively",()=>{
  assert.deepEqual(reviewStartupRoutes(fixture(),bridges),
    {status:"ROUTES_VERIFIED",uplink:"eth0",onLinkIpv4:["192.0.2.0/24","198.51.100.0/24","203.0.113.1/32"]});
});
test("nonstandard routing rules are rejected even if default route looks safe",()=>{
  for(const change of [
    (x:RouteInventory)=>{x.rules.splice(1,0,{priority:100,src:"all",table:"52"});},
    (x:RouteInventory)=>{x.rules[1]={priority:32766,src:"all",table:"main",fwmark:"0x1"};},
    (x:RouteInventory)=>{x.rules.pop();}
  ]){
    const x=fixture();change(x);
    assert.deepEqual(reviewStartupRoutes(x,bridges),{status:"BLOCKED",reason:"POLICY_ROUTING"});
  }
});
test("unknown tables, multipath, missing gateway or multiple defaults block",()=>{
  for(const change of [
    (x:RouteInventory)=>{x.routes.push({dst:"default",dev:"eth1",gateway:"192.0.2.1",flags:[]});},
    (x:RouteInventory)=>{Object.assign(x.routes[0],{nexthops:[]});},
    (x:RouteInventory)=>{delete x.routes[0].gateway;},
    (x:RouteInventory)=>{Object.assign(x.routes[1],{table:"52"});},
    (x:RouteInventory)=>{Object.assign(x.routes[1],{dst:"192.0.2.1/24"});},
    (x:RouteInventory)=>{Object.assign(x.routes[1],{dst:"0.0.0.0/0"});},
    (x:RouteInventory)=>{Object.assign(x.routes[1],{flags:["onlink"]});}
  ]){
    const x=fixture();change(x);
    assert.equal(reviewStartupRoutes(x,bridges).status,"BLOCKED");
  }
});
test("bridge, tunnel, enslaved or down uplink blocks",()=>{
  for(const change of [
    (x:RouteInventory)=>{x.links[0].ifname="kcp-out";x.routes[0].dev="kcp-out";},
    (x:RouteInventory)=>{Object.assign(x.links[0],{linkinfo:{info_kind:"tun"}});},
    (x:RouteInventory)=>{Object.assign(x.links[0],{master:"other"});},
    (x:RouteInventory)=>{x.links[0].flags=[];}
  ]){
    const x=fixture();change(x);
    assert.equal(reviewStartupRoutes(x,bridges).status,"BLOCKED");
  }
});
test("read-only route and rule changes between observations block",()=>{
  const f=fixture();
  let rules=0;
  assert.equal(readStartupRoutes(bridges,args=>{
    if(args.includes("rule")){
      if(++rules===2)return [];
      return f.rules;
    }
    return args.includes("route")?f.routes:f.links;
  }).status,"BLOCKED");
  assert.equal(readStartupRoutes(bridges,()=>{throw new Error("unavailable");}).status,"BLOCKED");
});

test("bare IPv4 destinations and explicit host prefixes agree; malformed prefixes block",()=>{
  for(const dst of ["203.0.113.1","203.0.113.1/32"]){
    const f=fixture();
    f.routes[3].dst=dst;
    assert.deepEqual(reviewStartupRoutes(f,bridges),
      {status:"ROUTES_VERIFIED",uplink:"eth0",onLinkIpv4:["192.0.2.0/24","198.51.100.0/24","203.0.113.1/32"]});
  }
  for(const dst of ["203.0.113.1/","203.0.113.1/032","203.0.113.1/32/1","203.0.113.1/33","203.0.113.1/24"]){
    const f=fixture();
    f.routes[3].dst=dst;
    assert.deepEqual(reviewStartupRoutes(f,bridges),{status:"BLOCKED",reason:"ROUTE_INVENTORY"});
  }
});
test("untrusted non-object route entries are rejected before route selection",()=>{
  for(const entry of [null,false,42,"default",[],{}]){
    const f=fixture();
    assert.deepEqual(readStartupRoutes(bridges,args=>{
      if(args.includes("rule"))return f.rules;
      return args.includes("route")?[...f.routes,entry]:f.links;
    }),{status:"BLOCKED",reason:"ROUTE_INVENTORY"});
  }
});

function overlayFixture():RouteInventory{
  const f=fixture();
  f.rules.splice(1,0,
    {priority:5210,src:"all",fwmark:"0x80000",fwmask:"0xff0000",table:"main"},
    {priority:5230,src:"all",fwmark:"0x80000",fwmask:"0xff0000",table:"default"},
    {priority:5250,src:"all",fwmark:"0x80000",fwmask:"0xff0000",action:"unreachable"},
    {priority:5270,src:"all",table:"52"});
  f.routes.push({dst:"100.64.1.2",dev:"tailscale0",table:"52",flags:[]});
  f.links.push({ifname:"tailscale0",link_type:"none",linkinfo:{info_kind:"tun"},flags:["UP","LOWER_UP"]});
  return f;
}
test("exact peer-only Tailscale routing remains isolated from ordinary HTTPS uplink",()=>{
  const f=overlayFixture();
  assert.deepEqual(reviewStartupRoutes(f,bridges),{
    status:"ROUTES_VERIFIED",uplink:"eth0",onLinkIpv4:[
      "100.64.1.2/32","192.0.2.0/24","198.51.100.0/24","203.0.113.1/32"]
  });
});
test("overlay exit routes, subnet routes, different rules and mismatched tunnel identity block",()=>{
  for(const change of [
    (f:RouteInventory)=>{f.routes.push({dst:"default",dev:"tailscale0",table:"52",flags:[]});},
    (f:RouteInventory)=>{f.routes[4].dst="0.0.0.0/1";},
    (f:RouteInventory)=>{f.routes[4].dst="192.168.1.0/24";},
    (f:RouteInventory)=>{f.routes[4].dst="100.64.1.0/24";},
    (f:RouteInventory)=>{f.routes[4].dev="eth0";},
    (f:RouteInventory)=>{f.routes[4].gateway="100.64.1.3";},
    (f:RouteInventory)=>{f.rules[3]={priority:5250,src:"all",table:"52"};},
    (f:RouteInventory)=>{f.links[1].linkinfo={info_kind:"bridge"};},
    (f:RouteInventory)=>{f.links[1].master="other";},
    (f:RouteInventory)=>{f.links[1].flags=[];}
  ]){
    const f=overlayFixture();change(f);
    assert.equal(reviewStartupRoutes(f,bridges).status,"BLOCKED");
  }
});
test("inactive explicit link routes are denied too, never an inactive default",()=>{
  const f=overlayFixture();
  f.routes.push({dst:"172.30.0.0/24",dev:"kcp-out",scope:"link",flags:["linkdown"]});
  const result=reviewStartupRoutes(f,bridges);
  assert.equal(result.status,"ROUTES_VERIFIED");
  if(result.status==="ROUTES_VERIFIED")assert.ok(result.onLinkIpv4.includes("172.30.0.0/24"));
  f.routes[0].flags=["linkdown"];
  assert.equal(reviewStartupRoutes(f,bridges).status,"BLOCKED");
});

test("only the bridge garbage-collection countdown is ignored during drift comparison",()=>{
  for(const changeConfig of [false,true]){
    const f=overlayFixture();
    let count=0;
    const result=readStartupRoutes(bridges,args=>{
      if(args.includes("rule"))return f.rules;
      if(args.includes("route"))return f.routes;
      count++;
      return [...f.links,{ifname:"kcp-out",link_type:"ether",flags:["UP"],
        linkinfo:{info_kind:"bridge",info_data:{gc_timer:count,vlan_filtering:changeConfig?count:0}}}];
    });
    assert.equal(result.status,changeConfig?"BLOCKED":"ROUTES_VERIFIED");
  }
});
