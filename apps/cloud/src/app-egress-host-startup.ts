/** Host-only firewall preparation. Never expose to HTTP or connector requests.
 * The deployment controller must hold a genuine exclusive lease that covers
 * workload lifecycle and firewall writers; assertHeld is its trusted contract,
 * not a mechanism to acquire that lease. No workload is started here.
 */
import {execFileSync} from "node:child_process";
import {isDeepStrictEqual} from "node:util";
import type {AppEgressSelectors} from "./app-egress-policy.js";
import {withDeploymentLease} from "./app-egress-deployment-lease.js";
import {observeStartupPreflight,type PreflightTargets} from "./app-egress-preflight.js";
import {readFirewallInventory} from "./app-egress-firewall-inventory.js";
import {validOwnedChain} from "./app-egress-firewall-review.js";
import {prepareStartupFirewall,type StartupFirewallPort} from "./app-egress-startup.js";

type Lease={assertHeld:()=>void};
type RestoreProgram="/usr/sbin/iptables-restore"|"/usr/sbin/ip6tables-restore";
export type HostStartupIO={
  preflight:typeof observeStartupPreflight;
  inventory:typeof readFirewallInventory;
  restore:(program:RestoreProgram,args:string[],input:string)=>void;
};
function restore(program:RestoreProgram,args:string[],input:string):void{
  execFileSync(program,args,{input,encoding:"utf8",timeout:15_000,maxBuffer:512*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["pipe","pipe","pipe"]});
}
const localIO:HostStartupIO={preflight:observeStartupPreflight,inventory:readFirewallInventory,restore};

function underLease<T>(lease:Lease,operation:()=>T):T{
  lease.assertHeld();
  const result=operation();
  lease.assertHeld();
  return result;
}
function makePort(targets:PreflightTargets,chain:string,lease:Lease,io:HostStartupIO,expectedSelectors?:AppEgressSelectors):StartupFirewallPort{
  const run=(family:"ipv4"|"ipv6",payload:string,test:boolean):void=>{
    if(Buffer.byteLength(payload)>512*1024)throw new Error("FIREWALL_PAYLOAD_TOO_LARGE");
    const program=family==="ipv4"?"/usr/sbin/iptables-restore":"/usr/sbin/ip6tables-restore";
    const args=["--wait","5","--noflush"];
    if(test)args.push("--test");
    underLease(lease,()=>{io.restore(program,args,payload);});
  };
  return {
    observe:()=>{
      const preflight=underLease(lease,()=>io.preflight(targets));
      if(preflight.status!=="PRECONDITIONS_OBSERVED")throw new Error("PREFLIGHT_BLOCKED");
      if(expectedSelectors&&!isDeepStrictEqual(preflight.selectors,expectedSelectors))
        throw new Error("REVIEWED_SELECTORS_CHANGED");
      const inventory=underLease(lease,()=>io.inventory(chain));
      if(inventory.snapshot.chain!==chain)throw new Error("CHAIN_IDENTITY_MISMATCH");
      return {...inventory,selectors:preflight.selectors,stopped:true,restartDisabled:true};
    },
    testRestore:(family,payload)=>{run(family,payload,true);},
    commitRestore:(family,payload)=>{run(family,payload,false);}
  };
}
/** Returns POLICY_VERIFIED only for the observed filter policy. Does not grant
 * startup permission or guarantee protection after release of the lease. */
export function prepareHostStartupFirewall(targets:PreflightTargets,chain:string,lease:Lease,io:HostStartupIO=localIO,expectedSelectors?:AppEgressSelectors):
  ReturnType<typeof prepareStartupFirewall>{
  try{
    if(!validOwnedChain(chain))return {status:"BLOCKED",stage:"inventory"};
    return prepareStartupFirewall(makePort(structuredClone(targets),chain,lease,io,structuredClone(expectedSelectors)));
  }catch{
    return {status:"BLOCKED",stage:"inventory"};
  }
}

/** Review controller boundary: local cooperative lock plus explicit I/O.
 * No production startup is selected here; the trusted caller supplies observations. */
export function prepareCoordinatedHostFirewall(targets:PreflightTargets,chain:string,io:Pick<HostStartupIO,"preflight"|"inventory">&Partial<Pick<HostStartupIO,"restore">>):
  ReturnType<typeof prepareStartupFirewall>{
  try{
    return withDeploymentLease(lease=>prepareHostStartupFirewall(targets,chain,lease,{restore,...io}));
  }catch{
    return {status:"BLOCKED",stage:"inventory"};
  }
}
