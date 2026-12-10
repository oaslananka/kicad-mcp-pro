/**
 * Startup policy sequencing, NOT a privileged executor or startup permission.
 * The trusted host adapter must hold an exclusive deployment lease throughout,
 * establish stopped workload and disabled automatic restart from live state,
 * independently resolve selectors, and use bounded, fixed restore operations.
 * Never construct this port from application/request input.
 */
import {isDeepStrictEqual} from "node:util";
import {buildAppEgressPolicy,type AppEgressSelectors} from "./app-egress-policy.js";
import {prepareFirewallInstall} from "./app-egress-firewall-transaction.js";
import type {FirewallSnapshot} from "./app-egress-firewall-review.js";

type Family="ipv4"|"ipv6";
type Observation={
  selectors:AppEgressSelectors;snapshot:FirewallSnapshot;
  ownedExists:boolean;stopped:boolean;restartDisabled:boolean;
};
export type StartupFirewallPort={
  observe:()=>Observation;
  testRestore:(family:Family,payload:string)=>void;
  commitRestore:(family:Family,payload:string)=>void;
};
type Stage="inventory"|"plan"|"dry-run"|"pre-commit"|"ipv4"|"ipv6"|"verification";
type Result={status:"POLICY_VERIFIED"}|{status:"BLOCKED";stage:Stage};

function expectedAfterIpv4(before:Observation):Observation{
  const next=structuredClone(before);
  const plan=buildAppEgressPolicy(next.selectors);
  const {ipv4,chain}=next.snapshot;
  ipv4.owned=plan.ipv4Egress;
  ipv4.dockerUser.unshift(...plan.ipv4InternalForward,[...plan.ipv4ForwardSelector,"-j",chain]);
  ipv4.input.unshift(...plan.ipv4Input);
  next.ownedExists=true;
  return next;
}
function expectedAfterIpv6(before:Observation):Observation{
  const next=structuredClone(before);
  const plan=buildAppEgressPolicy(next.selectors);
  next.snapshot.ipv6.dockerUser.unshift(...plan.ipv6Forward);
  next.snapshot.ipv6.input.unshift(...plan.ipv6Input);
  return next;
}
function observeStopped(port:StartupFirewallPort):Observation{
  const state=structuredClone(port.observe());
  if(!state.stopped||!state.restartDisabled)throw new Error("WORKLOAD_NOT_STOPPED");
  return state;
}
function requireExact(port:StartupFirewallPort,expected:Observation):void{
  if(!isDeepStrictEqual(observeStopped(port),expected))throw new Error("FIREWALL_STATE_CHANGED");
}
export function prepareStartupFirewall(port:StartupFirewallPort):Result{
  let stage:Stage="inventory";
  try{
    const before=observeStopped(port);
    stage="plan";
    const transaction=prepareFirewallInstall(before.selectors,before.snapshot,before.ownedExists);
    if(transaction.status==="BLOCKED"||transaction.status==="REMOVE")return {status:"BLOCKED",stage};
    if(transaction.status==="ALREADY_INSTALLED"){
      requireExact(port,before);
      return {status:"POLICY_VERIFIED"};
    }
    const afterIpv4=expectedAfterIpv4(before);
    const afterBoth=expectedAfterIpv6(afterIpv4);
    stage="dry-run";
    port.testRestore("ipv4",transaction.ipv4);
    port.testRestore("ipv6",transaction.ipv6);
    stage="pre-commit";
    requireExact(port,before);
    stage="ipv4";
    port.commitRestore("ipv4",transaction.ipv4);
    requireExact(port,afterIpv4);
    stage="ipv6";
    port.commitRestore("ipv6",transaction.ipv6);
    stage="verification";
    requireExact(port,afterBoth);
    return {status:"POLICY_VERIFIED"};
  }catch{
    // Do not remove partial protection or retry against a stale observation.
    // The host adapter must keep the workload stopped and reconcile failures.
    return {status:"BLOCKED",stage};
  }
}
