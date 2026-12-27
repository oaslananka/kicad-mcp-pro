import test from "node:test";
import assert from "node:assert/strict";
import {createCloudMcpHandler, type GenericMcpTool} from "../src/mcp.js";
import {CLOUD_DIRECT_TOOLS} from "../src/cloud-direct-tool-contracts.generated.js";
import {CLOUD_PREVIEW_TOOLS} from "../src/cloud-preview-tool-contracts.generated.js";
import {CLOUD_EXTRA_TOOLS} from "../src/cloud-extra-tool-contracts.generated.js";
import type {Inventory,Project} from "../src/store.js";
import type {Actor} from "../src/auth.js";

const projectId="22222222-2222-4222-8222-222222222222";
const deviceId="11111111-1111-4111-8111-111111111111";

type PostWriteChange="remove_grant"|"downgrade_grant"|"disable_project"|"change_device"|"revoke_token"|null;
function setup(
  edit:boolean,permitted:boolean,stale=false,grantEdit=edit,unavailable=false,
  postWriteChange:PostWriteChange=null,directTools=true,
  connection:{online:boolean;missedLookups:number}={online:true,missedLookups:0},
  previewTools=false,extraTools=false,localReadOnly=false
){
  let calls=0;
  let writeCalls=0;
  let granted=permitted;
  let currentDeviceId=deviceId;
  let currentGrantEdit=grantEdit;
  let projectEnabled=true;
  let tokenAllowed=true;
  const actor:Actor={
    sub:"user",clientId:"client",
    scopes:new Set(edit?["projects:read","projects:write"]:["projects:read"]),
    issuedAt:Math.floor(Date.now()/1000)
  };
  const inventory:Inventory={
    async listDevices(){return [];},
    async listProjects(){return [await this.getProject("user","client",projectId)].filter(
      (p):p is Project=>Boolean(p));},
    async getProject(_sub,_client,id){
      if(!granted||id!==projectId)return null;
      return {id:projectId,deviceId:currentDeviceId,alias:"Disposable board",
        enabled:projectEnabled,maxMode:currentGrantEdit?"write":"readonly",
        available:false,reason:"cloud_read_not_enabled"};
    },
    async isAccessTokenAllowed(){return tokenAllowed;}
  };
  const localCatalog=async(_dev:string,_proj:string,_offset:number,name?:string)=>{
    if(connection.missedLookups>0){connection.missedLookups--;return null;}
    const specs=(unavailable?[]:[...CLOUD_DIRECT_TOOLS,...CLOUD_PREVIEW_TOOLS,...CLOUD_EXTRA_TOOLS]).filter(spec=>spec.name===name||name===undefined)
      .map(spec=>({name:spec.name,description:spec.description,
        inputSchema:stale?{type:"object",properties:{new_required:{type:"number"}},required:["new_required"]}:
          spec.inputSchema as unknown as Record<string,unknown>,
        accessMode:localReadOnly?"readonly":spec.accessMode as "readonly"|"write"}));
    return {tools:specs as GenericMcpTool[],nextOffset:null};
  };
  const localCall=async(_dev:string,_proj:string,name:string,args:Record<string,unknown>,
    write:boolean)=>{
    calls++;
    if(write){
      writeCalls++;
      if(postWriteChange==="remove_grant")granted=false;
      if(postWriteChange==="downgrade_grant")currentGrantEdit=false;
      if(postWriteChange==="disable_project")projectEnabled=false;
      if(postWriteChange==="change_device")
        currentDeviceId="44444444-4444-4444-8444-444444444444";
      if(postWriteChange==="revoke_token")tokenAllowed=false;
    }
    assert.equal("project_id" in args,false);
    return {isError:false,structuredContent:{success:true,name,args}};
  };
  const handler=createCloudMcpHandler(
    inventory,actor,undefined,undefined,undefined,undefined,undefined,
    ()=>connection.online,undefined,undefined,localCatalog,localCall,directTools,previewTools,extraTools);
  const invoke=async(method:string,params:Record<string,unknown>={},id=1)=>{
    const payload={jsonrpc:"2.0",id,method,params:{...params,_meta:{
      "io.modelcontextprotocol/clientInfo":{name:"direct-tools-test",version:"1"},
      "io.modelcontextprotocol/protocolVersion":"2026-07-28",
      "io.modelcontextprotocol/clientCapabilities":{}
    }}};
    const resp=await handler.fetch(new Request("http://localhost/mcp",{
      method:"POST",headers:{
        "Content-Type":"application/json",
        "Accept":"application/json, text/event-stream",
        "MCP-Protocol-Version":"2026-07-28",
        "Mcp-Method":method,
        ...(method==="tools/call"&&typeof params.name==="string"?
          {"Mcp-Name":params.name}:{})
      },
      body:JSON.stringify(payload)
    }));
    const body=await resp.text();
    const dataLine=body.split("\n").find(l=>l.startsWith("data: "));
    return {status:resp.status,data:JSON.parse(dataLine?dataLine.slice(6):body)};
  };
  return {handler,invoke,get calls(){return calls;},get writes(){return writeCalls;}};
}

test("direct tools expose reviewed independent schemas and a versioned contract, not generic dispatch",async()=>{
  const t=setup(false,true);
  try{
    const response=await t.invoke("tools/list");
    assert.equal(response.status,200);
    const tools=response.data.result.tools as Array<{
      name:string;inputSchema:{properties:Record<string,unknown>;required?:string[]};
      annotations:{readOnlyHint:boolean;destructiveHint:boolean};
      _meta:Record<string,unknown>&{securitySchemes:Array<{scopes:string[]}>};
    }>;
    assert.ok(tools.some(tool=>tool.name==="kicad_get_version"));
    assert.ok(tools.some(tool=>tool.name==="sch_move_symbol"));
    assert.ok(tools.some(tool=>tool.name==="pcb_save"));
    assert.ok(tools.some(tool=>tool.name==="sch_add_symbol"));
    assert.ok(tools.some(tool=>tool.name==="sch_modify_property"));
    // Single live-board edits are preview tools; see the test below.
    assert.ok(!tools.some(tool=>tool.name==="pcb_add_track"));
    assert.ok(!tools.some(tool=>tool.name.startsWith("local_mcp_")));
    // Agent settings and directory reviewers list tools by title and effect.
    for(const tool of tools as Array<{name:string;title?:string;description?:string;
        annotations?:{title?:string;readOnlyHint?:boolean}}>){
      assert.ok(tool.title,tool.name+" has no title");
      assert.equal(typeof tool.annotations?.readOnlyHint,"boolean",tool.name);
      assert.doesNotMatch(tool.description??"",/local_mcp_/,tool.name);
    }
    const projects=await t.invoke("tools/call",{name:"list_projects",arguments:{}},9);
    assert.doesNotMatch(JSON.stringify(projects.data.result),/local_mcp_/);
    const selected=tools.find(tool=>tool.name==="sch_move_symbol")!;
    assert.equal(selected.annotations.readOnlyHint,false);
    assert.equal(selected.annotations.destructiveHint,true);
    assert.ok("project_id" in selected.inputSchema.properties);
    assert.deepEqual(selected.inputSchema.required,["reference","x_mm","y_mm"]);
    assert.deepEqual(selected._meta.securitySchemes,[{
      type:"oauth2",scopes:["projects:read","projects:write"]
    }]);
    assert.equal(selected._meta["com.kicad-mcp-pro.maturity"],"beta");
    assert.equal(String(selected._meta["com.kicad-mcp-pro.contractRevision"]).length,64);
    const read=await t.invoke("tools/call",{name:"kicad_get_version",arguments:{
      project_id:projectId
    }},2);
    assert.equal(read.data.result.structuredContent.success,true);
    assert.equal(t.calls,1);
  }finally{await t.handler.close();}
});

test("preview tools appear only when the operator turns them on",async()=>{
  type Listed={name:string;_meta?:Record<string,unknown>};
  const published=(tools:Listed[])=>tools.filter(tool=>
    CLOUD_DIRECT_TOOLS.some(known=>known.name===tool.name));
  const route={project_id:projectId,candidate_id:"a".repeat(64),ref1:"R1",pad1:"1",ref2:"R2",pad2:"1"};
  const off=setup(true,true);
  const on=setup(true,true,false,true,false,null,true,undefined,true);
  const reader=setup(false,true,false,false,false,null,true,undefined,true);
  try{
    const before=(await off.invoke("tools/list")).data.result.tools as Listed[];
    const after=(await on.invoke("tools/list")).data.result.tools as Listed[];
    for(const tool of CLOUD_PREVIEW_TOOLS){
      assert.ok(!before.some(listed=>listed.name===tool.name),tool.name);
      assert.ok(after.some(listed=>listed.name===tool.name),tool.name);
    }
    assert.equal(after.length,before.length+CLOUD_PREVIEW_TOOLS.length);
    // The published tools keep their exact contract and revision either way.
    assert.deepEqual(published(after),published(before));
    const refused=await off.invoke("tools/call",{name:"route_apply_candidate",arguments:route},2);
    assert.ok(refused.data.error||refused.data.result.isError);
    assert.equal(off.calls,0);
    const routed=await on.invoke("tools/call",{name:"route_apply_candidate",arguments:route},3);
    assert.equal(routed.data.result.structuredContent.success,true);
    assert.equal(on.writes,1);
    const denied=await reader.invoke("tools/call",{name:"route_apply_candidate",arguments:route},4);
    assert.match(JSON.stringify(denied.data),/insufficient_scope_write_required/);
    assert.equal(reader.calls,0);
  }finally{await off.handler.close();await on.handler.close();await reader.handler.close();}
});

test("a connected project is reported as available and an offline one says why",async()=>{
  const connection={online:true,missedLookups:0};
  const t=setup(false,true,false,false,false,null,true,connection);
  try{
    const list=async(id:number)=>(await t.invoke("tools/call",
      {name:"list_projects",arguments:{}},id)).data.result.structuredContent.projects[0];
    const online=await list(1);
    assert.equal(online.available,true);
    assert.equal(online.reason,"signed_session_connected");
    assert.match(online.guidance,/by name/);
    connection.online=false;
    const offline=await list(2);
    assert.equal(offline.available,false);
    assert.equal(offline.reason,"device_not_connected");
    assert.match(offline.guidance,/not connected/);
  }finally{await t.handler.close();}
});

test("an edit waits for a refreshing Connector and still runs only once",async()=>{
  const connection={online:true,missedLookups:1};
  const t=setup(true,true,false,true,false,null,true,connection);
  try{
    const moved=await t.invoke("tools/call",{name:"sch_move_symbol",arguments:{
      project_id:projectId,reference:"R1",x_mm:10,y_mm:20}},1);
    assert.equal(moved.data.result.structuredContent.success,true);
    assert.equal(t.writes,1);
  }finally{await t.handler.close();}
});

test("a computer that never answers gets a plain reason and no edit",{timeout:20_000},async()=>{
  const connection={online:false,missedLookups:100};
  const t=setup(true,true,false,true,false,null,true,connection);
  try{
    const moved=await t.invoke("tools/call",{name:"sch_move_symbol",arguments:{
      project_id:projectId,reference:"R1",x_mm:10,y_mm:20}},1);
    assert.equal(moved.data.result.isError,true);
    assert.equal(moved.data.result.structuredContent.reason,"device_not_connected");
    assert.equal(t.writes,0);
  }finally{await t.handler.close();}
});

test("direct write calls respect OAuth, project Edit and original schemas",async()=>{
  const read=setup(false,true);
  try{
    const denied=await read.invoke("tools/call",{name:"pcb_save",arguments:{
      project_id:projectId
    }},3);
    assert.equal(denied.data.result.isError,true);
    assert.match(JSON.stringify(denied.data),/insufficient_scope_write_required/);
    assert.equal(read.writes,0);
  }finally{await read.handler.close();}

  const readOnlyGrant=setup(true,true,false,false);
  try{
    const noGrant=await readOnlyGrant.invoke("tools/call",{name:"pcb_save",arguments:{
      project_id:projectId
    }},4);
    assert.equal(noGrant.data.result.isError,true);
    assert.match(JSON.stringify(noGrant.data),/project_edit_permission_required/);
    assert.equal(readOnlyGrant.writes,0);
  }finally{await readOnlyGrant.handler.close();}

  const editor=setup(true,true);
  try{
    const good=await editor.invoke("tools/call",{name:"pcb_save",arguments:{
      project_id:projectId
    }},4);
    assert.equal(good.data.result.structuredContent.success,true);
    assert.equal(editor.writes,1);
    const moved=await editor.invoke("tools/call",{name:"sch_move_symbol",arguments:{
      project_id:projectId,reference:"R1",x_mm:10,y_mm:20
    }},5);
    assert.equal(moved.data.result.structuredContent.success,true);
    assert.equal(editor.writes,2);
    const bad=await editor.invoke("tools/call",{name:"sch_move_symbol",arguments:{
      project_id:projectId,reference:"R1"
    }},6);
    assert.equal(bad.data.result.isError,true);
    assert.equal(editor.writes,2);
  }finally{await editor.handler.close();}
});

test("direct tools explain when the local Connector does not expose an operation",async()=>{
  const readUnavailable=setup(false,true,false,false,true);
  try{
    const result=await readUnavailable.invoke("tools/call",{name:"kicad_get_version",arguments:{
      project_id:projectId
    }});
    assert.equal(result.data.result.isError,true);
    assert.match(JSON.stringify(result.data),/open the selected project in KiCad/);
    assert.equal(readUnavailable.calls,0);
  }finally{await readUnavailable.handler.close();}

  const writeUnavailable=setup(true,true,false,true,true);
  try{
    const result=await writeUnavailable.invoke("tools/call",{name:"sch_move_symbol",arguments:{
      project_id:projectId,reference:"R1",x_mm:10,y_mm:20
    }});
    assert.equal(result.data.result.isError,true);
    assert.match(JSON.stringify(result.data),/open the project.s board in KiCad.*turn editing on/);
    assert.doesNotMatch(JSON.stringify(result.data),/signed native write/);
    assert.equal(writeUnavailable.calls,0);
  }finally{await writeUnavailable.handler.close();}
});

test("direct tools never dispatch on missing project or stale local schema",async()=>{
  const missing=setup(true,false);
  try{
    const result=await missing.invoke("tools/call",{name:"kicad_get_version",arguments:{
      project_id:projectId
    }});
    assert.equal(result.data.result.isError,true);
    assert.equal(missing.calls,0);
  }finally{await missing.handler.close();}
  const stale=setup(true,true,true);
  try{
    const result=await stale.invoke("tools/call",{name:"kicad_get_version",arguments:{
      project_id:projectId
    }});
    assert.equal(result.data.result.isError,true);
    assert.match(JSON.stringify(result.data),/local_tool_contract_mismatch/);
    assert.equal(stale.calls,0);
  }finally{await stale.handler.close();}
});

test("revocation during an in-flight signed write never produces client-visible success",async()=>{
  for(const change of [
    "remove_grant","downgrade_grant","disable_project","change_device","revoke_token"
  ] as const){
    for(const direct of [true,false]){
      const label=(direct?"direct ":"generic ")+change;
      const t=setup(true,true,false,true,false,change,direct);
      try{
        const tool=direct?"sch_move_symbol":"local_mcp_write";
        const args=direct
          ?{project_id:projectId,reference:"R1",x_mm:10,y_mm:20}
          :{project_id:projectId,tool_name:"sch_move_symbol",
            arguments:{reference:"R1",x_mm:10,y_mm:20}};
        const reply=await t.invoke("tools/call",{name:tool,arguments:args},117);
        const response=reply.data.result;
        assert.equal(t.writes,1,label+" must exercise actual local write relay");
        assert.equal(response?.isError,true,label+" must not report success after revocation");
        assert.equal(response?.structuredContent?.success,false,label);
        assert.equal(response?.structuredContent?.reason,"local_mcp_operation_unconfirmed",label);
        assert.equal(response?.structuredContent?.outcomeUnknown,true,label);
        assert.equal(response?.structuredContent?.retrySafe,false,label);
      }finally{await t.handler.close();}
    }
  }
});

function setupExtra(edit:boolean,extraTools=true,localReadOnly=false){
  return setup(edit,true,false,edit,false,null,true,undefined,false,extraTools,localReadOnly);
}

test("extra tools appear only when the operator turns them on",async()=>{
  type Listed={name:string;annotations:Record<string,unknown>};
  const off=setupExtra(true,false);
  const on=setupExtra(true);
  try{
    const before=(await off.invoke("tools/list")).data.result.tools as Listed[];
    const after=(await on.invoke("tools/list")).data.result.tools as Listed[];
    const extra=new Set<string>(CLOUD_EXTRA_TOOLS.map(tool=>tool.name));
    // The published tools keep their exact contract, and nothing else is added.
    assert.deepEqual(after.filter(tool=>!extra.has(tool.name)),before);
    assert.deepEqual(after.filter(tool=>extra.has(tool.name)).map(tool=>tool.name).sort(),
      [...extra].sort());
    const refused=await off.invoke("tools/call",{name:"export_bom",arguments:{}},2);
    assert.ok(refused.data.error||refused.data.result.isError);
    assert.equal(off.calls,0);
  }finally{await off.handler.close();await on.handler.close();}
});

test("a tool that saves a file needs edit access and never names its file",async()=>{
  const editor=setupExtra(true);
  const reader=setupExtra(false);
  try{
    const saved=await editor.invoke("tools/call",{name:"export_bom",arguments:{project_id:projectId}},2);
    assert.equal(saved.data.result.structuredContent.success,true);
    assert.equal(editor.writes,1);
    const denied=await reader.invoke("tools/call",{name:"export_bom",arguments:{project_id:projectId}},3);
    assert.match(JSON.stringify(denied.data),/insufficient_scope_write_required/);
    const read=await reader.invoke("tools/call",{name:"variant_list",arguments:{project_id:projectId}},4);
    assert.equal(read.data.result.structuredContent.success,true);
    assert.equal(reader.writes,0);
    for(const tool of CLOUD_EXTRA_TOOLS)
      for(const name of ["output_path","output_file","output_name"])
        assert.ok(!(name in tool.inputSchema.properties),tool.name);
  }finally{await editor.handler.close();await reader.handler.close();}
});

test("an older program on the computer never saves a file as a read",async()=>{
  // Connectors before this change report exports as reads.
  const t=setupExtra(true,true,true);
  try{
    const refused=await t.invoke("tools/call",{name:"export_bom",arguments:{project_id:projectId}},2);
    assert.match(JSON.stringify(refused.data),/local_tool_contract_mismatch/);
    assert.equal(t.calls,0);
  }finally{await t.handler.close();}
});
