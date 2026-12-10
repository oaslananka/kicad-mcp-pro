import assert from "node:assert/strict";
import {test} from "node:test";
import {buildAppEgressPolicy} from "../src/app-egress-policy.js";
import {reviewAppEgressFirewall,type FirewallSnapshot} from "../src/app-egress-firewall-review.js";

const plan=buildAppEgressPolicy({ingressBridge:"kcp-in",databaseBridge:"kcp-db",
  egressBridge:"kcp-out",uplink:"eno1",onLinkIpv4:["192.168.10.0/24"]});
const chain="KCP_REVIEW";
function fixture():FirewallSnapshot{
  return {
    backend:"iptables",chain,
    ipv4:{
      forward:[["-j","DOCKER-USER"],["-j","DOCKER-FORWARD"]],
      dockerUser:[...plan.ipv4InternalForward,["-i","kcp-out","-j",chain],["-j","RETURN"]],
      input:[...plan.ipv4Input,["-j","ACCEPT"]],
      owned:plan.ipv4Egress.map(rule=>[...rule])
    },
    ipv6:{
      forward:[["-j","DOCKER-USER"],["-j","DOCKER-FORWARD"]],
      dockerUser:plan.ipv6Forward.map(rule=>[...rule]),
      input:plan.ipv6Input.map(rule=>[...rule])
    }
  };
}
test("ordered exact owned policy and unconditional Docker dispatch are reviewable",()=>{
  assert.deepEqual(reviewAppEgressFirewall(plan,fixture()),
    {verdict:"REVIEW_PREREQUISITES_MET",findings:[]});
});
const cases:Array<[string,(x:FirewallSnapshot)=>void]>=[
  ["FIREWALL_BACKEND_UNSUPPORTED",x=>{x.backend="nftables";}],
  ["INVALID_OWNED_CHAIN",x=>{x.chain="DOCKER-USER";}],
  ["IPV4_FORWARD_DISPATCH_UNSAFE",x=>{x.ipv4.forward.unshift(["-j","ACCEPT"]);}],
  ["IPV6_FORWARD_DISPATCH_UNSAFE",x=>{x.ipv6.forward=[];}],
  ["IPV4_OWNED_POLICY_DRIFT",x=>{x.ipv4.owned.pop();}],
  ["IPV4_OWNED_POLICY_DRIFT",x=>{x.ipv4.owned.unshift(["-j","ACCEPT"]);}],
  ["IPV4_OWNED_POLICY_DRIFT",x=>{x.ipv4.owned.reverse();}],
  ["IPV4_OWNED_POLICY_DRIFT",x=>{x.ipv4.owned.splice(-2,1,["-j","RETURN"]);}],
  ["IPV4_DOCKER_USER_HOOKS_DRIFT",x=>{x.ipv4.dockerUser.shift();}],
  ["IPV4_DOCKER_USER_HOOKS_DRIFT",x=>{x.ipv4.dockerUser.unshift(["-j","RETURN"]);}],
  ["IPV4_INPUT_HOOKS_DRIFT",x=>{x.ipv4.input.reverse();}],
  ["IPV6_DOCKER_USER_HOOKS_DRIFT",x=>{x.ipv6.dockerUser.pop();}],
  ["IPV6_INPUT_HOOKS_DRIFT",x=>{x.ipv6.input.unshift(["-j","ACCEPT"]);}]
];
for(const [expected,mutate] of cases){
  test("review blocks "+expected,()=>{
    const snapshot=fixture();mutate(snapshot);
    const result=reviewAppEgressFirewall(plan,snapshot);
    assert.equal(result.verdict,"BLOCKED");
    assert.ok(result.findings.includes(expected));
  });
}

test("previous firewall inventory cannot approve a changed uplink or local route",()=>{
  const snapshot=fixture();
  const selectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",egressBridge:"kcp-out",
    uplink:"eno2",onLinkIpv4:["192.168.10.0/24"]};
  assert.equal(reviewAppEgressFirewall(buildAppEgressPolicy(selectors),snapshot).verdict,"BLOCKED");
  selectors.uplink="eno1";
  selectors.onLinkIpv4.push("192.168.11.0/24");
  assert.equal(reviewAppEgressFirewall(buildAppEgressPolicy(selectors),snapshot).verdict,"BLOCKED");
});
