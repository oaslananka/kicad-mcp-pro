import {createHash,scryptSync} from "node:crypto";
import {isIPv4} from "node:net";
import {hostname} from "node:os";
import {readFileSync} from "node:fs";
// Read public deployment selectors from Doppler-injected environment.
// Never print the full environment, access tokens or credential-bearing URLs.
const origin=process.env.PUBLIC_ORIGIN??"";
let parsed;
try { parsed=new URL(origin); } catch { throw new Error("PUBLIC_ORIGIN_REQUIRED"); }
if(parsed.protocol!=="https:"||parsed.origin!==origin||parsed.username||parsed.password||
   parsed.search||parsed.hash||parsed.pathname!=="/")
  throw new Error("INVALID_PUBLIC_ORIGIN");
const network=process.env.KICAD_TUNNEL_NETWORK??"";
if(!/^[A-Za-z][A-Za-z0-9_.-]{0,62}$/.test(network))
  throw new Error("INVALID_TUNNEL_NETWORK");
const subnet=process.env.KICAD_TUNNEL_SUBNET??"";
const appIp=process.env.KICAD_TUNNEL_APP_IP??"";
const peerIp=process.env.TRUSTED_CLOUDFLARED_PEERS??"";
function checkIngress(){
  const [address,prefix,...extra]=subnet.split("/");
  if(extra.length||prefix!=="29"||!isIPv4(address)||!isIPv4(appIp)||!isIPv4(peerIp))
    throw new Error("DEDICATED_INGRESS_ADDRESSES_REQUIRED");
  const parts=address.split(".").map(Number);
  const [a,b,c,d]=parts;
  const privateSubnet=a===10||(a===172&&b>=16&&b<=31)||(a===192&&b===168);
  if(!privateSubnet||d%8!==0)throw new Error("INVALID_PRIVATE_INGRESS_SUBNET");
  const valid=ip=>{
    const [x,y,z,last]=ip.split(".").map(Number);
    return x===a&&y===b&&z===c&&last>d+1&&last<d+7;
  };
  if(!valid(appIp)||!valid(peerIp)||appIp===peerIp)
    throw new Error("INVALID_PRIVATE_INGRESS_PEERS");
}
const githubId=process.env.GITHUB_CLIENT_ID??"";
const githubSecret=process.env.GITHUB_CLIENT_SECRET??"";
const googleId=process.env.GOOGLE_CLIENT_ID??"";
const googleSecret=process.env.GOOGLE_CLIENT_SECRET??"";
const github=Boolean(githubId&&githubSecret);
const google=Boolean(googleId&&googleSecret);
function checkTarget(){
  if(process.platform!=="linux")throw new Error("LINUX_DEPLOY_TARGET_REQUIRED");
  const host=process.env.KICAD_DEPLOY_TARGET_HOST??"";
  const expected=process.env.KICAD_DEPLOY_TARGET_ID??"";
  if(!host||host!==hostname()||!/^[a-f0-9]{64}$/.test(expected))throw new Error("DEPLOY_TARGET_MISMATCH");
  const machine=readFileSync("/etc/machine-id","utf8").trim();
  if(!/^[a-f0-9]{32}$/.test(machine)||createHash("sha256").update(machine).digest("hex")!==expected)
    throw new Error("DEPLOY_TARGET_MISMATCH");
  if(["ops_internal","coolify","bridge","host","none"].includes(network))throw new Error("DEDICATED_INGRESS_REQUIRED");
}
function checkProviderPairs(){
  if(Boolean(githubId)!==Boolean(githubSecret)||Boolean(googleId)!==Boolean(googleSecret))
    throw new Error("INCOMPLETE_OAUTH_PROVIDER_CREDENTIALS");
}
// Same rules as src/review-sign-in.ts: a bad value would stop the new app.
function checkReviewSignIn(){
  const hash=process.env.REVIEW_SIGN_IN_PASSWORD_HASH??"",until=process.env.REVIEW_SIGN_IN_UNTIL??"";
  if(!hash&&!until)return;
  const day=Date.parse(until+"T00:00:00Z");
  const realDay=/^\d{4}-\d{2}-\d{2}$/.test(until)&&Number.isFinite(day)&&
    new Date(day).toISOString().slice(0,10)===until;
  if(!/^[a-f0-9]{32}:[a-f0-9]{128}$/.test(hash)||!realDay||day-Date.now()>90*86_400_000)
    throw new Error("INVALID_REVIEW_SIGN_IN");
}
// Same rules as src/account-plans.ts. The key itself is never printed.
function checkBilling(){
  const url=(process.env.BILLING_SERVICE_URL??"").trim(),token=(process.env.BILLING_SERVICE_TOKEN??"").trim();
  if(!url&&!token)return;
  const parsed=URL.canParse(url)?new URL(url):null;
  if(!token||parsed?.protocol!=="https:"||parsed.username||parsed.password||parsed.search||parsed.hash)
    throw new Error("INVALID_BILLING_SETTINGS");
}
const kind=process.argv[2];
if(kind==="origin")process.stdout.write(origin+"\n");
else if(kind==="network")process.stdout.write(network+"\n");
else if(kind==="subnet"){checkIngress();process.stdout.write(subnet+"\n");}
else if(kind==="target"){
  checkTarget();
  process.stdout.write("Configured deployment target verified\n");
}else if(kind==="google"){
  checkProviderPairs();
  process.stdout.write(String(google)+"\n");
}else if(["validate","fingerprint","runtime-fingerprint"].includes(kind)){
  checkProviderPairs();
  checkIngress();
  // The fresh-VPS contract serves a first-party OAuth login, not an
  // externally provisioned identity system. Legacy production can continue
  // using AUTH_MODE=external; only this fresh-install validator is strict.
  const auth=process.env.AUTH_MODE??"";
  const allowedBootstrapAuthModes=new Set(["builtin"]);
  if(!allowedBootstrapAuthModes.has(auth))
    throw new Error("NEW_VPS_REQUIRES_BUILTIN_AUTH");
  const issuer=process.env.OAUTH_ISSUER??"",jwks=process.env.OAUTH_JWKS_URL??"";
  const audience=process.env.OAUTH_AUDIENCE??"";
  if(audience!==origin+"/mcp")throw new Error("OAUTH_AUDIENCE_MISMATCH");
  if(issuer!==origin+"/api/auth"||jwks!==origin+"/api/auth/jwks")
    throw new Error("BUILTIN_OAUTH_ORIGIN_MISMATCH");
  for(const value of [issuer,jwks]){
    let url;try{url=new URL(value);}catch{throw new Error("INVALID_OAUTH_URL");}
    if(url.protocol!=="https:"||url.username||url.password)throw new Error("INVALID_OAUTH_URL");
  }
  if(!(process.env.KICAD_DB_PASSWORD??""))throw new Error("KICAD_DB_PASSWORD_REQUIRED");
  // Better Auth itself refuses secrets shorter than 32 characters. Catch
  // mismatched Doppler configs before any database or network is allocated.
  if((process.env.BETTER_AUTH_SECRET??"").length<32)
    throw new Error("BETTER_AUTH_SECRET_TOO_SHORT");
  if(!github)throw new Error("BUILTIN_GITHUB_OAUTH_CREDENTIALS_REQUIRED");
  // Mirror the application's HTTPS-only origin allowlist validation. This
  // prevents a malformed optional Doppler value from crashing the new app
  // only after the database and ingress have already been provisioned.
  for(const entry of (process.env.ALLOWED_ORIGINS??"").split(",")){
    const value=entry.trim();
    if(!value)continue;
    let allowed;
    try{allowed=new URL(value);}catch{throw new Error("INVALID_ALLOWED_ORIGINS");}
    if(allowed.protocol!=="https:"||allowed.origin!==value||
       allowed.username||allowed.password)
      throw new Error("INVALID_ALLOWED_ORIGINS");
  }
  const deviceFlags=[
    ["PAIRING_DEVICE_API_ENABLED",process.env.PAIRING_DEVICE_API_ENABLED??null],
    ["CONNECTOR_WS_ENABLED",process.env.CONNECTOR_WS_ENABLED??null],
    ["CONNECTOR_OPERATOR_ONESHOT_ENABLED",process.env.CONNECTOR_OPERATOR_ONESHOT_ENABLED??null],
    ["CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED",process.env.CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED??null],
    ["CONNECTOR_MANAGED_READ_ENABLED",process.env.CONNECTOR_MANAGED_READ_ENABLED??null],
    ["CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED",process.env.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED??null],
    ["CLOUD_MCP_DIRECT_TOOL_PILOT",process.env.CLOUD_MCP_DIRECT_TOOL_PILOT??null],
    ["CLOUD_MCP_PREVIEW_TOOLS",process.env.CLOUD_MCP_PREVIEW_TOOLS??null],
    ["CLOUD_MCP_EXTRA_TOOLS",process.env.CLOUD_MCP_EXTRA_TOOLS??null]
  ];
  for(const [,configured] of deviceFlags){
    const value=configured??"false";
    if(!["true","false"].includes(value))throw new Error("INVALID_DEVICE_FLAG");
    if(kind!=="runtime-fingerprint"&&value==="true")throw new Error("DEVICE_ROLLOUT_REQUIRES_SEPARATE_SECURITY_ACCEPTANCE");
  }
  if(!["","true","false"].includes(process.env.OPEN_SIGN_UP??""))
    throw new Error("INVALID_OPEN_SIGN_UP");
  const domainToken=process.env.OPENAI_APPS_CHALLENGE??"";
  if(domainToken&&!/^[\w.~+/=-]{8,512}$/.test(domainToken))
    throw new Error("INVALID_OPENAI_APPS_CHALLENGE");
  checkReviewSignIn();
  checkBilling();
  // Somebody must be able to block an account once everyone can sign in.
  if(process.env.OPEN_SIGN_UP==="true"&&!(process.env.OWNER_ALLOWED_EMAILS??"").trim())
    throw new Error("OPEN_SIGN_UP_REQUIRES_OWNER_ALLOWLIST");
  // Remote editing is deployment-wide. Opening it to everyone is a separate,
  // explicit choice (OPEN_SIGN_UP), never the result of an empty owner list.
  if(process.env.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED==="true"&&
     !(process.env.OWNER_ALLOWED_EMAILS??"").trim())
    throw new Error("NATIVE_WRITE_REQUIRES_OWNER_ALLOWLIST");
  // The app refuses to start otherwise; say so before anything is deployed.
  if(process.env.CLOUD_MCP_DIRECT_TOOL_PILOT==="true"&&
     (process.env.CONNECTOR_MANAGED_READ_ENABLED!=="true"||
      process.env.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED!=="true"))
    throw new Error("NAMED_TOOLS_REQUIRE_MANAGED_READ_AND_WRITE");
  if(process.env.CLOUD_MCP_PREVIEW_TOOLS==="true"&&
     process.env.CLOUD_MCP_DIRECT_TOOL_PILOT!=="true")
    throw new Error("PREVIEW_TOOLS_REQUIRE_NAMED_TOOLS");
  if(process.env.CLOUD_MCP_EXTRA_TOOLS==="true"&&
     process.env.CLOUD_MCP_DIRECT_TOOL_PILOT!=="true")
    throw new Error("EXTRA_TOOLS_REQUIRE_NAMED_TOOLS");
  if(kind!=="validate"){
    // No raw credentials are emitted or persisted. Derive the entire config
    // fingerprint directly with memory-hard scrypt, not with a fast hash of
    // a password-bearing record. The production-random Better Auth root is
    // the private salt; all inputs stay inside this short-lived process.
    // Keep every eligible environment field explicitly enumerated.
    const values=[
      ["PUBLIC_ORIGIN",origin],
      ["OAUTH_ISSUER",issuer],["OAUTH_JWKS_URL",jwks],
      ["OAUTH_AUDIENCE",audience],
      ["KICAD_DB_PASSWORD",process.env.KICAD_DB_PASSWORD??null],
      ["AUTH_MODE",auth],
      ["BETTER_AUTH_SECRET",process.env.BETTER_AUTH_SECRET??null],
      ["GITHUB_CLIENT_ID",githubId],["GITHUB_CLIENT_SECRET",githubSecret],
      ["GOOGLE_CLIENT_ID",googleId],["GOOGLE_CLIENT_SECRET",googleSecret],
      ["OWNER_ALLOWED_EMAILS",process.env.OWNER_ALLOWED_EMAILS??null],
      ["OPEN_SIGN_UP",process.env.OPEN_SIGN_UP??null],
      ["OPENAI_APPS_CHALLENGE",process.env.OPENAI_APPS_CHALLENGE??null],
      ["REVIEW_SIGN_IN_PASSWORD_HASH",process.env.REVIEW_SIGN_IN_PASSWORD_HASH??null],
      ["REVIEW_SIGN_IN_UNTIL",process.env.REVIEW_SIGN_IN_UNTIL??null],
      ["BILLING_SERVICE_URL",process.env.BILLING_SERVICE_URL??null],
      ["BILLING_SERVICE_TOKEN",process.env.BILLING_SERVICE_TOKEN??null],
      ["MANAGEMENT_CLIENT_ID",process.env.MANAGEMENT_CLIENT_ID??null],
      ["ALLOWED_ORIGINS",process.env.ALLOWED_ORIGINS??null],
      ["KICAD_TUNNEL_NETWORK",network],
      ["KICAD_TUNNEL_SUBNET",subnet],["KICAD_TUNNEL_APP_IP",appIp],
      ["KICAD_DEPLOY_TARGET_HOST",process.env.KICAD_DEPLOY_TARGET_HOST??null],
      ["KICAD_DEPLOY_TARGET_ID",process.env.KICAD_DEPLOY_TARGET_ID??null],
      ["KICAD_CLOUDFLARE_TUNNEL_TOKEN",process.env.KICAD_CLOUDFLARE_TUNNEL_TOKEN??null],
      ...deviceFlags,
      ["CONNECTOR_INGRESS_MODE",process.env.CONNECTOR_INGRESS_MODE??null],
      ["TRUSTED_CLOUDFLARED_PEERS",process.env.TRUSTED_CLOUDFLARED_PEERS??null]
    ];
    const digest=scryptSync(
      JSON.stringify(values),process.env.BETTER_AUTH_SECRET,32
    ).toString("hex");
    process.stdout.write(digest+"\n");
  }else{
    process.stdout.write("Portable runtime configuration valid (secrets not printed)\n");
  }
}else throw new Error("Usage: portable-config.mjs origin|network|subnet|target|google|validate|fingerprint|runtime-fingerprint");
