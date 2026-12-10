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
import {parseArgs} from "node:util";

const ALNUM="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";

/** Plain character-set check (no regular expression): first, then the rest, bounded length. */
function isName(value,{first=ALNUM,rest=ALNUM,max}){
  if(typeof value!=="string"||value.length===0||value.length>max)return false;
  const chars=[...value];
  const head=chars[0];
  return head!==undefined&&first.includes(head)&&chars.slice(1).every(char=>rest.includes(char));
}
const isSelector=value=>isName(value,{rest:ALNUM+"_-",max:100});
const isCloudflareId=value=>isName(value,{max:64});
const isTunnelName=value=>isName(value,{rest:ALNUM+"._-",max:63});
const SECRET_NAMES=new Set(["BETTER_AUTH_SECRET","KICAD_DB_PASSWORD"]);
const OPERATOR_PROVIDED=["GITHUB_CLIENT_ID","GITHUB_CLIENT_SECRET","KICAD_CLOUDFLARE_TUNNEL_TOKEN"];
const DEVICE_FLAGS=["PAIRING_DEVICE_API_ENABLED","CONNECTOR_WS_ENABLED",
  "CONNECTOR_OPERATOR_ONESHOT_ENABLED","CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED"];
const INGRESS_GROUP=["KICAD_TUNNEL_SUBNET","KICAD_TUNNEL_APP_IP","TRUSTED_CLOUDFLARED_PEERS"];
const DEFAULT_OCTETS=[29,30,31,28,27,26,25,24,23,22,21,20,19,18];

const EXECUTABLES={doppler:"doppler",docker:"docker"};

/**
 * Doppler reads its project and config from these variables, so operator
 * selections never become command-line arguments.
 */
function dopplerScope(project,config){
  if(!isSelector(project)||!isSelector(config))throw new Error("INVALID_DOPPLER_SELECTOR");
  return {DOPPLER_PROJECT:project,DOPPLER_CONFIG:config};
}
const SAFE_ARG_CHARS=new Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.{} -");

/** Keep only the characters our fixed argument vocabulary and validated names use. */
function cleanArgument(arg){
  return typeof arg==="string"?[...arg].filter(char=>SAFE_ARG_CHARS.has(char)).join(""):null;
}

/** Make operator-supplied text safe for a log line (no control characters). */
export function safeLine(text){
  return String(text).replace(/[^ -~]/g,"?");
}

/**
 * Run an allow-listed executable without a shell. Every argument is reduced to
 * a conservative character set and rejected if that changes it; values for the
 * child go through stdin.
 */
export function runProcess(command,args,options={}){
  return new Promise(resolve=>{
    const executable=Object.hasOwn(EXECUTABLES,command)?EXECUTABLES[command]:null;
    const cleaned=Array.isArray(args)?args.map(cleanArgument):[];
    if(!executable||!Array.isArray(args)||cleaned.some((arg,index)=>arg===null||arg!==args[index])){
      resolve({code:127,stdout:""});return;
    }
    let child;
    const env={...process.env,...options.env};
    try{child=spawn(executable,cleaned,{env,stdio:["pipe","pipe","ignore"],windowsHide:true});}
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
  const result=await run("doppler",["secrets","--only-names","--json"],{env:dopplerScope(project,config)});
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
  if(!isSelector(project)||!isSelector(config))throw new Error("INVALID_DOPPLER_SELECTOR");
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
      return lines.map(safeLine).join("\n");
    }};
}

/** Write each planned value; the value is sent on stdin, never as an argument. */
export async function applyDopplerPlan(plan,{run=runProcess}={}){
  const writeEntry=async entry=>{
    let result;
    try{
      result=await run("doppler",["secrets","set",entry.name,"--no-interactive","--silent"],
        {input:entry.value,env:dopplerScope(plan.project,plan.config)});
    }catch{
      throw new Error(`DOPPLER_WRITE_FAILED name=${entry.name}`);
    }
    if(result.code!==0)throw new Error(`DOPPLER_WRITE_FAILED name=${entry.name}`);
  };
  // Sequential on purpose: stop at the first failure and keep Doppler's change log ordered.
  await plan.entries.reduce((previous,entry)=>previous.then(()=>writeEntry(entry)),Promise.resolve());
}

// ---------------------------------------------------------------- Cloudflare
const API="https://api.cloudflare.com/client/v4";
const API_ORIGIN="https://api.cloudflare.com";
const seg=encodeURIComponent;

function cloudflareClient(fetchImpl,apiToken){
  return async(method,path,body)=>{
    const target=new URL(API+path);
    if(target.origin!==API_ORIGIN||!target.pathname.startsWith("/client/v4/"))
      throw new Error("INVALID_API_URL");
    const response=await fetchImpl(target.href,{method,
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

function validateTunnelInput({origin,appIp,accountId,zoneId,apiToken,tunnelName}){
  const url=validOrigin(origin);
  if(!isIPv4(appIp??""))throw new Error("INVALID_APP_IP");
  if(!isCloudflareId(accountId))throw new Error("INVALID_ACCOUNT_ID");
  if(!isCloudflareId(zoneId))throw new Error("INVALID_ZONE_ID");
  if(!apiToken)throw new Error("CLOUDFLARE_API_TOKEN_REQUIRED");
  const hostname=url.hostname;
  const name=tunnelName??`kicad-cloud-${hostname.replaceAll(".","-")}`;
  if(!isTunnelName(name))throw new Error("INVALID_TUNNEL_NAME");
  return {hostname,name};
}

function inZone(hostname,zoneName){
  return Boolean(zoneName)&&(hostname===zoneName||hostname.endsWith("."+zoneName));
}

/** Decide whether the hostname's DNS already points at the tunnel. */
function dnsState(records,hostname,existing){
  const sameName=Array.isArray(records)?records:[];
  const target=existing?`${existing.id}.cfargotunnel.com`:null;
  const matches=target!==null&&sameName.length===1&&sameName[0].type==="CNAME"&&sameName[0].content===target;
  if(sameName.length&&!matches)throw new Error("DNS_RECORD_CONFLICT");
  return {target,matches,hostname};
}

/**
 * Create or reuse one dedicated, remotely managed Tunnel, route the public
 * hostname to the pinned application IP and keep the tunnel token in Doppler.
 */
export async function provisionTunnel({apply=false,fetchImpl=fetch,store,...input}){
  const {hostname,name}=validateTunnelInput(input);
  const {appIp,accountId,zoneId,apiToken}=input;
  const api=cloudflareClient(fetchImpl,apiToken);
  const account=`/accounts/${seg(accountId)}`;
  const zonePath=`/zones/${seg(zoneId)}`;

  const zone=await api("GET",zonePath);
  if(!inZone(hostname,String(zone?.name??"")))throw new Error("HOSTNAME_NOT_IN_ZONE");

  const found=await api("GET",`${account}/cfd_tunnel?name=${seg(name)}&is_deleted=false`);
  const existing=(Array.isArray(found)?found:[]).find(tunnel=>tunnel?.name===name);
  if(existing&&existing.config_src!=="cloudflare")throw new Error("TUNNEL_NOT_REMOTELY_MANAGED");

  const records=await api("GET",`${zonePath}/dns_records?name=${seg(hostname)}`);
  const dns=dnsState(records,hostname,existing);

  const service=`http://${appIp}:8787`; // NOSONAR: private ingress network, never public
  const steps=[
    existing?`reuse tunnel ${name}`:`create tunnel ${name} (remotely managed)`,
    `route ${hostname} -> ${service}; every other host answers 404`,
    dns.matches?`keep CNAME ${hostname} -> ${dns.target}`
      :`create CNAME ${hostname} -> ${dns.target??"<new-tunnel-id>.cfargotunnel.com"} (proxied)`,
    "store the tunnel token in Doppler as KICAD_CLOUDFLARE_TUNNEL_TOKEN"
  ];
  if(!apply)return {applied:false,plan:steps};

  const tunnel=existing??await api("POST",`${account}/cfd_tunnel`,{name,config_src:"cloudflare"});
  const tunnelPath=`${account}/cfd_tunnel/${seg(tunnel.id)}`;
  await api("PUT",`${tunnelPath}/configurations`,
    {config:{ingress:[{hostname,service},{service:"http_status:404"}]}});
  if(!dns.matches)await api("POST",`${zonePath}/dns_records`,
    {type:"CNAME",name:hostname,content:`${tunnel.id}.cfargotunnel.com`,proxied:true,
     comment:"KiCad MCP Pro Cloud tunnel"});
  const token=await api("GET",`${tunnelPath}/token`);
  if(typeof token!=="string"||!token)throw new Error("TUNNEL_TOKEN_UNAVAILABLE");
  await store(token);
  return {applied:true,plan:steps,tunnelId:tunnel.id,hostname,createdTunnel:!existing,createdDns:!dns.matches};
}

/** Store the tunnel token in Doppler through stdin. */
export function dopplerTokenStore({project,config,run=runProcess}){
  const scope=dopplerScope(project,config);
  return async token=>{
    const result=await run("doppler",["secrets","set","KICAD_CLOUDFLARE_TUNNEL_TOKEN","--no-interactive","--silent"],
      {input:token,env:scope});
    if(result.code!==0)throw new Error("DOPPLER_WRITE_FAILED name=KICAD_CLOUDFLARE_TUNNEL_TOKEN");
  };
}

// ---------------------------------------------------------------- CLI entry points
// The command-line scripts only forward process state to these functions, so
// they can be tested with injected dependencies. Both return an exit code.
const INIT_USAGE="Usage: node scripts/init-doppler-config.mjs --origin https://HOST --project P --config C [--network NAME] [--apply]";
const PROVISION_USAGE="Usage: CLOUDFLARE_API_TOKEN=... doppler run -p P -c C -- node scripts/provision-cloudflare-tunnel.mjs --account-id A --zone-id Z --doppler-project P --doppler-config C [--name TUNNEL] [--apply]";

function failure(log,scope,error){
  log(safeLine(`${scope}: ${error instanceof Error?error.message:"FAILED"}`),"error");
  return 1;
}

export async function initDopplerCli({argv,platform,env,readHost,run=runProcess,log=()=>undefined}){
  try{
    const {values}=parseArgs({args:argv,strict:true,options:{origin:{type:"string"},project:{type:"string"},
      config:{type:"string"},network:{type:"string"},apply:{type:"boolean",default:false}}});
    if(!values.origin||!values.project||!values.config){log(INIT_USAGE,"error");return 2;}
    if(platform!=="linux")throw new Error("LINUX_DEPLOY_TARGET_REQUIRED (run this on the target device)");
    if(env.DOPPLER_TOKEN)
      throw new Error("UNSET_DOPPLER_TOKEN (use your own `doppler login`, not a read-only service token)");
    const plan=await planDopplerConfig({origin:values.origin,project:values.project,config:values.config,
      host:readHost(),run,...(values.network?{network:values.network}:{})});
    log(plan.describe());
    if(!values.apply){
      log("\nDry run: nothing was written. Re-run with --apply to store these values.");
      return 0;
    }
    await applyDopplerPlan(plan,{run});
    log(`\nStored ${plan.entries.length} value(s) in Doppler. Secret values were not printed.`);
    log("Next: create the GitHub OAuth app with the callback URL above, store its id/secret in Doppler,");
    log("then run scripts/provision-cloudflare-tunnel.mjs for the tunnel and DNS route.");
    return 0;
  }catch(error){return failure(log,"init-doppler-config",error);}
}

export async function provisionCli({argv,env,fetchImpl=fetch,run=runProcess,log=()=>undefined}){
  try{
    const {values}=parseArgs({args:argv,strict:true,options:{"account-id":{type:"string"},
      "zone-id":{type:"string"},"doppler-project":{type:"string"},"doppler-config":{type:"string"},
      name:{type:"string"},origin:{type:"string"},"app-ip":{type:"string"},
      apply:{type:"boolean",default:false}}});
    if(!values["account-id"]||!values["zone-id"]||!values["doppler-project"]||!values["doppler-config"]){
      log(PROVISION_USAGE,"error");return 2;
    }
    const report=await provisionTunnel({
      origin:values.origin??env.PUBLIC_ORIGIN,appIp:values["app-ip"]??env.KICAD_TUNNEL_APP_IP,
      accountId:values["account-id"],zoneId:values["zone-id"],apiToken:env.CLOUDFLARE_API_TOKEN,
      tunnelName:values.name,apply:values.apply,fetchImpl,
      store:dopplerTokenStore({project:values["doppler-project"],config:values["doppler-config"],run})});
    log(report.plan.map(line=>safeLine("  - "+line)).join("\n"));
    log(report.applied
      ?"\nApplied. The tunnel token is stored in Doppler and was not printed."
      :"\nDry run: Cloudflare was only read. Re-run with --apply to make these changes.");
    return 0;
  }catch(error){return failure(log,"provision-cloudflare-tunnel",error);}
}
