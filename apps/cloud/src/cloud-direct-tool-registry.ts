import {fromJsonSchema, type McpServer} from "@modelcontextprotocol/server";
import {
  CLOUD_DIRECT_TOOL_REVISION,
  CLOUD_DIRECT_TOOLS,
  CLOUD_PROJECT_ID_SCHEMA
} from "./cloud-direct-tool-contracts.generated.js";
import {
  CLOUD_PREVIEW_TOOL_REVISION,
  CLOUD_PREVIEW_TOOLS
} from "./cloud-preview-tool-contracts.generated.js";
import {
  CLOUD_EXTRA_TOOL_REVISION,
  CLOUD_EXTRA_TOOLS
} from "./cloud-extra-tool-contracts.generated.js";

export type DirectCloudTool =
  (typeof CLOUD_DIRECT_TOOLS)[number]|(typeof CLOUD_PREVIEW_TOOLS)[number]|
  (typeof CLOUD_EXTRA_TOOLS)[number];
type DirectResult = Readonly<{
  content: Array<{type:"text";text:string}>;
  structuredContent: object;
  isError?: boolean;
  _meta?: Record<string, unknown>;
}>;

/** Static, reviewed tool names/schemas; no access to a local filesystem. */
export function registerDirectCloudMcpTools(
  server:McpServer,
  execute:(tool:DirectCloudTool,args:Record<string,unknown>)=>Promise<DirectResult>,
  previewToolsEnabled=false,
  extraToolsEnabled=false
):void{
  registerTools(server,execute,CLOUD_DIRECT_TOOLS,CLOUD_DIRECT_TOOL_REVISION);
  if(previewToolsEnabled)
    registerTools(server,execute,CLOUD_PREVIEW_TOOLS,CLOUD_PREVIEW_TOOL_REVISION);
  if(extraToolsEnabled)
    registerTools(server,execute,CLOUD_EXTRA_TOOLS,CLOUD_EXTRA_TOOL_REVISION);
}

function registerTools(
  server:McpServer,
  execute:(tool:DirectCloudTool,args:Record<string,unknown>)=>Promise<DirectResult>,
  tools:readonly DirectCloudTool[],
  revision:string
):void{
  for(const tool of tools){
    const inputSchema={
      ...tool.inputSchema,
      properties:{
        ...tool.inputSchema.properties,
        project_id:CLOUD_PROJECT_ID_SCHEMA
      }
    };
    server.registerTool(tool.name,{
      title:tool.title,
      description:tool.description,
      inputSchema:fromJsonSchema<Record<string,unknown>>(
        inputSchema as Parameters<typeof fromJsonSchema>[0]),
      annotations:tool.annotations,
      _meta:{
        securitySchemes:tool.securitySchemes.map(scheme=>({
          type:scheme.type,scopes:[...scheme.scopes]
        })),
        "com.kicad-mcp-pro.contractRevision":revision,
        "com.kicad-mcp-pro.maturity":tool.maturity
      }
    },args=>execute(tool,args));
  }
}
