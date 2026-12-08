/** Host-local, read-only composition of the pre-start observations.
 * Select targets independently in a trusted deployment controller.
 * PRECONDITIONS_OBSERVED is NOT authorization to start, a proof of
 * exclusive ownership, complete runtime attestation, firewall enforcement or edge trust.
 */
import {isDeepStrictEqual} from "node:util";
import {readStartupHardening} from "./app-egress-hardening.js";
import {readStartupWorkloadState} from "./app-egress-workload-state.js";
import {readStartupMembership,type StartupNetwork} from "./app-egress-startup-membership.js";
import {readStartupBridges,type BridgeTargets} from "./app-egress-bridge-state.js";
import {readStartupRoutes} from "./app-egress-route-state.js";
import {buildAppEgressPolicy,type AppEgressSelectors} from "./app-egress-policy.js";

export type PreflightTargets={app:string;proxy:string;database:string;networks:BridgeTargets};
export type PreflightReaders={
  workload:typeof readStartupWorkloadState;
  hardening:typeof readStartupHardening;
  membership:typeof readStartupMembership;
  bridges:typeof readStartupBridges;
  routes:typeof readStartupRoutes;
};
type RouteBlocked=Extract<ReturnType<typeof readStartupRoutes>,{status:"BLOCKED"}>;
type Blocked={status:"BLOCKED";stage:"targets"|"workload"|"hardening"|"membership"|"bridges"|"drift"|"inventory"}|
  {status:"BLOCKED";stage:"routes";reason:RouteBlocked["reason"]};
type Result={status:"PRECONDITIONS_OBSERVED";selectors:AppEgressSelectors}|Blocked;
type Observation=(Extract<Result,{status:"PRECONDITIONS_OBSERVED"}>&{proxyEgressBridge:string})|Blocked;
const localReaders:PreflightReaders={
  workload:readStartupWorkloadState,hardening:readStartupHardening,membership:readStartupMembership,
  bridges:readStartupBridges,routes:readStartupRoutes
};
function validId(id:string):boolean{return /^[a-f0-9]{64}$/.test(id);}
function validTargets(targets:PreflightTargets):boolean{
  const {app,proxy,database,networks}=targets;
  const ids=[app,proxy,database];
  const refs=Object.values(networks);
  return ids.every(validId)&&new Set(ids).size===3&&refs.length===4&&
    new Set(refs.map(n=>n.id)).size===4&&new Set(refs.map(n=>n.name)).size===4&&
    refs.every(n=>validId(n.id)&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(n.name));
}
/** The independently selected four network IDs and their expected members.
 * Both stopped and running inventory checks must use this same contract. */
export function startupMembershipTargets({app,proxy,database,networks}:PreflightTargets):StartupNetwork[]{
  return [
    {...networks.ingress,members:[app,proxy]},
    {...networks.database,members:[app,database]},
    {...networks.appEgress,members:[app]},
    {...networks.proxyEgress,members:[proxy]}
  ];
}
function observe(targets:PreflightTargets,read:PreflightReaders):Observation{
  const {app,proxy,database,networks}=targets;
  const state=read.workload([app,proxy,database]);
  if(!state.stopped||!state.restartDisabled)return {status:"BLOCKED",stage:"workload"};
  if(read.hardening({app,proxy,database}).status!=="HARDENING_VERIFIED")return {status:"BLOCKED",stage:"hardening"};
  const membership=startupMembershipTargets(targets);
  if(read.membership(membership).status!=="MEMBERSHIP_VERIFIED")return {status:"BLOCKED",stage:"membership"};
  const result=read.bridges(networks);
  if(result.status!=="BRIDGES_VERIFIED")return {status:"BLOCKED",stage:"bridges"};
  const {ingress,database:db,appEgress,proxyEgress}=result.bridges;
  const routes=read.routes([ingress,db,appEgress,proxyEgress]);
  if(routes.status==="BLOCKED")return {status:"BLOCKED",stage:"routes",reason:routes.reason};
  const selectors={ingressBridge:ingress,databaseBridge:db,egressBridge:appEgress,
    uplink:routes.uplink,onLinkIpv4:routes.onLinkIpv4};
  buildAppEgressPolicy(selectors);
  return {status:"PRECONDITIONS_OBSERVED",selectors,proxyEgressBridge:proxyEgress};
}
export function observeStartupPreflight(targets:PreflightTargets,read:PreflightReaders=localReaders):Result{
  try{
    if(!validTargets(targets))return {status:"BLOCKED",stage:"targets"};
    const first=structuredClone(observe(targets,read));
    if(first.status==="BLOCKED")return first;
    const second=observe(targets,read);
    if(second.status==="BLOCKED")return second;
    if(!isDeepStrictEqual(first,second))return {status:"BLOCKED",stage:"drift"};
    return {status:"PRECONDITIONS_OBSERVED",selectors:second.selectors};
  }catch{
    return {status:"BLOCKED",stage:"inventory"};
  }
}
