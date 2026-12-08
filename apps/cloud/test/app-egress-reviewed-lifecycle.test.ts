import assert from "node:assert/strict";
import {test} from "node:test";
import {startReviewedWorkloads,type ReviewedLifecyclePort} from "../src/app-egress-reviewed-lifecycle.js";

const ids={app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64)};
const order=[ids.database,ids.proxy,ids.app];
function fixture(){
  const events:string[]=[];
  const running=new Set<string>();
  let held=true;
  const lease={assertHeld:()=>{if(!held)throw new Error("lease lost");}};
  const port:ReviewedLifecyclePort={
    prepare:()=>{events.push("prepare");return true;},
    verifyPolicy:()=>{events.push("policy");},
    attest:(id,expected)=>{
      events.push("attest:"+id[0]+":"+expected);
      assert.equal(running.has(id),expected);
    },
    start:id=>{events.push("start:"+id[0]);running.add(id);},
    stop:id=>{events.push("stop:"+id[0]);running.delete(id);},
    verifyRuntime:()=>{events.push("runtime");assert.equal(running.size,3);}
  };
  return {events,running,lease,port,loseLease:()=>{held=false;}};
}
test("policy and immutable workload identity are verified before and after each ordered start",()=>{
  const f=fixture();
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"STARTED_REVIEWED"});
  assert.deepEqual([...f.running],order);
  assert.deepEqual(f.events,[
    "attest:c:false","attest:b:false","attest:a:false","prepare",
    "policy","attest:c:false","start:c","attest:c:true","policy",
    "policy","attest:b:false","start:b","attest:b:true","policy",
    "policy","attest:a:false","start:a","attest:a:true","policy",
    "runtime","policy","attest:c:true","attest:b:true","attest:a:true"]);
});
test("blocked preparation or malformed identities cannot reach a start",()=>{
  const f=fixture();f.port.prepare=()=>false;
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"BLOCKED",stage:"prepare",recovery:"NOT_NEEDED"});
  assert.equal(f.running.size,0);
  const g=fixture();
  assert.equal(startReviewedWorkloads({...ids,proxy:ids.app},g.lease,g.port).status,"BLOCKED");
  assert.deepEqual(g.events,[]);
});
test("a start that may have succeeded before throwing is included in reverse recovery",()=>{
  const f=fixture();
  const start=f.port.start;
  f.port.start=id=>{start(id);if(id===ids.proxy)throw new Error("ambiguous start");};
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"BLOCKED",stage:"start",recovery:"STOPPED"});
  assert.equal(f.running.size,0);
  assert.deepEqual(f.events.filter(e=>e.startsWith("stop:")),["stop:b","stop:c"]);
});
test("runtime rejection stops all attempted workloads and never removes protection",()=>{
  const f=fixture();f.port.verifyRuntime=()=>{throw new Error("runtime drift");};
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"BLOCKED",stage:"runtime",recovery:"STOPPED"});
  assert.equal(f.running.size,0);
  assert.deepEqual(f.events.filter(e=>e.startsWith("stop:")),["stop:a","stop:b","stop:c"]);
});
test("failed stop reports recovery required and still attempts other owned workloads",()=>{
  const f=fixture();
  f.port.verifyRuntime=()=>{throw new Error("runtime drift");};
  const stop=f.port.stop;
  f.port.stop=id=>{if(id===ids.app)throw new Error("stop failed");stop(id);};
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"BLOCKED",stage:"runtime",recovery:"REQUIRED"});
  assert.deepEqual([...f.running],[ids.app]);
  assert.deepEqual(f.events.filter(e=>e.startsWith("stop:")),["stop:b","stop:c"]);
});
test("lost lease prevents further starts or recovery writes and reports intervention needed",()=>{
  const f=fixture();
  const start=f.port.start;
  f.port.start=id=>{start(id);f.loseLease();};
  assert.deepEqual(startReviewedWorkloads(ids,f.lease,f.port),{status:"BLOCKED",stage:"start",recovery:"REQUIRED"});
  assert.deepEqual([...f.running],[ids.database]);
  assert.deepEqual(f.events.filter(e=>e.startsWith("start:")||e.startsWith("stop:")),["start:c"]);
});
