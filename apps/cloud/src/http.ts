import { randomUUID } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { Config } from "./config.js";
import type { Inventory } from "./store.js";
import { createCloudMcpHandler } from "./mcp.js";
import type { Verifier } from "./auth.js";
import type { GrantManagement, AccessMode } from "./grants.js";
import type { Identity } from "./identity.js";
import { browserResponse } from "./browser.js";
import { consentResponse } from "./consent.js";
import { connectionsResponse } from "./connections.js";
import {devicesResponse,type DeviceManagementPort,type ManagedReadPort} from "./devices.js";
import {pairingBrowserResponse} from "./pairing-browser.js";
import type {PairingReviewPort} from "./pairing-review.js";
import {handlePairingDeviceRequest} from "./pairing-device-http.js";
import type {PairingDevicePort} from "./pairing-device-api.js";
import type {RequestSourceResolver} from "./trusted-ingress.js";
import { oauthProviderResponse } from "./oauth-error.js";
import { renderLanding } from "./browser-ui.js";
import { uiCss } from "./ui-styles.js";
import {adminNavContext,appearanceContext,readAppearance,appearanceSelection,appearanceCookie} from "./appearance.js";
import {isCloudServiceOwner} from "./owner-admin.js";
import {publicAsset} from "./public-assets.js";
import {pairingReviewClient} from "./pairing-review-client.js";
import {deviceProjectsClient} from "./device-projects-client.js";
import {pairingLoginContinuationClient} from "./pairing-login-continuation.js";
import {copyValueClient} from "./copy-value.js";
import {ownerApiResponse,cliApproveResponse,type PgOwnerApiAccess} from "./owner-api.js";
import {matchToolCalls,type PgUsage} from "./usage.js";
import type {TrustedOAuthReadIdentity} from "./connector-read-gate.js";
import type {PreparedOwnerSummary,SummaryReadResult,PreparedOwnerDrc,DrcReadResult,
  PreparedOwnerInspection,InspectionReadResult,
  PreparedOwnerBoardCounts,BoardCountsReadResult,
  PreparedOwnerSchematicCounts,SchematicCountsReadResult} from "./connector-ws.js";
import {OwnerSummaryHttpPreparations} from "./owner-summary-http-preparations.js";
import type {ConnectorCapabilityClaim} from "./connector-capability-claim.js";

type SummaryRelay={
  localFolders?:import("./connector-ws.js").LocalFolderPort;
  isDeviceConnected?:(ownerSub:string,deviceId:string)=>boolean;
  getDeviceCapabilityClaim?:(ownerSub:string,deviceId:string)=>ConnectorCapabilityClaim|null;
  prepareOwnerSummary:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerSummary|null;
  requestSummary:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedOwnerSummary)=>Promise<SummaryReadResult|null>;
  prepareOwnerDrc?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerDrc|null;
  requestDrc?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedOwnerDrc)=>Promise<DrcReadResult|null>;
  prepareOwnerInspection?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerInspection|null;
  requestInspection?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedOwnerInspection)=>Promise<InspectionReadResult|null>;
  prepareOwnerBoardCounts?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerBoardCounts|null;
  requestBoardCounts?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedOwnerBoardCounts)=>Promise<BoardCountsReadResult|null>;
  prepareOwnerSchematicCounts?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerSchematicCounts|null;
  requestSchematicCounts?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedOwnerSchematicCounts)=>Promise<SchematicCountsReadResult|null>;
  prepareWriteRevisions?:(ownerSub:string,deviceId:string,
    projectId:string)=>Promise<import("./connector-ws.js").PreparedWriteRevisions|null>;
  requestWrite?:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,proof:object,persistToDisk:boolean)=>Promise<import("./connector-ws.js").WriteOperationResult|null>;
  getTrustedContext?:(ownerSub:string,
    deviceId:string)=>import("./connector-read-gate.js").TrustedConnectorContext|null;
  requestMcp?:(oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string,
    request:Readonly<{requestId:string;method:"catalog"|"call";offset?:number;
      toolName?:string;argumentsJson?:string;proof?:object}>)
      =>Promise<import("./connector-ws.js").GenericMcpReply|null>;
};
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

const MAX_BODY = 1024 * 1024;
const noCache = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
function json(res: ServerResponse, code: number, body: object, headers: Record<string,string> = {}) {
  res.writeHead(code, { ...noCache, ...headers, "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(body));
}
function deny(res: ServerResponse, code: number, error: string) {
  json(res, code, { error });
}
function bearerChallenge(config: Config) {
  return 'Bearer resource_metadata="' + config.publicOrigin + '/.well-known/oauth-protected-resource", scope="projects:read"';
}
async function requestBody(req: IncomingMessage): Promise<Buffer> {
  let length = 0;
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    const data = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    length += data.length;
    if (length > MAX_BODY) throw new Error("REQUEST_TOO_LARGE");
    chunks.push(data);
  }
  return Buffer.concat(chunks);
}
async function appearanceRequest(req:IncomingMessage,res:ServerResponse,origin:string):Promise<void>{
  if(req.method!=="POST"){
    json(res,405,{error:"method_not_allowed"},{Allow:"POST"});return;
  }
  if(req.headers.origin!==origin){deny(res,403,"origin_not_allowed");return;}
  if(req.headers["content-type"]?.split(";")[0].trim()!=="application/x-www-form-urlencoded"){
    deny(res,415,"unsupported_media_type");return;
  }
  const choice=appearanceSelection((await requestBody(req)).toString("utf8"));
  if(!choice){deny(res,400,"invalid_appearance");return;}
  res.writeHead(303,{...noCache,Location:choice.returnTo,"Set-Cookie":appearanceCookie(choice.mode,origin)});
  res.end();
}
function validHost(req: IncomingMessage, publicOrigin: string): boolean {
  const expected = new URL(publicOrigin);
  const host = req.headers.host;
  if (typeof host !== "string" || host.includes(",") || host.includes("@")) return false;
  if (host === expected.host) return true;
  if (expected.hostname === "127.0.0.1") return /^127\.0\.0\.1:[0-9]{1,5}$/.test(host);
  if (expected.hostname === "localhost") return /^localhost:[0-9]{1,5}$/.test(host);
  return false;
}
function validOrigin(req: IncomingMessage, config: Config): boolean {
  const origin = req.headers.origin;
  return origin === undefined || (typeof origin === "string" &&
    (origin === config.publicOrigin || config.allowedOrigins.includes(origin)));
}

// Fixed stage labels are safe for server-side diagnostics. Never include
// client identifiers, OAuth credentials, signed proofs or PCB contents.
export type CloudWriteBlockStage=
  "connector_not_ready"|"policy_denied"|"revisions_unavailable"|
  "reservation_denied"|"signing_failed"|"transport_no_result"|
  "response_mismatch"|"postgrant_revoked";
export type CloudHttpServices={
  grants?:GrantManagement;
  identity?:Pick<Identity,"handler"> & Partial<Pick<Identity,"api">>;
  /** Only passed from strictly loopback-gated local sandbox identity. */
  localDevWorkspace?:boolean;
  devices?:DeviceManagementPort;
  managedRead?:ManagedReadPort;
  managedNativeReadEnabled?:boolean;
  pairings?:PairingReviewPort;
  pairingDevice?:PairingDevicePort;
  deviceSource?:RequestSourceResolver;
  summaryRelay?:()=>SummaryRelay|null;
  // Browser-approved command-line management access. Absent unless a
  // database-backed token store and built-in identity are configured.
  ownerApi?:PgOwnerApiAccess;
  // Observation-only tool-call telemetry for the served MCP surface.
  // Missing tables or failures never fail a tool call.
  usage?:PgUsage;
  ownerAdmin?:import("./owner-admin.js").OwnerAdminServices;
  // Metadata-only, owner-granted + manually started local one-shot pilot.
  // Never enable this from an untrusted request or merely from WS presence.
  mcpProjectPresenceEnabled?:boolean;
  // Extra, default-OFF owner-foreground native DRC *counts only*.
  mcpProjectNativeDrcEnabled?:boolean;
  mcpProjectInspectionEnabled?:boolean;
  mcpProjectBoardCountsEnabled?:boolean;
  mcpProjectSchematicCountsEnabled?:boolean;
  mcpProjectWriteEnabled?:boolean;
  /** Optional authenticated generic MCP bridge, reusing the local server. */
  mcpGenericBridgeEnabled?:boolean;
  /** Reviewed independent MCP tool pilot, off unless Cloud operator enables it. */
  mcpDirectToolPilotEnabled?:boolean;
  writePreflight?:import("./connector-write-preflight.js").PgConnectorWritePreflight;
  writeIssuer?:import("./connector-write-issuer.js").OfflineWriteProofIssuer;
  /** Observation only: failures must never affect signed-write decisions. */
  onWriteBlocked?:(stage:CloudWriteBlockStage)=>void;
  // Trusted Cloud-to-owner HTTPS delivery only. If absent, /prepare
  // cannot claim success; a bearer client must never self-register scope.
  ownerIntentDelivery?:(scope:PreparedOwnerSummary)=>Promise<string|null>;
};

/** A native reply is not a successful edit until the requested outcome is evidenced.
 * Keep both native and disk flags in failure responses: a failed save can still
 * leave an unsaved edit in the live KiCad editor.
 */
function writeOutcomeIssue(
  result: import("./connector-ws.js").WriteOperationResult,
  saveRequested: boolean
):string|undefined {
  if(!result.nativeCommitted)return "native_commit_not_confirmed";
  if(saveRequested){
    if(!result.savedToDisk)return "disk_save_not_confirmed";
    if(!result.diskBoardSha256)return "disk_hash_not_confirmed";
  }else if(result.savedToDisk){
    return "unexpected_disk_save";
  }
  return undefined;
}

/** Never advertise native writes before signed proof + DB authorization
 * path is fully configured. Discovery alone does not grant OAuth permissions.
 */
function nativeWriteReady(services:CloudHttpServices):boolean{
  if(services.mcpProjectWriteEnabled!==true||
     typeof services.writeIssuer!=="function"||!services.writePreflight)
    return false;
  const relay=services.summaryRelay?.();
  return typeof relay?.prepareWriteRevisions==="function"&&
    typeof relay.requestWrite==="function"&&
    typeof relay.getTrustedContext==="function";
}

/** Named optional services prevent misleading positional dependency wiring. */
export function createHttpServer(
  config:Config,inventory:Inventory,verify:Verifier,services:CloudHttpServices={}
):Server{
  const preparations=new OwnerSummaryHttpPreparations();
  return createServer((req,res)=>{
    void (async()=>{
      const adminNav=await ownerAdminNavVisible(req,services);
      await appearanceContext.run(readAppearance(req.headers.cookie),()=>
        adminNavContext.run(adminNav,()=>
          handleRequest(req,res,config,inventory,verify,services,preparations)));
    })().catch(()=>{
      if(!res.headersSent)deny(res,500,"internal_error");
      else res.end();
    });
  });
}

async function ownerAdminNavVisible(req:IncomingMessage,services:CloudHttpServices):Promise<boolean>{
  const admin=services.ownerAdmin;
  const identity=services.identity;
  if(!admin||!identity?.api?.getSession||!req.headers.cookie)return false;
  try{
    const session=await identity.api.getSession({headers:new Headers({cookie:req.headers.cookie})});
    if(!session?.user)return false;
    let email=session.user.email??undefined;
    let verified=session.user.emailVerified===true;
    if(session.user.id){
      const account=await admin.store.account(session.user.id);
      if(account){
        email=account.email;
        verified=account.emailVerified;
      }
    }
    return isCloudServiceOwner(admin.allowlist,email,verified);
  }catch{
    return false;
  }
}

async function handleRequest(
  req:IncomingMessage,res:ServerResponse,config:Config,inventory:Inventory,
  verify:Verifier,services:CloudHttpServices,
  preparations:OwnerSummaryHttpPreparations
):Promise<void>{
    const {grants,identity,devices,pairings,pairingDevice,deviceSource,summaryRelay}=services;
    try {
      const path = new URL(req.url ?? "/", config.publicOrigin).pathname;
      // These GET routes only render the public sign-in form or redirect to it.
      // Navigation is safe even if an extension attaches an opaque Origin.
      // Stateful POSTs, OAuth callbacks and all other routes keep strict Origin checks.
      const publicLoginNavigation = req.method === "GET" &&
        (path === "/sign-in" || path === "/auth/start/github" || path === "/auth/start/google");
      if (!validHost(req, config.publicOrigin) ||
          (!publicLoginNavigation && !validOrigin(req, config))) {
        deny(res, 403, "origin_or_host_not_allowed");
        return;
      }
      if(path==="/appearance"){
        await appearanceRequest(req,res,config.publicOrigin);
        return;
      }
      if(pairingDevice&&await handlePairingDeviceRequest(req,res,pairingDevice,
        deviceSource??(()=>null),config.publicOrigin))return;
      // Public icon and agent-discovery files only. Fixed allowlist in
      // public-assets.ts prevents filesystem traversal and private data reads.
      const publicFile=publicAsset(path);
      if(publicFile && req.method==="GET"){
        res.writeHead(200,{"Content-Type":publicFile.contentType,
          "Cache-Control":"public, max-age=3600","X-Content-Type-Options":"nosniff",
          ...(path==="/index.md"?{"Link":'</>; rel="canonical", </llms.txt>; rel="describedby"'}:{})});
        res.end(publicFile.body);
        return;
      }
      if (path === "/assets/pairing-login-continuation.js" && req.method === "GET") {
        res.writeHead(200,{...noCache,"Content-Type":"text/javascript; charset=utf-8",
          "Referrer-Policy":"no-referrer"});
        res.end(pairingLoginContinuationClient);
        return;
      }
      if (path === "/assets/pairing-review.js" && req.method === "GET") {
        res.writeHead(200,{...noCache,"Content-Type":"text/javascript; charset=utf-8",
          "Referrer-Policy":"no-referrer"});
        res.end(pairingReviewClient);
        return;
      }
      if (path === "/assets/copy-value.js" && req.method === "GET") {
        res.writeHead(200,{...noCache,"Content-Type":"text/javascript; charset=utf-8",
          "Referrer-Policy":"no-referrer"});
        res.end(copyValueClient);
        return;
      }
      // Read-only static UI script used by the production device project
      // dialogs as well as the local sandbox. It never contains owner data.
      if (path === "/assets/device-projects.js" && req.method === "GET"){
        res.writeHead(200,{...noCache,"Content-Type":"text/javascript; charset=utf-8",
          "Referrer-Policy":"no-referrer"});
        res.end(deviceProjectsClient);
        return;
      }
      if (path === "/assets/ui.css" && req.method === "GET") {
        res.writeHead(200,{...noCache,"Content-Type":"text/css; charset=utf-8"});
        res.end(uiCss);
        return;
      }
      if (identity && (path === "/devices/projects/browse" ||
        path === "/devices/projects/select" || path === "/devices/projects/rename" ||
        path === "/sign-in" || path === "/account" || path === "/overview" || path === "/usage" || path === "/projects" || path === "/settings" || path === "/admin" || path === "/admin/account" || path === "/admin/account/block" || path === "/admin/account/unblock" || path === "/admin/account/delete" || path === "/account/delete" || path === "/consent" || path === "/connections" || path === "/connections/revoke" || path === "/devices" || path === "/devices/revoke" || path === "/devices/delete" || path === "/devices/enable" || path === "/devices/projects/create" || path === "/devices/projects/grant" || path === "/devices/projects/managed" || path === "/devices/projects/native" || path === "/devices/projects/delete" || path === "/devices/pairing" || path === "/devices/pairing/review" || path === "/api/owner/cli/approve" || path.startsWith("/auth/start/") || path.startsWith("/auth/link/"))) {
        const method=req.method??"GET";
        const headers=new Headers();
        for (const [name,value] of Object.entries(req.headers)) {
          if (typeof value==="string" && !["host","connection","content-length","transfer-encoding"].includes(name)){
            headers.set(name,value);
          }
        }
        const body=method==="GET" || method==="HEAD" ? undefined : await requestBody(req);
        const browserRequest=new Request(config.publicOrigin+(req.url??"/"),{
          method,headers,body:body?.toString("utf8")
        });
        let answer: Response | null;
        if (path==="/consent") {
          answer=await consentResponse(browserRequest,identity,config.publicOrigin,config.managementClientId);
        } else if (path==="/connections" || path==="/connections/revoke") {
          answer=await connectionsResponse(browserRequest,identity,config.publicOrigin,grants,
            nativeWriteReady(services));
        } else if(path==="/projects" || path==="/devices" || path==="/devices/revoke" || path==="/devices/delete" || path==="/devices/enable" || path==="/devices/projects/create" || path==="/devices/projects/grant" || path==="/devices/projects/managed" || path==="/devices/projects/native" || path==="/devices/projects/delete" ||
          path==="/devices/projects/browse" || path==="/devices/projects/select" ||
          path==="/devices/projects/rename"){
          answer=await devicesResponse(browserRequest,identity,config.publicOrigin,devices,{
            enrollmentAvailable:Boolean(pairingDevice),grants,
            deviceConnection:summaryRelay?.()?.isDeviceConnected,
            managedRead:services.managedRead,localFolders:summaryRelay?.()?.localFolders,
            nativeReadEnabled:services.managedNativeReadEnabled===true,
            nativeWriteAvailable:nativeWriteReady(services)});
        } else if(path==="/devices/pairing" || path==="/devices/pairing/review"){
          answer=await pairingBrowserResponse(browserRequest,identity,config.publicOrigin,pairings);
        } else if(path==="/api/owner/cli/approve"){
          // Browser-only approval of one command-line pairing request. The
          // page is absent when no token store is configured; never 404-quiet.
          answer=services.ownerApi?await cliApproveResponse(browserRequest,
            identity,config.publicOrigin,services.ownerApi):null;
        } else {
          answer=await browserResponse(browserRequest,identity,config.publicOrigin,devices,grants,
            services.usage,{deviceConnection:summaryRelay?.()?.isDeviceConnected,admin:services.ownerAdmin,
              nativeWriteAvailable:nativeWriteReady(services)});
        }
        if (answer) {
          const responseHeaders=Object.fromEntries(answer.headers);
          delete responseHeaders["set-cookie"];
          res.writeHead(answer.status,{
            ...noCache,...responseHeaders,
            ...(answer.headers.getSetCookie().length?{"Set-Cookie":answer.headers.getSetCookie()}:{})
          });
          res.end(Buffer.from(await answer.arrayBuffer()));
          return;
        }
      }
      if (path === "/health" && req.method === "GET") {
        json(res, 200, { status: "ok", mcp: "/mcp", remoteConnector: services.managedRead
          ? "managed_read" : services.mcpProjectPresenceEnabled
          ? "operator_one_shot_presence" :
          (services.mcpProjectNativeDrcEnabled||services.mcpProjectInspectionEnabled||
           services.mcpProjectBoardCountsEnabled||services.mcpProjectSchematicCountsEnabled)
          ? "operator_one_shot_read" : "not_implemented",
          nativeWriteReady:nativeWriteReady(services),
          revision: /^[0-9a-f]{40}$/.test(process.env.APP_REVISION ?? "") ? process.env.APP_REVISION : "unknown" });
        return;
      }
      if ((path === "/.well-known/oauth-protected-resource" || path === "/.well-known/oauth-protected-resource/mcp") && req.method === "GET") {
        json(res, 200, {
          resource: config.audience,
          authorization_servers: [config.issuer],
          // Initial discovery is read-only. A configured native writer may
          // advertise a separate opt-in scope; never grant it automatically.
          scopes_supported: nativeWriteReady(services)
            ? ["projects:read","projects:write"] : ["projects:read"],
          bearer_methods_supported: ["header"]
        });
        return;
      }
      if(path==="/" && req.method==="GET" && services.localDevWorkspace){
        res.writeHead(303,{...noCache,"Location":"/devices"});res.end();return;
      }
      if(path==="/" && req.method==="GET" &&
        (req.headers.accept??"").toLowerCase().includes("text/markdown")){
        const md=publicAsset("/index.md");
        if(!md){deny(res,500,"public_markdown_missing");return;}
        res.writeHead(200,{"Content-Type":md.contentType,
          "Cache-Control":"public, max-age=300",
          "Vary":"Accept","Link":'</>; rel="canonical", </llms.txt>; rel="describedby"',
          "X-Content-Type-Options":"nosniff"});
        res.end(md.body);
        return;
      }
      if (path === "/" && req.method === "GET") {
        res.writeHead(200,{...noCache,
          "Content-Type":"text/html; charset=utf-8",
          "Referrer-Policy":"same-origin",
          "Vary":"Accept",
          "Link":'</llms.txt>; rel="describedby", </index.md>; rel="alternate"; type="text/markdown"',
          "Content-Security-Policy":"default-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; style-src 'self'; img-src 'self'; manifest-src 'self'"
        });
        res.end(renderLanding(Boolean(identity)));
        return;
      }
      const authPath = path === "/api/auth" || path.startsWith("/api/auth/") ||
        path === "/.well-known/oauth-authorization-server" ||
        path.startsWith("/.well-known/oauth-authorization-server/") ||
        path === "/.well-known/openid-configuration" ||
        path.startsWith("/.well-known/openid-configuration/");
      if (authPath && identity) {
        const method=req.method ?? "GET";
        const headers=new Headers();
        for (const [name,value] of Object.entries(req.headers)) {
          if (typeof value === "string" && !["host","connection","transfer-encoding","content-length"].includes(name)) {
            headers.set(name,value);
          }
        }
        const payload=method==="GET" || method==="HEAD" ? undefined : await requestBody(req);
        const forwarded=new Request(config.publicOrigin + (req.url ?? "/"),{
          method,headers,body:payload?.toString("utf8")
        });
        const reply=await oauthProviderResponse(forwarded,request=>identity.handler(request));
        const outgoing=Object.fromEntries(reply.headers);
        delete outgoing["set-cookie"];
        delete outgoing["content-length"];
        const cookies=reply.headers.getSetCookie();
        res.writeHead(reply.status, {
          ...noCache, ...outgoing,
          ...(cookies.length ? {"Set-Cookie":cookies} : {})
        });
        res.end(Buffer.from(await reply.arrayBuffer()));
        return;
      }
      // Browser-approved command-line management surface: unauthenticated
      // start/poll pairing endpoints plus token-authenticated owner reads.
      // Host and Origin validation above already applied; CLI callers send
      // no Origin header and remain allowed by the fail-closed policy.
      if ((path === "/api/owner/cli/start" || path === "/api/owner/cli/poll" ||
           path.startsWith("/api/owner/v1/")) && services.ownerApi) {
        const method=req.method ?? "GET";
        const headers=new Headers();
        for (const [name,value] of Object.entries(req.headers)) {
          if (typeof value==="string" &&
              !["host","connection","content-length","transfer-encoding"].includes(name)){
            headers.set(name,value);
          }
        }
        const payload=method==="GET" || method==="HEAD" ? undefined : await requestBody(req);
        const apiRequest=new Request(config.publicOrigin+(req.url??"/"),{
          method,headers,body:payload?.toString("utf8")});
        const answer=await ownerApiResponse(apiRequest,config.publicOrigin,{
          ownerApi:services.ownerApi,devices,requestSource:deviceSource?.(req)??null,
          ...(grants?{grants}:{}),
          ...(services.usage?{usage:services.usage}:{}),
          deviceConnection:summaryRelay?.()?.isDeviceConnected});
        if(answer){
          const outgoing=Object.fromEntries(answer.headers);
          delete outgoing["content-length"];
          res.writeHead(answer.status,outgoing);
          res.end(Buffer.from(await answer.arrayBuffer()));
          return;
        }
      }
      const grantRoute = /^\/api\/v1\/projects\/([0-9a-f-]{36})\/grants$/.exec(path);
      if (grantRoute && req.method === "PUT" && grants) {
        const header = req.headers.authorization;
        const matched = typeof header === "string" ? /^Bearer ([A-Za-z0-9._~+/-]+={0,2})$/.exec(header) : null;
        if (!matched) { deny(res, 401, "authentication_required"); return; }
        let actor;
        try { actor = await verify(matched[1]); }
        catch { deny(res, 401, "invalid_access_token"); return; }
        if (!(await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))) {
          deny(res,401,"revoked_access_token"); return;
        }
        if (!config.managementClientId || actor.clientId !== config.managementClientId || !actor.scopes.has("projects:manage")) {
          deny(res, 403, "forbidden"); return;
        }
        if (req.headers["content-type"]?.split(";")[0]?.trim() !== "application/json") {
          deny(res, 415, "unsupported_media_type"); return;
        }
        let body: unknown;
        try { body = JSON.parse((await requestBody(req)).toString("utf8")); }
        catch { deny(res, 400, "invalid_json"); return; }
        if (!body || Array.isArray(body) || typeof body !== "object") {
          deny(res, 400, "invalid_grant"); return;
        }
        const fields = body as Record<string,unknown>;
        const mode = fields.maxMode;
        const clientId = fields.clientId;
        const enabled = fields.enabled;
        if (Object.keys(fields).length !== 3 || !["clientId","enabled","maxMode"].every(key => Object.hasOwn(fields,key)) ||
            typeof clientId !== "string" || clientId.length < 1 || clientId.length > 1024 ||
            typeof enabled !== "boolean" ||
            (mode !== "readonly" && mode !== "write" && mode !== "manufacturing")) {
          deny(res, 400, "invalid_grant"); return;
        }
        try {
          const ok = await grants.setGrant(actor.sub, actor.clientId, grantRoute[1], {
            clientId, enabled, maxMode: mode as AccessMode
          });
          if (!ok) { deny(res, 404, "not_found"); return; }
          json(res, 200, {updated:true}); return;
        } catch (error) {
          if (error instanceof Error && error.message === "POLICY_EXCEEDS_PROJECT") {
            deny(res, 409, "grant_exceeds_project_policy"); return;
          }
          if (error instanceof Error && error.message === "WRITE_CONSENT_REQUIRED") {
            deny(res, 409, "write_consent_required"); return;
          }
          throw error;
        }
      }
      // The relay is absent unless connector WS is explicitly enabled. The
      // bearer JWT, revocation cutoff and project grant are enforced before
      // any server-to-device request; no browser/session cookie is accepted.
      const isSummaryPrepare=path==="/api/v1/connector/project-summary/prepare";
      if ((isSummaryPrepare||path==="/api/v1/connector/project-summary") &&
          req.method==="POST"&&summaryRelay?.()) {
        const header=req.headers.authorization;
        const matched=typeof header==="string" ?
          /^Bearer ([A-Za-z0-9._~+/-]+={0,2})$/.exec(header) : null;
        if(!matched){deny(res,401,"authentication_required");return;}
        let actor;
        try{actor=await verify(matched[1]);}
        catch{deny(res,401,"invalid_access_token");return;}
        if(!actor.sub||!actor.scopes.has("projects:read")||
          !await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt)){
          deny(res,403,"forbidden");return;
        }
        if(req.headers["content-type"]?.split(";")[0]?.trim()!=="application/json"){
          deny(res,415,"unsupported_media_type");return;
        }
        const data=await requestBody(req);
        if(data.length>512){deny(res,400,"invalid_request");return;}
        let body:unknown;
        try{body=JSON.parse(data.toString("utf8"));}
        catch{deny(res,400,"invalid_request");return;}
        if(!body||typeof body!=="object"||Array.isArray(body)){
          deny(res,400,"invalid_request");return;
        }
        const fields=body as Record<string,unknown>;
        const requiredKeys=isSummaryPrepare
          ? ["deviceId","projectId"]
          : ["deviceId","projectId","requestId"];
        if(Object.keys(fields).length!==requiredKeys.length||
          !requiredKeys.every(key=>Object.hasOwn(fields,key))||
          typeof fields.deviceId!=="string"||!UUID.test(fields.deviceId)||
          typeof fields.projectId!=="string"||!UUID.test(fields.projectId)||
          (!isSummaryPrepare&&
            (typeof fields.requestId!=="string"||!UUID.test(fields.requestId)))){
          deny(res,400,"invalid_request");return;
        }
        const relay=summaryRelay();
        if(!relay){deny(res,404,"not_available");return;}
        const oauth={
          ownerSub:actor.sub,clientId:actor.clientId,
          accessTokenIssuedAtSeconds:actor.issuedAt
        };
        if(isSummaryPrepare){
          // Never publish a request for a project not owned by this client
          // and device. Recheck token after the awaited SQL grant lookup.
          const project=await inventory.getProject(actor.sub,actor.clientId,
            fields.projectId);
          if(!project||project.deviceId!==fields.deviceId){
            deny(res,403,"forbidden");return;
          }
          try{await verify(matched[1]);}
          catch{deny(res,403,"forbidden");return;}
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt)){
            deny(res,403,"forbidden");return;
          }
          const intent=preparations.prepare(matched[1],oauth,
            fields.deviceId,fields.projectId,
            ()=>relay.prepareOwnerSummary(oauth,fields.deviceId as string,fields.projectId as string));
          if(!intent||!services.ownerIntentDelivery){
            deny(res,404,"not_available");return;
          }
          let reviewUrl:string|null;
          try{reviewUrl=await services.ownerIntentDelivery(intent);}
          catch{reviewUrl=null;}
          if(!reviewUrl||intent.expiresAtUnixMs<=Date.now()){
            deny(res,404,"not_available");return;
          }
          json(res,200,{reviewUrl,requestId:intent.requestId,
            ownerSub:intent.ownerSub,clientId:intent.clientId,
            deviceId:intent.deviceId,projectId:intent.projectId,
            operation:intent.operation,origin:intent.origin,
            expiresAtUnixMs:intent.expiresAtUnixMs});
          return;
        }
        const prepared=preparations.take(fields.requestId as string,
          matched[1],oauth,fields.deviceId,fields.projectId);
        if(!prepared){deny(res,404,"not_available");return;}
        const result=await relay.requestSummary(oauth,
          fields.deviceId,fields.projectId,prepared);
        if(!result||result.requestId!==prepared.requestId){
          deny(res,404,"not_available");return;
        }
        // Reverify JWT expiry and cutoff before returning the data, not just
        // before dispatch. A token can expire during a local read.
        try{await verify(matched[1]);}
        catch{deny(res,403,"forbidden");return;}
        if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt)){
          deny(res,403,"forbidden");return;
        }
        // Device/project grants may be revoked after the socket-side check
        // but before this HTTP response is written. Re-evaluate the current
        // owner/client grant and device binding, never only the token cutoff.
        const currentProject=await inventory.getProject(actor.sub,actor.clientId,fields.projectId);
        if(!currentProject||currentProject.deviceId!==fields.deviceId){
          deny(res,403,"forbidden");return;
        }
        // This last grant lookup is also asynchronous. The access token can
        // expire while it runs, after the prior post-relay JWT verification.
        // Do not release any project-presence bytes without a fresh token
        // check immediately before constructing the HTTP response.
        try{await verify(matched[1]);}
        catch{deny(res,403,"forbidden");return;}
        // The final project lookup also awaits PostgreSQL. A client token
        // may be revoked while that query is in flight even when its JWT
        // signature and expiration are still valid. Check the cutoff at
        // the final response authorization point as well.
        if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt)){
          deny(res,403,"forbidden");return;
        }
        if(services.managedRead&&!await services.managedRead.isEnabled(
          oauth,fields.deviceId,fields.projectId,"project_summary")){
          deny(res,403,"forbidden");return;
        }
        if(services.managedRead &&
          !await services.managedRead.isEnabled(oauth,fields.deviceId,fields.projectId,"project_summary")){
          deny(res,403,"forbidden");return;
        }
        // A revoke can race the final SQL switch lookup as well.
        try{await verify(matched[1]);}
        catch{deny(res,403,"forbidden");return;}
        if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt)){
          deny(res,403,"forbidden");return;
        }
        json(res,200,result);return;
      }
      if (path !== "/mcp") {
        deny(res, 404, "not_found");
        return;
      }
      if (req.method !== "POST") {
        res.setHeader("Allow", "POST");
        deny(res, 405, "method_not_allowed");
        return;
      }
      const header = req.headers.authorization;
      const matched = typeof header === "string" ? /^Bearer ([A-Za-z0-9._~+/-]+={0,2})$/.exec(header) : null;
      if (!matched) {
        json(res, 401, { error: "authentication_required" }, { "WWW-Authenticate": bearerChallenge(config) });
        return;
      }
      let actor;
      try {
        actor = await verify(matched[1]);
      } catch {
        json(res, 401, { error: "invalid_access_token" }, { "WWW-Authenticate": bearerChallenge(config) });
        return;
      }
      if (!(await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))) {
        json(res,401,{error:"revoked_access_token"},{ "WWW-Authenticate":bearerChallenge(config) });
        return;
      }
      if (!actor.scopes.has("projects:read") || !actor.sub) {
        deny(res, 403, "insufficient_scope");
        return;
      }
      if (req.headers["content-type"]?.split(";")[0]?.trim() !== "application/json") {
        deny(res, 415, "unsupported_media_type");
        return;
      }
      const bytes = await requestBody(req);
      const headers = new Headers();
      for (const [name, value] of Object.entries(req.headers)) {
        if (typeof value === "string") headers.set(name, value);
      }
      // Authorization was checked above; do not forward the bearer token to the SDK.
      headers.delete("authorization");
      const request = new Request(config.publicOrigin + "/mcp", {
        method: "POST", headers, body: bytes.toString("utf8")
      });
      const presenceReader=services.mcpProjectPresenceEnabled&&summaryRelay?.()
        ? async(deviceId:string,projectId:string)=>{
          // The MCP tool never accepts paths, owner IDs or OAuth client IDs.
          // All identities come from the verified bearer and Cloud inventory.
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay();
          if(!relay)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const intent=relay.prepareOwnerSummary(oauth,deviceId,projectId);
          if(!intent)return null;
          const result=await relay.requestSummary(oauth,deviceId,projectId,intent);
          if(!result||result.requestId!==intent.requestId||
            result.projectId!==projectId||result.operation!=="project_summary")
            return null;
          // Revocation or expiry during the remote request cannot release a
          // stale project presence result, even if the local socket answered.
          const current=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!current||current.deviceId!==deviceId)return null;
          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          if(services.managedRead&&!await services.managedRead.isEnabled(
            oauth,deviceId,projectId,"project_summary"))return null;

          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))return null;
          const {projectPresent,boardPresent,schematicPresent}=result.files;
          return {projectPresent,boardPresent,schematicPresent};
        } : undefined;
      const drcReader=services.mcpProjectNativeDrcEnabled&&summaryRelay?.()
        ? async(deviceId:string,projectId:string)=>{
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay();
          if(!relay?.prepareOwnerDrc||!relay.requestDrc)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const intent=relay.prepareOwnerDrc(oauth,deviceId,projectId);
          if(!intent)return null;
          const result=await relay.requestDrc(oauth,deviceId,projectId,intent);
          if(!result||result.requestId!==intent.requestId||
            result.projectId!==projectId||result.operation!=="run_drc")return null;
          const current=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!current||current.deviceId!==deviceId)return null;
          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          if(services.managedRead&&!await services.managedRead.isEnabled(
            oauth,deviceId,projectId,"run_drc"))return null;
          return result.counts;
        } : undefined;
      const inspectionReader=services.mcpProjectInspectionEnabled&&summaryRelay?.()
        ? async(deviceId:string,projectId:string)=>{
          // Same real OAuth client/project/device authorization, without
          // accepting client-supplied filesystem paths or operation names.
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay();
          if(!relay?.prepareOwnerInspection||!relay.requestInspection)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const intent=relay.prepareOwnerInspection(oauth,deviceId,projectId);
          if(!intent)return null;
          const result=await relay.requestInspection(oauth,deviceId,projectId,intent);
          if(!result||result.requestId!==intent.requestId||
             result.projectId!==projectId||
             result.operation!=="project_worker_inspection")return null;
          const current=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!current||current.deviceId!==deviceId)return null;
          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(
            actor.sub,actor.clientId,actor.issuedAt))return null;
          if(services.managedRead&&!await services.managedRead.isEnabled(
            oauth,deviceId,projectId,"project_worker_inspection"))return null;
          return result.status;
        } : undefined;
      const boardReader=services.mcpProjectBoardCountsEnabled&&summaryRelay?.()
        ? async(deviceId:string,projectId:string)=>{
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))
            return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay();
          if(!relay?.prepareOwnerBoardCounts||!relay.requestBoardCounts)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const intent=relay.prepareOwnerBoardCounts(oauth,deviceId,projectId);
          if(!intent)return null;
          const result=await relay.requestBoardCounts(oauth,deviceId,projectId,intent);
          if(!result||result.requestId!==intent.requestId||
             result.projectId!==projectId||result.operation!=="project_board_counts")
            return null;
          const current=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!current||current.deviceId!==deviceId)return null;
          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))
            return null;
          if(services.managedRead&&!await services.managedRead.isEnabled(
            oauth,deviceId,projectId,"project_board_counts"))return null;
          return {...result.counts,source:result.source};
        } : undefined;
      const schematicReader=services.mcpProjectSchematicCountsEnabled&&summaryRelay?.()
        ? async(deviceId:string,projectId:string)=>{
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))
            return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay();
          if(!relay?.prepareOwnerSchematicCounts||!relay.requestSchematicCounts)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const intent=relay.prepareOwnerSchematicCounts(oauth,deviceId,projectId);
          if(!intent)return null;
          const result=await relay.requestSchematicCounts(oauth,deviceId,projectId,intent);
          if(!result||result.requestId!==intent.requestId||
             result.projectId!==projectId||result.operation!=="project_schematic_counts")
            return null;
          const current=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!current||current.deviceId!==deviceId)return null;
          try{await verify(matched[1]);}catch{return null;}
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))
            return null;
          if(services.managedRead&&!await services.managedRead.isEnabled(
            oauth,deviceId,projectId,"project_schematic_counts"))return null;
          return result.counts;
        } : undefined;
      const writeBlocked=(stage:CloudWriteBlockStage):void=>{
         // Diagnostics cannot alter authorization or native-write outcomes.
         try{services.onWriteBlocked?.(stage);}catch{/* observation only */}
       };
       const writer = nativeWriteReady(services) && summaryRelay?.()
        ? async (
            deviceId: string,
            projectId: string,
            command: {
              reference: string;
              xMm: number;
              yMm: number;
              rotationDeg?: number | null;
              saveToDisk?: boolean;
            }
          ): Promise<import("./mcp.js").ProjectWriteResult | null> => {
            if (!actor.scopes.has("projects:read") || !actor.scopes.has("projects:write")) return null;
            const project = await inventory.getProject(actor.sub, actor.clientId, projectId);
            if (!project || project.deviceId !== deviceId) return null;
            if (!await inventory.isAccessTokenAllowed(actor.sub, actor.clientId, actor.issuedAt)) return null;
            try { await verify(matched[1]); } catch { return null; }
            const relay = summaryRelay();
            if (!relay?.prepareWriteRevisions || !relay.requestWrite || !relay.getTrustedContext) return null;
            const connection = relay.getTrustedContext(actor.sub, deviceId);
            if (!connection) {writeBlocked("connector_not_ready");return null;}
            if (services.writePreflight) {
              const policyAllowed = await services.writePreflight.checkCurrentPolicy(actor, connection, projectId);
              if (!policyAllowed) {writeBlocked("policy_denied");return null;}
            }
            const revisions = await relay.prepareWriteRevisions(actor.sub, deviceId, projectId);
            if (!revisions) {writeBlocked("revisions_unavailable");return null;}
            const requestId = randomUUID();
            const nowMs = Date.now();
            const deadlineUnixMs = nowMs + 8_000;
            if (services.writePreflight) {
              const reserved = await services.writePreflight.reserveAuthorizedWrite(actor, connection, projectId, requestId, deadlineUnixMs);
              if (!reserved) {writeBlocked("reservation_denied");return null;}
            }
            const candidate = {
              kind: "connector.write_request",
              version: revisions.expectedLiveBoardSha256 ? 2 : 1,
              requestId,
              deviceId,
              projectId,
              sessionId: connection.sessionId,
              deadlineUnixMs,
              command: {
                operation: "pcb_move_footprint",
                reference: command.reference,
                xMm: command.xMm,
                yMm: command.yMm,
                rotationDeg: command.rotationDeg ?? null,
                expectedBoardSha256: revisions.expectedBoardSha256,
                ...(revisions.expectedLiveBoardSha256 ? { expectedLiveBoardSha256: revisions.expectedLiveBoardSha256 } : {})
              }
            };
            const binding = {
              deviceId,
              projectId,
              sessionId: connection.sessionId,
              sessionExpiresUnixMs: nowMs + 60_000,
              allowedOperations: ["pcb_move_footprint"] as const
            };
            if (!services.writeIssuer) {writeBlocked("signing_failed");return null;}
            const proofBuf = services.writeIssuer(candidate, binding, nowMs);
            if (!proofBuf) {writeBlocked("signing_failed");return null;}
            const proposalObj: object = JSON.parse(proofBuf.toString("utf8"));
            const oauth = {
              ownerSub: actor.sub,
              clientId: actor.clientId,
              accessTokenIssuedAtSeconds: actor.issuedAt
            };
            const result = await relay.requestWrite(
              oauth,
              deviceId,
              projectId,
              proposalObj,
              command.saveToDisk ?? true
            );
            if (!result) {writeBlocked("transport_no_result");return null;}
            if (result.requestId !== requestId || result.projectId !== projectId) {
              writeBlocked("response_mismatch");return null;
            }
            if (!await inventory.isAccessTokenAllowed(actor.sub, actor.clientId, actor.issuedAt)) {
              writeBlocked("postgrant_revoked");return null;
            }
            // The owner may revoke a client/project grant while an already
            // dispatched signed write is executing. Never issue a *success*
            // result under a stale grant. This is a delivery fence, NOT a
            // claim that native KiCad state was rolled back or unmodified.
            if (!services.writePreflight || !await services.writePreflight.checkCurrentPolicy(
              actor, connection, projectId)) {
              writeBlocked("postgrant_revoked");return null;
            }
            const issue=writeOutcomeIssue(result,command.saveToDisk??true);
            return {
              success: issue===undefined,
              operation: "pcb_move_footprint",
              nativeCommitted: result.nativeCommitted,
              savedToDisk: result.savedToDisk,
              ...(result.diskBoardSha256 ? { diskBoardSha256: result.diskBoardSha256 } : {}),
              ...(issue ? {message:issue} : {})
            };
          }
        : undefined;
      // One generic transport for the installed local MCP catalog. Neither
      // client-supplied tool names nor parameters influence local project paths,
      // trusted device identity or the pinned Cloud signing key.
      const genericEnabled=services.mcpGenericBridgeEnabled===true&&
        typeof summaryRelay?.()?.requestMcp==="function";
      const genericCatalog:import("./mcp.js").GenericMcpCatalogReader|undefined =
        genericEnabled?async(deviceId,projectId,offset,toolName)=>{
          if(!actor.scopes.has("projects:read"))return null;
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId)return null;
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay?.();
          if(!relay?.requestMcp)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const requestId=randomUUID();
          const reply=await relay.requestMcp(oauth,deviceId,projectId,{
            requestId,method:"catalog",offset,...(toolName?{toolName}:{})
          });
          // The authenticated WebSocket already binds these identifiers.
          // Preserve that guarantee at this API boundary as well: a stale
          // or different relay implementation must never cross project scope.
          if(!reply?.ok||reply.method!=="catalog"||
             reply.requestId!==requestId||reply.projectId!==projectId||
             !reply.tools)return null;
          // An owner/client revoke during local discovery cannot release a
          // stale catalog or tool schema.
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))return null;
          if(!await inventory.getProject(actor.sub,actor.clientId,projectId))return null;
          try{await verify(matched[1]);}catch{return null;}
          return {tools:reply.tools,nextOffset:reply.nextOffset??null};
        }:undefined;
      const genericCall:import("./mcp.js").GenericMcpCaller|undefined =
        genericEnabled?async(deviceId,projectId,name,args,requiresWrite)=>{
          const project=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!project||project.deviceId!==deviceId||
             !actor.scopes.has("projects:read")||
             (requiresWrite&&(!actor.scopes.has("projects:write")||project.maxMode!=="write")))
            return null;
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))return null;
          try{await verify(matched[1]);}catch{return null;}
          const relay=summaryRelay?.();
          if(!relay?.requestMcp)return null;
          const oauth={ownerSub:actor.sub,clientId:actor.clientId,
            accessTokenIssuedAtSeconds:actor.issuedAt};
          const requestId=randomUUID();
          const argumentsJson=JSON.stringify(args);
          let proof:object|undefined;
          let connection:ReturnType<NonNullable<SummaryRelay["getTrustedContext"]>>=null;
          if(requiresWrite){
            if(!services.writePreflight||!services.writeIssuer||!relay.getTrustedContext)
              return null;
            connection=relay.getTrustedContext(actor.sub,deviceId);
            if(!connection||!await services.writePreflight.checkCurrentPolicy(
              actor,connection,projectId))return null;
            const nowMs=Date.now();
            const deadlineUnixMs=nowMs+8_000;
            if(!await services.writePreflight.reserveAuthorizedWrite(
              actor,connection,projectId,requestId,deadlineUnixMs))return null;
            const candidate={kind:"connector.mcp_tool_write",version:1,
              requestId,deviceId,projectId,sessionId:connection.sessionId,
              deadlineUnixMs,toolName:name,argumentsJson};
            const binding={deviceId,projectId,sessionId:connection.sessionId,
              sessionExpiresUnixMs:nowMs+60_000,
              allowedOperations:["mcp_bridge"]};
            const signed=services.writeIssuer(candidate,binding,nowMs);
            if(!signed)return null;
            proof=JSON.parse(signed.toString("utf8")) as object;
          }
          const reply=await relay.requestMcp(oauth,deviceId,projectId,{
            requestId,method:"call",toolName:name,argumentsJson,...(proof?{proof}:{})
          });
          // The signed local result is valid only for the exact request and
          // owner-granted project that dispatched it. Treat any mismatch as
          // unknown write outcome, never as authorization to retry.
          if(!reply?.ok||reply.method!=="call"||
             reply.requestId!==requestId||reply.projectId!==projectId)return null;
          if(!await inventory.isAccessTokenAllowed(actor.sub,actor.clientId,actor.issuedAt))
            return null;
          const live=await inventory.getProject(actor.sub,actor.clientId,projectId);
          if(!live||live.deviceId!==deviceId||
             (requiresWrite&&live.maxMode!=="write"))return null;
          try{await verify(matched[1]);}catch{return null;}
          if(requiresWrite&&(!connection||!services.writePreflight||
              !await services.writePreflight.checkCurrentPolicy(actor,connection,projectId)))
            return null;
          return reply.result??null;
        }:undefined;
      const signedRelay=summaryRelay?.();
      const handler=createCloudMcpHandler(
        inventory,actor,presenceReader,drcReader,inspectionReader,boardReader,schematicReader,
        signedRelay?.isDeviceConnected,signedRelay?.getDeviceCapabilityClaim,
        writer,config.publicOrigin+"/.well-known/oauth-protected-resource",
        genericCatalog,genericCall,services.mcpDirectToolPilotEnabled===true);
      let output: Response;
      try {
        output = await handler.fetch(request);
      } finally {
        await handler.close();
      }
      const outBody=Buffer.from(await output.arrayBuffer());
      // Observation-only telemetry: exactly one record per deterministically
      // attributable tools/call request/response pair. An SSE or unmatchable
      // body records nothing; a recording failure never affects the response.
      if(services.usage&&actor.sub){
        for(const call of matchToolCalls(bytes.toString("utf8"),outBody.toString("utf8")))
          void services.usage.record(actor.sub,actor.clientId,call.tool,call.status);
      }
      const outHeaders = Object.fromEntries(output.headers);
      delete outHeaders["set-cookie"];
      res.writeHead(output.status, { ...noCache, ...outHeaders });
      res.end(outBody);
    } catch (error) {
      if (!res.headersSent) {
        deny(res, error instanceof Error && error.message === "REQUEST_TOO_LARGE" ? 413 : 500,
          error instanceof Error && error.message === "REQUEST_TOO_LARGE" ? "request_too_large" : "internal_error");
      } else {
        res.end();
      }
    }
}
