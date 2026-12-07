import assert from "node:assert/strict";
import {test} from "node:test";
import {parseFirewallInventory,readFirewallInventory} from "../src/app-egress-firewall-inventory.js";
import {prepareFirewallInstall} from "../src/app-egress-firewall-transaction.js";

const chain="KCP_REVIEW";
const selectors={ingressBridge:"kcp-in",databaseBridge:"kcp-db",egressBridge:"kcp-out",
  uplink:"eno1",onLinkIpv4:["192.168.10.0/24"]};
const clean=[
  "-P INPUT ACCEPT","-P FORWARD DROP","-P OUTPUT ACCEPT","-N DOCKER-USER","-N DOCKER-FORWARD",
  "-A FORWARD -j DOCKER-USER","-A FORWARD -j DOCKER-FORWARD",
  '-A INPUT -m comment --comment "unrelated rule" -j ACCEPT'
].join("\n")+"\n";
test("complete ordered listing preserves quoted tokens and supplies the actual planner",()=>{
  const {snapshot,ownedExists}=parseFirewallInventory("iptables",chain,clean,clean);
  assert.equal(ownedExists,false);
  assert.deepEqual(snapshot.ipv4.forward,[["-j","DOCKER-USER"],["-j","DOCKER-FORWARD"]]);
  assert.deepEqual(snapshot.ipv4.input,[["-m","comment","--comment","unrelated rule","-j","ACCEPT"]]);
  assert.deepEqual(snapshot.ipv4.owned,[]);
  assert.equal(prepareFirewallInstall(selectors,snapshot,ownedExists).status,"INSTALL");
});
test("declared empty owned chain is not treated as absent",()=>{
  const listing=clean.replace("-N DOCKER-USER","-N KCP_REVIEW\n-N DOCKER-USER");
  const {snapshot,ownedExists}=parseFirewallInventory("iptables",chain,listing,clean);
  assert.equal(ownedExists,true);
  assert.equal(prepareFirewallInstall(selectors,snapshot,ownedExists).status,"BLOCKED");
});
test("ordered owned rules and escaped comment survive parsing",()=>{
  const listing=clean.replace("-N DOCKER-USER","-N KCP_REVIEW\n-N DOCKER-USER")
    + '-A KCP_REVIEW -m comment --comment "a \\"quoted\\" value" -j DROP\n';
  const {snapshot}=parseFirewallInventory("iptables",chain,listing,clean);
  assert.deepEqual(snapshot.ipv4.owned,[["-m","comment","--comment",'a "quoted" value',"-j","DROP"]]);
});
test("incomplete, malformed, or foreign-reference listings fail closed",()=>{
  for(const listing of ["",clean.replace("-P OUTPUT ACCEPT\n",""),
    clean.replace("-N DOCKER-USER\n",""),clean+"-N DOCKER-USER\n",
    clean+"-A UNKNOWN -j DROP\n",clean+'-A INPUT -m comment --comment "unfinished\n',
    clean+"-X DOCKER-USER\n",clean+"-N\n",clean+"-N INPUT\n",clean+"-P DOCKER-USER ACCEPT\n",clean+"-A INPUT\n",clean+"-A DOCKER-FORWARD -j KCP_REVIEW\n",
    clean+"-A INPUT -m comment --comment "+ "a".repeat(9000)+" -j DROP\n",
    clean+"-A INPUT -j DROP\u0000\n"]){
    assert.throws(()=>parseFirewallInventory("iptables",chain,listing,clean));
  }
  assert.throws(()=>parseFirewallInventory("iptables",chain,clean,clean+"-N KCP_REVIEW\n"));
  assert.throws(()=>parseFirewallInventory("iptables",chain,clean,clean+"-A DOCKER-USER -j KCP_REVIEW\n"));
  assert.throws(()=>parseFirewallInventory("nftables",chain,clean,clean));
  assert.throws(()=>parseFirewallInventory("iptables","DOCKER-USER",clean,clean));
});
test("control-character and ASCII chain-name boundaries remain fail closed",()=>{
  for(const control of ["\u0000","\u001f","\u007f"]){
    const listing=clean+'-A INPUT -m comment --comment "a'+control+'b" -j DROP\n';
    assert.throws(()=>parseFirewallInventory("iptables",chain,listing,clean));
  }
  for(const name of ["échain","aé","-bad",".bad","a/b"]){
    assert.throws(()=>parseFirewallInventory("iptables",chain,clean+"-N "+name+"\n",clean));
  }
  const listing=clean+'-A INPUT -m comment --comment "ok 😀" -j ACCEPT\n-N _a.9-foo\n';
  const {snapshot}=parseFirewallInventory("iptables",chain,listing,clean);
  assert.deepEqual(snapshot.ipv4.input.at(-1),["-m","comment","--comment","ok 😀","-j","ACCEPT"]);
});
test("collector uses local Docker backend and fixed read-only filter commands",()=>{
  const calls:string[][]=[];
  const read=(program:string,args:string[])=>{
    calls.push([program,...args]);
    return program==="/usr/bin/docker"?'{"Driver":"iptables"}':clean;
  };
  assert.equal(readFirewallInventory(chain,read).ownedExists,false);
  assert.deepEqual(calls,[
    ["/usr/bin/docker","--host","unix:///var/run/docker.sock","info","--format","{{json .FirewallBackend}}"],
    ["/usr/sbin/iptables","-t","filter","-S"],
    ["/usr/sbin/ip6tables","-t","filter","-S"]
  ]);
  assert.throws(()=>readFirewallInventory(chain,()=> '{"Driver":"nftables"}'));
  assert.throws(()=>readFirewallInventory(chain,()=> {throw new Error("permission denied");}));
});
