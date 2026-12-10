import assert from "node:assert/strict";
import {test} from "node:test";
import * as workloadState from "../src/app-egress-workload-state.js";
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

test("stopped lifecycle epochs distinguish an intervening start and stop",()=>{
  const f=fixture();
  const read=(args:string[])=>{
    const record=f.records.find(value=>value.Id===args.at(-1));
    return record&&{...record,State:{...record.State,
      StartedAt:"2026-12-08T05:00:00.000000001Z",FinishedAt:"2026-12-08T05:00:01.000000002Z"}};
  };
  for(const record of f.records)record.State.Status="exited";
  assert.equal(typeof workloadState.readStoppedWorkloadEpochs,"function");
  const first=workloadState.readStoppedWorkloadEpochs(ids,read);
  assert.deepEqual(first,ids.map(id=>({id,startedAt:"2026-12-08T05:00:00.000000001Z",finishedAt:"2026-12-08T05:00:01.000000002Z"})));
  const changed=workloadState.readStoppedWorkloadEpochs(ids,args=>{
    const record=read(args);
    return {...record,State:{...record?.State,StartedAt:"2026-12-08T05:00:02.000000003Z",FinishedAt:"2026-12-08T05:00:03.000000004Z"}};
  });
  assert.notDeepEqual(first,changed);
});
test("epoch observation rejects never-started, running, unsafe or incomplete state",()=>{
  const f=fixture();
  for(const record of f.records)record.State.Status="exited";
  for(const change of [
    {Status:"created"},{Running:true,Pid:123},{Paused:true},
    {StartedAt:"0001-01-01T00:00:00Z"},{StartedAt:"invalid"},
    {FinishedAt:undefined},{FinishedAt:"2026-12-08T04:59:59Z"}
  ]){
    const read=(args:string[])=>{
      const record=f.records.find(value=>value.Id===args.at(-1));
      return {...record,State:{...record?.State,StartedAt:"2026-12-08T05:00:00Z",
        FinishedAt:"2026-12-08T05:00:01Z",...change}};
    };
    assert.throws(()=>workloadState.readStoppedWorkloadEpochs(ids,read),/UNSAFE_WORKLOAD_EPOCH/);
  }
  f.records[0].RestartPolicy.Name="always";
  assert.throws(()=>workloadState.readStoppedWorkloadEpochs(ids,args=>{
    const record=f.records.find(value=>value.Id===args.at(-1));
    return {...record,State:{...record?.State,StartedAt:"2026-12-08T05:00:00Z",FinishedAt:"2026-12-08T05:00:01Z"}};
  }),/UNSAFE_WORKLOAD_EPOCH/);
});
