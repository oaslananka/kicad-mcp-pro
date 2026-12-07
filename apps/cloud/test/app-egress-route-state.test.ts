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
