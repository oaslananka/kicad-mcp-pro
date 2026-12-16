/** Read-only minimum host isolation review, not complete image/mount attestation. */
import {execFileSync} from "node:child_process";

type Targets={app:string;proxy:string;database:string};
type Read=(args:string[])=>unknown;
type Host={
  Privileged?:unknown;PublishAllPorts?:unknown;PortBindings?:unknown;ReadonlyRootfs?:unknown;
  CapAdd?:unknown;CapDrop?:unknown;SecurityOpt?:unknown;PidMode?:unknown;IpcMode?:unknown;
  UTSMode?:unknown;Devices?:unknown;DeviceRequests?:unknown;NetworkMode?:unknown;
  DeviceCgroupRules?:unknown;CgroupnsMode?:unknown;UsernsMode?:unknown;
};
type RecordState={Id?:unknown;Host?:Host};
const format='{"Id":{{json .Id}},"Host":{'+
  '"Privileged":{{json .HostConfig.Privileged}},"PublishAllPorts":{{json .HostConfig.PublishAllPorts}},'+
  '"PortBindings":{{json .HostConfig.PortBindings}},"ReadonlyRootfs":{{json .HostConfig.ReadonlyRootfs}},'+
  '"CapAdd":{{json .HostConfig.CapAdd}},"CapDrop":{{json .HostConfig.CapDrop}},'+
  '"SecurityOpt":{{json .HostConfig.SecurityOpt}},"PidMode":{{json .HostConfig.PidMode}},'+
  '"IpcMode":{{json .HostConfig.IpcMode}},"UTSMode":{{json .HostConfig.UTSMode}},'+
  '"Devices":{{json .HostConfig.Devices}},"DeviceRequests":{{json .HostConfig.DeviceRequests}},'+
  '"DeviceCgroupRules":{{json .HostConfig.DeviceCgroupRules}},"CgroupnsMode":{{json .HostConfig.CgroupnsMode}},'+
  '"UsernsMode":{{json .HostConfig.UsernsMode}},"NetworkMode":{{json .HostConfig.NetworkMode}}}}';
function localRead(args:string[]):unknown{
  return JSON.parse(execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:5_000,maxBuffer:32*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
  }));
}
function emptyList(value:unknown):boolean{
  return value===null||(Array.isArray(value)&&value.length===0);
}
function noPorts(value:unknown):boolean{
  return value===null||(typeof value==="object"&&!Array.isArray(value)&&Object.keys(value).length===0);
}
function networkMode(value:unknown):boolean{
  return typeof value==="string"&&value.length>0&&
    !["host","none","default","bridge"].includes(value)&&!value.startsWith("container:");
}
function minimum(host:Host):boolean{
  return host.Privileged===false&&host.PublishAllPorts===false&&noPorts(host.PortBindings)&&
    host.PidMode===""&&host.UTSMode===""&&host.IpcMode==="private"&&networkMode(host.NetworkMode)&&
    host.CgroupnsMode==="private"&&host.UsernsMode===""&&emptyList(host.DeviceCgroupRules)&&
    emptyList(host.Devices)&&emptyList(host.DeviceRequests)&&emptyList(host.CapAdd)&&
    Array.isArray(host.SecurityOpt)&&host.SecurityOpt.length===1&&
    (host.SecurityOpt.includes("no-new-privileges:true")||host.SecurityOpt.includes("no-new-privileges"));
}
function verify(id:string,strict:boolean,read:Read):boolean{
  const record=read(["inspect","--type","container","--format",format,id]) as RecordState|null;
  if(record?.Id!==id||!record.Host||!minimum(record.Host))return false;
  const host=record.Host;
  return !strict||(host.ReadonlyRootfs===true&&Array.isArray(host.CapDrop)&&host.CapDrop.includes("ALL"));
}
export function readStartupHardening(targets:Targets,read:Read=localRead):{status:"HARDENING_VERIFIED"|"BLOCKED"}{
  try{
    const ids=[targets.app,targets.proxy,targets.database];
    if(new Set(ids).size!==3||!ids.every(id=>/^[a-f0-9]{64}$/.test(id)))return {status:"BLOCKED"};
    return {status:verify(targets.app,true,read)&&verify(targets.proxy,true,read)&&
      verify(targets.database,false,read)?"HARDENING_VERIFIED":"BLOCKED"};
  }catch{
    return {status:"BLOCKED"};
  }
}
