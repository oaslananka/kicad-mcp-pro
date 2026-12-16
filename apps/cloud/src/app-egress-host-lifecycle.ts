/** Host-local reviewed lifecycle adapter. Trusted callers supply independent
 * targets, selector expectations and workload attestation. This is not a
 * production entrypoint, authorization boundary or reboot guard.
 */
import {execFileSync} from "node:child_process";
import {prepareHostStartupFirewall} from "./app-egress-host-startup.js";
import {readFirewallInventory} from "./app-egress-firewall-inventory.js";
import {reviewAppEgressFirewall,validOwnedChain} from "./app-egress-firewall-review.js";
import {buildAppEgressPolicy,type AppEgressSelectors} from "./app-egress-policy.js";
import {startupMembershipTargets,type PreflightTargets} from "./app-egress-preflight.js";
import {readStartupHardening} from "./app-egress-hardening.js";
import {readRunningMembership} from "./app-egress-startup-membership.js";
import {readReviewedWorkload,type WorkloadExpectation} from "./app-egress-workload-attestation.js";
import type {ReviewedLifecyclePort} from "./app-egress-reviewed-lifecycle.js";

type Lease={assertHeld:()=>void};
type Checks=Pick<ReviewedLifecyclePort,"verifyRuntime">&{
  workloads:Record<"app"|"proxy"|"database",WorkloadExpectation>;
  databaseReady:()=>void;
};
function lifecycleCommand(action:"start"|"stop",id:string):void{
  const args=action==="start"?["start",id]:["stop","--time","10",id];
  execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:25_000,maxBuffer:32*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},
    stdio:["ignore","pipe","pipe"]
  });
}
export function createReviewedHostPort(
  targets:PreflightTargets,chain:string,lease:Lease,
  selectors:AppEgressSelectors,checks:Checks
):ReviewedLifecyclePort{
  const selected=structuredClone(targets);
  const expected=structuredClone(selectors);
  const plan=buildAppEgressPolicy(expected);
  const ids=new Set([selected.app,selected.proxy,selected.database]);
  if(ids.size!==3||[...ids].some(id=>!/^[a-f0-9]{64}$/.test(id))||!validOwnedChain(chain))
    throw new Error("INVALID_REVIEW_TARGETS");
  const membership=startupMembershipTargets(selected);
  const workloads=structuredClone(checks.workloads);
  const expectations=new Map([
    [selected.app,workloads.app],[selected.proxy,workloads.proxy],[selected.database,workloads.database]
  ]);
  function requireMember(id:string):void{
    lease.assertHeld();
    if(!ids.has(id))throw new Error("UNREVIEWED_WORKLOAD");
  }
  function verifyMembership():void{
    lease.assertHeld();
    if(readRunningMembership(membership).status!=="MEMBERSHIP_VERIFIED")
      throw new Error("RUNNING_MEMBERSHIP_BLOCKED");
    lease.assertHeld();
  }
  return {
    prepare:()=>prepareHostStartupFirewall(selected,chain,lease,undefined,expected).status==="POLICY_VERIFIED",
    verifyPolicy:()=>{
      lease.assertHeld();
      if(readStartupHardening(selected).status!=="HARDENING_VERIFIED")
        throw new Error("REVIEWED_HARDENING_CHANGED");
      lease.assertHeld();
      const inventory=readFirewallInventory(chain);
      if(!inventory.ownedExists||inventory.snapshot.chain!==chain||
         reviewAppEgressFirewall(plan,inventory.snapshot).verdict!=="REVIEW_PREREQUISITES_MET")
        throw new Error("REVIEWED_POLICY_CHANGED");
      lease.assertHeld();
    },
    attest:(id,running)=>{
      requireMember(id);
      const expectation=expectations.get(id);
      if(!expectation||readReviewedWorkload(id,expectation,running).status!=="WORKLOAD_VERIFIED")
        throw new Error("REVIEWED_WORKLOAD_CHANGED");
      lease.assertHeld();
    },
    start:id=>{
      requireMember(id);
      lifecycleCommand("start",id);
      lease.assertHeld();
      if(id===selected.database)checks.databaseReady();
      lease.assertHeld();
    },
    stop:id=>{
      requireMember(id);
      lifecycleCommand("stop",id);
      lease.assertHeld();
    },
    verifyRuntime:()=>{
      verifyMembership();
      checks.verifyRuntime();
      verifyMembership();
    }
  };
}
