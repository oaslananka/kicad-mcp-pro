/**
 * Review-only app firewall policy for Docker's iptables backend.
 * This pure builder does not inspect or modify the host. Selectors must
 * come from independently verified bridge and route inventory.
 */
import {isIP} from "node:net";

export type AppEgressSelectors={
  ingressBridge:string;
  databaseBridge:string;
  egressBridge:string;
  uplink:string;
  onLinkIpv4:string[];
};

// IANA special-purpose IPv4 registry. Network octets and prefix length
// are policy data, not host addresses or runtime deployment selectors.
// Intentionally conservative: deny entire reserved blocks, including
// globally reachable exceptions within the IETF protocol assignments.
const specialUseIpv4:ReadonlyArray<readonly [number[],number]>= [
  [[0,0,0,0],8],          // This network
  [[10,0,0,0],8],         // RFC 1918
  [[100,64,0,0],10],      // Shared address space
  [[127,0,0,0],8],        // Loopback
  [[169,254,0,0],16],     // Link local
  [[172,16,0,0],12],      // RFC 1918
  [[192,0,0,0],24],       // IETF protocol assignments
  [[192,0,2,0],24],       // Documentation
  [[192,88,99,0],24],     // Deprecated 6to4 relay
  [[192,168,0,0],16],     // RFC 1918
  [[198,18,0,0],15],      // Benchmarking
  [[198,51,100,0],24],    // Documentation
  [[203,0,113,0],24],     // Documentation
  [[224,0,0,0],3]         // Multicast and reserved
];

function validInterface(name:string):boolean{
  const alphaNumeric="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
  return name.length>=1&&name.length<=15&&name!=="lo"&&
    alphaNumeric.includes(name.charAt(0))&&
    [...name].every(char=>(alphaNumeric+"_.-").includes(char));
}
function canonicalNetwork(value:string):boolean{
  const parts=value.split("/");
  if(parts.length!==2)return false;
  const [address,rawPrefix]=parts;
  const prefix=Number(rawPrefix);
  if(isIP(address)!==4||!Number.isInteger(prefix)||prefix<1||prefix>32||
     String(prefix)!==rawPrefix)return false;
  const number=address.split(".").reduce((result,octet)=>result*256+Number(octet),0);
  return number%(2**(32-prefix))===0;
}
function validateSelectors(selectors:AppEgressSelectors):string[]{
  const interfaces=[selectors.ingressBridge,selectors.databaseBridge,
    selectors.egressBridge,selectors.uplink];
  if(!interfaces.every(validInterface)||new Set(interfaces).size!==4)
    throw new Error("INVALID_EGRESS_INTERFACE_SELECTORS");
  if(!selectors.onLinkIpv4.length||selectors.onLinkIpv4.length>256||
     !selectors.onLinkIpv4.every(canonicalNetwork))
    throw new Error("INVALID_EGRESS_ROUTE_INVENTORY");
  return interfaces.slice(0,3);
}
export function buildAppEgressPolicy(selectors:AppEgressSelectors){
  const bridges=validateSelectors(selectors);
  const reserved=specialUseIpv4.map(([octets,prefix])=>octets.join(".")+"/"+prefix);
  const denied=[...new Set([...reserved,...selectors.onLinkIpv4])]
    .sort((a,b)=>a.localeCompare(b,"en"));
  const input=bridges.map(name=>["-i",name,"-j","DROP"]);
  return {
    mode:"review-only" as const,
    // Append to an exclusively owned fixture chain; no global ACCEPT.
    ipv4Egress:[
      ...denied.map(range=>["-d",range,"-j","DROP"]),
      ["-o",selectors.uplink,"-p","tcp","-m","tcp","--dport","443","-m","conntrack",
        "--ctstate","NEW,ESTABLISHED","-j","RETURN"],
      ["-j","DROP"]
    ],
    ipv4ForwardSelector:["-i",selectors.egressBridge],
    // Same-bridge peer and DB traffic stays subject to Docker's own rules.
    ipv4InternalForward:[selectors.ingressBridge,selectors.databaseBridge]
      .map(name=>["-i",name,"!","-o",name,"-j","DROP"]),
    ipv4Input:input,
    ipv6Input:input.map(rule=>[...rule]),
    ipv6Forward:bridges.flatMap(name=>[["-i",name,"-j","DROP"],["-o",name,"-j","DROP"]])
  };
}
