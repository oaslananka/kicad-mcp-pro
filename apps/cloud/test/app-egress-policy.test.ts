import assert from "node:assert/strict";
import {test} from "node:test";
import {buildAppEgressPolicy,type AppEgressSelectors} from "../src/app-egress-policy.js";

function fixture():AppEgressSelectors{
  return {ingressBridge:"kcp-in",databaseBridge:"kcp-db",egressBridge:"kcp-out",
    uplink:"eno1",onLinkIpv4:["203.0.113.0/24","192.168.10.0/24","11.22.33.0/24"]};
}
test("explicit app egress review permits only TCP HTTPS on approved uplink after destination denials",()=>{
  const plan=buildAppEgressPolicy(fixture());
  assert.equal(plan.mode,"review-only");
  const allowed=["-o","eno1","-p","tcp","-m","tcp","--dport","443","-m","conntrack",
    "--ctstate","NEW,ESTABLISHED","-j","RETURN"];
  assert.deepEqual(plan.ipv4Egress.slice(-2),[allowed,["-j","DROP"]]);
  for(const range of ["0.0.0.0/8","10.0.0.0/8","100.64.0.0/10","127.0.0.0/8",
    "169.254.0.0/16","172.16.0.0/12","192.0.0.0/24","192.0.2.0/24",
    "192.88.99.0/24","192.168.0.0/16","198.18.0.0/15","198.51.100.0/24","203.0.113.0/24",
    "224.0.0.0/3","192.168.10.0/24","11.22.33.0/24"]){
    assert.ok(plan.ipv4Egress.some(rule=>rule.join(" ")==="-d "+range+" -j DROP"),range);
  }
  assert.equal(plan.ipv4Egress.filter(rule=>rule.includes("RETURN")).length,1);
  assert.ok(plan.ipv4Egress.every(rule=>!rule.includes("ACCEPT")));
  assert.equal(new Set(plan.ipv4Egress.map(rule=>rule.join(" "))).size,plan.ipv4Egress.length);
  assert.deepEqual(plan.ipv4Input,["kcp-in","kcp-db","kcp-out"].map(name=>["-i",name,"-j","DROP"]));
  assert.deepEqual(plan.ipv6Input,plan.ipv4Input);
  assert.deepEqual(plan.ipv6Forward,["kcp-in","kcp-db","kcp-out"].flatMap(name=>
    [["-i",name,"-j","DROP"],["-o",name,"-j","DROP"]]));
  assert.deepEqual(plan.ipv4ForwardSelector,["-i","kcp-out"]);
  assert.deepEqual(plan.ipv4InternalForward,["kcp-in","kcp-db"].map(name=>
    ["-i",name,"!","-o",name,"-j","DROP"]));
});
test("plan is deterministic regardless of duplicate or reordered on-link ranges",()=>{
  const one=fixture(),two=fixture();
  two.onLinkIpv4.reverse();two.onLinkIpv4.push("203.0.113.0/24");
  assert.deepEqual(buildAppEgressPolicy(one),buildAppEgressPolicy(two));
});
test("reject wildcard, shared or malformed interfaces and incomplete on-link inventory",()=>{
  for(const delta of [
    {egressBridge:""},{egressBridge:"kcp+"},{egressBridge:"-eth0"},
    {egressBridge:"kcp db"},{egressBridge:"x".repeat(16)},{egressBridge:"kcp-in"},
    {uplink:"kcp-out"},{uplink:"lo"},{onLinkIpv4:[]},
    {onLinkIpv4:["0.0.0.0/0"]},{onLinkIpv4:["192.168.10.1/24"]},
    {onLinkIpv4:["2001:db8::/32"]},{onLinkIpv4:["192.168.10.0/33"]},
    {onLinkIpv4:["192.168.010.0/24"]},{onLinkIpv4:["192.168.10.0/024"]},
    {onLinkIpv4:["192.168.10.0/24; invalid"]}
  ]){
    assert.throws(()=>buildAppEgressPolicy({...fixture(),...delta}));
  }
});
