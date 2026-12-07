import assert from "node:assert/strict";
import {test} from "node:test";
import {readStartupWorkloadState,type WorkloadRead} from "../src/app-egress-workload-state.js";

const ids=["a".repeat(64),"b".repeat(64),"c".repeat(64)] as const;
function fixture(){
  const records=ids.map(Id=>({Id,State:{Status:"created",Running:false,Paused:false,
    Restarting:false,Dead:false,Pid:0},RestartPolicy:{Name:"no",MaximumRetryCount:0}}));
  const calls:string[][]=[];
  const read:WorkloadRead=(args)=>{
    calls.push(args);
    return records.find(record=>record.Id===args.at(-1));
  };
  return {records,calls,read};
}
test("fresh exact workload IDs are inspected without reading environment or invoking containers",()=>{
  const f=fixture();
  f.records[1].State.Status="exited";
  assert.deepEqual(readStartupWorkloadState(ids,f.read),{stopped:true,restartDisabled:true});
  assert.equal(f.calls.length,3);
  for(const [index,args] of f.calls.entries()){
    assert.deepEqual(args.slice(0,4),["inspect","--type","container","--format"]);
    assert.equal(args.at(-1),ids[index]);
    assert.doesNotMatch(args.join(" "),/Config.Env|Mounts|Logs/);
  }
});
test("unsafe or incomplete runtime state never counts as stopped",()=>{
  for(const state of [
    {Status:"running",Running:true,Pid:10},
    {Status:"paused",Paused:true,Running:true,Pid:10},
    {Status:"restarting",Restarting:true},
    {Status:"dead",Dead:true},
    {Status:"removing"},
    {Status:"created",Pid:1},
    {Status:"exited",Running:undefined}
  ]){
    const f=fixture();
    Object.assign(f.records[1].State,state);
    assert.equal(readStartupWorkloadState(ids,f.read).stopped,false);
  }
});
test("every workload must explicitly disable automatic restart",()=>{
  for(const policy of [
    {Name:"always",MaximumRetryCount:0},
    {Name:"unless-stopped",MaximumRetryCount:0},
    {Name:"on-failure",MaximumRetryCount:2},
    {Name:"",MaximumRetryCount:0},
    {Name:"no",MaximumRetryCount:1},
    {Name:"no",MaximumRetryCount:undefined}
  ]){
    const f=fixture();
    Object.assign(f.records[2].RestartPolicy,policy);
    assert.equal(readStartupWorkloadState(ids,f.read).restartDisabled,false);
  }
});
test("invalid IDs, duplicate IDs and mismatched observations are rejected",()=>{
  const f=fixture();
  for(const invalid of [["--help",ids[1],ids[2]],[ids[0],ids[0],ids[2]],[ids[0],ids[1]]]){
    assert.throws(()=>readStartupWorkloadState(invalid,f.read),/INVALID_WORKLOAD_IDS/);
  }
  assert.deepEqual(f.calls,[]);
  assert.throws(()=>readStartupWorkloadState(ids,()=>f.records[0]),/WORKLOAD_IDENTITY_MISMATCH/);
  assert.throws(()=>readStartupWorkloadState(ids,()=>null),/WORKLOAD_IDENTITY_MISMATCH/);
});
test("missing or malformed state fails closed",()=>{
  const f=fixture();
  assert.deepEqual(readStartupWorkloadState(ids,args=>({Id:args.at(-1)})),
    {stopped:false,restartDisabled:false});
  assert.throws(()=>readStartupWorkloadState(ids,()=>{throw new Error("unavailable");}));
  assert.deepEqual(f.calls,[]);
});
