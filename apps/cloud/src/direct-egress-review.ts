/**
 * Structural review of the separate direct-egress candidate only.
 * Never authorizes deployment or changes the strict ingress gate.
 * Host firewall, DNS/SSRF, runtime drift, and edge provenance are separate.
 */
import {isIP} from "node:net";
import {endianness} from "node:os";
import {
  inspectIngressTopology,type IngressTopology,type DockerContainerSnapshot,
  type DockerNetworkSnapshot
} from "./ingress-topology.js";

export type ReviewContainer=DockerContainerSnapshot & {
  HostConfig:DockerContainerSnapshot["HostConfig"] & {ReadonlyRootfs?:boolean};
};
export type ReviewNetwork=DockerNetworkSnapshot & {
  EnableIPv6?:boolean;
  Options?:Record<string,string>|null;
};
export type DirectEgressReview=Omit<IngressTopology,"app"|"proxy"|"networks"> & {
  app:ReviewContainer;
  proxy:ReviewContainer;
  database:ReviewContainer;
  networks:ReviewNetwork[];
  expectedAppIp:string;
  appEgress:string;
  proxyEgress:string;
  databaseNetwork:string;
  /** Observed TCP listeners for the application's port, not configured HOST. */
  listeningAddresses:string[];
};
type FindingSet=Set<string>;
function gatewayMode(network:ReviewNetwork):string|undefined{
  return network.Options?.["com.docker.network.bridge.gateway_mode_ipv4"];
}
function hasTrustedInterfaces(network:ReviewNetwork):boolean{
  return Boolean(network.Options?.["com.docker.network.bridge.trusted_host_interfaces"]);
}

function exactMembers(actual:string[],expected:string[]):boolean{
  return actual.length===expected.length&&expected.every(value=>actual.includes(value));
}
function validInventory(state:DirectEgressReview):boolean{
  const ids=[state.app.Id,state.proxy.Id,state.database.Id];
  const names=[state.privateNetwork,state.databaseNetwork,state.appEgress,state.proxyEgress];
  return ids.every(Boolean)&&new Set(ids).size===3&&names.every(Boolean)&&
    new Set(names).size===4&&isIP(state.expectedAppIp)===4&&
    isIP(state.expectedProxyIp)===4&&state.expectedAppIp!==state.expectedProxyIp&&
    new Set(state.networks.map(n=>n.Name)).size===state.networks.length;
}
function privateIngress(state:DirectEgressReview,findings:FindingSet):void{
  // Reuse the strict gate's ingress checks, never its verdict. The one
  // intentionally different condition is separately audited below.
  for(const finding of inspectIngressTopology(state).findings){
    if(finding!=="APP_HAS_NONPRIVATE_NETWORK")findings.add(finding);
  }
  const network=state.networks.find(n=>n.Name===state.privateNetwork);
  if(!network||gatewayMode(network)!=="isolated"||
     !safeBridge(network,true,[state.app.Id,state.proxy.Id])||
     hasTrustedInterfaces(network))
    findings.add("INGRESS_GATEWAY_NOT_ISOLATED");
  const endpoint=new Map(Object.entries(state.app.NetworkSettings.Networks)).get(state.privateNetwork);
  if(endpoint?.IPAddress!==state.expectedAppIp)
    findings.add("APP_IP_MISMATCH");
  if(!exactMembers(state.listeningAddresses,[state.expectedAppIp]))
    findings.add("APP_LISTENER_NOT_PRIVATE");
}
function validateMembership(state:DirectEgressReview,findings:FindingSet):void{
  const {app,proxy,database,privateNetwork,databaseNetwork,appEgress,proxyEgress}=state;
  for(const [container,names,finding] of [
    [app,[privateNetwork,databaseNetwork,appEgress],"APP_NETWORK_MEMBERSHIP_MISMATCH"],
    [proxy,[privateNetwork,proxyEgress],"PROXY_NETWORK_MEMBERSHIP_MISMATCH"],
    [database,[databaseNetwork],"DATABASE_NETWORK_MEMBERSHIP_MISMATCH"]
  ] as const){
    if(!exactMembers(Object.keys(container.NetworkSettings.Networks),[...names]))
      findings.add(finding);
  }
}
function safeBridge(network:ReviewNetwork|undefined,internal:boolean,ids:string[]):boolean{
  return network?.Driver==="bridge"&&network.Internal===internal&&
    network.Attachable===false&&network.EnableIPv6===false&&
    exactMembers(Object.keys(network.Containers??{}),ids);
}
function safeEgress(network:ReviewNetwork|undefined,id:string):boolean{
  if(!network||!safeBridge(network,false,[id]))return false;
  return (gatewayMode(network)??"nat")==="nat"&&!hasTrustedInterfaces(network);
}
function validateBridges(state:DirectEgressReview,findings:FindingSet):void{
  const find=(name:string)=>state.networks.find(n=>n.Name===name);
  if(!safeBridge(find(state.databaseNetwork),true,[state.app.Id,state.database.Id]))
    findings.add("DATABASE_BRIDGE_UNSAFE");
  if(!safeEgress(find(state.appEgress),state.app.Id))
    findings.add("APP_EGRESS_BRIDGE_UNSAFE");
  if(!safeEgress(find(state.proxyEgress),state.proxy.Id))
    findings.add("PROXY_EGRESS_BRIDGE_UNSAFE");
}
function safeContainer(container:ReviewContainer):boolean{
  const host=container.HostConfig;
  const mode=host.NetworkMode??"";
  return Boolean(mode)&&mode!=="host"&&mode!=="none"&&!mode.startsWith("container:")&&
    host.Privileged===false&&host.PortBindings!==undefined&&
    Object.values(host.PortBindings??{}).every(value=>value===null);
}
function hardened(container:ReviewContainer):boolean{
  const host=container.HostConfig;
  return safeContainer(container)&&host.ReadonlyRootfs===true&&
    (host.CapAdd??[]).length===0&&(host.CapDrop??[]).includes("ALL")&&
    (host.SecurityOpt??[]).includes("no-new-privileges:true");
}
function validateHardening(state:DirectEgressReview,findings:FindingSet):void{
  if(!hardened(state.app))findings.add("APP_HARDENING_UNSAFE");
  if(!hardened(state.proxy))findings.add("PROXY_HARDENING_UNSAFE");
  if(!safeContainer(state.database))findings.add("DATABASE_HARDENING_UNSAFE");
}
export type DirectEgressReviewReport={
  verdict:"BLOCKED"|"REVIEW_PREREQUISITES_MET";
  findings:string[];
};
export function inspectDirectEgressReview(state:DirectEgressReview):DirectEgressReviewReport{
  if(!validInventory(state))
    return {verdict:"BLOCKED",findings:["INVALID_REVIEW_INVENTORY"]};
  const findings:FindingSet=new Set();
  privateIngress(state,findings);
  validateMembership(state,findings);
  validateBridges(state,findings);
  validateHardening(state,findings);
  const ordered=[...findings].sort((a,b)=>a.localeCompare(b));
  return {verdict:ordered.length?"BLOCKED":"REVIEW_PREREQUISITES_MET",findings:ordered};
}

/** Linux proc socket inventory. Any IPv6 listener on the app port is unsafe. */
export function reviewListeningAddresses(tcp:string,tcp6:string):string[]{
  const applicationPort=(8787).toString(16).toUpperCase();
  function listening(table:string):string[]{
    const rows=table.trim().split("\n");
    if(!rows[0]?.includes("local_address"))throw new Error("INVALID_SOCKET_INVENTORY");
    return rows.slice(1).flatMap(row=>{
      const columns=row.trim().split(/\s+/);
      if(columns[3]!=="0A")return [];
      const [address,port]=columns[1]?.split(":")??[];
      return port===applicationPort&&address?[address]:[];
    });
  }
  const ipv4=listening(tcp).map(address=>{
    if(!/^[0-9A-Fa-f]{8}$/.test(address))throw new Error("INVALID_SOCKET_INVENTORY");
    const bytes=Buffer.from(address,"hex");
    if(endianness()==="LE")bytes.reverse();
    return [...bytes].join(".");
  });
  return ipv4.concat(listening(tcp6).map(()=>"ipv6"));
}
