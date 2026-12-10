/** Minimal read-only Docker inventory; never inspect container environment. */
import {execFileSync} from "node:child_process";
import {reviewListeningAddresses,type DirectEgressReview,type ReviewContainer,type ReviewNetwork} from "./direct-egress-review.js";

export type DockerRead=<T>(args:string[])=>T;
function dockerRead<T>(args:string[]):T{
  const result=execFileSync("/usr/bin/docker",args,{
    encoding:"utf8",timeout:5_000,maxBuffer:256*1024,
    stdio:["ignore","pipe","pipe"]
  });
  return JSON.parse(result) as T;
}
const containerFormat='{"Id":{{json .Id}},"Name":{{json .Name}},'+
  '"HostConfig":{"NetworkMode":{{json .HostConfig.NetworkMode}},'+
  '"PortBindings":{{json .HostConfig.PortBindings}},'+
  '"Privileged":{{json .HostConfig.Privileged}},'+
  '"CapAdd":{{json .HostConfig.CapAdd}},'+
  '"CapDrop":{{json .HostConfig.CapDrop}},'+
  '"SecurityOpt":{{json .HostConfig.SecurityOpt}},'+
  '"ReadonlyRootfs":{{json .HostConfig.ReadonlyRootfs}}},'+
  '"NetworkSettings":{"Networks":{{json .NetworkSettings.Networks}}}}';
const networkFormat='{"Name":{{json .Name}},"Driver":{{json .Driver}},'+
  '"Internal":{{json .Internal}},"Attachable":{{json .Attachable}},'+
  '"EnableIPv6":{{json .EnableIPv6}},"Options":{{json .Options}},'+
  '"Containers":{{json .Containers}}}';
export function readIngressContainer(name:string,read:DockerRead=dockerRead):ReviewContainer{
  const snapshot=read<ReviewContainer>(["inspect","--type","container","--format",containerFormat,name]);
  if(snapshot.Name!=="/"+name&&snapshot.Name!==name)
    throw new Error("INVENTORY_IDENTITY_MISMATCH");
  return snapshot;
}
export function readIngressNetwork(name:string,read:DockerRead=dockerRead):ReviewNetwork{
  const snapshot=read<ReviewNetwork>(["network","inspect","--format",networkFormat,name]);
  if(snapshot.Name!==name)throw new Error("INVENTORY_IDENTITY_MISMATCH");
  return snapshot;
}
export function readIngressSockets(id:string,read:DockerRead=dockerRead):{tcp:string;tcp6:string}{
  if(id.length!==64||[...id].some(char=>!"0123456789abcdef".includes(char)))throw new Error("INVENTORY_IDENTITY_MISMATCH");
  return read(["exec",id,"node","-e",
    'const fs=require("node:fs");console.log(JSON.stringify({tcp:fs.readFileSync("/proc/net/tcp","utf8"),tcp6:fs.readFileSync("/proc/net/tcp6","utf8")}))']);
}

type ReviewSelectors=Pick<DirectEgressReview,"privateNetwork"|"databaseNetwork"|
  "appEgress"|"proxyEgress"|"expectedAppIp"|"expectedProxyIp"> & {
  app:string;proxy:string;database:string;
};
export function collectDirectEgressReview(selectors:ReviewSelectors,read:DockerRead=dockerRead):DirectEgressReview{
  const app=readIngressContainer(selectors.app,read);
  const proxy=readIngressContainer(selectors.proxy,read);
  const database=readIngressContainer(selectors.database,read);
  const names=new Set([app,proxy,database].flatMap(c=>Object.keys(c.NetworkSettings.Networks)));
  const sockets=readIngressSockets(app.Id,read);
  return {...selectors,app,proxy,database,networks:[...names].map(name=>readIngressNetwork(name,read)),
    listeningAddresses:reviewListeningAddresses(sockets.tcp,sockets.tcp6)};
}
