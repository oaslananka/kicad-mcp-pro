/** Read-only startup inventory of three explicitly selected immutable container IDs.
 * A trusted deployment lease must exclude concurrent starts or replacements.
 * This observation does not prove network membership or permit startup.
 */
import {execFileSync} from "node:child_process";

type WorkloadRecord={
  Id?:unknown;
  State?:{
    Status?:unknown;Running?:unknown;Paused?:unknown;Restarting?:unknown;Dead?:unknown;Pid?:unknown;
    StartedAt?:unknown;FinishedAt?:unknown;
  };
  RestartPolicy?:{Name?:unknown;MaximumRetryCount?:unknown};
};
export type WorkloadRead=(args:string[])=>unknown;
const format='{"Id":{{json .Id}},"State":{"Status":{{json .State.Status}},'+
  '"Running":{{json .State.Running}},"Paused":{{json .State.Paused}},'+
  '"Restarting":{{json .State.Restarting}},"Dead":{{json .State.Dead}},'+
  '"Pid":{{json .State.Pid}}},"RestartPolicy":{{json .HostConfig.RestartPolicy}}}';

function localDockerRead(args:string[]):unknown{
  return JSON.parse(execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:5_000,maxBuffer:32*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},
    stdio:["ignore","pipe","pipe"]
  }));
}
function validId(id:string):boolean{
  return id.length===64&&[...id].every(char=>"0123456789abcdef".includes(char));
}
function isStopped(record:WorkloadRecord):boolean{
  const state=record.State;
  return (state?.Status==="created"||state?.Status==="exited")&&
    state.Running===false&&state.Paused===false&&state.Restarting===false&&
    state.Dead===false&&state.Pid===0;
}
function restartDisabled(record:WorkloadRecord):boolean{
  return record.RestartPolicy?.Name==="no"&&record.RestartPolicy.MaximumRetryCount===0;
}
function readRecords(ids:readonly string[],read:WorkloadRead,projection:string){
  if(ids.length!==3||!ids.every(validId)||new Set(ids).size!==ids.length)
    throw new Error("INVALID_WORKLOAD_IDS");
  return ids.map(id=>{
    const record=read(["inspect","--type","container","--format",projection,id]) as WorkloadRecord|null;
    if(record?.Id!==id)throw new Error("WORKLOAD_IDENTITY_MISMATCH");
    return {...record,Id:id};
  });
}
export function readStartupWorkloadState(ids:readonly string[],read:WorkloadRead=localDockerRead){
  const records=readRecords(ids,read,format);
  return {stopped:records.every(isStopped),restartDisabled:records.every(restartDisabled)};
}

const epochFormat=format.replace('"Pid":{{json .State.Pid}}',
  '"Pid":{{json .State.Pid}},"StartedAt":{{json .State.StartedAt}},"FinishedAt":{{json .State.FinishedAt}}');
function validTimestamp(value:unknown):value is string{
  return typeof value==="string"&&value.length<=40&&value.endsWith("Z")&&
    Number.isFinite(Date.parse(value))&&!value.startsWith("0001-");
}
/** Capture the exact stopped lifecycle epochs after a completed run.
 * Compare them across a daemon restart to detect any intervening start/stop.
 * This is bounded evidence, not continuous monitoring or startup permission.
 */
export function readStoppedWorkloadEpochs(ids:readonly string[],read:WorkloadRead=localDockerRead){
  return readRecords(ids,read,epochFormat).map(record=>{
    const {StartedAt,FinishedAt}=record.State??{};
    if(record.State?.Status!=="exited"||!isStopped(record)||!restartDisabled(record)||
       !validTimestamp(StartedAt)||!validTimestamp(FinishedAt)||Date.parse(FinishedAt)<Date.parse(StartedAt))
      throw new Error("UNSAFE_WORKLOAD_EPOCH");
    return {id:record.Id,startedAt:StartedAt,finishedAt:FinishedAt};
  });
}
