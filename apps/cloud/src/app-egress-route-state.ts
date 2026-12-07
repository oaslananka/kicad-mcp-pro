/** Conservative, read-only IPv4 route review for a single ordinary uplink.
 * Unsupported policy routing is a blocker, not a reason to change host routes.
 * An exclusive deployment lease and independent firewall review are required.
 */
import {execFileSync} from "node:child_process";
import {isIP} from "node:net";
import {isDeepStrictEqual} from "node:util";

type Route={
  dst?:unknown;dev?:unknown;gateway?:unknown;scope?:unknown;table?:unknown;
  type?:unknown;flags?:unknown;protocol?:unknown;prefsrc?:unknown;metric?:unknown;
};
type Link={ifname?:unknown;link_type?:unknown;flags?:unknown;master?:unknown;linkinfo?:unknown};
export type RouteInventory={rules:unknown[];routes:Route[];links:Link[]};
type Result={status:"ROUTES_VERIFIED";uplink:string;onLinkIpv4:string[]}|
  {status:"BLOCKED";reason:"POLICY_ROUTING"|"ROUTE_INVENTORY"|"UPLINK"|"DRIFT"};
type RouteRead=(args:string[])=>unknown;
const ordinaryRules=[
  {priority:0,src:"all",table:"local"},
  {priority:32766,src:"all",table:"main"},
  {priority:32767,src:"all",table:"default"}
];
const allowedRouteKeys=new Set(["dst","dev","gateway","scope","table","type","flags","protocol","prefsrc","metric"]);

function localRead(args:string[]):unknown{
  return JSON.parse(execFileSync("/usr/sbin/ip",args,{
    encoding:"utf8",timeout:5_000,maxBuffer:512*1024,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]
  }));
}
function blocked(reason:Extract<Result,{status:"BLOCKED"}>["reason"]):Result{
  return {status:"BLOCKED",reason};
}
function validInterface(name:unknown):name is string{
  return typeof name==="string"&&name!=="lo"&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,14}$/.test(name);
}
function prefix(dst:unknown):string|null{
  if(typeof dst!=="string")return null;
  const parts=dst.split("/");
  const address=parts[0];
  const rawPrefix=parts.at(1);
  const length=Number(rawPrefix??"32");
  if(parts.length>2||isIP(address)!==4||!Number.isInteger(length)||length<1||length>32||
    (rawPrefix!==undefined&&String(length)!==rawPrefix))return null;
  const number=address.split(".").reduce((n,octet)=>n*256+Number(octet),0);
  return number%(2**(32-length))===0?address+"/"+length:null;
}
function plainRoute(value:unknown):value is Route{
  if(typeof value!=="object"||value===null||Array.isArray(value))return false;
  const route=value as Route;
  return Object.keys(route).every(key=>allowedRouteKeys.has(key))&&
    (validInterface(route.dev)||route.dev==="lo")&&Array.isArray(route.flags)&&route.flags.length===0&&
    (route.gateway===undefined||(typeof route.gateway==="string"&&isIP(route.gateway)===4));
}
function destination(route:Route):string|null{
  if(route.table==="local"){
    if(route.type!=="local"&&route.type!=="broadcast")return null;
  }else if((route.table!==undefined&&route.table!=="main")||
    (route.type!==undefined&&route.type!=="unicast"))return null;
  return prefix(route.dst);
}
function plainUplink(link:Link|undefined,bridges:readonly string[]):boolean{
  return !!link&&validInterface(link.ifname)&&!bridges.includes(link.ifname)&&
    link.link_type==="ether"&&link.master===undefined&&link.linkinfo===undefined&&
    Array.isArray(link.flags)&&link.flags.includes("UP");
}
export function reviewStartupRoutes(inventory:RouteInventory,bridges:readonly string[]):Result{
  if(!isDeepStrictEqual(inventory.rules,ordinaryRules))return blocked("POLICY_ROUTING");
  if(!Array.isArray(inventory.routes)||inventory.routes.length>1024||
    !Array.isArray(inventory.links)||inventory.links.length>1024)return blocked("ROUTE_INVENTORY");
  if(inventory.routes.some(route=>!plainRoute(route)))return blocked("ROUTE_INVENTORY");
  const defaults=inventory.routes.filter(route=>route.dst==="default");
  const route=defaults[0];
  if(defaults.length!==1||route.gateway===undefined||
    (route.scope!==undefined&&route.scope!=="global")||
    (route.table!==undefined&&route.table!=="main")||
    (route.type!==undefined&&route.type!=="unicast"))return blocked("ROUTE_INVENTORY");
  const links=inventory.links.filter(link=>link.ifname===route.dev);
  if(links.length!==1||!plainUplink(links[0],bridges)||!validInterface(route.dev))return blocked("UPLINK");
  const denied=new Set<string>();
  for(const entry of inventory.routes){
    if(entry===route)continue;
    const range=destination(entry);
    if(!range)return blocked("ROUTE_INVENTORY");
    denied.add(range);
  }
  if(!denied.size||denied.size>256)return blocked("ROUTE_INVENTORY");
  return {status:"ROUTES_VERIFIED",uplink:route.dev,onLinkIpv4:[...denied].sort((a,b)=>a.localeCompare(b,"en"))};
}
function observe(read:RouteRead):RouteInventory{
  return {rules:read(["-j","-4","rule","show"]) as unknown[],
    routes:read(["-j","-4","route","show","table","all"]) as Route[],
    links:read(["-j","-d","link","show"]) as Link[]};
}
export function readStartupRoutes(bridges:readonly string[],read:RouteRead=localRead):Result{
  try{
    const first=observe(read);
    const result=reviewStartupRoutes(first,bridges);
    if(result.status==="BLOCKED")return result;
    if(!isDeepStrictEqual(first,observe(read)))return blocked("DRIFT");
    return result;
  }catch{
    return blocked("ROUTE_INVENTORY");
  }
}
