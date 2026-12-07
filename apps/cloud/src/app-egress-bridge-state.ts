/** Read-only pre-start bridge identity review. Does not authorize startup.
 * Independently chosen immutable network IDs and an exclusive deployment lease
 * remain required. Never use request input as selectors.
 */
import {execFileSync} from "node:child_process";

type NetworkRef={id:string;name:string};
export type BridgeTargets={ingress:NetworkRef;database:NetworkRef;appEgress:NetworkRef;proxyEgress:NetworkRef};
type Role=keyof BridgeTargets;
export type BridgeRead=(program:"docker"|"ip",args:string[])=>unknown;
type DockerNetwork={
  Id?:unknown;Name?:unknown;Driver?:unknown;Scope?:unknown;Internal?:unknown;
  Attachable?:unknown;EnableIPv4?:unknown;EnableIPv6?:unknown;Ingress?:unknown;
  ConfigOnly?:unknown;Options?:Record<string,unknown>|null;Containers?:Record<string,unknown>|null;
};
type Link={ifname?:unknown;ifindex?:unknown;master?:unknown;linkinfo?:{info_kind?:unknown}};
type BridgeNames=Record<Role,string>;
type Result={status:"BRIDGES_VERIFIED";bridges:BridgeNames}|{status:"BLOCKED"};
const optionPrefix="com.docker.network.bridge.";
const format='{"Id":{{json .Id}},"Name":{{json .Name}},"Driver":{{json .Driver}},'+
  '"Scope":{{json .Scope}},"Internal":{{json .Internal}},"Attachable":{{json .Attachable}},'+
  '"EnableIPv4":{{json .EnableIPv4}},"EnableIPv6":{{json .EnableIPv6}},"Ingress":{{json .Ingress}},'+
  '"ConfigOnly":{{json .ConfigOnly}},"Options":{{json .Options}},"Containers":{{json .Containers}}}';

function readLocal(program:"docker"|"ip",args:string[]):unknown{
  const command=program==="docker"?"/usr/bin/docker":"/usr/sbin/ip";
  const fixedArgs=program==="docker"?["--host","unix:///var/run/docker.sock",...args]:args;
  return JSON.parse(execFileSync(command,fixedArgs,{
    encoding:"utf8",timeout:5_000,maxBuffer:512*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},
    stdio:["ignore","pipe","pipe"]
  }));
}
function invalid():never{throw new Error("INVALID_BRIDGE_INVENTORY");}
function validTargets(targets:BridgeTargets):boolean{
  const refs=[targets.ingress,targets.database,targets.appEgress,targets.proxyEgress];
  return new Set(refs.map(r=>r.id)).size===4&&new Set(refs.map(r=>r.name)).size===4&&
    refs.every(r=>/^[a-f0-9]{64}$/.test(r.id)&&/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}$/.test(r.name));
}
function isEmptyObject(value:unknown):boolean{
  return Boolean(value)&&typeof value==="object"&&!Array.isArray(value)&&Object.keys(value as object).length===0;
}
function validNetwork(n:DockerNetwork,ref:NetworkRef,internal:boolean):boolean{
  return n.Id===ref.id&&n.Name===ref.name&&n.Driver==="bridge"&&n.Scope==="local"&&
    n.Internal===internal&&n.Attachable===false&&n.EnableIPv4===true&&n.EnableIPv6===false&&
    n.Ingress===false&&n.ConfigOnly===false&&isEmptyObject(n.Containers);
}
function bridgeName(n:DockerNetwork,ref:NetworkRef,role:Role):string{
  const options=n.Options??{};
  if(typeof options!=="object"||Array.isArray(options))return invalid();
  const allowed=new Set([optionPrefix+"name",optionPrefix+"gateway_mode_ipv4"]);
  if(Object.keys(options).some(key=>!allowed.has(key)))return invalid();
  const mode=options[optionPrefix+"gateway_mode_ipv4"]??"nat";
  if(role==="ingress"?mode!=="isolated":mode!=="nat")return invalid();
  const name=options[optionPrefix+"name"]??"br-"+ref.id.slice(0,12);
  if(typeof name!=="string"||!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$/.test(name)||
    name==="lo"||name==="docker0")return invalid();
  return name;
}
function observeBridge(role:Role,ref:NetworkRef,read:BridgeRead):string{
  const n=read("docker",["network","inspect","--format",format,ref.id]) as DockerNetwork;
  if(!validNetwork(n,ref,role==="ingress"||role==="database"))return invalid();
  return bridgeName(n,ref,role);
}
function verifyLinks(names:BridgeNames,read:BridgeRead):void{
  const links=read("ip",["-j","-d","link","show"]) as Link[];
  if(!Array.isArray(links)||links.length>1024)return invalid();
  const indexes=new Set<number>();
  for(const name of Object.values(names)){
    const matches=links.filter(link=>link.ifname===name);
    const link=matches[0];
    if(matches.length!==1||link.linkinfo?.info_kind!=="bridge"||link.master!==undefined||
      typeof link.ifindex!=="number"||!Number.isInteger(link.ifindex)||link.ifindex<1||
      indexes.has(link.ifindex)||links.some(candidate=>candidate.master===name||candidate.master===link.ifindex))
      return invalid();
    indexes.add(link.ifindex);
  }
}
export function readStartupBridges(targets:BridgeTargets,read:BridgeRead=readLocal):Result{
  try{
    if(!validTargets(targets))return {status:"BLOCKED"};
    const bridges:BridgeNames={
      ingress:observeBridge("ingress",targets.ingress,read),
      database:observeBridge("database",targets.database,read),
      appEgress:observeBridge("appEgress",targets.appEgress,read),
      proxyEgress:observeBridge("proxyEgress",targets.proxyEgress,read)
    };
    if(new Set(Object.values(bridges)).size!==4)return {status:"BLOCKED"};
    verifyLinks(bridges,read);
    const repeated=new Map<Role,string>([
      ["ingress",observeBridge("ingress",targets.ingress,read)],
      ["database",observeBridge("database",targets.database,read)],
      ["appEgress",observeBridge("appEgress",targets.appEgress,read)],
      ["proxyEgress",observeBridge("proxyEgress",targets.proxyEgress,read)]
    ]);
    if(!Object.entries(bridges).every(([role,name])=>repeated.get(role as Role)===name))return {status:"BLOCKED"};
    return {status:"BRIDGES_VERIFIED",bridges};
  }catch{
    return {status:"BLOCKED"};
  }
}
