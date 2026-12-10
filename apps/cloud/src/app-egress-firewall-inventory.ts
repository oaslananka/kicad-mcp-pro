/** Read-only ordered filter inventory. Never install, remove, or persist rules. */
import {execFileSync} from "node:child_process";
import {validOwnedChain,type FirewallSnapshot} from "./app-egress-firewall-review.js";

type Rules=string[][];
type Chains=Map<string,Rules>;
type Inventory={snapshot:FirewallSnapshot;ownedExists:boolean};
type InventoryRead=(program:string,args:string[])=>string;
const builtins=new Set(["INPUT","FORWARD","OUTPUT"]);
const maxBytes=512*1024;
function invalid():never{throw new Error("INVALID_FIREWALL_INVENTORY");}
function tokens(line:string):string[]{
  if(!line.length||line.length>8192||[...line].some(c=>{
    const code=c.codePointAt(0)??0;
    return code<32||code===127;
  }))
    return invalid();
  const raw=line.match(/"(?:[^"\\]|\\["\\])*"|[^ \t"\\]+/g)??[];
  if(raw.join(" ")!==line)return invalid();
  return raw.map(value=>value.startsWith('"')?JSON.parse(value) as string:value);
}
function declareChain(chains:Chains,action:string,name:string,rest:string[]):void{
  if(!name||chains.has(name)||!/^\w[\w.-]{0,27}$/.test(name))return invalid();
  if(action==="-P"){
    if(!builtins.has(name)||rest.length!==1||!["ACCEPT","DROP"].includes(rest[0]))return invalid();
  }else if(builtins.has(name)||rest.length!==0)return invalid();
  chains.set(name,[]);
}
function parseFilter(listing:string):Chains{
  if(Buffer.byteLength(listing)>maxBytes||!listing.endsWith("\n"))return invalid();
  const chains:Chains=new Map();
  for(const line of listing.slice(0,-1).split("\n")){
    const [action,name,...rest]=tokens(line);
    if(action==="-P"||action==="-N")declareChain(chains,action,name,rest);
    else if(action==="-A"){
      const rules=chains.get(name);
      if(!rules||rest.length===0)return invalid();
      rules.push(rest);
    }else return invalid();
  }
  for(const name of [...builtins,"DOCKER-USER"])if(!chains.has(name))return invalid();
  return chains;
}
function checkForeignReferences(chains:Chains,owned:string,allowOwnedHooks:boolean):void{
  for(const [name,rules] of chains){
    if(allowOwnedHooks&&(name==="DOCKER-USER"||name===owned))continue;
    if(rules.some(rule=>rule.some((token,index)=>
      ["-j","-g","--jump","--goto"].includes(token)&&rule.at(index+1)===owned)))return invalid();
  }
}
function baseFilter(chains:Chains){
  const required=(name:string)=>chains.get(name)??invalid();
  return {forward:required("FORWARD"),dockerUser:required("DOCKER-USER"),input:required("INPUT")};
}
export function parseFirewallInventory(backend:string,chain:string,ipv4:string,ipv6:string):Inventory{
  if(backend!=="iptables"||!validOwnedChain(chain))return invalid();
  const v4=parseFilter(ipv4);
  const v6=parseFilter(ipv6);
  if(v6.has(chain))return invalid();
  checkForeignReferences(v4,chain,true);
  checkForeignReferences(v6,chain,false);
  return {ownedExists:v4.has(chain),snapshot:{backend,chain,
    ipv4:{...baseFilter(v4),owned:v4.get(chain)??[]},ipv6:baseFilter(v6)}};
}
function readCommand(program:string,args:string[]):string{
  return execFileSync(program,args,{encoding:"utf8",timeout:5_000,maxBuffer:maxBytes,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"},stdio:["ignore","pipe","pipe"]});
}
export function readFirewallInventory(chain:string,read:InventoryRead=readCommand):Inventory{
  if(!validOwnedChain(chain))return invalid();
  const backend=JSON.parse(read("/usr/bin/docker",["--host","unix:///var/run/docker.sock",
    "info","--format","{{json .FirewallBackend}}"])) as {Driver?:unknown}|null;
  if(backend?.Driver!=="iptables")return invalid();
  return parseFirewallInventory(backend.Driver,chain,
    read("/usr/sbin/iptables",["-t","filter","-S"]),
    read("/usr/sbin/ip6tables",["-t","filter","-S"]));
}
