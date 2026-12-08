/** Minimal host-local workload identity observation, not image signature,
 * volume provisioning, secret-file content or complete container attestation.
 * Expectations must come from a trusted independently reviewed creation plan.
 */
import {execFileSync} from "node:child_process";
import {isDeepStrictEqual} from "node:util";

type VolumeMount={type:"volume";name:string;source:string;destination:string;rw:boolean};
type BindMount={type:"bind";source:string;destination:string;rw:boolean};
export type WorkloadExecution={entrypoint:readonly string[];command:readonly string[];workingDirectory:string};
export type WorkloadExpectation={
  image:string;user:string;execution:WorkloadExecution;mounts:readonly (VolumeMount|BindMount)[];tmpfs:Record<string,string>;
};
type MountRecord={Type?:unknown;Name?:unknown;Source?:unknown;Destination?:unknown;RW?:unknown;Driver?:unknown;Propagation?:unknown};
type Observation={
  Id?:unknown;Image?:unknown;User?:unknown;Mounts?:unknown;Tmpfs?:unknown;
  Entrypoint?:unknown;Cmd?:unknown;WorkingDir?:unknown;
  State?:{Status?:unknown;Running?:unknown;Paused?:unknown;Restarting?:unknown;Dead?:unknown;Pid?:unknown};
  Restart?:{Name?:unknown;MaximumRetryCount?:unknown};
};
type Read=(args:string[])=>unknown;
const format='{"Id":{{json .Id}},"Image":{{json .Image}},'+
  '"Mounts":{{json (index . "Mounts")}},"Tmpfs":{{json (index .HostConfig "Tmpfs")}},'+
  '"Entrypoint":{{json (index .Config "Entrypoint")}},"Cmd":{{json (index .Config "Cmd")}},'+
  '"WorkingDir":{{json (index .Config "WorkingDir")}},'+
  '"User":{{json (index .Config "User")}},"State":{"Status":{{json .State.Status}},'+
  '"Running":{{json .State.Running}},"Paused":{{json .State.Paused}},'+
  '"Restarting":{{json .State.Restarting}},"Dead":{{json .State.Dead}},"Pid":{{json .State.Pid}}},'+
  '"Restart":{{json .HostConfig.RestartPolicy}}}';
function localRead(args:string[]):unknown{
  return JSON.parse(execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:5_000,maxBuffer:32*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
  }));
}
function matchesState(observed:Observation,running:boolean):boolean{
  const state=observed.State;
  if(state?.Running!==running||state.Paused!==false||
     state.Restarting!==false||state.Dead!==false||
     observed.Restart?.Name!=="no"||observed.Restart.MaximumRetryCount!==0)return false;
  return running?state.Status==="running"&&typeof state.Pid==="number"&&
    Number.isSafeInteger(state.Pid)&&state.Pid>0:
    (state.Status==="created"||state.Status==="exited")&&state.Pid===0;
}
function matchesMount(actual:MountRecord,expected:VolumeMount|BindMount):boolean{
  if(actual.Type!==expected.type||actual.Source!==expected.source||
     actual.Destination!==expected.destination||actual.RW!==expected.rw)return false;
  return expected.type==="volume"?actual.Name===expected.name&&actual.Driver==="local":
    expected.rw===false&&actual.Propagation==="rprivate";
}
function isMountRecord(value:unknown):value is MountRecord & {Destination:string}{
  return value!==null&&typeof value==="object"&&
    "Destination" in value&&typeof value.Destination==="string";
}
function matchesMounts(observed:Observation,expected:WorkloadExpectation):boolean{
  const destinations=[...expected.mounts.map(mount=>mount.destination),...Object.keys(expected.tmpfs)];
  if(new Set(destinations).size!==destinations.length)return false;
  if(!isDeepStrictEqual(observed.Tmpfs??{},expected.tmpfs))return false;
  const mounts=observed.Mounts??[];
  if(!Array.isArray(mounts)||mounts.length>32||
     !mounts.every(isMountRecord))return false;
  if(new Set(mounts.map(mount=>mount.Destination)).size!==mounts.length)return false;
  const persistent=mounts.filter(mount=>mount.Type!=="tmpfs");
  if(persistent.length!==expected.mounts.length)return false;
  return mounts.filter(mount=>mount.Type==="tmpfs").every(mount=>
    Object.hasOwn(expected.tmpfs,mount.Destination))&&
    expected.mounts.every(mount=>persistent.some(actual=>matchesMount(actual,mount)));
}
function matchesExecution(observed:Observation,expected:WorkloadExecution):boolean{
  return isDeepStrictEqual(observed.Entrypoint===null?[]:observed.Entrypoint,expected.entrypoint)&&
    isDeepStrictEqual(observed.Cmd===null?[]:observed.Cmd,expected.command)&&
    (observed.WorkingDir===null?"":observed.WorkingDir)===expected.workingDirectory;
}
function validDigest(value:string):boolean{
  return value.length===64&&[...value].every(char=>"0123456789abcdef".includes(char));
}
export function readReviewedWorkload(id:string,expected:WorkloadExpectation,running:boolean,read:Read=localRead):
  {status:"WORKLOAD_VERIFIED"|"BLOCKED"}{
  try{
    if(!validDigest(id)||!expected.image.startsWith("sha256:")||!validDigest(expected.image.slice(7)))return {status:"BLOCKED"};
    const actual=read(["inspect","--type","container","--format",format,id]) as Observation|null;
    if(actual?.Id!==id||actual.Image!==expected.image||(actual.User??"")!==expected.user||
       !matchesState(actual,running)||!matchesExecution(actual,expected.execution)||!matchesMounts(actual,expected))return {status:"BLOCKED"};
    return {status:"WORKLOAD_VERIFIED"};
  }catch{return {status:"BLOCKED"};}
}
