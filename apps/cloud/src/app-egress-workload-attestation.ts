/** Minimal host-local workload identity observation, not image signature,
 * volume provisioning, secret-file content or complete container attestation.
 * Expectations must come from a trusted independently reviewed creation plan.
 */
import {execFileSync} from "node:child_process";
import {isDeepStrictEqual} from "node:util";
import {lstatSync,realpathSync} from "node:fs";
import {posix} from "node:path";

type VolumeMount={type:"volume";name:string;source:string;destination:string;rw:boolean};
type FileIdentity={device:string;inode:string;uid:number;gid:number;mode:number;size:string;mtimeNs:string;ctimeNs:string};
type BindMount={type:"bind";source:string;destination:string;rw:boolean;identity:FileIdentity};
export type WorkloadExecution={entrypoint:readonly string[];command:readonly string[];workingDirectory:string;environment:readonly string[]};
export type WorkloadExpectation={
  image:string;user:string;execution:WorkloadExecution;mounts:readonly (VolumeMount|BindMount)[];tmpfs:Record<string,string>;
};
type MountRecord={Type?:unknown;Name?:unknown;Source?:unknown;Destination?:unknown;RW?:unknown;Driver?:unknown;Propagation?:unknown};
type Observation={
  Id?:unknown;Image?:unknown;User?:unknown;Mounts?:unknown;Tmpfs?:unknown;
  Entrypoint?:unknown;Cmd?:unknown;WorkingDir?:unknown;Env?:unknown;
  State?:{Status?:unknown;Running?:unknown;Paused?:unknown;Restarting?:unknown;Dead?:unknown;Pid?:unknown};
  Restart?:{Name?:unknown;MaximumRetryCount?:unknown};
};
type Read=(args:string[])=>unknown;
const format='{"Id":{{json .Id}},"Image":{{json .Image}},'+
  '"Mounts":{{json (index . "Mounts")}},"Tmpfs":{{json (index .HostConfig "Tmpfs")}},'+
  '"Entrypoint":{{json (index .Config "Entrypoint")}},"Cmd":{{json (index .Config "Cmd")}},'+
  '"WorkingDir":{{json (index .Config "WorkingDir")}},"Env":{{json (index .Config "Env")}},'+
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
function canonicalPath(value:string):boolean{
  return typeof value==="string"&&value.startsWith("/")&&value!=="/"&&
    !value.includes("\0")&&posix.normalize(value)===value&&!value.endsWith("/");
}
// Metadata only. A trusted creation plan supplies the expected identity;
// do not derive expectations from the observed container or read secret bytes.
function fileIdentity(path:string):FileIdentity|null{
  const info=lstatSync(path,{bigint:true});
  if(!info.isFile()||info.nlink!==1n)return null;
  return {device:String(info.dev),inode:String(info.ino),uid:Number(info.uid),gid:Number(info.gid),
    mode:Number(info.mode),size:String(info.size),mtimeNs:String(info.mtimeNs),ctimeNs:String(info.ctimeNs)};
}
// Capture only reviewed, canonical, single-link host files. This is metadata,
// not a content digest or permission to read the file's bytes.
export function captureReviewedBindSource(path:string):FileIdentity|null{
  if(process.platform!=="linux"||!canonicalPath(path))return null;
  try{return realpathSync(path)===path?fileIdentity(path):null;}
  catch{return null;}
}
function matchesBindIdentity(mount:BindMount,observed:Observation):boolean{
  if(!canonicalPath(mount.destination)||!mount.identity||
    !isDeepStrictEqual(captureReviewedBindSource(mount.source),mount.identity))return false;
  if(observed.State?.Running===true){
    // Compare the file visible in the running mount namespace. No exec in the
    // container and no file-content access. Unavailable procfs access blocks.
    const pid=observed.State.Pid;
    if(typeof pid!=="number"||!Number.isSafeInteger(pid)||pid<=0||
      !isDeepStrictEqual(fileIdentity(`/proc/${pid}/root${mount.destination}`),mount.identity))return false;
  }
  return isDeepStrictEqual(captureReviewedBindSource(mount.source),mount.identity);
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
    expected.mounts.every(mount=>persistent.some(actual=>matchesMount(actual,mount))&&
      (mount.type!=="bind"||matchesBindIdentity(mount,observed)));
}
// Environment values can contain credentials: compare only in memory and
// expose no keys, values or digests in errors or results. Reject ambiguous keys.
function environmentMap(value:unknown):Map<string,string>|null{
  if(!Array.isArray(value)||value.length>256)return null;
  const result=new Map<string,string>();
  for(const entry of value){
    if(typeof entry!=="string"||entry.includes("\0"))return null;
    const separator=entry.indexOf("=");
    if(separator<=0)return null;
    const key=entry.slice(0,separator);
    if(result.has(key))return null;
    result.set(key,entry.slice(separator+1));
  }
  return result;
}
// The expected environment comes from an independently selected image and
// explicit create options, never from Docker's observed container metadata.
export function reviewedCreationEnvironment(defaults:readonly string[],options:readonly string[]):string[]{
  const result=new Map<string,string>();
  function merge(entries:readonly string[]):void{
    const keys=new Set<string>();
    for(const value of entries){
      if(typeof value!=="string"||value.includes("\0"))throw new Error("INVALID_FIXTURE_ENVIRONMENT");
      const separator=value.indexOf("=");
      if(separator<=0)throw new Error("INVALID_FIXTURE_ENVIRONMENT");
      const key=value.slice(0,separator);
      if(keys.has(key))throw new Error("DUPLICATE_FIXTURE_ENVIRONMENT");
      keys.add(key);result.set(key,value);
    }
  }
  merge(defaults);
  const overrides:string[]=[];
  for(let i=0;i<options.length;i++)if(options[i]==="--env"){
    const value=options[++i];
    if(typeof value!=="string")throw new Error("INVALID_FIXTURE_ENVIRONMENT");
    overrides.push(value);
  }
  merge(overrides);
  return [...result.values()];
}
function matchesEnvironment(actual:unknown,expected:unknown):boolean{
  const observed=environmentMap(actual===null?[]:actual),reviewed=environmentMap(expected);
  return observed!==null&&reviewed!==null&&observed.size===reviewed.size&&
    [...reviewed].every(([key,value])=>observed.get(key)===value);
}
function matchesExecution(observed:Observation,expected:WorkloadExecution):boolean{
  return isDeepStrictEqual(observed.Entrypoint===null?[]:observed.Entrypoint,expected.entrypoint)&&
    isDeepStrictEqual(observed.Cmd===null?[]:observed.Cmd,expected.command)&&
    (observed.WorkingDir===null?"":observed.WorkingDir)===expected.workingDirectory&&
    matchesEnvironment(observed.Env,expected.environment);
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
