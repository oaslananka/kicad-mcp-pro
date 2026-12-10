import assert from "node:assert/strict";
import {test} from "node:test";
import {buildAppEgressPolicy,type AppEgressSelectors} from "../src/app-egress-policy.js";
import {prepareFirewallInstall,prepareFirewallRemoval} from "../src/app-egress-firewall-transaction.js";
import type {FirewallSnapshot} from "../src/app-egress-firewall-review.js";

const selectors:AppEgressSelectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",
  egressBridge:"kcp-out",uplink:"eno1",onLinkIpv4:["192.168.10.0/24"]};
const chain="KCP_REVIEW";
const plan=buildAppEgressPolicy(selectors);
function clean():FirewallSnapshot{
  return {backend:"iptables",chain,ipv4:{forward:[["-j","DOCKER-USER"]],
    dockerUser:[["-j","RETURN"]],input:[["-j","ACCEPT"]],owned:[]},
    ipv6:{forward:[["-j","DOCKER-USER"]],dockerUser:[],input:[]}};
}
function installed():FirewallSnapshot{
  const s=clean();
  s.ipv4.owned=plan.ipv4Egress.map(rule=>[...rule]);
  s.ipv4.dockerUser.unshift(...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]);
  s.ipv4.input.unshift(...plan.ipv4Input);
  s.ipv6.dockerUser.unshift(...plan.ipv6Forward);
  s.ipv6.input.unshift(...plan.ipv6Input);
  return s;
}
test("first install renders narrow per-family transactions, preserving unrelated rules",()=>{
  const r=prepareFirewallInstall(selectors,clean(),false);
  assert.equal(r.status,"INSTALL");
  if(r.status!=="INSTALL")return;
  assert.ok(r.ipv4.startsWith("*filter\n-N KCP_REVIEW\n"));
  assert.ok(r.ipv4.includes("-A KCP_REVIEW -j DROP\n"));
  assert.ok(r.ipv4.includes("-I DOCKER-USER 1 -i kcp-out -j KCP_REVIEW\n"));
  assert.ok(r.ipv6.includes("-I INPUT 1 -i kcp-in -j DROP\n"));
  for(const payload of [r.ipv4,r.ipv6]){
    assert.ok(payload.endsWith("COMMIT\n"));
    assert.ok(!payload.includes("-F "));
    assert.ok(!payload.includes("-P "));
    assert.ok(!payload.includes("-j ACCEPT"));
  }
});
test("exact existing policy is idempotent; partial policy and collisions block",()=>{
  assert.equal(prepareFirewallInstall(selectors,installed(),true).status,"ALREADY_INSTALLED");
  const empty=clean();
  assert.equal(prepareFirewallInstall(selectors,empty,true).status,"BLOCKED");
  const broken=installed();broken.ipv4.owned.pop();
  assert.equal(prepareFirewallInstall(selectors,broken,true).status,"BLOCKED");
  const conflict=clean();conflict.ipv6.input.push(["-i","kcp-out","-j","DROP"]);
  assert.equal(prepareFirewallInstall(selectors,conflict,false).status,"BLOCKED");
  const duplicate=installed();duplicate.ipv4.input.push([...plan.ipv4Input[0]]);
  assert.equal(prepareFirewallInstall(selectors,duplicate,true).status,"BLOCKED");
  assert.equal(prepareFirewallRemoval(selectors,duplicate,true,true).status,"BLOCKED");
  const wrongBackend=clean();wrongBackend.backend="nftables";
  assert.equal(prepareFirewallInstall(selectors,wrongBackend,false).status,"BLOCKED");
  const wrongChain=clean();wrongChain.chain="DOCKER-USER";
  assert.equal(prepareFirewallInstall(selectors,wrongChain,false).status,"BLOCKED");
  const missingDispatch=clean();missingDispatch.ipv6.forward=[];
  assert.equal(prepareFirewallInstall(selectors,missingDispatch,false).status,"BLOCKED");
  const inconsistent=clean();inconsistent.ipv4.owned=[["-j","DROP"]];
  assert.equal(prepareFirewallInstall(selectors,inconsistent,false).status,"BLOCKED");
  const unsafe=clean();unsafe.ipv4.forward.unshift(["-j","ACCEPT"]);
  assert.equal(prepareFirewallInstall(selectors,unsafe,false).status,"BLOCKED");
});
test("removal requires exact installed policy and explicit stopped workload",()=>{
  assert.equal(prepareFirewallRemoval(selectors,installed(),true,false).status,"BLOCKED");
  assert.equal(prepareFirewallRemoval(selectors,clean(),false,true).status,"BLOCKED");
  const r=prepareFirewallRemoval(selectors,installed(),true,true);
  assert.equal(r.status,"REMOVE");
  if(r.status!=="REMOVE")return;
  assert.ok(r.ipv4.includes("-D DOCKER-USER -i kcp-out -j KCP_REVIEW\n"));
  assert.ok(r.ipv4.includes("-F KCP_REVIEW\n-X KCP_REVIEW\n"));
  assert.ok(!r.ipv4.includes("-F DOCKER-USER"));
  assert.ok(!r.ipv6.includes("-F INPUT"));
});
