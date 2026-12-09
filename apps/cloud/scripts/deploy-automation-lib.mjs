// Operator-side deployment helpers. They prepare the Doppler configuration and
// the Cloudflare Tunnel that the existing Doppler-first installer consumes.
// Nothing here deploys code, opens a port or touches a running service.
//
// Safety rules shared by both helpers:
// - Read-only by default; mutations need an explicit --apply.
// - Secret values travel on stdin only, never in arguments or output.
// - Existing Doppler values and DNS records are never overwritten.
// - Errors name a stable code, never a response body or a credential.
import {createHash,randomBytes} from "node:crypto";
import {spawn} from "node:child_process";
import {isIPv4} from "node:net";

const SELECTOR=/^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$/;
const SECRET_NAMES=new Set(["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD"]);
const OPERATOR_PROVIDED=["GITHUB_CLIENT_ID","GITHUB_CLIENT_SECRET","KICAD_CLOUDFLARE_TUNNEL_TOKEN"];
const DEVICE_FLAGS=["PAIRING_DEVICE_API_ENABLED","CONNECTOR_WS_ENABLED",
  "CONNECTOR_OPERATOR_ONESHOT_ENABLED","CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED"];
const INGRESS_GROUP=["KICAD_TUNNEL_SUBNET","KICAD_TUNNEL_APP_IP","TRUSTED_CLOUDFLARED_PEERS"];
const DEFAULT_OCTETS=[29,30,31,28,27,26,25,24,23,22,21,20,19,18];

/** Run a process without a shell. Values for the child go through stdin. */
export function runProcess(command,args,options={}){
  return new Promise(resolve=>{
    let child;
    try{child=spawn(command,args,{stdio:["pipe","pipe","ignore"],windowsHide:true});}
    catch{resolve({code:127,stdout:""});return;}
    const chunks=[];
    child.stdout.on("data",chunk=>chunks.push(chunk));
    child.on("error",()=>resolve({code:127,stdout:""}));
    child.on("close",code=>resolve({code:code??1,stdout:Buffer.concat(chunks).toString("utf8")}));
    child.stdin.on("error",()=>undefined);
    child.stdin.end(options.input??"");
  });
}

function validOrigin(origin){
  let url;
  try{url=new URL(origin);}catch{throw new Error("INVALID_PUBLIC_ORIGIN");}
  if(url.protocol!=="https:"||url.origin!==origin||url.username||url.password||
     url.search||url.hash||url.pathname!=="/")throw new Error("INVALID_PUBLIC_ORIGIN");
  return url;
}

function ipv4ToInt(address){
  return address.split(".").reduce((n,part)=>n*256+Number(part),0);
}
function cidrRange(cidr){
  const [address,prefixText]=cidr.split("/");
  const prefix=Number(prefixText);
  if(!isIPv4(address)||!Number.isInteger(prefix)||prefix<0||prefix>32)return null;
  const size=2**(32-prefix);
  const start=Math.floor(ipv4ToInt(address)/size)*size;
  return [start,start+size-1];
}

/** First unused private /29 in 172.16.0.0/12, avoiding every known network. */
export function pickFreeSubnet(existing,{candidateOctets=DEFAULT_OCTETS}={}){
  const used=existing.map(cidrRange).filter(Boolean);
  for(const second of candidateOctets)
    for(let third=0;third<256;third++)
      for(let fourth=0;fourth<256;fourth+=8){
        const start=ipv4ToInt(`172.${second}.${third}.${fourth}`);
        const end=start+7;
        if(!used.some(([a,b])=>start<=b&&end>=a))return `172.${second}.${third}.${fourth}/29`;
      }
  throw new Error("NO_FREE_INGRESS_SUBNET");
}

async function existingSecretNames(run,project,config){
  const result=await run("doppler",["secrets","--only-names","--json","--project",project,"--config",config]);
  if(result.code!==0)throw new Error("DOPPLER_READ_FAILED");
  let parsed;
  try{parsed=JSON.parse(result.stdout);}catch{throw new Error("DOPPLER_READ_FAILED");}
  if(Array.isArray(parsed))return new Set(parsed.map(String));
  if(parsed&&typeof parsed==="object")return new Set(Object.keys(parsed));
  throw new Error("DOPPLER_READ_FAILED");
}

async function dockerSubnets(run){
  const listed=await run("docker",["network","ls","-q"]);
  if(listed.code!==0)throw new Error("DOCKER_REQUIRED");
  const ids=listed.stdout.split(/\s+/).filter(Boolean);
  if(!ids.length)return [];
  const inspected=await run("docker",["network","inspect","--format",
    "{{range .IPAM.Config}}{{.Subnet}} {{end}}",...ids]);
  if(inspected.code!==0)throw new Error("DOCKER_REQUIRED");
  return inspected.stdout.split(/\s+/).filter(value=>/^\d+\.\d+\.\d+\.\d+\/\d+$/.test(value));
}

/**
 * Build (never apply) the list of Doppler values this host needs. Values that
 * already exist in Doppler are left alone: rotating the database password or
 * the auth root secret after first use would orphan stored state.
 */
export async function planDopplerConfig({origin,project,config,host,run=runProcess,
  random=randomBytes,network="kicad_private_ingress"}){
  validOrigin(origin);
  if(!SELECTOR.test(project??"")||!SELECTOR.test(config??""))throw new Error("INVALID_DOPPLER_SELECTOR");
  if(!/^[A-Za-z][A-Za-z0-9_.-]{0,62}$/.test(network))throw new Error("INVALID_TUNNEL_NETWORK");
  if(!host?.hostname||!/^[a-f0-9]{32}$/.test(String(host.machineId??"").trim()))
    throw new Error("INVALID_DEPLOY_TARGET");
  const present=await existingSecretNames(run,project,config);
  const entries=[];const skipped=[];
  const want=(name,value,kind)=>{
    if(present.has(name)){skipped.push(name);return;}
    entries.push({name,value,kind,secret:SECRET_NAMES.has(name)});
  };
  const wantGroup=(names,make)=>{
    const have=names.filter(name=>present.has(name));
    if(have.length){skipped.push(...have);return;}
    for(const [name,value,kind] of make())entries.push({name,value,kind,secret:false});
  };
  want("PUBLIC_ORIGIN",origin,"given");
  want("OAUTH_ISSUER",origin+"/api/auth","derived");
  want("OAUTH_JWKS_URL",origin+"/api/auth/jwks","derived");
  want("OAUTH_AUDIENCE",origin+"/mcp","derived");
  want("AUTH_MODE","builtin","default");
  want("KICAD_DB_PASSWORD",random(32).toString("base64url"),"generated");
  want("BETTER_AUTH_SECRET",random(48).toString("base64url"),"generated");
  want("KICAD_DEPLOY_TARGET_HOST",host.hostname,"detected");
  want("KICAD_DEPLOY_TARGET_ID",createHash("sha256").update(String(host.machineId).trim()).digest("hex"),"detected");
  want("KICAD_TUNNEL_NETWORK",network,"default");
  if(!INGRESS_GROUP.some(name=>present.has(name))){
    const subnet=pickFreeSubnet(await dockerSubnets(run));
    const base=subnet.split("/")[0].split(".").map(Number);
    const at=offset=>`${base[0]}.${base[1]}.${base[2]}.${base[3]+offset}`;
    wantGroup(INGRESS_GROUP,()=>[
      ["KICAD_TUNNEL_SUBNET",subnet,"detected"],
      ["KICAD_TUNNEL_APP_IP",at(2),"derived"],
      ["TRUSTED_CLOUDFLARED_PEERS",at(3),"derived"]]);
  }else wantGroup(INGRESS_GROUP,()=>[]);
  for(const flag of DEVICE_FLAGS)want(flag,"false","default");
  want("CONNECTOR_INGRESS_MODE","cloudflare","default");
  const operatorMustProvide=OPERATOR_PROVIDED.filter(name=>!present.has(name));
  const githubCallback=origin+"/api/auth/callback/github";
  return {project,config,entries,skipped,operatorMustProvide,githubCallback,
    describe(){
      const lines=[`Doppler ${project}/${config}`];
      for(const entry of entries){
        const visible=entry.secret?"<redacted>":entry.value;
        lines.push(`  + ${entry.name.padEnd(38)} ${entry.kind.padEnd(9)} ${visible}`);
      }
      for(const name of skipped)lines.push(`  = ${name.padEnd(38)} kept (already set)`);
      for(const name of operatorMustProvide)lines.push(`  ! ${name.padEnd(38)} you must provide`);
      lines.push(`GitHub OAuth callback URL: ${githubCallback}`);
      return lines.join("\n");
    }};
}

/** Write each planned value; the value is sent on stdin, never as an argument. */
export async function applyDopplerPlan(plan,{run=runProcess}={}){
  for(const entry of plan.entries){
    let result;
    try{
      result=await run("doppler",["secrets","set",entry.name,"--project",plan.project,
        "--config",plan.config,"--no-interactive","--silent"],{input:entry.value});
    }catch{
      throw new Error(`DOPPLER_WRITE_FAILED name=${entry.name}`);
    }
    if(result.code!==0)throw new Error(`DOPPLER_WRITE_FAILED name=${entry.name}`);
  }
}

// ---------------------------------------------------------------- Cloudflare
const API="https://api.cloudflare.com/client/v4";
const ID=/^[A-Za-z0-9]{1,64}$/;
const TUNNEL_NAME=/^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$/;

function cloudflareClient(fetchImpl,apiToken){
  return async(method,path,body)=>{
    const response=await fetchImpl(API+path,{method,
      headers:{Authorization:`Bearer ${apiToken}`,"Content-Type":"application/json"},
      ...(body===undefined?{}:{body:JSON.stringify(body)})});
    let payload=null;
    try{payload=await response.json();}catch{/* handled below */}
    if(!response.ok||!payload?.success){
      const codes=(payload?.errors??[]).map(e=>e?.code).filter(Number.isInteger).join(",")||"none";
      throw new Error(`CLOUDFLARE_API_ERROR status=${response.status} codes=${codes}`);
    }
    return payload.result;
  };
}

/**
 * Create or reuse one dedicated, remotely managed Tunnel, route the public
 * hostname to the pinned application IP and keep the tunnel token in Doppler.
 */
export async function provisionTunnel({origin,appIp,accountId,zoneId,apiToken,tunnelName,
  apply=false,fetchImpl=fetch,store}){
  const url=validOrigin(origin);
  if(!isIPv4(appIp??""))throw new Error("INVALID_APP_IP");
  if(!ID.test(accountId??""))throw new Error("INVALID_ACCOUNT_ID");
  if(!ID.test(zoneId??""))throw new Error("INVALID_ZONE_ID");
  if(!apiToken)throw new Error("CLOUDFLARE_API_TOKEN_REQUIRED");
  const hostname=url.hostname;
  const name=tunnelName??`kicad-cloud-${hostname.replaceAll(".","-")}`;
  if(!TUNNEL_NAME.test(name))throw new Error("INVALID_TUNNEL_NAME");
  const api=cloudflareClient(fetchImpl,apiToken);

  const zone=await api("GET",`/zones/${zoneId}`);
  const zoneName=String(zone?.name??"");
  if(!zoneName||(hostname!==zoneName&&!hostname.endsWith("."+zoneName)))
    throw new Error("HOSTNAME_NOT_IN_ZONE");

  const found=await api("GET",`/accounts/${accountId}/cfd_tunnel?name=${encodeURIComponent(name)}&is_deleted=false`);
  const existing=(Array.isArray(found)?found:[]).find(tunnel=>tunnel?.name===name);
  if(existing&&existing.config_src!=="cloudflare")throw new Error("TUNNEL_NOT_REMOTELY_MANAGED");

  const records=await api("GET",`/zones/${zoneId}/dns_records?name=${encodeURIComponent(hostname)}`);
  const sameName=Array.isArray(records)?records:[];
  const target=existing?`${existing.id}.cfargotunnel.com`:null;
  const dnsOk=target!==null&&sameName.length===1&&sameName[0].type==="CNAME"&&sameName[0].content===target;
  if(sameName.length&&!dnsOk)throw new Error("DNS_RECORD_CONFLICT");

  const service=`http://${appIp}:8787`;
  const steps=[
    existing?`reuse tunnel ${name}`:`create tunnel ${name} (remotely managed)`,
    `route ${hostname} -> ${service}; every other host answers 404`,
    dnsOk?`keep CNAME ${hostname} -> ${target}`
      :`create CNAME ${hostname} -> ${target??"<new-tunnel-id>.cfargotunnel.com"} (proxied)`,
    "store the tunnel token in Doppler as KICAD_CLOUDFLARE_TUNNEL_TOKEN"
  ];
  if(!apply)return {applied:false,plan:steps};

  const tunnel=existing??await api("POST",`/accounts/${accountId}/cfd_tunnel`,
    {name,config_src:"cloudflare"});
  await api("PUT",`/accounts/${accountId}/cfd_tunnel/${tunnel.id}/configurations`,
    {config:{ingress:[{hostname,service},{service:"http_status:404"}]}});
  if(!dnsOk)await api("POST",`/zones/${zoneId}/dns_records`,
    {type:"CNAME",name:hostname,content:`${tunnel.id}.cfargotunnel.com`,proxied:true,
     comment:"KiCad MCP Pro Cloud tunnel"});
  const token=await api("GET",`/accounts/${accountId}/cfd_tunnel/${tunnel.id}/token`);
  if(typeof token!=="string"||!token)throw new Error("TUNNEL_TOKEN_UNAVAILABLE");
  await store(token);
  return {applied:true,plan:steps,tunnelId:tunnel.id,hostname,createdTunnel:!existing,createdDns:!dnsOk};
}

/** Store the tunnel token in Doppler through stdin. */
export function dopplerTokenStore({project,config,run=runProcess}){
  if(!SELECTOR.test(project??"")||!SELECTOR.test(config??""))throw new Error("INVALID_DOPPLER_SELECTOR");
  return async token=>{
    const result=await run("doppler",["secrets","set","KICAD_CLOUDFLARE_TUNNEL_TOKEN","--project",project,
      "--config",config,"--no-interactive","--silent"],{input:token});
    if(result.code!==0)throw new Error("DOPPLER_WRITE_FAILED name=KICAD_CLOUDFLARE_TUNNEL_TOKEN");
  };
}
