/** Host review lifecycle only. Not a deployment authorization or reboot guard.
 * Trusted synchronous I/O must independently attest the exact container IDs,
 * current topology and firewall. The caller owns the lifecycle/firewall lease.
 * No application or HTTP request may construct this port.
 */
type Targets={app:string;proxy:string;database:string};
type Lease={assertHeld:()=>void};
export type ReviewedLifecyclePort={
  prepare:()=>boolean;
  verifyPolicy:()=>void;
  attest:(id:string,running:boolean)=>void;
  start:(id:string)=>void;
  stop:(id:string)=>void;
  verifyRuntime:()=>void;
};
type Stage="targets"|"attestation"|"prepare"|"start"|"runtime";
type Recovery="NOT_NEEDED"|"STOPPED"|"REQUIRED";
type Result={status:"STARTED_REVIEWED"}|{status:"BLOCKED";stage:Stage;recovery:Recovery};

function guarded<T>(lease:Lease,operation:()=>T):T{
  lease.assertHeld();
  const result=operation();
  lease.assertHeld();
  return result;
}
function recover(attempted:readonly string[],lease:Lease,port:ReviewedLifecyclePort):Recovery{
  if(!attempted.length)return "NOT_NEEDED";
  let complete=true;
  for(const id of [...attempted].reverse()){
    try{
      guarded(lease,()=>{port.stop(id);});
      guarded(lease,()=>{port.attest(id,false);});
    }catch{
      complete=false;
    }
  }
  return complete?"STOPPED":"REQUIRED";
}
function attestAll(ids:readonly string[],running:boolean,lease:Lease,port:ReviewedLifecyclePort):void{
  for(const id of ids)guarded(lease,()=>{port.attest(id,running);});
}
function startOne(id:string,attempted:string[],lease:Lease,port:ReviewedLifecyclePort):void{
  guarded(lease,port.verifyPolicy);
  guarded(lease,()=>{port.attest(id,false);});
  guarded(lease,()=>{
    // The start may have reached the daemon before a timeout/error returns.
    attempted.push(id);
    port.start(id);
  });
  guarded(lease,()=>{port.attest(id,true);});
  guarded(lease,port.verifyPolicy);
}
export function startReviewedWorkloads(targets:Targets,lease:Lease,port:ReviewedLifecyclePort):Result{
  const ids=[targets.database,targets.proxy,targets.app];
  if(new Set(ids).size!==3||!ids.every(id=>/^[a-f0-9]{64}$/.test(id)))
    return {status:"BLOCKED",stage:"targets",recovery:"NOT_NEEDED"};
  let stage:Stage="attestation";
  const attempted:string[]=[];
  try{
    attestAll(ids,false,lease,port);
    stage="prepare";
    if(!guarded(lease,port.prepare))return {status:"BLOCKED",stage,recovery:"NOT_NEEDED"};
    stage="start";
    for(const id of ids)startOne(id,attempted,lease,port);
    stage="runtime";
    guarded(lease,port.verifyRuntime);
    guarded(lease,port.verifyPolicy);
    attestAll(ids,true,lease,port);
    return {status:"STARTED_REVIEWED"};
  }catch{
    // Never remove firewall protection, retry a start or mutate without the lease.
    return {status:"BLOCKED",stage,recovery:recover(attempted,lease,port)};
  }
}
