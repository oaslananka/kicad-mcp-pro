/** Review-only ordered filter inventory. No rule installation or release approval. */
import type {buildAppEgressPolicy} from "./app-egress-policy.js";

type Rules=string[][];
type FilterSnapshot={forward:Rules;dockerUser:Rules;input:Rules};
export type FirewallSnapshot={
  backend:string;
  chain:string;
  ipv4:FilterSnapshot & {owned:Rules};
  ipv6:FilterSnapshot;
};
type AppEgressPlan=ReturnType<typeof buildAppEgressPolicy>;
type ReviewReport={verdict:"BLOCKED"|"REVIEW_PREREQUISITES_MET";findings:string[]};

function sameRule(actual:string[]|undefined,expected:string[]):boolean{
  return actual!==undefined&&actual.length===expected.length&&
    actual.every((value,index)=>value===expected.at(index));
}
function prefix(actual:Rules,expected:Rules):boolean{
  return actual.length>=expected.length&&
    expected.every((rule,index)=>sameRule(actual.at(index),rule));
}
function sameRules(actual:Rules,expected:Rules):boolean{
  return actual.length===expected.length&&prefix(actual,expected);
}
export function validOwnedChain(chain:string):boolean{
  const allowed="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_";
  return chain.startsWith("KCP_")&&chain.length>4&&chain.length<=28&&
    [...chain].every(char=>allowed.includes(char));
}
export function reviewAppEgressFirewall(plan:AppEgressPlan,snapshot:FirewallSnapshot):ReviewReport{
  if(snapshot.backend!=="iptables")
    return {verdict:"BLOCKED",findings:["FIREWALL_BACKEND_UNSUPPORTED"]};
  if(!validOwnedChain(snapshot.chain))
    return {verdict:"BLOCKED",findings:["INVALID_OWNED_CHAIN"]};
  const findings:string[]=[];
  const {ipv4,ipv6,chain}=snapshot;
  if(!prefix(ipv4.forward,[["-j","DOCKER-USER"]]))findings.push("IPV4_FORWARD_DISPATCH_UNSAFE");
  if(!prefix(ipv6.forward,[["-j","DOCKER-USER"]]))findings.push("IPV6_FORWARD_DISPATCH_UNSAFE");
  if(!sameRules(ipv4.owned,plan.ipv4Egress))findings.push("IPV4_OWNED_POLICY_DRIFT");
  if(!prefix(ipv4.dockerUser,[...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]]))
    findings.push("IPV4_DOCKER_USER_HOOKS_DRIFT");
  if(!prefix(ipv4.input,plan.ipv4Input))findings.push("IPV4_INPUT_HOOKS_DRIFT");
  if(!prefix(ipv6.dockerUser,plan.ipv6Forward))findings.push("IPV6_DOCKER_USER_HOOKS_DRIFT");
  if(!prefix(ipv6.input,plan.ipv6Input))findings.push("IPV6_INPUT_HOOKS_DRIFT");
  return {verdict:findings.length?"BLOCKED":"REVIEW_PREREQUISITES_MET",findings};
}
