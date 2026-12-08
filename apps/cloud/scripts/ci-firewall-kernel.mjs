// Disposable Linux network namespace only. No Docker daemon, credentials,
// real workload starts, or production configuration. The synthetic preflight
// isolates the real filter transaction and lock from host inventory.
import assert from "node:assert/strict";
import {readlinkSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {prepareCoordinatedHostFirewall} from "../dist/app-egress-host-startup.js";
import {parseFirewallInventory} from "../dist/app-egress-firewall-inventory.js";
import {buildAppEgressPolicy} from "../dist/app-egress-policy.js";
import {reviewAppEgressFirewall} from "../dist/app-egress-firewall-review.js";

assert.notEqual(readlinkSync("/proc/self/ns/net"),readlinkSync("/proc/1/ns/net"),
  "Refusing to touch the runner's main network namespace");
const links=JSON.parse(execFileSync("/usr/sbin/ip",["-j","link","show"],{encoding:"utf8"}));
assert.deepEqual(links.map(link=>link.ifname),["lo"],"Expected fresh network namespace");
const options={encoding:"utf8",timeout:5000,stdio:["ignore","pipe","pipe"]};
execFileSync("/usr/sbin/iptables",["-N","DOCKER-USER"],options);
execFileSync("/usr/sbin/ip6tables",["-N","DOCKER-USER"],options);
execFileSync("/usr/sbin/iptables",["-I","FORWARD","1","-j","DOCKER-USER"],options);
execFileSync("/usr/sbin/ip6tables",["-I","FORWARD","1","-j","DOCKER-USER"],options);
execFileSync("/usr/sbin/iptables",["-N","KCP_FIXTURE_OTHER"],options);
execFileSync("/usr/sbin/iptables",["-A","KCP_FIXTURE_OTHER","-j","RETURN"],options);
const targets={app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64),networks:{
  ingress:{id:"1".repeat(64),name:"ingress"},database:{id:"2".repeat(64),name:"db"},
  appEgress:{id:"3".repeat(64),name:"app-out"},proxyEgress:{id:"4".repeat(64),name:"proxy-out"}
}};
const selectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",egressBridge:"kcp-out",
  uplink:"eth0",onLinkIpv4:["192.0.2.0/24"]};
const chain="KCP_REVIEW";
const ipv4=()=>execFileSync("/usr/sbin/iptables",["-t","filter","-S"],options);
const ipv6=()=>execFileSync("/usr/sbin/ip6tables",["-t","filter","-S"],options);
const io={
  preflight:()=>({status:"PRECONDITIONS_OBSERVED",selectors}),
  inventory:()=>parseFirewallInventory("iptables",chain,ipv4(),ipv6())
};
assert.deepEqual(prepareCoordinatedHostFirewall(targets,chain,io),{status:"POLICY_VERIFIED"});
const installed=io.inventory();
assert.equal(installed.ownedExists,true);
assert.equal(reviewAppEgressFirewall(buildAppEgressPolicy(selectors),installed.snapshot).verdict,
  "REVIEW_PREREQUISITES_MET");
const before=[ipv4(),ipv6()];
assert.match(before[0],/^-A KCP_FIXTURE_OTHER -j RETURN$/m);
assert.deepEqual(prepareCoordinatedHostFirewall(targets,chain,io),{status:"POLICY_VERIFIED"});
assert.deepEqual([ipv4(),ipv6()],before,"Repeated preparation must not change rules");
const blocked={...io,preflight:()=>({status:"BLOCKED",stage:"hardening"})};
assert.equal(prepareCoordinatedHostFirewall(targets,chain,blocked).status,"BLOCKED");
assert.deepEqual([ipv4(),ipv6()],before);
console.log("PASS: actual dual-family kernel restore, exact review, unrelated chain preserved, repeat and blocked preflight unchanged");
