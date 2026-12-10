/** Read-only necessary-condition check before starting the direct-egress candidate.
 * Docker omits stopped attachments from network inspect. Audit configured
 * attachments of all local containers as well. No startup or mutation.
 * An exclusive host lease and independent network topology review are still required.
 */
import {execFileSync} from "node:child_process";

export type StartupNetwork={name:string;id:string;members:readonly string[]};
export type MembershipRead=(args:string[])=>string;
type Endpoint={NetworkID?:unknown};
type MembershipMode="stopped"|"running";
type Container={Id?:unknown;Networks?:Record<string,Endpoint|null>};
type Network={Id?:unknown;Name?:unknown;Containers?:Record<string,unknown>|null};
const containerFormat='{"Id":{{json .Id}},"Networks":{{json .NetworkSettings.Networks}}}';
const networkFormat='{"Id":{{json .Id}},"Name":{{json .Name}},"Containers":{{json .Containers}}}';

function localRead(args:string[]):string{
  return execFileSync("/usr/bin/docker",["--host","unix:///var/run/docker.sock",...args],{
    encoding:"utf8",timeout:5_000,maxBuffer:256*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},
    stdio:["ignore","pipe","pipe"]
  });
}
function validId(id:string):boolean{
  return /^[a-f0-9]{64}$/.test(id);
}
function validSelectors(networks:readonly StartupNetwork[]):boolean{
  const members=networks.flatMap(n=>n.members);
  return networks.length===4&&new Set(networks.map(n=>n.name)).size===4&&
    new Set(networks.map(n=>n.id)).size===4&&new Set(members).size===3&&
    members.every(validId)&&networks.every(n=>validId(n.id)&&
      /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}$/.test(n.name)&&
      n.members.length>0&&new Set(n.members).size===n.members.length);
}
function listIds(read:MembershipRead):string[]{
  const ids=read(["ps","--all","--no-trunc","--format","{{.ID}}"]).trim().split("\n");
  if(ids.length>256||!ids.every(validId)||new Set(ids).size!==ids.length)
    throw new Error("INVALID_CONTAINER_INVENTORY");
  return ids.sort((a,b)=>a.localeCompare(b));
}
function verifyNetwork(network:StartupNetwork,read:MembershipRead,mode:MembershipMode):void{
  const actual=JSON.parse(read(["network","inspect","--format",networkFormat,network.id])) as Network;
  if(actual.Id!==network.id||actual.Name!==network.name||
     !actual.Containers||typeof actual.Containers!=="object"||Array.isArray(actual.Containers)||
     !matchesMembers(Object.keys(actual.Containers),mode==="running"?network.members:[]))
    throw new Error("NETWORK_MEMBERSHIP_OR_IDENTITY_CHANGED");
}
function matchesMembers(actual:string[],expected:readonly string[]):boolean{
  return actual.length===expected.length&&expected.every(id=>actual.includes(id));
}
function matchesEndpoint(endpoint:Endpoint|null|undefined,id:string,mode:MembershipMode):boolean{
  return Boolean(endpoint&&(endpoint.NetworkID===id||
    (mode==="stopped"&&endpoint.NetworkID==="")));
}
function verifyContainer(id:string,networks:readonly StartupNetwork[],read:MembershipRead,mode:MembershipMode):void{
  const actual=JSON.parse(read(["inspect","--type","container","--format",containerFormat,id])) as Container;
  if(actual.Id!==id||!actual.Networks||typeof actual.Networks!=="object"||Array.isArray(actual.Networks))
    throw new Error("CONTAINER_INVENTORY_CHANGED");
  const expected=networks.filter(n=>n.members.includes(id));
  const actualNames=Object.keys(actual.Networks);
  if(expected.length&&actualNames.length!==expected.length)
    throw new Error("UNEXPECTED_WORKLOAD_NETWORK");
  for(const network of networks){
    const attached=Object.hasOwn(actual.Networks,network.name);
    const endpoint=attached?actual.Networks[network.name]:undefined;
    if(expected.includes(network)){
      if(!matchesEndpoint(endpoint,network.id,mode))
        throw new Error("MISSING_OR_CHANGED_ATTACHMENT");
    }else if(attached||Object.values(actual.Networks).some(e=>e?.NetworkID===network.id)){
      throw new Error("FOREIGN_ATTACHMENT");
    }
  }
}
function reviewMembership(networks:readonly StartupNetwork[],read:MembershipRead,mode:MembershipMode):
  {status:"MEMBERSHIP_VERIFIED"|"BLOCKED"}{
  try{
    if(!validSelectors(networks))return {status:"BLOCKED"};
    const before=listIds(read);
    if(networks.some(n=>n.members.some(id=>!before.includes(id))))return {status:"BLOCKED"};
    for(const network of networks)verifyNetwork(network,read,mode);
    for(const id of before)verifyContainer(id,networks,read,mode);
    for(const network of networks)verifyNetwork(network,read,mode);
    if(before.join("\n")!==listIds(read).join("\n"))return {status:"BLOCKED"};
    return {status:"MEMBERSHIP_VERIFIED"};
  }catch{
    return {status:"BLOCKED"};
  }
}

// The stopped mode deliberately permits empty NetworkID only because Docker
// has not assigned an endpoint yet. Running observations require exact IDs
// and all expected live members, never merely matching network names.
export function readStartupMembership(networks:readonly StartupNetwork[],read:MembershipRead=localRead){
  return reviewMembership(networks,read,"stopped");
}
export function readRunningMembership(networks:readonly StartupNetwork[],read:MembershipRead=localRead){
  return reviewMembership(networks,read,"running");
}
