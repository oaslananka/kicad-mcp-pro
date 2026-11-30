import {type IncomingMessage, type Server} from "node:http";
import {
  ConnectorCapabilityClaimSchema,allowsClaimedRead,type ConnectorCapabilityClaim
} from "./connector-capability-claim.js";
import {randomUUID} from "node:crypto";
import {performance} from "node:perf_hooks";
import type {TrustedOAuthReadIdentity} from "./connector-read-gate.js";
import type {Socket} from "node:net";
import {WebSocket,WebSocketServer} from "ws";
import {z} from "zod";
import {BoundConnectorConnections} from "./connector-transport-binding.js";
import {ConnectorReadSequence} from "./connector-read-sequence.js";
import type {PgDeviceHandshakes} from "./device-handshake.js";
import type {RequestSourceResolver} from "./trusted-ingress.js";

export type DeviceProofPort=Pick<PgDeviceHandshakes,"issue"|"verify"|"cancel">;
export type ManagedReadGrantPort={
  isEnabled:(oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string,
    operation:ReadOperation)=>Promise<boolean>;
};
/**
 * High-assurance mode: a separately verified owner approval must be consumed.
 * The explicit presence-only local pilot is lower assurance; it relies on
 * an existing owner-granted OAuth project scope and a manually started local
 * one-shot device session. Neither mode authorizes commands or file contents.
 */
export type OwnerReadConsentPort={
  consume:(scope:Readonly<{
    oauth:TrustedOAuthReadIdentity;deviceId:string;projectId:string;
    requestId:string;origin:string;operation:"project_summary";expiresAtUnixMs:number;
  }>)=>Promise<boolean>;
};
export type PreparedOwnerSummary=Readonly<{
  requestId:string;ownerSub:string;clientId:string;deviceId:string;
  projectId:string;origin:string;operation:"project_summary";
  expiresAtUnixMs:number;
}>;
export type PreparedOwnerDrc=Omit<PreparedOwnerSummary,"operation">&{
  operation:"run_drc";
};
export type PreparedOwnerInspection=Omit<PreparedOwnerSummary,"operation">&{
  operation:"project_worker_inspection";
};
export type PreparedOwnerBoardCounts=Omit<PreparedOwnerSummary,"operation">&{
  operation:"project_board_counts";
};
export type PreparedOwnerSchematicCounts=Omit<PreparedOwnerSummary,"operation">&{
  operation:"project_schematic_counts";
};
type PreparedRead=PreparedOwnerSummary|PreparedOwnerDrc|PreparedOwnerInspection|
  PreparedOwnerBoardCounts|PreparedOwnerSchematicCounts;
type ReadOperation="project_summary"|"run_drc"|"project_worker_inspection"|"project_board_counts"|"project_schematic_counts";
type State="new"|"device_challenge"|"session_challenge"|"ready"|"closed";
export type LocalFolderListing={
  folderId:string;name:string;parentId:string|null;project:boolean;
  more:boolean;folders:ReadonlyArray<{id:string;name:string;project:boolean}>;
};
export type NativeFolderSelection={
  status:"selected"|"cancelled"|"invalid";
  folderId?:string;name?:string;
  projects?:ReadonlyArray<{id:string;name:string}>;
};
export type LocalFolderPort={
  getProjectPath:(owner:string,deviceId:string,projectId:string)=>Promise<string|null>;
  chooseFolder:(owner:string,deviceId:string)=>Promise<NativeFolderSelection|null>;
  listFolder:(owner:string,deviceId:string,folderId:string)=>Promise<LocalFolderListing|null>;
  bindFolder:(owner:string,deviceId:string,folderId:string,projectId:string)=>Promise<boolean>;
  supportsBrowse?:(owner:string,deviceId:string)=>boolean;
};
type FolderPending={
  requestId:string;operation:"list"|"bind"|"choose"|"path";timer:NodeJS.Timeout;
  resolve:(result:LocalFolderListing|NativeFolderSelection|string|boolean|null)=>void;
};
const folderResponse=z.discriminatedUnion("operation",[
  z.strictObject({
    kind:z.literal("connector.local_browser_result"),version:z.literal(1),
    requestId:z.uuid(),operation:z.literal("path"),
    path:z.string().max(2048).nullable()
      .refine(p=>p===null||(!/[\x00-\x1f]/.test(p)&&
        /^[A-Za-z]:\\/.test(p)&&p.toLowerCase().endsWith(".kicad_pro")))
  }),
  z.strictObject({
    kind:z.literal("connector.local_browser_result"),version:z.literal(1),
    requestId:z.uuid(),operation:z.literal("choose"),
    status:z.enum(["selected","cancelled","invalid"]),
    folderId:z.string().min(1).max(64).optional(),
    name:z.string().min(1).max(76).optional(),
    projects:z.array(z.strictObject({
      id:z.string().min(1).max(64),
      name:z.string().min(1).max(76)
    })).min(1).max(25).optional()
  }),
  z.strictObject({
    kind:z.literal("connector.local_browser_result"),version:z.literal(1),
    requestId:z.uuid(),operation:z.literal("list"),folderId:z.string().min(1).max(64),
    name:z.string().max(76),parentId:z.string().min(1).max(64).nullable(),
    project:z.boolean(),more:z.boolean(),folders:z.array(z.strictObject({
      id:z.string().min(1).max(64),name:z.string().min(1).max(76),project:z.boolean()
    })).max(35)
  }),
  z.strictObject({
    kind:z.literal("connector.local_browser_result"),version:z.literal(1),
    requestId:z.uuid(),operation:z.literal("bind"),ok:z.boolean()
  })
]);

export type SummaryReadResult={
  kind:"connector.local_read_preview";version:1;requestId:string;
  projectId:string;operation:"project_summary";
  files:{projectPresent:boolean;boardPresent:boolean;schematicPresent:boolean};
};
export type DrcReadResult={
  kind:"connector.local_drc_preview";version:1;requestId:string;
  projectId:string;operation:"run_drc";
  counts:{violations:number;unconnectedItems:number};
};
export type InspectionReadResult={
  kind:"connector.local_worker_inspection";version:1;requestId:string;
  projectId:string;operation:"project_worker_inspection";
  status:{
    engineVersion:string;cliAvailable:boolean;ipcAvailable:boolean;
    capabilities:{fileBackedDrc:boolean;fileBackedErc:boolean;
      livePcbRead:boolean;liveSchematicRead:boolean};
  };
};
export type BoardCountsReadResult={
  kind:"connector.local_board_counts";version:1;requestId:string;
  projectId:string;operation:"project_board_counts";
  source:"live-gui"|"file-backed";
  counts:{tracks:number;vias:number;footprints:number;zones:number;nets:number;shapes:number};
};
export type SchematicCountsReadResult={
  kind:"connector.local_schematic_counts";version:1;requestId:string;
  projectId:string;operation:"project_schematic_counts";
  counts:{components:number;populated:number;dnp:number;inBom:number};
};
type ReadResult=SummaryReadResult|DrcReadResult|InspectionReadResult|
  BoardCountsReadResult|SchematicCountsReadResult;
type PendingRead={requestId:string;projectId:string;operation:ReadOperation;sequence:number;
  deadline:number;monotonicDeadline:number;
  resolve:(value:ReadResult|null)=>void;timer:NodeJS.Timeout};
export type PreparedWriteRevisions = Readonly<{
  expectedBoardSha256: string;
  expectedLiveBoardSha256?: string;
}>;
export type WriteOperationResult = Readonly<{
  requestId: string;
  projectId: string;
  operation: "pcb_move_footprint";
  nativeCommitted: boolean;
  savedToDisk: boolean;
  diskBoardSha256?: string;
}>;
type RevisionsPending = {
  requestId: string;
  timer: NodeJS.Timeout;
  resolve: (value: PreparedWriteRevisions | null) => void;
};
type WritePending = {
  requestId: string;
  projectId: string;
  sequence: number;
  timer: NodeJS.Timeout;
  resolve: (value: WriteOperationResult | null) => void;
};
export type GenericMcpReply=Readonly<{
  kind:"connector.mcp_result";version:1;requestId:string;projectId:string;
  method:"catalog"|"call";ok:boolean;
  tools?:Array<{name:string;description:string;inputSchema:Record<string,unknown>;accessMode:"readonly"|"write"}>;
  nextOffset?:number|null;
  result?:unknown;
}>;
// Local KiCad checks may include an external CLI run after MCP worker startup.
// Catalog discovery also starts a fresh local worker; live KiCad and cold
// Windows startup can exceed 11s. Keep proof-bearing calls on the short deadline.
export function mcpRequestBudget(
  request:Readonly<{method:"catalog"|"call";toolName?:string;proof?:object}>
):Readonly<{timeoutMs:number;minSessionRemainingMs:number}>{
  const readCall=request.method==="call"&&request.proof===undefined;
  const validationRead=readCall&&
    (request.toolName==="run_drc"||request.toolName==="run_erc");
  const discovery=request.method==="catalog"&&request.proof===undefined;
  // One atomic group has multiple verified mutations but a single signed
  // admission deadline. Extend only its response budget, never proof expiry.
  const atomicGroup=request.method==="call"&&request.proof!==undefined&&
    request.toolName==="pcb_apply_edit_group";
  let timeoutMs=11_000;
  if(validationRead)timeoutMs=75_000;
  else if(readCall||discovery||atomicGroup)timeoutMs=30_000;
  return {timeoutMs,minSessionRemainingMs:timeoutMs+1_000};
}

type McpPending={
  requestId:string;projectId:string;method:"catalog"|"call";
  sequence:number;timer:NodeJS.Timeout;
  resolve:(value:GenericMcpReply|null)=>void;
};
type Entry={
  phase:State; owner:string; device:string; challenge:string; nonce:string;
  queued:number; pending:Promise<void>; timer:NodeJS.Timeout | null;
  lastPong:number; sessionDeadline?:number; readSent?:boolean;
  readSequence:ConnectorReadSequence;
  folderBrowseSupported:boolean;
  pendingCatalogClaim?:ConnectorCapabilityClaim;
  catalogClaim?:ConnectorCapabilityClaim;
  awaiting?:PendingRead; validating?:PendingRead; folderPending?:FolderPending;
  revisionsPending?:RevisionsPending; writePending?:WritePending;
  mcpBridgeSupported?:boolean; mcpPending?:McpPending;
};
const hello=z.strictObject({
  kind:z.literal("device.hello"),version:z.literal(1),
  ownerSub:z.string().min(1).max(256),deviceId:z.uuid(),
  folderBrowse:z.literal(1).optional(),
  mcpBridge:z.literal(1).optional(),
  catalog:ConnectorCapabilityClaimSchema.optional()
});
const proof=z.strictObject({kind:z.literal("device.proof"),version:z.literal(1),
  signature:z.string().regex(/^[A-Za-z0-9_-]{86}$/)});
const sessionProof=z.strictObject({kind:z.literal("connector.session_proof"),version:z.literal(1),
  signature:z.string().regex(/^[A-Za-z0-9_-]{86}$/)});
const readResult=z.strictObject({
  kind:z.literal("connector.read_result"),version:z.literal(1),
  sequence:z.number().int().min(1).max(16),result:z.discriminatedUnion("operation",[
    z.strictObject({
      kind:z.literal("connector.local_read_preview"),version:z.literal(1),
      requestId:z.uuid(),projectId:z.uuid(),operation:z.literal("project_summary"),
      files:z.strictObject({projectPresent:z.boolean(),boardPresent:z.boolean(),
        schematicPresent:z.boolean()})
    }),
    z.strictObject({
      kind:z.literal("connector.local_drc_preview"),version:z.literal(1),
      requestId:z.uuid(),projectId:z.uuid(),operation:z.literal("run_drc"),
      counts:z.strictObject({
        violations:z.number().int().nonnegative().max(1000000),
        unconnectedItems:z.number().int().nonnegative().max(1000000)
      })
    })
,
    z.strictObject({
      kind:z.literal("connector.local_worker_inspection"),version:z.literal(1),
      requestId:z.uuid(),projectId:z.uuid(),operation:z.literal("project_worker_inspection"),
      status:z.strictObject({
        engineVersion:z.string().regex(/^[0-9A-Za-z][0-9A-Za-z.+_-]{0,79}$/),
        cliAvailable:z.boolean(),
        ipcAvailable:z.boolean(),
        capabilities:z.strictObject({
          fileBackedDrc:z.boolean(),fileBackedErc:z.boolean(),
          livePcbRead:z.boolean(),liveSchematicRead:z.boolean()
        })
      })
    }),
    z.strictObject({
      kind:z.literal("connector.local_board_counts"),version:z.literal(1),
      requestId:z.uuid(),projectId:z.uuid(),operation:z.literal("project_board_counts"),
      source:z.enum(["live-gui","file-backed"]),
      counts:z.strictObject({
        tracks:z.number().int().nonnegative().max(1_000_000),
        vias:z.number().int().nonnegative().max(1_000_000),
        footprints:z.number().int().nonnegative().max(1_000_000),
        zones:z.number().int().nonnegative().max(1_000_000),
        nets:z.number().int().nonnegative().max(1_000_000),
        shapes:z.number().int().nonnegative().max(1_000_000)
      })
    }),
    z.strictObject({
      kind:z.literal("connector.local_schematic_counts"),version:z.literal(1),
      requestId:z.uuid(),projectId:z.uuid(),operation:z.literal("project_schematic_counts"),
      counts:z.strictObject({
        components:z.number().int().nonnegative().max(1_000_000),
        populated:z.number().int().nonnegative().max(1_000_000),
        dnp:z.number().int().nonnegative().max(1_000_000),
        inBom:z.number().int().nonnegative().max(1_000_000)
      }).refine(
        counts=>counts.populated<=counts.components&&counts.dnp<=counts.components&&
          counts.inBom<=counts.components,"Invalid schematic counts")
    })  ])
});
const writeRevisionsResult = z.strictObject({
  kind: z.literal("connector.write_revisions_result"),
  version: z.literal(1),
  requestId: z.uuid(),
  expectedBoardSha256: z.string().regex(/^[a-f0-9]{64}$/),
  expectedLiveBoardSha256: z.string().regex(/^[a-f0-9]{64}$/).optional()
});
const writeResult = z.strictObject({
  kind: z.literal("connector.write_result"),
  version: z.literal(1),
  sequence: z.number().int().min(1).max(16),
  result: z.strictObject({
    requestId: z.uuid(),
    projectId: z.uuid(),
    operation: z.literal("pcb_move_footprint"),
    nativeCommitted: z.boolean(),
    savedToDisk: z.boolean(),
    diskBoardSha256: z.string().regex(/^[a-f0-9]{64}$/).optional()
  })
});
const mcpResponse=z.strictObject({
  kind:z.literal("connector.mcp_result"),version:z.literal(1),
  sequence:z.number().int().min(1).max(16),
  result:z.strictObject({
    kind:z.literal("connector.mcp_result"),version:z.literal(1),
    requestId:z.uuid(),projectId:z.uuid(),
    method:z.enum(["catalog","call"]),ok:z.boolean(),
    tools:z.array(z.strictObject({
      name:z.string().regex(/^[a-z][a-z0-9_]{0,127}$/),
      description:z.string().max(2048),
      inputSchema:z.record(z.string(),z.unknown()),
      accessMode:z.enum(["readonly","write"])
    })).max(8).optional(),
    nextOffset:z.number().int().min(0).max(512).nullable().optional(),
    result:z.unknown().optional()
  })
});
const CLOSE_POLICY=1008;

/** A trusted read timeout is not a revoked grant. The old session is closed;
 * only a *new*, freshly signed session may accept another request. A
 * proof-bearing tool call is potentially mutating, so it stays fail-closed.
 */
export function mcpTimeoutDisposition(
  request:Readonly<{method:"catalog"|"call";proof?:object}>
):Readonly<{code:number;reason:string}>{
  return request.method==="catalog"||
    (request.method==="call"&&request.proof===undefined)
    ?{code:1013,reason:"read_timeout"}
    :{code:CLOSE_POLICY,reason:"policy"};
}
const MAX_SOCKETS=96;
const MAX_PER_IP=6;
const MAX_PER_MINUTE=12;
const MINUTE=60_000;
const INITIAL_TIMEOUT=15_000;
const PROOF_TIMEOUT=60_000;
const MAX_SESSION=300_000;

/** A signed lease expiring normally is not a revoked device or bad signature.
 * Only an authenticated ready session may close normally at its lifetime cap. */
export function connectorExpiryDisposition(phase:string):{code:number;reason:string}{
  return phase==="ready"
    ? {code:1000,reason:"session_expired"}
    : {code:CLOSE_POLICY,reason:"policy"};
}

function decodeSignature(raw:string):Buffer|null{
  const bytes=Buffer.from(raw,"base64url");
  return bytes.length===64&&bytes.toString("base64url")===raw?bytes:null;
}
function denyUpgrade(socket:Socket,status=403):void{
  if(socket.destroyed)return;
  socket.end("HTTP/1.1 "+status+" Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
}
function isAllowedUpgrade(req:IncomingMessage,origin:string):boolean{
  const expected=new URL(origin);
  return req.method==="GET"&&req.url==="/api/v1/connector/ws"&&
    req.headers.host===expected.host&&
    // No browser-initiated WebSockets, cookies, bearer tokens or claimed protocol.
    req.headers.origin===undefined&&req.headers.cookie===undefined&&
    req.headers.authorization===undefined&&
    req.headers["sec-websocket-protocol"]===undefined&&
    req.headers["sec-websocket-extensions"]===undefined;
}
function asJson(raw:Buffer):unknown{
  try{return JSON.parse(raw.toString("utf8")) as unknown;}catch{return null;}
}
/**
 * Live WebSocket transport for an outbound device-initiated connection.
 * Feature gated OFF by default. Native read-only DRC counts require a second
 * explicit one-shot operator flag; no arbitrary command or file-data relay.
 * TLS termination MUST be enforced by a trusted ingress before activation
 * in production; the upgrade route itself is HTTP on the internal listener.
 */
export function attachConnectorWebSocket(
  httpServer:Server,
  options:{
    publicOrigin:string;
    proofs:DeviceProofPort;
    connections:BoundConnectorConnections;
    /** No production owner-consent verifier has been provisioned. Fail closed. */
    ownerConsent?:OwnerReadConsentPort;
    /** Separate default-OFF owner-managed project switch; original OAuth and
     * signed device/session authorization remain mandatory for every read. */
    managedGrant?:ManagedReadGrantPort;
    /** Default OFF; device must additionally claim this native operation. */
    managedNativeRead?:boolean;
    /**
     * Explicit no-customer metadata pilot: the owner already granted the
     * OAuth client/project in Cloud and manually started a one-shot device
     * process. No independent WebAuthn ceremony is asserted by this mode.
     * A separate, default-off flag is required before a single native DRC
     * counts-only operation can be requested. No general commands or paths.
     */
    operatorLocalOnce?:boolean;
    // Separate opt-in flag for foreground owner-operated native DRC counts.
    // Without this flag even the local one-shot pilot cannot run KiCad.
    operatorNativeDrcOnce?:boolean;
    // Separate manually started, one-shot project worker inspection.
    operatorInspectionOnce?:boolean;
    operatorBoardCountsOnce?:boolean;
    operatorSchematicCountsOnce?:boolean;
    /** Explicit single-user, loopback development only. Never used in production. */
    localDevFolderBrowse?:boolean;
    /** Signed device owner folder browse in production; separate from local-dev. */
    productionFolderBrowse?:boolean;
    maxConnections?:number;
    sourceOf:RequestSourceResolver;
  }
):{close:()=>Promise<void>;
  prepareOwnerSummary:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerSummary|null;
  requestSummary:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerSummary)=>Promise<SummaryReadResult|null>;
  prepareOwnerDrc:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerDrc|null;
  requestDrc:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerDrc)=>Promise<DrcReadResult|null>;
  prepareOwnerInspection:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerInspection|null;
  requestInspection:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerInspection)=>Promise<InspectionReadResult|null>;
  prepareOwnerBoardCounts:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerBoardCounts|null;
  requestBoardCounts:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerBoardCounts)=>Promise<BoardCountsReadResult|null>;
  prepareOwnerSchematicCounts:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string)=>PreparedOwnerSchematicCounts|null;
  requestSchematicCounts:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerSchematicCounts)=>Promise<SchematicCountsReadResult|null>;
  isDeviceConnected:(ownerSub:string,deviceId:string)=>boolean;
  /** Authenticated claim only; an advertised operation is not a grant. */
  getDeviceCapabilityClaim:(ownerSub:string,deviceId:string)=>ConnectorCapabilityClaim|null;
  prepareWriteRevisions:(owner:string,deviceId:string,
    projectId:string)=>Promise<PreparedWriteRevisions|null>;
  requestWrite:(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,proof:object,persistToDisk?:boolean)=>Promise<WriteOperationResult|null>;
  requestMcp:(oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string,
    request:Readonly<{requestId:string;method:"catalog"|"call";offset?:number;
      toolName?:string;argumentsJson?:string;proof?:object}>)
      =>Promise<GenericMcpReply|null>;
  getTrustedContext:(ownerSub:string,
    deviceId:string)=>import("./connector-read-gate.js").TrustedConnectorContext|null;
  localFolders:LocalFolderPort}{
  // Never let a lightweight pilot setting downgrade an independent owner
  // approval dependency, even when used outside the production entrypoint.
  if(options.operatorLocalOnce&&options.ownerConsent)
    throw Error("Conflicting owner approval modes");
  if(options.managedNativeRead&&!options.managedGrant)
    throw Error("Managed native reads require independently scoped owner grants");
  if(options.managedGrant&&(options.operatorLocalOnce||options.ownerConsent))
    throw Error("Managed Connector cannot share one-shot approval modes");
  if(options.operatorNativeDrcOnce&&!options.operatorLocalOnce)
    throw Error("Native DRC pilot requires explicit local one-shot mode");
  if(options.operatorInspectionOnce&&!options.operatorLocalOnce)
    throw Error("Project inspection requires explicit local one-shot mode");
  if(options.operatorBoardCountsOnce&&!options.operatorLocalOnce)
    throw Error("PCB counts require explicit local one-shot mode");
  if(options.operatorSchematicCountsOnce&&!options.operatorLocalOnce)
    throw Error("Schematic counts require explicit local one-shot mode");
  if(options.localDevFolderBrowse&&options.productionFolderBrowse)
    throw Error("Conflicting folder browse modes");
  const folderBrowse=Boolean(options.localDevFolderBrowse||options.productionFolderBrowse);
  const wss=new WebSocketServer({noServer:true,perMessageDeflate:false,
    maxPayload:65_536,clientTracking:true});
  const sockets=new Set<WebSocket>();
  const readyDevices=new Map<string,{socket:WebSocket,entry:Entry}>();
  const socketKey=(owner:string,device:string)=>JSON.stringify([owner,device]);
  const ipOpen=new Map<string,number>();
  const ipWindows=new Map<string,{start:number,count:number}>();
  // Per-device throttle limits challenge reservation from self-claimed IDs.
  // Distributed DoS limits are still required before feature activation.
  const deviceWindows=new Map<string,{start:number,count:number}>();
  const preparedIntents=new WeakMap<PreparedRead,{
    socket:WebSocket;scope:string;deadline:number;
  }>();
  const reservedSockets=new WeakMap<WebSocket,PreparedRead>();
  let stopped=false;
  const waitingOAuth=new WeakMap<PendingRead,TrustedOAuthReadIdentity>();

  function allowWindow(buckets:Map<string,{start:number,count:number}>,
    id:string,max:number):boolean{
    const now=performance.now();
    const prior=buckets.get(id);
    if(!prior||now-prior.start>=MINUTE){
      buckets.set(id,{start:now,count:1});return true;
    }
    if(prior.count>=max)return false;
    prior.count++;return true;
  }
  function reject(ws:WebSocket):void{
    if(ws.readyState===WebSocket.OPEN)ws.close(CLOSE_POLICY,"policy");
    else ws.terminate();
  }
  const upgrade=(req:IncomingMessage,socket:Socket,head:Buffer):void=>{
    const ip=options.sourceOf(req);
    if(stopped||!ip||!isAllowedUpgrade(req,options.publicOrigin)){
      denyUpgrade(socket);return;
    }
    if(sockets.size>=(options.maxConnections??MAX_SOCKETS)||
       (ipOpen.get(ip)??0)>=MAX_PER_IP||
       !allowWindow(ipWindows,ip,MAX_PER_MINUTE)){
      denyUpgrade(socket,429);return;
    }
    try{
      wss.handleUpgrade(req,socket,head,ws=>{
        sockets.add(ws);
        ipOpen.set(ip,(ipOpen.get(ip)??0)+1);
        const entry:Entry={phase:"new",owner:"",device:"",challenge:"",
          nonce:"",queued:0,pending:Promise.resolve(),timer:null,lastPong:Date.now(),
          readSequence:new ConnectorReadSequence(options.managedGrant?16:1),folderBrowseSupported:false,
          mcpBridgeSupported:false};
        function expire(ms:number):void{
          if(entry.timer)clearTimeout(entry.timer);
          entry.timer=setTimeout(()=>{
            const close=connectorExpiryDisposition(entry.phase);
            entry.phase="closed";
            if(ws.readyState===WebSocket.OPEN)ws.close(close.code,close.reason);
            else ws.terminate();
          },ms);
          entry.timer.unref();
        }
        function closed():boolean{return entry.phase==="closed";}
        function fail():void{
          entry.phase="closed";
          entry.readSequence.close();
          if(entry.awaiting){
            clearTimeout(entry.awaiting.timer);
            entry.awaiting.resolve(null);
            entry.awaiting=undefined;
          }
          if(entry.validating){
            clearTimeout(entry.validating.timer);
            entry.validating.resolve(null);
            entry.validating=undefined;
          }
          if(entry.folderPending){
            clearTimeout(entry.folderPending.timer);
            entry.folderPending.resolve(null);
            entry.folderPending=undefined;
          }
          if(entry.revisionsPending){
            clearTimeout(entry.revisionsPending.timer);
            entry.revisionsPending.resolve(null);
            entry.revisionsPending=undefined;
          }
          if(entry.writePending){
            clearTimeout(entry.writePending.timer);
            entry.writePending.resolve(null);
            entry.writePending=undefined;
          }
          if(entry.mcpPending){
            clearTimeout(entry.mcpPending.timer);
            entry.mcpPending.resolve(null);
            entry.mcpPending=undefined;
          }
          reject(ws);
        }
        function send(msg:object):void{
          if(ws.readyState!==WebSocket.OPEN)throw Error("socket_closed");
          ws.send(JSON.stringify(msg));
        }
        async function cancelChallenge():Promise<void>{
          if(entry.challenge){
            const id=entry.challenge;
            entry.challenge="";
            await options.proofs.cancel(entry.owner,entry.device,id);
          }
        }
        async function frame(payload:Buffer,isBinary:boolean):Promise<void>{
          if(entry.phase==="closed"||isBinary||payload.length===0||
             payload.length>(entry.phase==="ready"&&entry.mcpBridgeSupported?
                65_536:folderBrowse?8192:1024)){
            fail();return;
          }
          const raw=asJson(payload);
          if(entry.phase==="new"){
            const parsed=hello.safeParse(raw);
            if(!parsed.success ||
               !allowWindow(deviceWindows,parsed.data.ownerSub+":"+parsed.data.deviceId,5)){
              fail();return;
            }
            entry.owner=parsed.data.ownerSub;entry.device=parsed.data.deviceId;
            entry.folderBrowseSupported=parsed.data.folderBrowse===1;
            entry.mcpBridgeSupported=parsed.data.mcpBridge===1;
            entry.pendingCatalogClaim=parsed.data.catalog;
            const issue=await options.proofs.issue(entry.owner,entry.device);
            if(issue.kind!=="issued"){fail();return;}
            entry.challenge=issue.challengeId;entry.nonce=issue.nonce;
            if(ws.readyState!==WebSocket.OPEN||closed()){
              await cancelChallenge();return;
            }
            entry.phase="device_challenge";
            expire(Math.min(PROOF_TIMEOUT,Math.max(1,issue.expiresAtMs-Date.now())));
            send({kind:"device.challenge",version:1,challengeId:issue.challengeId,
              deviceId:issue.deviceId,nonce:issue.nonce,expiresAtMs:issue.expiresAtMs});
            return;
          }
          if(entry.phase==="device_challenge"){
            const parsed=proof.safeParse(raw);
            const signature=parsed.success?decodeSignature(parsed.data.signature):null;
            if(!signature){fail();return;}
            const verified=await options.proofs.verify(entry.owner,entry.device,
              entry.challenge,entry.nonce,signature);
            if(verified.kind!=="verified"){fail();return;}
            entry.challenge="";entry.nonce="";
            if(ws.readyState!==WebSocket.OPEN||closed())return;
            const session=await options.connections.begin(ws,{
              ownerSub:entry.owner,deviceId:verified.deviceId});
            if(session.kind!=="issued"){fail();return;}
            if(ws.readyState!==WebSocket.OPEN||closed()){
              await options.connections.disconnect(ws);return;
            }
            entry.phase="session_challenge";
            entry.sessionDeadline=performance.now()+MAX_SESSION;
            expire(Math.min(PROOF_TIMEOUT,Math.max(1,session.expiresAtMs-Date.now())));
            send({kind:"connector.session_challenge",version:1,
              sessionId:session.sessionId,challengeId:session.challengeId,
              deviceId:verified.deviceId,nonce:session.nonce,binding:session.binding,
              expiresAtMs:session.expiresAtMs});
            return;
          }
          if(entry.phase==="session_challenge"){
            const parsed=sessionProof.safeParse(raw);
            const signature=parsed.success?decodeSignature(parsed.data.signature):null;
            if(!signature||!await options.connections.activate(ws,signature)){
              fail();return;
            }
            if(closed()||ws.readyState!==WebSocket.OPEN)return;
            entry.phase="ready";
            entry.catalogClaim=entry.pendingCatalogClaim;
            entry.pendingCatalogClaim=undefined;
            expire(Math.max(1,(entry.sessionDeadline??0)-performance.now()));
            send({kind:"connector.ready",version:1});
            readyDevices.set(socketKey(entry.owner,entry.device),{socket:ws,entry});
            return;
          }
          // Device-local folder selection is a separate *owner-only* sandbox
          // request. No file contents, paths, OAuth tokens or tool results.
          if(entry.phase==="ready"&&folderBrowse&&entry.folderPending){
            const pending=entry.folderPending;
            entry.folderPending=undefined;
            clearTimeout(pending.timer);
            const reply=folderResponse.safeParse(raw);
            if(!reply.success||pending.requestId!==reply.data.requestId||
               pending.operation!==reply.data.operation){
              pending.resolve(null);fail();return;
            }
            if(reply.data.operation==="path"){
              pending.resolve(reply.data.path);
            }else if(reply.data.operation==="choose"){
              if(reply.data.status==="selected"&&(!reply.data.folderId||!reply.data.name||
                !reply.data.projects?.length)){
                pending.resolve(null);fail();return;
              }
              pending.resolve({status:reply.data.status,
                ...(reply.data.folderId?{folderId:reply.data.folderId}:{}),
                ...(reply.data.name?{name:reply.data.name}:{}),
                ...(reply.data.projects?{projects:reply.data.projects}:{})});
            }else if(reply.data.operation==="list"){
              pending.resolve({
                folderId:reply.data.folderId,name:reply.data.name,
                parentId:reply.data.parentId,project:reply.data.project,
                more:reply.data.more,folders:reply.data.folders
              });
            }else{pending.resolve(reply.data.ok);}
            return;
          }
          if(entry.phase==="ready"&&entry.revisionsPending){
            const pending=entry.revisionsPending;
            entry.revisionsPending=undefined;
            clearTimeout(pending.timer);
            const reply=writeRevisionsResult.safeParse(raw);
            if(!reply.success||pending.requestId!==reply.data.requestId){
              pending.resolve(null);fail();return;
            }
            pending.resolve({
              expectedBoardSha256:reply.data.expectedBoardSha256,
              ...(reply.data.expectedLiveBoardSha256?{expectedLiveBoardSha256:reply.data.expectedLiveBoardSha256}:{})
            });
            return;
          }
          if(entry.phase==="ready"&&entry.mcpPending){
            const pending=entry.mcpPending;
            entry.mcpPending=undefined;
            clearTimeout(pending.timer);
            const reply=mcpResponse.safeParse(raw);
            if(!reply.success||reply.data.sequence!==pending.sequence||
               reply.data.result.requestId!==pending.requestId||
               reply.data.result.projectId!==pending.projectId||
               reply.data.result.method!==pending.method||
               !entry.readSequence.complete(pending.sequence)){
              pending.resolve(null);fail();return;
            }
            try{send({kind:"connector.mcp_ack",version:1,
              sequence:pending.sequence,requestId:pending.requestId});}
            catch{pending.resolve(null);fail();return;}
            pending.resolve(reply.data.result);
            return;
          }
          if(entry.phase==="ready"&&entry.writePending){
            const pending=entry.writePending;
            entry.writePending=undefined;
            clearTimeout(pending.timer);
            const reply=writeResult.safeParse(raw);
            if(!reply.success||reply.data.sequence!==pending.sequence||
               reply.data.result.requestId!==pending.requestId||
               reply.data.result.projectId!==pending.projectId){
              pending.resolve(null);fail();return;
            }
            // Never acknowledge a response until the signed-session
            // sequence has been validated and released for the next call.
            if(!entry.readSequence.complete(pending.sequence)){
              pending.resolve(null);fail();return;
            }
            try{
              send({
                kind:"connector.write_ack",version:1,
                sequence:pending.sequence,requestId:pending.requestId
              });
            }catch{
              pending.resolve(null);fail();return;
            }
            pending.resolve(reply.data.result);
            return;
          }
          // A result is meaningful only if this same authenticated socket
          // has an outstanding, pre-authorized server-originated request.
          if(entry.phase==="ready"&&entry.awaiting){
            const pending=entry.awaiting;
            entry.awaiting=undefined;
            entry.validating=pending;
            // Do not cancel the 12s request watchdog while the final
            // database grant check is still awaiting a response. Otherwise
            // a stalled query can hold the HTTP relay promise indefinitely.
            const decoded=readResult.safeParse(raw);
            if(!decoded.success||Date.now()>=pending.deadline||
               performance.now()>=pending.monotonicDeadline||
               decoded.data.sequence!==pending.sequence||
               decoded.data.result.requestId!==pending.requestId||
               decoded.data.result.projectId!==pending.projectId||
               decoded.data.result.operation!==pending.operation){
              entry.validating=undefined;
              clearTimeout(pending.timer);
              pending.resolve(null);fail();return;
            }
            // Revocation between request and result must discard the answer.
            // The OAuth authority is bound in the pending closure below.
            const allowed=await options.connections.authorizeOutgoingSummary(
              ws,waitingOAuth.get(pending)!,pending.projectId) &&
              (!options.managedGrant||await options.managedGrant.isEnabled(
                waitingOAuth.get(pending)!,entry.device,pending.projectId,pending.operation));
            entry.validating=undefined;
            clearTimeout(pending.timer);
            // The database grant check is asynchronous. Neither its start
            // time nor a previously valid socket extends the signed request
            // deadline or the device session lease.
            if(!allowed||closed()||ws.readyState!==WebSocket.OPEN||
               Date.now()>=pending.deadline||
               performance.now()>=pending.monotonicDeadline||
               performance.now()>=(entry.sessionDeadline??0)){
              pending.resolve(null);fail();return;
            }
            if(!entry.readSequence.complete(decoded.data.sequence)){
              pending.resolve(null);fail();return;
            }
            send({kind:"connector.read_ack",version:1,sequence:pending.sequence,
              requestId:pending.requestId});
            pending.resolve(decoded.data.result);
            if(!options.managedGrant)ws.close(1000,"read_completed");
            return;
          }
          // No native operation, unsolicited result, or arbitrary frame.
          fail();
        }
        expire(INITIAL_TIMEOUT);
        ws.on("pong",()=>{entry.lastPong=Date.now();});
        ws.on("message",(data,isBinary)=>{
          if(closed()){fail();return;}
          entry.queued++;
          if(entry.queued>4){fail();return;}
          const bytes=Buffer.isBuffer(data)?data:Buffer.from(data as ArrayBuffer);
          entry.pending=entry.pending.then(()=>frame(bytes,isBinary))
            .catch(()=>{fail();}).finally(()=>{entry.queued--;});
        });
        ws.on("close",()=>{
          entry.phase="closed";
          entry.readSequence.close();
          if(entry.timer)clearTimeout(entry.timer);
          sockets.delete(ws);
          const key=socketKey(entry.owner,entry.device);
          if(readyDevices.get(key)?.socket===ws)readyDevices.delete(key);
          if(entry.awaiting){
            clearTimeout(entry.awaiting.timer);
            entry.awaiting.resolve(null);
            entry.awaiting=undefined;
          }
          if(entry.validating){
            clearTimeout(entry.validating.timer);
            entry.validating.resolve(null);
            entry.validating=undefined;
          }
          if(entry.folderPending){
            clearTimeout(entry.folderPending.timer);
            entry.folderPending.resolve(null);
            entry.folderPending=undefined;
          }
          if(entry.revisionsPending){
            clearTimeout(entry.revisionsPending.timer);
            entry.revisionsPending.resolve(null);
            entry.revisionsPending=undefined;
          }
          if(entry.writePending){
            clearTimeout(entry.writePending.timer);
            entry.writePending.resolve(null);
            entry.writePending=undefined;
          }
          if(entry.mcpPending){
            clearTimeout(entry.mcpPending.timer);
            entry.mcpPending.resolve(null);
            entry.mcpPending=undefined;
          }
          const count=(ipOpen.get(ip)??1)-1;
          if(count<=0)ipOpen.delete(ip);else ipOpen.set(ip,count);
          void Promise.allSettled([
            cancelChallenge(),
            options.connections.disconnect(ws)
          ]);
        });
        ws.on("error",()=>{fail();});
      });
    }catch{denyUpgrade(socket);}
  };
  httpServer.on("upgrade",upgrade);
  const heartbeat=setInterval(()=>{
    const now=performance.now();
    for(const ws of sockets){
      // ping/pong checks transport liveness, NOT extension of DB lease.
      const e=(ws as WebSocket & {isAlive?:boolean});
      // Missed transport heartbeat is not a failed device authorization.
      // Termination yields an abnormal close that the owner client may retry.
      if(e.isAlive===false){ws.terminate();continue;}
      e.isAlive=false;
      ws.once("pong",()=>{e.isAlive=true;});
      if(ws.readyState===WebSocket.OPEN)ws.ping();
    }
    if(ipWindows.size>1024)for(const [ip,b] of ipWindows)
      if(now-b.start>=MINUTE)ipWindows.delete(ip);
    if(deviceWindows.size>1024)for(const [id,b] of deviceWindows)
      if(now-b.start>=MINUTE)deviceWindows.delete(id);
  },30_000);
  heartbeat.unref();
  /**
   * Prepare the exact owner-facing intent BEFORE a browser WebAuthn ceremony.
   * Server-side only: no Cloud HTTP route and no bearer-token semantics.
   */
  function prepareRead(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string,operation:ReadOperation):PreparedRead|null{
    if(operation==="run_drc"&&!(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorNativeDrcOnce)))
      return null;
    if(operation==="project_worker_inspection"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorInspectionOnce)))return null;
    if(operation==="project_board_counts"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorBoardCountsOnce)))return null;
    if(operation==="project_schematic_counts"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorSchematicCountsOnce)))return null;
    if(stopped||(!options.ownerConsent&&!options.operatorLocalOnce&&!options.managedGrant)||!oauth||
       typeof oauth.ownerSub!=="string"||!oauth.ownerSub||
       typeof oauth.clientId!=="string"||!oauth.clientId||
       !/^[0-9a-f-]{36}$/i.test(deviceId)||
       !/^[0-9a-f-]{36}$/i.test(projectId))return null;
    const active=readyDevices.get(socketKey(oauth.ownerSub,deviceId));
    const managedDrc=Boolean(options.managedGrant&&options.managedNativeRead&&operation==="run_drc");
    if(!active||active.entry.phase!=="ready"||
       (active.entry.readSent&&!options.managedGrant)||active.entry.validating||
       active.entry.awaiting||active.socket.readyState!==WebSocket.OPEN||
       (active.entry.sessionDeadline??0)-performance.now()<(managedDrc?75_000:40_000)||
       reservedSockets.has(active.socket))return null;
    if(options.managedNativeRead&&operation!=="project_summary"&&
       !active.entry.catalogClaim)return null;
     if(!allowsClaimedRead(active.entry.catalogClaim??null,operation))return null;
    const intent=Object.freeze({
      requestId:randomUUID(),ownerSub:oauth.ownerSub,clientId:oauth.clientId,
      deviceId,projectId,origin:options.publicOrigin,
      operation,expiresAtUnixMs:Date.now()+30_000
    }) as PreparedRead;
    preparedIntents.set(intent,{
      socket:active.socket,
      scope:JSON.stringify([oauth.ownerSub,oauth.clientId,deviceId,projectId]),
      deadline:performance.now()+30_000
    });
    reservedSockets.set(active.socket,intent);
    const timeout=setTimeout(()=>{
      if(reservedSockets.get(active.socket)===intent)
        reservedSockets.delete(active.socket);
    },30_000);
    timeout.unref();
    return intent;
  }

  function prepareOwnerSummary(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string):PreparedOwnerSummary|null{
    return prepareRead(oauth,deviceId,projectId,"project_summary") as PreparedOwnerSummary|null;
  }
  function prepareOwnerDrc(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string):PreparedOwnerDrc|null{
    return prepareRead(oauth,deviceId,projectId,"run_drc") as PreparedOwnerDrc|null;
  }
  function prepareOwnerInspection(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string):PreparedOwnerInspection|null{
    return prepareRead(oauth,deviceId,projectId,
      "project_worker_inspection") as PreparedOwnerInspection|null;
  }
  function prepareOwnerBoardCounts(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string):PreparedOwnerBoardCounts|null{
    return prepareRead(oauth,deviceId,projectId,
      "project_board_counts") as PreparedOwnerBoardCounts|null;
  }
  function prepareOwnerSchematicCounts(oauth:TrustedOAuthReadIdentity,
    deviceId:string,projectId:string):PreparedOwnerSchematicCounts|null{
    return prepareRead(oauth,deviceId,projectId,
      "project_schematic_counts") as PreparedOwnerSchematicCounts|null;
  }

  async function requestRead(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared:PreparedRead|undefined,
    operation:ReadOperation):Promise<ReadResult|null>{
    if(operation==="run_drc"&&!(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorNativeDrcOnce)))
      return null;
    if(operation==="project_worker_inspection"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorInspectionOnce)))return null;
    if(operation==="project_board_counts"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorBoardCountsOnce)))return null;
    if(operation==="project_schematic_counts"&&
       !(options.managedNativeRead||(options.operatorLocalOnce&&options.operatorSchematicCountsOnce)))return null;
    if(stopped||(!options.ownerConsent&&!options.operatorLocalOnce&&!options.managedGrant)||!oauth||typeof oauth.ownerSub!=="string"||
      !/^[0-9a-f-]{36}$/i.test(deviceId)||
      !/^[0-9a-f-]{36}$/i.test(projectId))return null;
    const active=readyDevices.get(socketKey(oauth.ownerSub,deviceId));
    if(!active)return null;
    const {socket,entry}=active;
    const managedDrc=Boolean(options.managedGrant&&options.managedNativeRead&&operation==="run_drc");
    if(options.managedNativeRead&&operation!=="project_summary"&&
       !entry.catalogClaim)return null;
     if(!allowsClaimedRead(entry.catalogClaim??null,operation))return null;
    // Never dispatch using the old direct-consent shortcut.
    if(!prepared||typeof prepared!=="object")return null;
    const reserved=preparedIntents.get(prepared);
    if(!reserved)return null;
    // A prepared consent identity can be presented only once, even if
    // its object was paired with a different OAuth client or device.
    preparedIntents.delete(prepared);
    if(reservedSockets.get(reserved.socket)===prepared)
      reservedSockets.delete(reserved.socket);
    if(reserved.socket!==socket||
       reserved.scope!==JSON.stringify([
         oauth.ownerSub,oauth.clientId,deviceId,projectId
       ])||
       prepared.ownerSub!==oauth.ownerSub||
       prepared.clientId!==oauth.clientId||
       prepared.deviceId!==deviceId||prepared.projectId!==projectId||
       prepared.origin!==options.publicOrigin||
       prepared.operation!==operation||
       reserved.deadline<=performance.now()||
       prepared.expiresAtUnixMs<=Date.now())return null;
    const requestId=prepared.requestId;
    const ownerExpiresAtUnixMs=prepared.expiresAtUnixMs;
    const ownerExpiresAtMonotonic=reserved.deadline;
    if(entry.phase!=="ready"||(entry.readSent&&!options.managedGrant)||
       entry.awaiting||entry.validating||
      socket.readyState!==WebSocket.OPEN||
      (entry.sessionDeadline??0)-performance.now()<(managedDrc?65_000:10_000))return null;
    const sequence=entry.readSequence.reserve();
    if(sequence===null)return null;
    if(!options.managedGrant)entry.readSent=true; // Preserve original one-shot semantics.
    // A registered verifier must consume a freshly owner-authenticated,
    // one-shot assertion; OAuth and device signatures cannot replace it.
    let consentTimer:ReturnType<typeof setTimeout>|undefined;
    let consentTimedOut=false;
    let onConsentDisconnect:()=>void=()=>{};
    const consentDisconnected=new Promise<boolean>(resolve=>{
      onConsentDisconnect=()=>resolve(false);
      socket.once("close",onConsentDisconnect);
    });
    let consented:boolean;
    try{
      consented=await Promise.race([
        options.managedGrant ?
          options.managedGrant.isEnabled(oauth,deviceId,projectId,operation) :
        options.operatorLocalOnce ? Promise.resolve(true) :
          options.ownerConsent!.consume({oauth,deviceId,projectId,requestId,
            origin:options.publicOrigin,operation:"project_summary",
            expiresAtUnixMs:ownerExpiresAtUnixMs}),
        new Promise<boolean>(resolve=>{
          consentTimer=setTimeout(()=>{consentTimedOut=true;resolve(false);},8_000);
          consentTimer.unref();
        }),
        consentDisconnected
      ]).finally(()=>{
        if(consentTimer)clearTimeout(consentTimer);
        socket.off("close",onConsentDisconnect);
      });
    }catch{reject(socket);return null;}
    if(!consented||consentTimedOut||entry.phase!=="ready"||
      socket.readyState!==WebSocket.OPEN||
      performance.now()>=ownerExpiresAtMonotonic||
      Date.now()>=ownerExpiresAtUnixMs){
      reject(socket);return null;
    }
    let preflightTimer:ReturnType<typeof setTimeout>|undefined;
    let preflightTimedOut=false;
    let onDisconnect:()=>void=()=>{};
    // A stalled *initial* database grant check must not leave the HTTP
    // request pending before the 12-second read watchdog even exists.
    // A disconnected device must release that wait immediately as well.
    const disconnected=new Promise<boolean>(resolve=>{
      onDisconnect=()=>resolve(false);
      socket.once("close",onDisconnect);
    });
    let allowed:boolean;
    try{
      allowed=await Promise.race([
        options.connections.authorizeOutgoingSummary(socket,oauth,projectId),
        new Promise<boolean>(resolve=>{
          preflightTimer=setTimeout(()=>{preflightTimedOut=true;resolve(false);},8_000);
          preflightTimer.unref();
        }),
        disconnected
      ]).finally(()=>{
        if(preflightTimer)clearTimeout(preflightTimer);
        socket.off("close",onDisconnect);
      });
    }catch{
      // Database failures are authorization denial, not an open or
      // retryable remote read capability. Never leave a ready socket.
      reject(socket);return null;
    }
    if(preflightTimedOut){reject(socket);return null;}
    if(!allowed||entry.phase!=="ready"||socket.readyState!==WebSocket.OPEN||
      (entry.sessionDeadline??0)-performance.now()<(managedDrc?65_000:10_000))return null;
    if(performance.now()>=ownerExpiresAtMonotonic||Date.now()>=ownerExpiresAtUnixMs){
      reject(socket);return null;
    }
    return new Promise<ReadResult|null>(resolve=>{
      const timer=setTimeout(()=>{
        entry.awaiting=undefined;
        entry.validating=undefined;
        resolve(null);reject(socket);
      },managedDrc?55_000:12_000);
      timer.unref();
      // Wall milliseconds remain in the wire frame; local authorization cannot
      // be extended by changing the host system clock.
      // The 30s managed intent is checked before dispatch. A signed, explicitly
      // scoped DRC job then has its own bounded deadline for the Windows CLI.
      // Legacy one-shot and metadata reads preserve their original 8s fence.
      const deadline=managedDrc?Date.now()+50_000:
        Math.min(Date.now()+8_000,ownerExpiresAtUnixMs);
      const monotonicDeadline=managedDrc?performance.now()+50_000:
        Math.min(performance.now()+8_000,ownerExpiresAtMonotonic);
      if(deadline<=Date.now()||monotonicDeadline<=performance.now()){
        clearTimeout(timer);resolve(null);reject(socket);return;
      }
      const pending:PendingRead={requestId,projectId,operation,sequence,
        deadline,monotonicDeadline,resolve,timer};
      waitingOAuth.set(pending,oauth);
      entry.awaiting=pending;
      try{socket.send(JSON.stringify({
        kind:"connector.authorized_read",version:1,sequence,
        request:{kind:"connector.read_request",version:1,requestId,
          deviceId,projectId,operation,deadlineUnixMs:deadline}
      }));}catch{
        clearTimeout(timer);entry.awaiting=undefined;resolve(null);reject(socket);
      }
    });
  }

  async function requestSummary(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerSummary):Promise<SummaryReadResult|null>{
    const result=await requestRead(oauth,deviceId,projectId,prepared,"project_summary");
    return result?.operation==="project_summary"?result:null;
  }
  async function requestDrc(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerDrc):Promise<DrcReadResult|null>{
    const result=await requestRead(oauth,deviceId,projectId,prepared,"run_drc");
    return result?.operation==="run_drc"?result:null;
  }
  async function requestInspection(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerInspection):Promise<InspectionReadResult|null>{
    const result=await requestRead(oauth,deviceId,projectId,prepared,
      "project_worker_inspection");
    return result?.operation==="project_worker_inspection"?result:null;
  }

  async function requestBoardCounts(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerBoardCounts):Promise<BoardCountsReadResult|null>{
    const result=await requestRead(oauth,deviceId,projectId,prepared,"project_board_counts");
    return result?.operation==="project_board_counts"?result:null;
  }
  async function requestSchematicCounts(oauth:TrustedOAuthReadIdentity,deviceId:string,
    projectId:string,prepared?:PreparedOwnerSchematicCounts):Promise<SchematicCountsReadResult|null>{
    const result=await requestRead(oauth,deviceId,projectId,prepared,"project_schematic_counts");
    return result?.operation==="project_schematic_counts"?result:null;
  }
  async function queryFolder(owner:string,deviceId:string,operation:"list"|"bind"|"choose"|"path",
    folderId:string,projectId?:string):Promise<LocalFolderListing|NativeFolderSelection|string|boolean|null>{
    // The owner/device pair is taken from the authenticated signed session.
    // Browser-supplied tokens never become filesystem paths on the server.
    if(!folderBrowse||!owner||owner.length>256)return null;
    if(options.localDevFolderBrowse&&owner!=="local-dev-owner")return null;
    if(options.productionFolderBrowse&&owner==="local-dev-owner")return null;
    if((operation==="list"||operation==="bind")&&
       (folderId.length<1||folderId.length>64||
        !/^[A-Za-z0-9_-]+$/.test(folderId)))return null;
    if((operation==="choose"||operation==="path")&&folderId!=="")return null;
    if((operation==="bind"||operation==="path")&&
      (!projectId||!z.uuid().safeParse(projectId).success))return null;
    const active=readyDevices.get(socketKey(owner,deviceId));
    if(!active||active.entry.phase!=="ready"||
       active.socket.readyState!==WebSocket.OPEN||
       !active.entry.folderBrowseSupported||
       active.entry.folderPending||active.entry.awaiting||active.entry.validating||
       (active.entry.sessionDeadline??0)-performance.now()<8_000)return null;
    // A signed session is renewed by the Connector on expiry. Do not
    // block Browse for the last 130 seconds of a valid 5-minute lease;
    // allow a bounded request while the existing lease is still valid.
    const remaining=Math.max(0,(active.entry.sessionDeadline??0)-performance.now());
    const waitMs=Math.max(1,Math.min(operation==="choose"?120_000:5_000,
      remaining-2_000));
    const requestId=randomUUID();
    return new Promise<LocalFolderListing|NativeFolderSelection|string|boolean|null>(resolve=>{
      const timer=setTimeout(()=>{
        if(active.entry.folderPending?.requestId===requestId)
          active.entry.folderPending=undefined;
        resolve(null);
      },waitMs);
      timer.unref();
      active.entry.folderPending={requestId,operation,timer,resolve};
      try{active.socket.send(JSON.stringify({
        kind:"connector.local_browser_request",version:1,operation,
        requestId,...((operation==="choose"||operation==="path")?{}:{folderId}),
        ...(projectId?{projectId}:{})
      }));}catch{
        clearTimeout(timer);
        active.entry.folderPending=undefined;
        resolve(null);
      }
    });
  }
  const localFolders:LocalFolderPort={
    supportsBrowse(owner,deviceId){
      const active=readyDevices.get(socketKey(owner,deviceId));
      return Boolean(folderBrowse&&!stopped&&active?.entry.phase==="ready"&&
        active.entry.folderBrowseSupported&&active.socket.readyState===WebSocket.OPEN&&
        (active.entry.sessionDeadline??0)>performance.now());
    },
    async getProjectPath(owner,deviceId,projectId){
      const value=await queryFolder(owner,deviceId,"path","",projectId);
      return typeof value==="string"?value:null;
    },
    async chooseFolder(owner,deviceId){
      const answer=await queryFolder(owner,deviceId,"choose","");
      return answer&&typeof answer==="object"&&"status" in answer?answer:null;
    },
    async listFolder(owner,deviceId,folderId){
      const answer=await queryFolder(owner,deviceId,"list",folderId);
      return answer&&typeof answer==="object"&&! ("status" in answer)?answer:null;
    },
    async bindFolder(owner,deviceId,folderId,projectId){
      return await queryFolder(owner,deviceId,"bind",folderId,projectId)===true;
    }
  };
  function isDeviceConnected(ownerSub:string,deviceId:string):boolean{
    if(stopped)return false;
    const ready=readyDevices.get(socketKey(ownerSub,deviceId));
    return Boolean(ready&&ready.entry.phase==="ready"&&
      ready.socket.readyState===WebSocket.OPEN&&
      (ready.entry.sessionDeadline??0)>performance.now());
  }
  function getDeviceCapabilityClaim(ownerSub:string,deviceId:string):
    ConnectorCapabilityClaim|null{
    if(!isDeviceConnected(ownerSub,deviceId))return null;
    const claim=readyDevices.get(socketKey(ownerSub,deviceId))?.entry.catalogClaim;
    return claim?{...claim,operations:[...claim.operations]}:null;
  }
  async function prepareWriteRevisions(
    owner: string, deviceId: string, projectId: string
  ): Promise<PreparedWriteRevisions | null> {
    if (stopped || !owner || !/^[0-9a-f-]{36}$/i.test(deviceId) || !/^[0-9a-f-]{36}$/i.test(projectId)) return null;
    const active = readyDevices.get(socketKey(owner, deviceId));
    if (!active || active.entry.phase !== "ready" || active.socket.readyState !== WebSocket.OPEN ||
        active.entry.awaiting || active.entry.validating || active.entry.folderPending ||
        active.entry.revisionsPending || active.entry.writePending ||
        (active.entry.sessionDeadline ?? 0) - performance.now() < 8_000) return null;
    if (active.entry.catalogClaim && !active.entry.catalogClaim.operations.includes("move_footprint")) {
      return null;
    }
    const requestId = randomUUID();
    return new Promise<PreparedWriteRevisions | null>(resolve => {
      const timer = setTimeout(() => {
        if (active.entry.revisionsPending?.requestId === requestId) {
          active.entry.revisionsPending = undefined;
        }
        resolve(null);
      }, 5_000);
      timer.unref();
      active.entry.revisionsPending = { requestId, timer, resolve };
      try {
        active.socket.send(JSON.stringify({
          kind: "connector.prepare_write_revisions",
          version: 1,
          requestId,
          deviceId,
          projectId
        }));
      } catch {
        clearTimeout(timer);
        active.entry.revisionsPending = undefined;
        resolve(null);
      }
    });
  }
  async function requestWrite(
    oauth: TrustedOAuthReadIdentity, deviceId: string, projectId: string,
    proof: object, persistToDisk: boolean = true
  ): Promise<WriteOperationResult | null> {
    if (stopped || !oauth || !/^[0-9a-f-]{36}$/i.test(deviceId) || !/^[0-9a-f-]{36}$/i.test(projectId)) return null;
    const active = readyDevices.get(socketKey(oauth.ownerSub, deviceId));
    if (!active || active.entry.phase !== "ready" || active.socket.readyState !== WebSocket.OPEN ||
        active.entry.awaiting || active.entry.validating || active.entry.folderPending ||
        active.entry.revisionsPending || active.entry.writePending || active.entry.mcpPending ||
        (active.entry.sessionDeadline ?? 0) - performance.now() < 10_000) return null;
    if (active.entry.catalogClaim && !active.entry.catalogClaim.operations.includes("move_footprint")) {
      return null;
    }
    // This is a second, transport-owned authorization boundary AFTER Cloud's
    // earlier issuer/DB reservation. A grant, token or signed device session
    // can be revoked in between; never send to the owner socket unchecked.
    if (!await options.connections.authorizeOutgoingWrite(active.socket,oauth,projectId)) {
      return null;
    }
    // The auth lookup may await a DB transaction while the owner disconnects
    // or a fresh signed socket replaces this one. Do not reserve a sequence on
    // a stale transport even if the DB lookup succeeded.
    if (stopped || readyDevices.get(socketKey(oauth.ownerSub,deviceId))!==active ||
        active.entry.phase!=="ready" || active.socket.readyState!==WebSocket.OPEN ||
        active.entry.awaiting || active.entry.validating || active.entry.folderPending ||
        active.entry.revisionsPending || active.entry.writePending || active.entry.mcpPending ||
        (active.entry.sessionDeadline??0)-performance.now()<10_000) return null;
    // Validate the sealed proposal before reserving a sequence; malformed
    // input must not strand the signed session's single in-flight slot.
    const proposal = proof as { payload?: string };
    if (!proposal || typeof proposal.payload !== "string") return null;
    let decodedPayload: { requestId?: string };
    try {
      decodedPayload = JSON.parse(Buffer.from(proposal.payload, "base64url").toString("utf8"));
    } catch {
      return null;
    }
    const requestId = decodedPayload.requestId;
    if (!requestId || typeof requestId !== "string") return null;
    const sequence = active.entry.readSequence.reserve();
    if (sequence === null) return null;

    return new Promise<WriteOperationResult | null>(resolve => {
      const timer = setTimeout(() => {
        if (active.entry.writePending?.requestId === requestId) {
          active.entry.writePending = undefined;
        }
        resolve(null);
        reject(active.socket);
      }, 12_000);
      timer.unref();
      active.entry.writePending = { requestId, projectId, sequence, timer, resolve };
      try {
        active.socket.send(JSON.stringify({
          kind: "connector.authorized_write",
          version: 1,
          sequence,
          projectId,
          proof,
          persistToDisk
        }));
      } catch {
        clearTimeout(timer);
        active.entry.writePending = undefined;
        resolve(null);
        reject(active.socket);
      }
    });
  }
  async function requestMcp(
    oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string,
    request:Readonly<{requestId:string;method:"catalog"|"call";offset?:number;
      toolName?:string;argumentsJson?:string;proof?:object}>
  ):Promise<GenericMcpReply|null>{
    if(stopped||!oauth||!z.uuid().safeParse(deviceId).success||
       !z.uuid().safeParse(projectId).success||
       !z.uuid().safeParse(request.requestId).success)return null;
    const budget=mcpRequestBudget(request);
    const current=readyDevices.get(socketKey(oauth.ownerSub,deviceId));
    if(!current||current.entry.phase!=="ready"||
       current.socket.readyState!==WebSocket.OPEN||
       current.entry.mcpBridgeSupported!==true||
       current.entry.catalogClaim?.operations.includes("mcp_bridge")!==true||
       current.entry.awaiting||current.entry.validating||
       current.entry.folderPending||current.entry.revisionsPending||
       current.entry.writePending||current.entry.mcpPending||
       (current.entry.sessionDeadline??0)-performance.now()<budget.minSessionRemainingMs)return null;
    // Signed generic MCP calls are potentially mutating. A live Read grant
    // must not survive as permission to dispatch WRITE after an Edit downgrade.
    const admitted=request.proof
      ?await options.connections.authorizeOutgoingWrite(current.socket,oauth,projectId)
      :await options.connections.authorizeOutgoingSummary(current.socket,oauth,projectId);
    if(!admitted||stopped||
       readyDevices.get(socketKey(oauth.ownerSub,deviceId))!==current||
       current.entry.phase!=="ready"||current.socket.readyState!==WebSocket.OPEN||
       current.entry.awaiting||current.entry.validating||
       current.entry.folderPending||current.entry.revisionsPending||
       current.entry.writePending||current.entry.mcpPending||
       (current.entry.sessionDeadline??0)-performance.now()<budget.minSessionRemainingMs)return null;
    if(request.method==="catalog"){
      if(!Number.isSafeInteger(request.offset)||request.offset!<0||
         request.offset!>512||
          (request.toolName!==undefined&&
           !/^[a-z][a-z0-9_]{0,127}$/.test(request.toolName)))return null;
    }else if(request.method==="call"){
      if(typeof request.toolName!=="string"||
         !/^[a-z][a-z0-9_]{0,127}$/.test(request.toolName)||
         typeof request.argumentsJson!=="string"||
         Buffer.byteLength(request.argumentsJson,"utf8")>32_768)return null;
    }else return null;
    const sequence=current.entry.readSequence.reserve();
    if(sequence===null)return null;
    return new Promise<GenericMcpReply|null>(resolve=>{
      const timer=setTimeout(()=>{
        if(current.entry.mcpPending?.requestId===request.requestId){
          current.entry.mcpPending=undefined;
        }
        resolve(null);
        const close=mcpTimeoutDisposition(request);
        if(current.socket.readyState===WebSocket.OPEN)
          current.socket.close(close.code,close.reason);
        else current.socket.terminate();
      },budget.timeoutMs);
      timer.unref();
      current.entry.mcpPending={requestId:request.requestId,
        projectId,method:request.method,sequence,timer,resolve};
      try{
        current.socket.send(JSON.stringify({
          kind:"connector.mcp_request",version:1,sequence,
          request:{
            kind:"connector.mcp_request",version:1,
            requestId:request.requestId,projectId,method:request.method,
            ...(request.method==="catalog"?{
              offset:request.offset,
              ...(request.toolName?{toolName:request.toolName}:{})
            }:{
              toolName:request.toolName,argumentsJson:request.argumentsJson,
              ...(request.proof?{proof:request.proof}:{})
            })
          }
        }));
      }catch{
        clearTimeout(timer);current.entry.mcpPending=undefined;
        resolve(null);reject(current.socket);
      }
    });
  }
  function getTrustedContext(ownerSub: string, deviceId: string): import("./connector-read-gate.js").TrustedConnectorContext | null {
    const active = readyDevices.get(socketKey(ownerSub, deviceId));
    if (!active || active.entry.phase !== "ready" || active.socket.readyState !== WebSocket.OPEN) return null;
    return options.connections.getTrustedContext(active.socket);
  }
  return {prepareOwnerSummary,requestSummary,prepareOwnerDrc,requestDrc,
    prepareOwnerInspection,requestInspection,prepareOwnerBoardCounts,requestBoardCounts,
    prepareOwnerSchematicCounts,requestSchematicCounts,prepareWriteRevisions,requestWrite,
    requestMcp,
    getTrustedContext,isDeviceConnected,
    getDeviceCapabilityClaim,localFolders,
    close:async()=>{
    if(stopped)return;
    stopped=true;
    clearInterval(heartbeat);
    httpServer.off("upgrade",upgrade);
    for(const ws of sockets)ws.terminate();
    await new Promise<void>(resolve=>wss.close(()=>resolve()));
  }};
}
