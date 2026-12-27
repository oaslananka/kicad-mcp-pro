import { loadConfig } from "./config.js";
import {Pool} from "pg";
import {PgDeviceHandshakes} from "./device-handshake.js";
import {PgConnectorSessions} from "./connector-session.js";
import {PgConnectorReadGate} from "./connector-read-gate.js";
import {PgManagedReadAccess} from "./connector-managed-read-access.js";
import {BoundConnectorConnections} from "./connector-transport-binding.js";
import {attachConnectorWebSocket} from "./connector-ws.js";
import {openOwnerConsentRuntime} from "./owner-read-consumer-runtime.js";
import {openConfiguredOwnerIntentDelivery} from "./owner-read-intent-runtime.js";
import {PgDeviceManagement} from "./device-management.js";
import {PgPairingReview} from "./pairing-review.js";
import {PgPairingDeviceAPI} from "./pairing-device-api.js";
import {configuredDeviceSource,localDevLoopbackSource} from "./trusted-ingress.js";
import { createVerifier } from "./auth.js";
import { createHttpServer } from "./http.js";
import { PgGrantManagement } from "./grants.js";
import { configuredIdentity } from "./identity.js";
import {createLocalDevIdentity} from "./local-dev-identity.js";
import {recoverLocalDevSessions} from "./local-dev-recovery.js";
import {PgUsage} from "./usage.js";
import {PgOwnerAdmin} from "./owner-admin.js";
import {PgAccountLifecycle} from "./account-lifecycle.js";
import {parseOwnerAllowlist} from "./owner-allowlist.js";
import {reviewSignInFromEnvironment,watchReviewClosing} from "./review-sign-in.js";
import {AccountPlans,billingFromEnvironment} from "./account-plans.js";
import {RequestLimit,requestsThisMonth} from "./request-limit.js";
import {PgOwnerApiAccess} from "./owner-api.js";
import {PgConnectorWritePreflight} from "./connector-write-preflight.js";

const config = loadConfig();
const localDevWorkspace=process.env.AUTH_MODE==="local_dev";
const identity = localDevWorkspace?createLocalDevIdentity(config):configuredIdentity(config);
const inventory = new PgGrantManagement(config.databaseUrl,Boolean(identity));
// Deliberately disabled until trusted WSS ingress, device onboarding and
// real local connector acceptance have been verified.
const wsEnabled=process.env.CONNECTOR_WS_ENABLED==="true";
// Managed mode is OFF unless explicitly enabled by the Cloud operator.
const managedReadEnabled=process.env.CONNECTOR_MANAGED_READ_ENABLED==="true";
// A separate OFF-by-default native read gate never authorizes an operation itself.
const managedNativeReadEnabled=process.env.CONNECTOR_MANAGED_NATIVE_READ_ENABLED==="true";
const managedNativeWriteEnabled=process.env.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED==="true";
// Generic bridge needs only the already authorized managed Connector. The
// signed local process still decides which installed profile/tools are usable.
const mcpGenericBridgeEnabled=managedReadEnabled;
// A separately reviewed, static direct-tool pilot; default OFF for production.
const mcpDirectToolPilotEnabled=process.env.CLOUD_MCP_DIRECT_TOOL_PILOT==="true";
if(mcpDirectToolPilotEnabled&&(!managedReadEnabled||!managedNativeWriteEnabled))
  throw Error("Direct MCP pilot requires signed managed Connector mode and native write approval");
// Newer named tools, tried on staging before they join the published list.
const mcpPreviewToolsEnabled=process.env.CLOUD_MCP_PREVIEW_TOOLS==="true";
if(mcpPreviewToolsEnabled&&!mcpDirectToolPilotEnabled)
  throw new Error("Preview tools require the direct MCP pilot");
// More named tools (file output, parts, analysis), tried on staging first.
const mcpExtraToolsEnabled=process.env.CLOUD_MCP_EXTRA_TOOLS==="true";
if(mcpExtraToolsEnabled&&!mcpDirectToolPilotEnabled)
  throw new Error("Extra tools require the direct MCP pilot");
if(managedNativeReadEnabled&&!managedReadEnabled)
  throw Error("Managed native reads require signed managed Connector mode");
if(managedNativeWriteEnabled&&!managedReadEnabled)
  throw Error("Managed native writes require signed managed Connector mode");
if(wsEnabled&&!localDevWorkspace&&!config.publicOrigin.startsWith("https://")){
  throw new Error("Connector WebSocket requires externally terminated HTTPS");
}
const connectorPool=(wsEnabled||Boolean(identity))?new Pool({connectionString:config.databaseUrl}):null;
// Only the isolated, single-worker sandbox may expire its own stale sockets.
if(localDevWorkspace&&connectorPool)await recoverLocalDevSessions(connectorPool);
if(managedNativeWriteEnabled&&!connectorPool)
  throw new Error("Native write requires a signed connector database");
// Explicitly independent PostgreSQL role; never issue owner approvals here.
// With the default flag OFF, reads remain disabled even if WSS is enabled.
const ownerConsentRuntime=await openOwnerConsentRuntime(
  process.env,config.publicOrigin,wsEnabled,connectorPool);
const ownerIntentDelivery=await openConfiguredOwnerIntentDelivery(
  process.env,config.publicOrigin,{
    wsEnabled,ownerConsentEnabled:Boolean(ownerConsentRuntime),
    identityEnabled:Boolean(identity)
  });
// Plans belong to the hosted service only: off, without any limit, unless both settings are present.
const billing=identity&&connectorPool&&!localDevWorkspace?billingFromEnvironment(process.env):undefined;
const plans=billing?new AccountPlans(billing):undefined;
const deviceManagement=identity&&connectorPool?new PgDeviceManagement(connectorPool):undefined;
const pairingReview=identity&&connectorPool?
  new PgPairingReview(connectorPool,process.env.BETTER_AUTH_SECRET??""):undefined;
const pairingDeviceEnabled=process.env.PAIRING_DEVICE_API_ENABLED==="true";
if(managedReadEnabled&&!pairingDeviceEnabled)
  throw Error("Managed Connector requires enrolled signed devices");
// No additional issuer, OAuth App or domain for the optional presence-only
// pilot. It is deliberately OFF unless the owner explicitly opts in.
// Local user presence is weaker than independent WebAuthn. It must never
// authorize file contents, writes or arbitrary commands. Native DRC counts
// require a separate explicit one-shot flag and remain a limited pilot.
const operatorLocalOnce=process.env.CONNECTOR_OPERATOR_ONESHOT_ENABLED==="true";
if(managedReadEnabled&&(!wsEnabled||!identity||operatorLocalOnce||ownerConsentRuntime||
  process.env.OWNER_READ_CONSUMER_ENABLED==="true"))
  throw Error("Managed Connector requires signed WSS and built-in identity, without one-shot modes");
const managedRead=managedReadEnabled&&connectorPool?new PgManagedReadAccess(connectorPool):undefined;
// Separate owner-operated native DRC **count-only** pilot, OFF by default.
const operatorNativeDrc=process.env.CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED==="true";
const operatorInspection=process.env.CONNECTOR_OPERATOR_INSPECTION_ENABLED==="true";
const operatorBoardCounts=process.env.CONNECTOR_OPERATOR_BOARD_COUNTS_ENABLED==="true";
const operatorSchematicCounts=process.env.CONNECTOR_OPERATOR_SCHEMATIC_COUNTS_ENABLED==="true";
if(operatorNativeDrc&&!operatorLocalOnce)
  throw Error("Native DRC requires the manually operated one-shot pilot");
if(operatorInspection&&!operatorLocalOnce)
  throw Error("Project inspection requires the manually operated one-shot pilot");
if(operatorBoardCounts&&!operatorLocalOnce)
  throw Error("PCB counts require the manually operated one-shot pilot");
if(operatorSchematicCounts&&!operatorLocalOnce)
  throw Error("Schematic counts require the manually operated one-shot pilot");
if(operatorLocalOnce&&(!wsEnabled||!pairingDeviceEnabled||!identity||
    ownerConsentRuntime||process.env.OWNER_READ_CONSUMER_ENABLED==="true")){
  throw Error("Local one-shot pilot needs built-in identity, pairing and WS only");
}
if(pairingDeviceEnabled&&(!identity||(!localDevWorkspace&&!config.publicOrigin.startsWith("https://")))){
  throw new Error("Device pairing API requires built-in identity and trusted HTTPS ingress");
}
const pairingDevice=pairingDeviceEnabled&&connectorPool?
  new PgPairingDeviceAPI(connectorPool,process.env.BETTER_AUTH_SECRET??""):undefined;
// Tool-call telemetry, ON for database-backed deployments.
// Recorded values are client, tool, status and time; no arguments or
// content. Set USAGE_TELEMETRY_ENABLED=false to disable the insert path.
const usageEnabled=process.env.USAGE_TELEMETRY_ENABLED!=="false";
const usage=usageEnabled&&connectorPool?new PgUsage(connectorPool):undefined;
// A plan limits the requests of a month, so without the counter it could not apply.
if(plans&&!usage)throw new Error("A billing service needs USAGE_TELEMETRY_ENABLED");
function planServices(active:AccountPlans,db:NonNullable<typeof connectorPool>){
  const used=(owner:string)=>requestsThisMonth(db,owner);
  return {billing:{plans:active,requestsThisMonth:used},
    requestLimit:new RequestLimit(async owner=>(await active.current(owner))?.requestLimit,used)};
}
// Browser-approved command-line management needs the same database-backed
// token store and built-in identity as the approval page. Without identity,
// no approval can complete, so the surface is not constructed at all.
const ownerApi=identity&&connectorPool?new PgOwnerApiAccess(connectorPool,process.env.BETTER_AUTH_SECRET??""):undefined;
// Temporary store-review access: off unless configured, and closed after its end date.
const reviewSignIn=identity&&!localDevWorkspace?reviewSignInFromEnvironment(process.env,config.publicOrigin):undefined;
const reviewClosing=identity&&connectorPool&&!localDevWorkspace?watchReviewClosing(
  connectorPool,new PgAccountLifecycle(connectorPool),config.publicOrigin,reviewSignIn):undefined;
await reviewClosing?.check();
// Enabling either public device surface requires an explicit, fixed
// cloudflared TCP peer allowlist; no trust-all or unverified header fallback.
// Device source trust is explicit and mutually exclusive; only an accepted,
// private owner SSH forward may use the private mode. The default stays the
// existing fail-closed Cloudflare source policy.
const deviceSource=(wsEnabled||pairingDeviceEnabled||ownerApi)?
  (localDevWorkspace?localDevLoopbackSource:configuredDeviceSource(process.env)):undefined;
// Lazy binding keeps all read surfaces absent when connector WS is disabled.
let connectorRelay:ReturnType<typeof attachConnectorWebSocket>|null=null;
const server=createHttpServer(config, inventory, createVerifier(config), {grants:inventory, identity:identity, localDevWorkspace, devices:deviceManagement, managedRead, pairings:pairingReview, pairingDevice:pairingDevice, deviceSource:deviceSource,
  managedNativeReadEnabled,
  mcpProjectPresenceEnabled:operatorLocalOnce||managedReadEnabled,
  mcpProjectNativeDrcEnabled:operatorNativeDrc||managedNativeReadEnabled,
  mcpProjectInspectionEnabled:operatorInspection,
  mcpProjectBoardCountsEnabled:operatorBoardCounts,
  mcpProjectSchematicCountsEnabled:operatorSchematicCounts,summaryRelay:()=>connectorRelay,
  mcpProjectWriteEnabled:managedNativeWriteEnabled&&Boolean(connectorPool),
  mcpGenericBridgeEnabled,
  mcpDirectToolPilotEnabled,
  mcpPreviewToolsEnabled,
  mcpExtraToolsEnabled,
  ...(connectorPool&&managedNativeWriteEnabled?{writePreflight:new PgConnectorWritePreflight(connectorPool)}:{}),
  // Stage-only diagnostic: no write tickets, access tokens or KiCad content.
  onWriteBlocked:stage=>process.stderr.write("Cloud WRITE blocked: "+stage+"\n"),
  ...(ownerIntentDelivery?{ownerIntentDelivery}:{}),
  ...(usage?{usage}:{}),
  ...(ownerApi?{ownerApi}:{}),
  ...(reviewSignIn?{reviewSignIn}:{}),
  ...(plans&&connectorPool?planServices(plans,connectorPool):{}),
  ...(identity&&connectorPool?{ownerAdmin:{
    allowlist:parseOwnerAllowlist(process.env.OWNER_ALLOWED_EMAILS),
    store:new PgOwnerAdmin(connectorPool),
    lifecycle:new PgAccountLifecycle(connectorPool)
  }}:{})});
const connectorWs=wsEnabled&&connectorPool?attachConnectorWebSocket(server,{
  publicOrigin:config.publicOrigin,
  sourceOf:deviceSource!,
  proofs:new PgDeviceHandshakes(connectorPool),
  ...(ownerConsentRuntime?{ownerConsent:ownerConsentRuntime.consent}:{}),
  ...(managedRead?{managedGrant:managedRead,managedNativeRead:managedNativeReadEnabled}:{}),
  operatorLocalOnce,operatorNativeDrcOnce:operatorNativeDrc,
  operatorInspectionOnce:operatorInspection,
  operatorBoardCountsOnce:operatorBoardCounts,
  operatorSchematicCountsOnce:operatorSchematicCounts,
  localDevFolderBrowse:localDevWorkspace,
  productionFolderBrowse:!localDevWorkspace,
  connections:new BoundConnectorConnections(
    new PgConnectorSessions(connectorPool),
    new PgConnectorReadGate(connectorPool))
}):null;
connectorRelay=connectorWs;
server.listen(config.port, config.host, () => {
  // Never log credential-bearing URLs, project data or request bodies.
  process.stdout.write("Cloud MCP server listening on configured interface\n");
});
for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.once(signal, () => {
    void (async()=>{
      reviewClosing?.stop();
      await connectorWs?.close();
      await ownerConsentRuntime?.close();
      await new Promise<void>(resolve=>server.close(()=>resolve()));
      await connectorPool?.end();
      await inventory.close();
      process.exit(0);
    })().catch(()=>process.exit(1));
  });
}
