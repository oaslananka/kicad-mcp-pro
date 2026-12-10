/** Review-only transactions. No host execution and no cross-family atomicity. */
import {buildAppEgressPolicy,type AppEgressSelectors} from "./app-egress-policy.js";
import {reviewAppEgressFirewall,validOwnedChain,type FirewallSnapshot} from "./app-egress-firewall-review.js";

type Rules=string[][];
type Plan=ReturnType<typeof buildAppEgressPolicy>;
type Blocked={status:"BLOCKED";reason:string};
type Transaction={status:"INSTALL"|"REMOVE";ipv4:string;ipv6:string};
type InstallResult=Blocked|Transaction|{status:"ALREADY_INSTALLED"};

function blocked(reason:string):Blocked{return {status:"BLOCKED",reason};}
function dispatchFirst(rules:Rules):boolean{
  const first=rules.at(0);
  return first?.length===2&&first.at(0)==="-j"&&first.at(1)==="DOCKER-USER";
}
function hooks(plan:Plan,chain:string){
  return {ipv4:[...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]],
    ipv6:plan.ipv6Forward};
}
function relatedRules(rules:Rules,selectors:AppEgressSelectors,chain:string):boolean{
  const names=new Set([selectors.ingressBridge,selectors.databaseBridge,selectors.egressBridge,chain]);
  return rules.some(rule=>rule.some(token=>names.has(token)));
}
function hasConflicts(selectors:AppEgressSelectors,snapshot:FirewallSnapshot,plan:Plan,installed:boolean):boolean{
  const groups=hooks(plan,snapshot.chain);
  const offset=(rules:Rules,expected:Rules)=>installed?rules.slice(expected.length):rules;
  const {ipv4,ipv6,chain}=snapshot;
  return [
    ipv4.forward,ipv6.forward,
    offset(ipv4.dockerUser,groups.ipv4),offset(ipv4.input,plan.ipv4Input),
    offset(ipv6.dockerUser,groups.ipv6),offset(ipv6.input,plan.ipv6Input)
  ].some(rules=>relatedRules(rules,selectors,chain));
}
function render(lines:string[]):string{
  return ["*filter",...lines,"COMMIT",""].join("\n");
}
function append(chain:string,rules:Rules):string[]{
  return rules.map(rule=>"-A "+chain+" "+rule.join(" "));
}
function prepend(chain:string,rules:Rules):string[]{
  return [...rules].reverse().map(rule=>"-I "+chain+" 1 "+rule.join(" "));
}
function remove(chain:string,rules:Rules):string[]{
  return rules.map(rule=>"-D "+chain+" "+rule.join(" "));
}
export function prepareFirewallInstall(selectors:AppEgressSelectors,snapshot:FirewallSnapshot,ownedExists:boolean):InstallResult{
  const plan=buildAppEgressPolicy(selectors);
  const {chain,ipv4,ipv6}=snapshot;
  if(snapshot.backend!=="iptables"||!validOwnedChain(chain)||
     !dispatchFirst(ipv4.forward)||!dispatchFirst(ipv6.forward))
    return blocked("UNSAFE_FIREWALL_INVENTORY");
  if(ownedExists){
    if(reviewAppEgressFirewall(plan,snapshot).verdict!=="REVIEW_PREREQUISITES_MET"||
       hasConflicts(selectors,snapshot,plan,true))return blocked("EXISTING_POLICY_REQUIRES_REVIEW");
    return {status:"ALREADY_INSTALLED"};
  }
  if(ipv4.owned.length||hasConflicts(selectors,snapshot,plan,false))
    return blocked("CONFLICTING_POLICY");
  const groups=hooks(plan,chain);
  return {status:"INSTALL",
    ipv4:render(["-N "+chain,...append(chain,plan.ipv4Egress),
      ...prepend("DOCKER-USER",groups.ipv4),...prepend("INPUT",plan.ipv4Input)]),
    ipv6:render([...prepend("DOCKER-USER",groups.ipv6),...prepend("INPUT",plan.ipv6Input)])};
}
export function prepareFirewallRemoval(selectors:AppEgressSelectors,snapshot:FirewallSnapshot,ownedExists:boolean,workloadStopped:boolean):Blocked|Transaction{
  const plan=buildAppEgressPolicy(selectors);
  if(!workloadStopped||!ownedExists||
     reviewAppEgressFirewall(plan,snapshot).verdict!=="REVIEW_PREREQUISITES_MET"||
     hasConflicts(selectors,snapshot,plan,true))return blocked("REMOVAL_REQUIRES_STOPPED_EXACT_POLICY");
  const {chain}=snapshot;
  const groups=hooks(plan,chain);
  return {status:"REMOVE",
    ipv4:render([...remove("DOCKER-USER",groups.ipv4),...remove("INPUT",plan.ipv4Input),
      "-F "+chain,"-X "+chain]),
    ipv6:render([...remove("DOCKER-USER",groups.ipv6),...remove("INPUT",plan.ipv6Input)])};
}
