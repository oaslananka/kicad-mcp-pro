import {createHash} from "node:crypto";

const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const NAME=/^[a-z][a-z0-9_]{0,127}$/;
const NEVER_BRIDGE=new Set(["export_manufacturing_package",
  "manufacturing_quality_gate","check_design_for_manufacture"]);
const CANDIDATE_KEYS="argumentsJson,deadlineUnixMs,deviceId,kind,projectId,requestId,sessionId,toolName,version";
type Binding=Readonly<{
  deviceId:string;projectId:string;sessionId:string;
  sessionExpiresUnixMs:number;allowedOperations:readonly string[];
}>;

/** The single-use ticket sent with every remote MCP mutation. It carries no
 * signature: it travels over the device-authenticated Connector session, and
 * the local Connector checks device, project, session, exact arguments, expiry
 * and single use before running the tool. Field set must match
 * src/kicad_mcp/cloud_generic_mcp_proof.py.
 */
export function createGenericMcpWriteTicket(
  candidate:unknown,binding:Binding,nowMs:number):Buffer|null{
  if(!Number.isSafeInteger(nowMs)||!Number.isSafeInteger(binding.sessionExpiresUnixMs)||
     !binding.allowedOperations.includes("mcp_bridge")||
     !candidate||typeof candidate!=="object"||Array.isArray(candidate))return null;
  const cmd=candidate as Record<string,unknown>;
  const {requestId,deviceId,projectId,sessionId,deadlineUnixMs,toolName,argumentsJson}=cmd;
  if(Object.keys(cmd).sort((a,b)=>a.localeCompare(b,"en")).join(",")!==CANDIDATE_KEYS||
     cmd.kind!=="connector.mcp_tool_write"||cmd.version!==2||
     [requestId,deviceId,projectId,sessionId].some(
       value=>typeof value!=="string"||!UUID.test(value))||
     deviceId!==binding.deviceId||projectId!==binding.projectId||
     sessionId!==binding.sessionId||
     !Number.isSafeInteger(deadlineUnixMs)||
     (deadlineUnixMs as number)<=nowMs||
     (deadlineUnixMs as number)>nowMs+10_000||
     (deadlineUnixMs as number)>binding.sessionExpiresUnixMs||
     typeof toolName!=="string"||!NAME.test(toolName)||NEVER_BRIDGE.has(toolName)||
     typeof argumentsJson!=="string"||
     Buffer.byteLength(argumentsJson,"utf8")>32_768)return null;
  try{
    const args=JSON.parse(argumentsJson) as unknown;
    if(!args||typeof args!=="object"||Array.isArray(args))return null;
  }catch{return null;}
  return Buffer.from(JSON.stringify({
    kind:"connector.mcp_tool_write",version:2,requestId,deviceId,projectId,
    sessionId,deadlineUnixMs,toolName,
    argumentsSha256:createHash("sha256").update(argumentsJson,"utf8").digest("hex")
  }),"utf8");
}
