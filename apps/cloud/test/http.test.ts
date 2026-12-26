import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import type {PreparedOwnerSummary} from "../src/connector-ws.js";
import type {ConnectorCapabilityClaim} from "../src/connector-capability-claim.js";
import type {TrustedOAuthReadIdentity} from "../src/connector-read-gate.js";
import { createServer as httpCreateServer, request as httpRequest, type Server } from "node:http";
import { after, before, test } from "node:test";
import type { AddressInfo } from "node:net";
import { createHttpServer } from "../src/http.js";
import type { Config } from "../src/config.js";
import type { Inventory, Device, Project } from "../src/store.js";
import type { Actor, Verifier } from "../src/auth.js";
import type { GrantManagement } from "../src/grants.js";

const capabilityCatalogTool = "list_project_capabilities";
const id = "3fa85f64-5717-4562-b3fc-2c963f66afa6";
const mockProject: Project = {
  id, alias: "USB-C Controller", deviceId: "d108b5f4-22f2-4b3c-b62d-55163fa34814",
  enabled: true, maxMode: "readonly", available: false,
  reason: "cloud_read_not_enabled"
};
let accessAllowed = true;
const inventory: Inventory = {
  async isAccessTokenAllowed(){return accessAllowed;},
  async listDevices(owner,clientId): Promise<Device[]> {
    return owner === "user-a" && clientId === "test-client"
      ? [{id:mockProject.deviceId, alias:"Workstation", enabled:true, lastSeenAt:null, connected:false}]
      : [];
  },
  async listProjects(owner, clientId) { return owner === "user-a" && clientId === "test-client" ? [mockProject] : []; },
  async getProject(owner, clientId, projectId) { return owner === "user-a" && clientId === "test-client" && projectId === id ? mockProject : null; }
};
const managementCalls: unknown[] = [];
const grants: GrantManagement = {
  async revokeClient(owner,client) {
    managementCalls.push({owner,client,action:"revoke"});
    return owner==="user-a" ? 1 : 0;
  },
  async setGrant(owner, client, project, policy) {
    managementCalls.push({owner,client,project,policy});
    if (owner !== "user-a") return false;
    if (policy.maxMode === "write") throw new Error("POLICY_EXCEEDS_PROJECT");
    return project === id;
  }
};
// The synthetic JWT is the same token for both prepare and completion.
// Its issuance time must not change when CI crosses a wall-clock second.
const fixtureTokenIssuedAt=Math.floor(Date.now()/1000);
const verify: Verifier = async token => {
  if (!["test-user-a","test-user-b","admin-user-a","rogue-admin"].includes(token)) throw new Error("invalid");
  const actor: Actor = {
    sub: token === "test-user-b" ? "user-b" : "user-a",
    clientId: token === "admin-user-a" ? "portal-client" : token === "rogue-admin" ? "other-client" : "test-client",
    scopes: new Set(["projects:read", ...(["admin-user-a","rogue-admin"].includes(token) ? ["projects:manage"] : [])]),
    issuedAt: fixtureTokenIssuedAt
  };
  return actor;
};
const config: Config = {
  host:"127.0.0.1", port:0, publicOrigin:"http://127.0.0.1",
  issuer:"https://issuer.example", jwksUrl:"https://issuer.example/keys",
  audience:"http://127.0.0.1/mcp", databaseUrl:"unused", allowedOrigins:[], managementClientId:"portal-client"
};
let server: Server;
let endpoint: string;
before(async () => {
  server = createHttpServer(config, inventory, verify, {grants:grants});
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  endpoint = "http://127.0.0.1:" + (server.address() as AddressInfo).port;
});
after(async () => { await new Promise<void>(resolve => server.close(() => resolve())); });
const headers = (token = "test-user-a", method?:string, name?:string) => ({
  "Authorization": "Bearer " + token,
  "Content-Type": "application/json",
  "Accept": "application/json, text/event-stream",
  "MCP-Protocol-Version": "2026-07-28",
  ...(method ? {"Mcp-Method":method} : {}),
  ...(name ? {"Mcp-Name":name} : {})
});
function payload(method:string, params:object={}) {
  return JSON.stringify({jsonrpc:"2.0", id:1, method, params: {
    ...params, _meta:{"io.modelcontextprotocol/clientInfo":{name:"security-test",version:"1.0.0"},"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}
  }});
}
async function call(method:string, params:object={}, token = "test-user-a", toolName?:string) {
  const res = await fetch(endpoint+"/mcp", {
    method:"POST", headers:headers(token,method,toolName),
    body:payload(method,params)
  });
  return { status:res.status, data:await res.json() as Record<string,any> };
}
test("public health and OAuth resource discovery are metadata-only", async () => {
  const health = await fetch(endpoint+"/health");
  assert.equal(health.status, 200);
  assert.equal((await health.json()).remoteConnector, "not_implemented");
  const meta = await fetch(endpoint+"/.well-known/oauth-protected-resource");
  const metadata=await meta.json();
  assert.equal(metadata.resource,config.audience);
  assert.equal(metadata.resource_name,"KiCad MCP Pro");
  assert.deepEqual(metadata.scopes_supported,["projects:read"],
    "MCP discovery must not ask every new client for write access");
  const nested = await fetch(endpoint+"/.well-known/oauth-protected-resource/mcp");
  assert.deepEqual((await nested.json()).scopes_supported,["projects:read"]);
});
test("MCP denies anonymous and invalid bearer traffic before tool discovery", async () => {
  const anon = await fetch(endpoint+"/mcp", {method:"POST",body:payload("tools/list"),headers:{"Content-Type":"application/json"}});
  assert.equal(anon.status,401);
  assert.match(anon.headers.get("www-authenticate")??"",/oauth-protected-resource/);
  const wrong = await call("tools/list",{},"invalid");
  assert.equal(wrong.status,401);
});
test("MCP tools/list advertises only bounded Cloud inventory tools", async () => {
  const out = await call("tools/list");
  assert.equal(out.status,200,JSON.stringify(out.data));
  const names=(out.data.result?.tools??[]).map((t:{name:string})=>t.name);
  assert.deepEqual(names.sort(), ["discover_project_workflow","get_project","get_service_status","list_devices",capabilityCatalogTool,"list_projects"]);
  assert.equal(names.includes("pcb_delete_items"), false);
});
test("Cloud category discovery cannot expose a disabled or foreign local tool",async()=>{
  const ask=async(token:string,projectId?:string)=>{
    const response=await call("tools/call",{
      name:capabilityCatalogTool,
      arguments:projectId?{project_id:projectId}:{}
    },token,capabilityCatalogTool);
    assert.equal(response.status,200);
    return response.data.result.structuredContent as Record<string,unknown>;
  };
  const selected=await ask("test-user-a",id);
  assert.equal(selected.catalogAvailable,true);
  assert.deepEqual(selected.categories,[]);
  const unauthorized=await ask("test-user-b",id);
  assert.deepEqual(unauthorized,{
    catalogAvailable:false,selectionRequired:false,categories:[]
  });
  const invalid=await ask("test-user-a",randomUUID());
  assert.deepEqual(invalid,{
    catalogAvailable:false,selectionRequired:false,categories:[]
  });
});

test("MCP inventory reflects only the real owner-scoped signed Connector session",async()=>{
  let ready=false;
  const observations:string[]=[];
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;},
    isDeviceConnected(owner:string,deviceId:string){
      observations.push(owner+":"+deviceId);
      return ready&&owner==="user-a"&&deviceId===mockProject.deviceId;
    }
  };
  const proxy=createHttpServer(config,inventory,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const base="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  const callTool=async(token:string,name:string,args:object={})=>{
    const response=await fetch(base+"/mcp",{
      method:"POST",headers:headers(token,"tools/call",name),
      body:payload("tools/call",{name,arguments:args})
    });
    return {status:response.status,
      value:(await response.json() as Record<string,any>).result?.structuredContent};
  };
  try{
    const offlineDevice=await callTool("test-user-a","list_devices");
    assert.equal(offlineDevice.value.devices[0].connected,false);
    const offlineProjects=await callTool("test-user-a","list_projects");
    assert.equal(offlineProjects.value.projects[0].connectorConnected,false);
    assert.equal(offlineProjects.value.projects[0].available,false);
    assert.equal(offlineProjects.value.projects[0].reason,"device_not_connected");
    const offlineCatalog=await callTool("test-user-a",capabilityCatalogTool);
    assert.equal(offlineCatalog.value.catalogAvailable,true);
    assert.equal(offlineCatalog.value.connectorConnected,false);
    assert.equal(offlineCatalog.value.categories[0].tools[0].state,"device_not_connected");
    assert.equal(offlineCatalog.value.categories[0].tools[0].canExecuteNow,false);
    ready=true;
    const onlineCatalog=await callTool("test-user-a",capabilityCatalogTool);
    assert.equal(onlineCatalog.value.connectorConnected,true);
    assert.equal(onlineCatalog.value.categories[0].tools[0].state,"owner_session_required");
    assert.equal(onlineCatalog.value.categories[0].tools[0].canExecuteNow,false);
    const onlineDevice=await callTool("test-user-a","list_devices");
    assert.equal(onlineDevice.value.devices[0].connected,true);
    const grantedProjects=await callTool("test-user-a","list_projects");
    assert.equal(grantedProjects.value.projects[0].connectorConnected,true);
    assert.equal(grantedProjects.value.projects[0].available,false,
      "Open socket cannot grant a new KiCad operation");
    assert.equal(grantedProjects.value.projects[0].reason,"owner_operation_required");
    const direct=await callTool("test-user-a","get_project",{project_id:id});
    assert.equal(direct.value.project.connectorConnected,true);
    assert.equal(direct.value.project.reason,"owner_operation_required");
    const foreign=await callTool("test-user-b","list_devices");
    assert.deepEqual(foreign.value.devices,[]);
    const forbidden=await callTool("test-user-b","get_project",{project_id:id});
    assert.equal(forbidden.value.found,false);
    const service=await callTool("test-user-a","get_service_status");
    assert.equal(service.value.status,"local_presence_pilot");
    assert.equal(service.value.remoteKiCadExecution,false);
    assert.ok(observations.every(item=>item==="user-a:"+mockProject.deviceId),
      "Never inspect another owner's socket from a foreign OAuth account");
    ready=false;
    assert.equal((await callTool("test-user-a","list_devices")).value.devices[0].connected,false);
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("Cloud status distinguishes bounded local counts from an unimplemented connector",async()=>{
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;}
  };
  const proxy=createHttpServer(config,inventory,verify,{
    summaryRelay:()=>relay,mcpProjectBoardCountsEnabled:true
  });
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  try{
    const health=await fetch(origin+"/health");
    assert.equal((await health.json()).remoteConnector,"operator_one_shot_read");
    const response=await fetch(origin+"/mcp",{
      method:"POST",headers:headers("test-user-a","tools/call","get_service_status"),
      body:payload("tools/call",{name:"get_service_status",arguments:{}})
    });
    const data=await response.json() as Record<string,any>;
    assert.equal(data.result.structuredContent.status,"local_project_read_pilot");
    assert.equal(data.result.structuredContent.remoteKiCadExecution,true);
    assert.equal(data.result.structuredContent.devicePairing,true);
    const list=await fetch(origin+"/mcp",{
      method:"POST",headers:headers("test-user-a","tools/call","list_projects"),
      body:payload("tools/call",{name:"list_projects",arguments:{}})
    });
    assert.equal((await list.json() as Record<string,any>).result.structuredContent
      .projects[0].reason,"device_not_connected");
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("task discovery reports only enabled, granted Cloud operations",async()=>{
  const inspect=async(token:string,task:string,projectId?:string)=>{
    const args={task,...(projectId?{project_id:projectId}:{})};
    const response=await call("tools/call",{
      name:"discover_project_workflow",arguments:args
    },token,"discover_project_workflow");
    assert.equal(response.status,200);
    return response.data.result.structuredContent as Record<string,unknown>;
  };
  // The default Cloud instance only lists metadata. No native operations
  // may appear in task discovery if the corresponding reader is not enabled.
  for(const task of ["inspect_engine","check_board_drc","check_project_files"]){
    const disabled=await inspect("test-user-a",task,id);
    assert.equal(disabled.available,false);
    assert.equal(disabled.reason,"cloud_operation_not_enabled");
    assert.deepEqual(disabled.tools,[]);
  }
  const foreign=await inspect("test-user-b","inspect_engine",id);
  assert.deepEqual(foreign,{available:false,selectionRequired:false,tools:[]});
  const unknown=await inspect("test-user-a","inspect_engine",randomUUID());
  assert.deepEqual(unknown,{available:false,selectionRequired:false,tools:[]});
  const invalid=await call("tools/call",{
    name:"discover_project_workflow",arguments:{task:"edit_pcb",project_id:id}
  },"test-user-a","discover_project_workflow");
  assert.equal(invalid.status,200);
  assert.match(JSON.stringify(invalid.data),/isError|invalid/i);
});

test("task discovery respects enabled operation and ambiguous project selection",async()=>{
  const another:Project={...mockProject,id:randomUUID(),alias:"Second board"};
  const scoped:Inventory={
    ...inventory,
    async listProjects(owner,client){
      return owner==="user-a"&&client==="test-client"?[mockProject,another]:[];
    },
    async getProject(owner,client,projectId){
      return owner==="user-a"&&client==="test-client"?
        [mockProject,another].find(p=>p.id===projectId)??null:null;
    }
  };
  const proxy=createHttpServer(config,scoped,verify,{
    mcpProjectInspectionEnabled:true,
    summaryRelay:()=>({
      prepareOwnerInspection:()=>null,
      requestInspection:async()=>null,
      prepareOwnerSummary:()=>null,
      requestSummary:async()=>null
    })
  });
  await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  async function discover(args:object,token="test-user-a"){
    const reply=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,"tools/call","discover_project_workflow"),
      body:payload("tools/call",{name:"discover_project_workflow",arguments:args})
    });
    assert.equal(reply.status,200);
    return ((await reply.json()) as any).result.structuredContent;
  }
  try{
    const browse=await fetch(origin+"/mcp",{
      method:"POST",
      headers:headers("test-user-a","tools/call",capabilityCatalogTool),
      body:payload("tools/call",{name:capabilityCatalogTool,arguments:{}})
    });
    assert.deepEqual(((await browse.json()) as any).result.structuredContent,{
      catalogAvailable:false,selectionRequired:true,categories:[]
    });
    const ambiguous=await discover({task:"inspect_engine"});
    assert.deepEqual(ambiguous,{
      available:false,selectionRequired:true,tools:[]
    });
    assert.deepEqual(await discover({task:"inspect_engine",project_id:another.id}),{
      available:true,selectionRequired:false,
      tools:["get_project_engine_status"],requiresOwnerSession:true
    });
    const drc=await discover({task:"check_board_drc",project_id:another.id});
    assert.equal(drc.available,false);
    assert.deepEqual(drc.tools,[]);
    assert.equal(drc.reason,"cloud_operation_not_enabled");
    const catalogReply=await fetch(origin+"/mcp",{
      method:"POST",
      headers:headers("test-user-a","tools/call",capabilityCatalogTool),
      body:payload("tools/call",{
        name:capabilityCatalogTool,arguments:{project_id:another.id}
      })
    });
    assert.equal(catalogReply.status,200);
    const catalog=((await catalogReply.json()) as any).result.structuredContent;
    assert.equal(catalog.catalogAvailable,true);
    assert.equal(catalog.connectorConnected,false);
    assert.deepEqual(catalog.categories.map((g:{category:string})=>g.category),["project"]);
    assert.deepEqual(catalog.categories[0].tools.map((t:{tool:string})=>t.tool),[
      "get_project_engine_status"
    ]);
    assert.equal(catalog.categories[0].tools[0].canExecuteNow,false);
    assert.equal(catalog.categories[0].tools[0].state,"device_not_connected");
    const filteredReply=await fetch(origin+"/mcp",{
      method:"POST",
      headers:headers("test-user-a","tools/call",capabilityCatalogTool),
      body:payload("tools/call",{
        name:capabilityCatalogTool,arguments:{project_id:another.id,category:"pcb"}
      })
    });
    assert.deepEqual(
      ((await filteredReply.json()) as any).result.structuredContent.categories,[]
    );
    const foreign=await discover({task:"inspect_engine",project_id:another.id},"test-user-b");
    assert.equal(foreign.available,false);
    assert.deepEqual(foreign.tools,[]);
  }finally{
    await new Promise<void>(done=>proxy.close(()=>done()));
  }
});

test("MCP calls are owner scoped; other users cannot discover projects", async () => {
  const a = await call("tools/call",{name:"list_projects",arguments:{}},"test-user-a","list_projects");
  assert.equal(a.status,200,JSON.stringify(a.data));
  assert.match(JSON.stringify(a.data),/USB-C Controller/);
  const b = await call("tools/call",{name:"list_projects",arguments:{}},"test-user-b","list_projects");
  assert.equal(b.status,200,JSON.stringify(b.data));
  assert.doesNotMatch(JSON.stringify(b.data),/USB-C Controller/);
  const foreign = await call("tools/call",{name:"get_project",arguments:{project_id:id}},"test-user-b","get_project");
  assert.equal(foreign.status,200,JSON.stringify(foreign.data));
  assert.doesNotMatch(JSON.stringify(foreign.data),/USB-C Controller/);
});
test("rejects untrusted browser Origin and oversized messages", async () => {
  const origin = await fetch(endpoint+"/mcp",{method:"POST",headers:{Origin:"https://attacker.example"},body:"{}"});
  assert.equal(origin.status,403);
  const large = await fetch(endpoint+"/mcp",{method:"POST",headers:headers(),body:" ".repeat(1048577)});
  assert.equal(large.status,413);
});
test("unknown URLs are not an enrollment API",async()=>{
  const r=await fetch(endpoint+"/api/devices",{method:"POST",headers:headers(),body:"{}"});
  assert.equal(r.status,404);
});


test("project grant endpoint requires first-party OAuth client and admin scope",async()=>{
  const path="/api/v1/projects/"+id+"/grants";
  const body=JSON.stringify({clientId:"claude-mcp-client",enabled:true,maxMode:"readonly"});
  async function send(token:string, value=body) {
    const result=await fetch(endpoint+path,{method:"PUT",headers:headers(token),body:value});
    return result.status;
  }
  assert.equal(await send("invalid"),401);
  assert.equal(await send("test-user-a"),403);
  assert.equal(await send("rogue-admin"),403);
  assert.equal(await send("admin-user-a",JSON.stringify({clientId:"client",enabled:true,maxMode:"readonly",localPath:"C:/Secrets"})),400);
  assert.equal(await send("admin-user-a",JSON.stringify({clientId:"client",enabled:true,maxMode:"write"})),409);
  assert.equal(await send("admin-user-a"),200);
  assert.deepEqual(managementCalls.at(-1),{
    owner:"user-a",client:"portal-client",project:id,
    policy:{clientId:"claude-mcp-client",enabled:true,maxMode:"readonly"}
  });
  const foreign=await fetch(endpoint+"/api/v1/projects/8a1dcd04-15d1-4354-86f5-2918b4a8b2e9/grants",{
    method:"PUT",headers:headers("admin-user-a"),body
  });
  assert.equal(foreign.status,404);
});


test("identity routes are proxied only when enabled, preserving response cookies",async()=>{
  const mockIdentity = {
    handler: async (request: Request) => {
      assert.equal(new URL(request.url).origin,config.publicOrigin);
      return new Response(JSON.stringify({authenticated:false}),{
        status:200,
        headers:{"content-type":"application/json","set-cookie":"state=opaque; Path=/; HttpOnly; SameSite=Lax"}
      });
    }
  };
  const proxy=createHttpServer(config, inventory, verify, {grants:grants, identity:mockIdentity});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const port=(proxy.address() as AddressInfo).port;
  try {
    const base="http://127.0.0.1:"+port;
    const discovery=await fetch(base+"/.well-known/oauth-authorization-server/api/auth");
    assert.equal(discovery.status,200);
    assert.match(discovery.headers.get("set-cookie")??"",/HttpOnly/);
    // Untrusted/opaque Origin on public GET navigation is harmless; the
    // browser must still complete the same-origin POST with CSRF checks.
    const navigation=await fetch(base+"/auth/start/github",{
      headers:{Origin:"null"},redirect:"manual"
    });
    assert.equal(navigation.status,303);
    assert.equal(navigation.headers.get("location"),"/sign-in");
    const publicSignIn=await fetch(base+"/sign-in",{headers:{Origin:"chrome-extension://fixture"}});
    assert.equal(publicSignIn.status,200);
    assert.match(await publicSignIn.text(),/Continue with GitHub/);
    const maliciousPost=await fetch(base+"/auth/start/github",{
      method:"POST",headers:{Origin:"null","Content-Type":"application/x-www-form-urlencoded"},
      body:"oauth_query=",redirect:"manual"
    });
    assert.equal(maliciousPost.status,403);
    const protectedRoute=await fetch(base+"/api/auth/jwks",{headers:{Origin:"null"}});
    assert.equal(protectedRoute.status,403);
    // Raw HTTP is needed: undici's fetch overrides the supplied Host header.
    const forgedHostStatus=await new Promise<number>((resolve,reject)=>{
      const req=httpRequest({hostname:"127.0.0.1",port,path:"/auth/start/github",
        headers:{Host:"forged.invalid",Origin:"null"}},response=>{
        response.resume();response.on("end",()=>resolve(response.statusCode??0));
      });
      req.on("error",reject);req.end();
    });
    assert.equal(forgedHostStatus,403);
    const keys=await fetch(base+"/api/auth/jwks");
    assert.equal(keys.status,200);
    assert.deepEqual(await keys.json(),{authenticated:false});
  } finally {
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("consent URL is unreachable when built-in identity is disabled",async()=>{
  const response=await fetch(endpoint+"/consent?client_id=unknown");
  assert.equal(response.status,404);
});
test("HTTP consent rejects forged unsigned request even if identity is configured",async()=>{
  const mockIdentity={
    handler:async (_request:Request)=>Response.json({client_id:"unknown",client_name:"Unknown"}),
    $context:Promise.resolve({secret:"test-auth-secret-for-consent"}),
    api:{getSession:async()=>({user:{id:"test-user"}})}
  };
  const proxy=createHttpServer(config, inventory, verify, {grants:grants, identity:mockIdentity as never});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const port=(proxy.address() as AddressInfo).port;
  try{
    const response=await fetch("http://127.0.0.1:"+port+"/consent?client_id=unknown&scope=projects%3Aread");
    assert.equal(response.status,403);
    assert.doesNotMatch(await response.text(),/Approve<\/button>/);
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("connection management is fail-closed without built-in identity",async()=>{
  assert.equal((await fetch(endpoint+"/connections")).status,404);
  const response=await fetch(endpoint+"/connections/revoke",{method:"POST",headers:{"Origin":config.publicOrigin,
    "Content-Type":"application/x-www-form-urlencoded"},body:"id=anything"});
  assert.equal(response.status,404);
});
test("HTTP connection list requires signed-in session",async()=>{
  const mockIdentity={
    handler:async()=>Response.json({client_id:"test"}),
    api:{getSession:async()=>null},
    $context:Promise.resolve({secret:"test-only-not-a-production-secret"})
  };
  const proxy=createHttpServer(config, inventory, verify, {grants:grants, identity:mockIdentity as never});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  try {
    const port=(proxy.address() as AddressInfo).port;
    const res=await fetch("http://127.0.0.1:"+port+"/connections",{redirect:"manual"});
    assert.equal(res.status,303);
    assert.equal(res.headers.get("location"),"/sign-in");
  } finally {
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});


test("workspace routes reach browser auth flow through the HTTP server",async()=>{
  const mockIdentity={
    handler:async()=>Response.json({client_id:"test"}),
    api:{getSession:async()=>null},
    $context:Promise.resolve({secret:"test-only-not-a-production-secret"})
  };
  const server=createHttpServer(config, inventory, verify, {grants, identity:mockIdentity as never});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  try {
    const base="http://127.0.0.1:"+(server.address() as AddressInfo).port;
    for(const path of ["/usage","/projects","/devices","/connections"]) {
      const response=await fetch(base+path,{redirect:"manual"});
      assert.equal(response.status,303,path+" should require sign-in");
      assert.equal(response.headers.get("location"),"/sign-in");
    }
    for(const [path,target] of [["/settings","/sign-in"],["/overview","/projects"],["/account","/projects"]]) {
      const response=await fetch(base+path,{redirect:"manual"});
      assert.equal(response.status,303,path+" should redirect to its workspace page");
      assert.equal(response.headers.get("location"),target);
    }
  }finally{
    await new Promise<void>(resolve=>server.close(()=>resolve()));
  }
});

test("signed-in workspace Usage route displays honest no-data state",async()=>{
  const mockIdentity={
    handler:async()=>Response.json({client_id:"test"}),
    api:{getSession:async()=>({user:{id:"user-a",email:"example@example.com"}})},
    $context:Promise.resolve({secret:"test-only-not-a-production-secret"})
  };
  const server=createHttpServer(config, inventory, verify, {grants, identity:mockIdentity as never});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  try{
    const base="http://127.0.0.1:"+(server.address() as AddressInfo).port;
    const response=await fetch(base+"/usage");
    assert.equal(response.status,200);
    const html=await response.text();
    assert.match(html,/Activity is not available right now/);
    assert.match(html,/class="sidebar-account" title="example@example\.com"/);
    assert.match(html,/src="\/assets\/icon-32\.png"/);
    assert.doesNotMatch(html,/473|10[.,]000|Standard Developer Plan/);
  }finally{
    await new Promise<void>(resolve=>server.close(()=>resolve()));
  }
});

test("a revoked signed JWT is rejected at MCP and management edges",async()=>{
  accessAllowed=false;
  try {
    const mcp=await fetch(endpoint+"/mcp",{
      method:"POST",
      headers:headers("test-user-a"),
      body:JSON.stringify({jsonrpc:"2.0",id:731,method:"tools/list",params:{}})
    });
    assert.equal(mcp.status,401);
    assert.equal((await mcp.json()).error,"revoked_access_token");
    const grant=await fetch(endpoint+"/api/v1/projects/"+id+"/grants",{
      method:"PUT",headers:headers("admin-user-a"),
      body:JSON.stringify({clientId:"test-client",enabled:true,maxMode:"readonly"})
    });
    assert.equal(grant.status,401);
    assert.equal((await grant.json()).error,"revoked_access_token");
  } finally {
    accessAllowed=true;
  }
});

test("public interface and same-origin stylesheet use hardened headers",async()=>{
  const landing=await fetch(endpoint+"/");
  assert.equal(landing.status,200);
  assert.match(landing.headers.get("content-type")??"",/text\/html/);
  assert.match(landing.headers.get("content-security-policy")??"",/style-src 'self'/);
  const body=await landing.text();
  assert.match(body,/KiCad MCP Cloud/);
  assert.match(body,/Sign-in is not available yet/);
  assert.doesNotMatch(body,/href="\/sign-in"/);
  const style=await fetch(endpoint+"/assets/ui.css");
  assert.equal(style.status,200);
  assert.match(style.headers.get("content-type")??"",/text\/css/);
  assert.match(await style.text(),/\.sidebar-links/);
  assert.equal((await fetch(endpoint+"/assets/ui.js")).status,404);
});

function testPrepared(
  actor:TrustedOAuthReadIdentity,deviceId:string,projectId:string
):PreparedOwnerSummary{
  return Object.freeze({
    requestId:randomUUID(),ownerSub:actor.ownerSub,clientId:actor.clientId,
    deviceId,projectId,origin:config.publicOrigin,
    operation:"project_summary",expiresAtUnixMs:Date.now()+30_000
  });
}
const summaryPath="/api/v1/connector/project-summary";
const testIntentDelivery=async(scope:PreparedOwnerSummary)=>(
  "https://owner.example.test/owner-read/review?requestId="+scope.requestId
);
async function postLoopbackSummary(
  origin:string,route:"prepare"|"complete",bearer:string,body:string
):Promise<Response>{
  const address=new URL(origin);
  if(address.protocol!=="http:"||address.hostname!=="127.0.0.1"||
     !/^[0-9]{1,5}$/.test(address.port))
    throw Error("Only the local fixture server is supported");
  const path=route==="prepare"?summaryPath+"/prepare":summaryPath;
  return new Promise<Response>((resolve,reject)=>{
    const request=httpRequest({
      hostname:"127.0.0.1",port:Number(address.port),path,
      method:"POST",headers:headers(bearer)
    },reply=>{
      const chunks:Buffer[]=[];
      reply.on("data",(part:Buffer)=>chunks.push(Buffer.from(part)));
      reply.on("end",()=>resolve(new Response(Buffer.concat(chunks),{
        status:reply.statusCode??500
      })));
      reply.on("error",reject);
    });
    request.on("error",reject);
    request.end(body);
  });
}
async function prepareHttpRead(origin:string,bearer:string,body:string){
  return postLoopbackSummary(origin,"prepare",bearer,body);
}
async function completeHttpRead(origin:string,bearer:string,
  deviceId:string,projectId:string,requestId:string){
  return postLoopbackSummary(origin,"complete",bearer,
    JSON.stringify({deviceId,projectId,requestId}));
}
async function twoStepHttpRead(origin:string,token:string,
  deviceId:string,projectId:string):Promise<Response>{
  const ready=await prepareHttpRead(origin,token,JSON.stringify({deviceId,projectId}));
  if(!ready.ok)return ready;
  const scope=await ready.json() as {requestId:string};
  return completeHttpRead(origin,token,deviceId,projectId,scope.requestId);
}

test("Cloud HTTP read refuses grant revocation after relay result but before reply",async()=>{
  const path="/api/v1/connector/project-summary";
  let grantActive=true;
  let lookedUp=0;
  const boundedInventory:Inventory={
    ...inventory,
    async getProject(owner,clientId,projectId){
      lookedUp++;
      if(!grantActive)return null;
      return inventory.getProject(owner,clientId,projectId);
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_actor:unknown,_device:string,projectId:string,
      prepared:PreparedOwnerSummary){
      // Simulates a real owner revocation in the interleaving between the
      // WSS relay's acceptance and the HTTP response write.
      grantActive=false;
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:false,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config,boundedInventory,verify,{summaryRelay:()=>relay,ownerIntentDelivery:testIntentDelivery});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  try{
    const port=(proxy.address() as AddressInfo).port;
    const result=await twoStepHttpRead("http://127.0.0.1:"+port,
      "test-user-a",mockProject.deviceId,id);
    assert.equal(result.status,403,
      "Revoke-after-relay must not return project presence bytes to the client");
    assert.equal(lookedUp,2);
    assert.deepEqual(await result.json(),{error:"forbidden"});
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("Cloud HTTP read denies token expiry during the final awaited project lookup",async()=>{
  const path="/api/v1/connector/project-summary";
  let expired=false;
  let verifications=0;
  let lookups=0;
  const expiryVerifier:Verifier=async token=>{
    verifications++;
    if(expired)throw Error("synthetic access token expired");
    return verify(token);
  };
  const delayedInventory:Inventory={
    ...inventory,
    async getProject(owner,clientId,projectId){
      lookups++;
      const found=await inventory.getProject(owner,clientId,projectId);
      // Simulate a JWT expiry exactly while the final project/grant
      // lookup was awaited, after the first post-relay JWT verification.
      if(lookups===2)expired=true;
      return found;
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_actor:unknown,_device:string,projectId:string,
      prepared:PreparedOwnerSummary){
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:false,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config,delayedInventory,expiryVerifier,{summaryRelay:()=>relay,ownerIntentDelivery:testIntentDelivery});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  try{
    const port=(proxy.address() as AddressInfo).port;
    const result=await twoStepHttpRead("http://127.0.0.1:"+port,
      "test-user-a",mockProject.deviceId,id);
    assert.equal(result.status,403,
      "Token expired during final grant lookup must never release project presence");
    assert.deepEqual(await result.json(),{error:"forbidden"});
    assert.equal(lookups,2);
    assert.equal(verifications,5,
      "HTTP must verify JWT immediately before delivering the final metadata");
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("Cloud HTTP read denies token revocation during the final project lookup",async()=>{
  let tokenActive=true;
  let cutoffChecks=0;
  let projectChecks=0;
  const boundedInventory:Inventory={
    ...inventory,
    async isAccessTokenAllowed(){
      cutoffChecks++;
      return tokenActive;
    },
    async getProject(owner,clientId,projectId){
      projectChecks++;
      const project=await inventory.getProject(owner,clientId,projectId);
      // Model revocation committed while the last project query awaited
      // the database, after the previous cutoff check succeeded.
      if(projectChecks===2)tokenActive=false;
      return project;
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_actor:unknown,_device:string,projectId:string,
      prepared:PreparedOwnerSummary){
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:false,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config,boundedInventory,verify,{summaryRelay:()=>relay,ownerIntentDelivery:testIntentDelivery});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  try{
    const port=(proxy.address() as AddressInfo).port;
    const result=await twoStepHttpRead("http://127.0.0.1:"+port,
      "test-user-a",mockProject.deviceId,id);
    assert.equal(result.status,403,
      "revocation completed during final project lookup must deny presence data");
    assert.deepEqual(await result.json(),{error:"forbidden"});
    assert.equal(projectChecks,2);
    assert.equal(cutoffChecks,5,
      "final project lookup must be followed by a new cutoff check");
  }finally{
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("Cloud read route is absent without connector and validates OAuth and payload when attached",async()=>{
  const path="/api/v1/connector/project-summary";
  const validBody=JSON.stringify({deviceId:mockProject.deviceId,projectId:id});
  const absent=await fetch(endpoint+path,{method:"POST",headers:headers(),body:validBody});
  assert.equal(absent.status,404);
  const calls:unknown[]=[];
  const mockRelay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(actor:unknown,deviceId:string,projectId:string,
      prepared:PreparedOwnerSummary){
      calls.push({actor,deviceId,projectId,prepared});
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:false,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config, inventory, verify, {grants:grants, summaryRelay:()=>mockRelay,ownerIntentDelivery:testIntentDelivery});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  try{
    const send=(token:string,body=validBody)=>prepareHttpRead(origin,token,body);
    assert.equal((await send("invalid")).status,401);
    assert.equal((await send("test-user-b",JSON.stringify({deviceId:"bad",projectId:id}))).status,400);
    assert.equal((await send("test-user-a",JSON.stringify({deviceId:mockProject.deviceId,
      projectId:id,operation:"run_drc"}))).status,400);
    assert.equal(calls.length,0);
    accessAllowed=false;
    assert.equal((await send("test-user-a")).status,403);
    accessAllowed=true;
    const ready=await send("test-user-a");
    assert.equal(ready.status,200);
    const scope=await ready.json() as PreparedOwnerSummary;
    assert.equal(scope.ownerSub,"user-a");
    assert.equal(scope.clientId,"test-client");
    assert.equal(scope.deviceId,mockProject.deviceId);
    assert.equal(scope.projectId,id);
    assert.equal(calls.length,0,"Preparing never reads from the device");
    const accepted=await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,scope.requestId);
    assert.equal(accepted.status,200);
    assert.equal((await accepted.json() as {files:{projectPresent:boolean}})
      .files.projectPresent,true);
    assert.equal(calls.length,1);
    assert.equal((calls[0] as {prepared:PreparedOwnerSummary}).prepared.requestId,
      scope.requestId);
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,scope.requestId)).status,404,
      "A completed HTTP intent cannot be replayed");
    assert.equal((await fetch(origin+path,{method:"POST",headers:headers(),
      body:validBody})).status,400,
      "Old immediate read format must be rejected");
    // Even a buggy relay must not authorize a different device merely
    // because the client has a grant for this project.
    const wrongDevice=await send("test-user-a",JSON.stringify({
      deviceId:"11111111-1111-4111-8111-111111111111",projectId:id
    }));
    assert.equal(wrongDevice.status,403);
    assert.deepEqual(await wrongDevice.json(),{error:"forbidden"});
  }finally{
    accessAllowed=true;
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});


test("prepared HTTP request is token-bound, single-use, scope-bound and not a bearer grant",async()=>{
  const observed:string[]=[];
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_actor:TrustedOAuthReadIdentity,_device:string,
      projectId:string,prepared:PreparedOwnerSummary){
      observed.push(prepared.requestId);
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:false,schematicPresent:false}};
    }
  };
  const verifier:Verifier=token=>token==="alternate-signed-token"
    ? verify("test-user-a") : verify(token);
  const proxy=createHttpServer(config,inventory,verifier,{summaryRelay:()=>relay,ownerIntentDelivery:testIntentDelivery});
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  const start=async()=>{
    const response=await prepareHttpRead(origin,"test-user-a",
      JSON.stringify({deviceId:mockProject.deviceId,projectId:id}));
    assert.equal(response.status,200);
    return response.json() as Promise<PreparedOwnerSummary>;
  };
  try{
    const intent=await start();
    assert.equal(observed.length,0,"Preparation cannot read device metadata");
    assert.equal((await completeHttpRead(origin,"admin-user-a",
      mockProject.deviceId,id,intent.requestId)).status,404,
      "Different OAuth client cannot complete another client's request");
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,intent.requestId)).status,404,
      "A mismatched completion burns the one-use request");
    assert.equal(observed.length,0);

    const otherToken=await start();
    assert.equal((await completeHttpRead(origin,"alternate-signed-token",
      mockProject.deviceId,id,otherToken.requestId)).status,404,
      "A different bearer token for the same owner/client cannot spend an intent");
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,otherToken.requestId)).status,404,
      "A token-substitution attempt consumes the prepared reference");

    const other=await start();
    assert.equal((await completeHttpRead(origin,"test-user-a",
      randomUUID(),id,other.requestId)).status,404,
      "One approval cannot be redirected to another device");
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,other.requestId)).status,404);

    const third=await start();
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,randomUUID(),third.requestId)).status,404,
      "One approval cannot be redirected to another project");
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,third.requestId)).status,404);

    const concurrent=await start();
    const results=await Promise.all([
      completeHttpRead(origin,"test-user-a",mockProject.deviceId,id,
        concurrent.requestId),
      completeHttpRead(origin,"test-user-a",mockProject.deviceId,id,
        concurrent.requestId)
    ]);
    assert.deepEqual(results.map(x=>x.status).sort(),[200,404]);
    assert.deepEqual(observed,[concurrent.requestId]);
    assert.equal((await completeHttpRead(origin,"test-user-a",
      mockProject.deviceId,id,concurrent.requestId)).status,404);

    const noPreparation=await fetch(origin+summaryPath,{
      method:"POST",headers:headers(),
      body:JSON.stringify({deviceId:mockProject.deviceId,projectId:id})
    });
    assert.equal(noPreparation.status,400,
      "Legacy direct read payload cannot dispatch a connector request");
  }finally{
    await new Promise<void>(r=>proxy.close(()=>r()));
  }
});


test("Cloud prepared HTTP read fails closed without authenticated owner delivery",async()=>{
  let reads=0;
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){
      reads++;
      return null;
    }
  };
  const noDelivery=createHttpServer(config,inventory,verify,{
    summaryRelay:()=>relay
  });
  const deniedDelivery=createHttpServer(config,inventory,verify,{
    summaryRelay:()=>relay,
    ownerIntentDelivery:async()=>null
  });
  try{
    for(const proxy of [noDelivery,deniedDelivery]){
      await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
      const endpoint="http://127.0.0.1:"+
        (proxy.address() as AddressInfo).port;
      const attempt=await prepareHttpRead(endpoint,"test-user-a",
        JSON.stringify({deviceId:mockProject.deviceId,projectId:id}));
      assert.equal(attempt.status,404,
        "Client cannot obtain a preparatory request without trusted issuer delivery");
      assert.equal(reads,0);
    }
  }finally{
    for(const proxy of [noDelivery,deniedDelivery]){
      if(proxy.listening)await new Promise<void>(done=>proxy.close(()=>done()));
    }
  }
});

// The no-customer pilot uses an existing owner grant and an explicitly
// launched local one-shot process. No independent WebAuthn claim is made.
test("MCP one-shot presence pilot denies foreign and revoked project access",async()=>{
  let reads=0,grantActive=true,revokeDuringRead=false;
  const scoped:Inventory={
    ...inventory,
    async getProject(owner,clientId,projectId){
      if(!grantActive)return null;
      return inventory.getProject(owner,clientId,projectId);
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_oauth:unknown,_deviceId:string,projectId:string,
      prepared:PreparedOwnerSummary){
      reads++;
      if(revokeDuringRead)grantActive=false;
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:true,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  const invoke=async(method:string,params:object,token="test-user-a",name?:string)=>{
    const response=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,method,name),body:payload(method,params)
    });
    return {status:response.status,data:await response.json() as Record<string,any>};
  };
  try{
    const health=await fetch(origin+"/health");
    assert.equal((await health.json()).remoteConnector,"operator_one_shot_presence");
    const tools=await invoke("tools/list",{});
    assert.equal(tools.status,200);
    const all=(tools.data.result?.tools??[]).map((t:{name:string})=>t.name);
    assert.ok(all.includes("get_project_presence"));
    assert.equal(all.some((n:string)=>/run_drc|run_erc|write|delete/.test(n)),false);
    const bad=await invoke("tools/call",{
      name:"get_project_presence",arguments:{project_id:id}
    },"invalid","get_project_presence");
    assert.equal(bad.status,401);
    const foreign=await invoke("tools/call",{
      name:"get_project_presence",arguments:{project_id:id}
    },"test-user-b","get_project_presence");
    assert.equal(foreign.status,200);
    assert.match(JSON.stringify(foreign.data),/available/);
    assert.doesNotMatch(JSON.stringify(foreign.data),/boardPresent/);
    assert.equal(reads,0);
    const present=await invoke("tools/call",{
      name:"get_project_presence",arguments:{project_id:id}
    },"test-user-a","get_project_presence");
    assert.equal(present.status,200,JSON.stringify(present.data));
    assert.match(JSON.stringify(present.data),/"projectPresent":true/);
    assert.match(JSON.stringify(present.data),/"boardPresent":true/);
    assert.doesNotMatch(JSON.stringify(present.data),/USB-C Controller|\/home\/|localPath|run_drc/);
    assert.equal(reads,1);
    const implicit=await invoke("tools/call",{
      name:"get_project_presence",arguments:{}
    },"test-user-a","get_project_presence");
    assert.equal(implicit.status,200);
    assert.match(JSON.stringify(implicit.data),/"projectPresent":true/);
    assert.equal(reads,2,"single granted project should be selected implicitly");
    revokeDuringRead=true;
    const revoked=await invoke("tools/call",{
      name:"get_project_presence",arguments:{project_id:id}
    },"test-user-a","get_project_presence");
    assert.equal(revoked.status,200);
    assert.doesNotMatch(JSON.stringify(revoked.data),/boardPresent/);
    assert.match(JSON.stringify(revoked.data),/"available":false/);
    assert.equal(reads,3);
    grantActive=true;revokeDuringRead=false;accessAllowed=false;
    const cutoff=await invoke("tools/call",{
      name:"get_project_presence",arguments:{project_id:id}
    },"test-user-a","get_project_presence");
    assert.equal(cutoff.status,401);
    assert.equal(reads,3);
  }finally{
    grantActive=true;revokeDuringRead=false;accessAllowed=true;
    await new Promise<void>(resolve=>proxy.close(()=>resolve()));
  }
});

test("native DRC count tool is separate, scoped, revocable and OFF unless opted in",async()=>{
  let reads=0;
  let grantActive=true;
  let revokeDuringRead=false;
  let nativeGrantActive=true;
  let revokeNativeGrantDuringRead=false;
  const scoped:Inventory={
    ...inventory,
    async getProject(owner,clientId,projectId){
      if(!grantActive)return null;
      return inventory.getProject(owner,clientId,projectId);
    }
  };
  const managed={
    isEnabled:async(_oauth:unknown,_deviceId:string,_projectId:string,operation:string)=>
      operation!=="run_drc"||nativeGrantActive
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;},
    prepareOwnerDrc(oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string){
      if(oauth.ownerSub!=="user-a"||oauth.clientId!=="test-client"||
        deviceId!==mockProject.deviceId||projectId!==id)return null;
      return {...testPrepared(oauth,deviceId,projectId),operation:"run_drc" as const};
    },
    async requestDrc(_oauth:TrustedOAuthReadIdentity,_deviceId:string,
      projectId:string,prepared:{requestId:string}){
      reads++;
      if(revokeDuringRead)grantActive=false;
      if(revokeNativeGrantDuringRead)nativeGrantActive=false;
      return {kind:"connector.local_drc_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"run_drc" as const,
        counts:{violations:2,unconnectedItems:0}};
    }
  };
  const disabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  const enabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true,
    mcpProjectNativeDrcEnabled:true,managedRead:managed as never
  });
  try{
    for(const [proxy,isEnabled] of [[disabled,false],[enabled,true]] as const){
      await new Promise<void>(resolve=>proxy.listen(0,"127.0.0.1",resolve));
      const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
      const invoke=async(method:string,params:object,token="test-user-a",name?:string)=>{
        const result=await fetch(origin+"/mcp",{
          method:"POST",headers:headers(token,method,name),body:payload(method,params)
        });
        return {status:result.status,data:await result.json() as Record<string,any>};
      };
      const tools=await invoke("tools/list",{});
      const names=(tools.data.result?.tools??[]).map((t:{name:string})=>t.name);
      assert.equal(names.includes("get_project_drc_counts"),isEnabled);
      if(!isEnabled)continue;
      const unauthorized=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{project_id:id}
      },"invalid","get_project_drc_counts");
      assert.equal(unauthorized.status,401);
      const foreign=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{project_id:id}
      },"test-user-b","get_project_drc_counts");
      assert.equal(foreign.status,200);
      assert.doesNotMatch(JSON.stringify(foreign.data),/violations/);
      assert.equal(reads,0);
      const accepted=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{project_id:id}
      },"test-user-a","get_project_drc_counts");
      assert.equal(accepted.status,200,JSON.stringify(accepted.data));
      assert.match(JSON.stringify(accepted.data),/"violations":2/);
      assert.match(JSON.stringify(accepted.data),/"unconnectedItems":0/);
      assert.doesNotMatch(JSON.stringify(accepted.data),/USB-C Controller|localPath|\.kicad_pcb/);
      assert.equal(reads,1);
      const implicit=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{}
      },"test-user-a","get_project_drc_counts");
      assert.equal(implicit.status,200);
      assert.match(JSON.stringify(implicit.data),/"violations":2/);
      assert.equal(reads,2);
      revokeDuringRead=true;
      const revoked=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{project_id:id}
      },"test-user-a","get_project_drc_counts");
      assert.equal(revoked.status,200);
      assert.match(JSON.stringify(revoked.data),/"available":false/);
      assert.doesNotMatch(JSON.stringify(revoked.data),/"violations"/);
      assert.equal(reads,3);
      grantActive=true;revokeDuringRead=false;revokeNativeGrantDuringRead=true;
      const revokedNative=await invoke("tools/call",{
        name:"get_project_drc_counts",arguments:{project_id:id}
      },"test-user-a","get_project_drc_counts");
      assert.equal(revokedNative.status,200);
      assert.match(JSON.stringify(revokedNative.data),/"available":false/);
      assert.doesNotMatch(JSON.stringify(revokedNative.data),/"violations"/);
      assert.equal(reads,4,"The final managed operation grant must block stale DRC data");
    }
  }finally{
    grantActive=true;
    revokeDuringRead=false;
    for(const proxy of [disabled,enabled]){
      if(proxy.listening)await new Promise<void>(resolve=>proxy.close(()=>resolve()));
    }
  }
});


test("Cloud presence selects only unambiguous granted projects",async()=>{
  const another={...mockProject,id:randomUUID(),alias:"Sensor Board"};
  let relayed=0;
  const scoped:Inventory={
    ...inventory,
    async listProjects(owner,clientId){
      return owner==="user-a"&&clientId==="test-client" ? [mockProject,another] : [];
    },
    async getProject(owner,clientId,projectId){
      return owner==="user-a"&&clientId==="test-client"
        ? [mockProject,another].find(project=>project.id===projectId)??null : null;
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(_oauth:unknown,_device:string,projectId:string,
      prepared:PreparedOwnerSummary){
      relayed++;
      return {kind:"connector.local_read_preview" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_summary" as const,
        files:{projectPresent:true,boardPresent:true,schematicPresent:false}};
    }
  };
  const proxy=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  const invoke=async(token:string,args:object)=>{
    const response=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,"tools/call","get_project_presence"),
      body:payload("tools/call",{name:"get_project_presence",arguments:args})
    });
    return {status:response.status,body:JSON.stringify(await response.json())};
  };
  try{
    const ambiguous=await invoke("test-user-a",{});
    assert.equal(ambiguous.status,200);
    assert.match(ambiguous.body,/"selectionRequired":true/);
    assert.doesNotMatch(ambiguous.body,/boardPresent/);
    const foreign=await invoke("test-user-b",{});
    assert.equal(foreign.status,200);
    assert.doesNotMatch(foreign.body,/selectionRequired":true/);
    assert.equal(relayed,0,"ambiguous and foreign calls must not reach the device");
    const selected=await invoke("test-user-a",{project_id:another.id});
    assert.equal(selected.status,200);
    assert.match(selected.body,/"boardPresent":true/);
    assert.equal(relayed,1);
  }finally{
    await new Promise<void>(done=>proxy.close(()=>done()));
  }
});


test("implicit project selection rechecks a grant after listing",async()=>{
  let projectLookups=0,relayed=0;
  const stale:Inventory={
    ...inventory,
    async listProjects(){return [mockProject];},
    async getProject(){projectLookups++;return null;}
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){relayed++;return null;}
  };
  const proxy=createHttpServer(config,stale,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  try{
    const response=await fetch(origin+"/mcp",{
      method:"POST",headers:headers("test-user-a","tools/call","get_project_presence"),
      body:payload("tools/call",{name:"get_project_presence",arguments:{}})
    });
    assert.equal(response.status,200);
    const output=JSON.stringify(await response.json());
    assert.match(output,/"available":false/);
    assert.doesNotMatch(output,/boardPresent/);
    assert.equal(projectLookups,1);
    assert.equal(relayed,0);
  }finally{
    await new Promise<void>(done=>proxy.close(()=>done()));
  }
});

test("manual project-engine status tool is explicit, scoped, path-free and revocable",async()=>{
  let reads=0,grantActive=true,revokeDuringRead=false;
  const scoped:Inventory={
    ...inventory,
    async getProject(owner,clientId,projectId){
      if(!grantActive)return null;
      return inventory.getProject(owner,clientId,projectId);
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;},
    prepareOwnerInspection(oauth:TrustedOAuthReadIdentity,deviceId:string,projectId:string){
      if(oauth.ownerSub!=="user-a"||oauth.clientId!=="test-client"||
        deviceId!==mockProject.deviceId||projectId!==id)return null;
      return {...testPrepared(oauth,deviceId,projectId),
        operation:"project_worker_inspection" as const};
    },
    async requestInspection(_oauth:TrustedOAuthReadIdentity,_deviceId:string,
      projectId:string,prepared:{requestId:string}){
      reads++;
      if(revokeDuringRead)grantActive=false;
      return {kind:"connector.local_worker_inspection" as const,version:1 as const,
        requestId:prepared.requestId,projectId,operation:"project_worker_inspection" as const,
        status:{engineVersion:"4.6.1",cliAvailable:true,ipcAvailable:false,
          capabilities:{fileBackedDrc:true,fileBackedErc:true,
            livePcbRead:false,liveSchematicRead:false}}};
    }
  };
  const disabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true
  });
  const enabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectPresenceEnabled:true,
    mcpProjectInspectionEnabled:true
  });
  try{
    for(const [proxy,isEnabled] of [[disabled,false],[enabled,true]] as const){
      await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
      const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
      const invoke=async(method:string,params:object,token="test-user-a",name?:string)=>{
        const result=await fetch(origin+"/mcp",{
          method:"POST",headers:headers(token,method,name),body:payload(method,params)
        });
        return {status:result.status,data:await result.json() as Record<string,any>};
      };
      const list=await invoke("tools/list",{});
      const names=(list.data.result?.tools??[]).map((t:{name:string})=>t.name);
      assert.equal(names.includes("get_project_engine_status"),isEnabled);
      if(!isEnabled)continue;
      const foreign=await invoke("tools/call",{
        name:"get_project_engine_status",arguments:{project_id:id}
      },"test-user-b","get_project_engine_status");
      assert.equal(foreign.status,200);
      assert.doesNotMatch(JSON.stringify(foreign.data),/engineVersion/);
      assert.equal(reads,0);
      const accepted=await invoke("tools/call",{
        name:"get_project_engine_status",arguments:{project_id:id}
      },"test-user-a","get_project_engine_status");
      assert.equal(accepted.status,200);
      assert.match(JSON.stringify(accepted.data),/"engineVersion":"4\.6\.1"/);
      assert.match(JSON.stringify(accepted.data),/"cliAvailable":true/);
      assert.match(JSON.stringify(accepted.data),/"fileBackedDrc":true/);
      assert.match(JSON.stringify(accepted.data),/"liveSchematicRead":false/);
      assert.doesNotMatch(JSON.stringify(accepted.data),/localPath|kicad_pcb|PRIVATE/);
      assert.equal(reads,1);
      const implicit=await invoke("tools/call",{
        name:"get_project_engine_status",arguments:{}
      },"test-user-a","get_project_engine_status");
      assert.equal(implicit.status,200);
      assert.match(JSON.stringify(implicit.data),/"ipcAvailable":false/);
      assert.equal(reads,2);
      revokeDuringRead=true;
      const revoked=await invoke("tools/call",{
        name:"get_project_engine_status",arguments:{project_id:id}
      },"test-user-a","get_project_engine_status");
      assert.equal(revoked.status,200);
      assert.match(JSON.stringify(revoked.data),/"available":false/);
      assert.doesNotMatch(JSON.stringify(revoked.data),/engineVersion/);
      assert.equal(reads,3);
    }
  }finally{
    revokeDuringRead=false;grantActive=true;
    await new Promise<void>(done=>disabled.close(()=>done()));
    await new Promise<void>(done=>enabled.close(()=>done()));
  }
});


test("board-count MCP tool stays absent unless opted in and rechecks owner grants",async()=>{
  let calls=0,active=true;
  const scoped:Inventory={
    ...inventory,
    async getProject(owner,client,projectId){
      if(!active)return null;
      return inventory.getProject(owner,client,projectId);
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;},
    prepareOwnerBoardCounts:(_oauth:TrustedOAuthReadIdentity,_device:string,
      projectId:string)=>({...testPrepared(
        {ownerSub:"user-a",clientId:"test-client",accessTokenIssuedAtSeconds:0},
        mockProject.deviceId,projectId),operation:"project_board_counts" as const}),
    async requestBoardCounts(_oauth:TrustedOAuthReadIdentity,_device:string,
      projectId:string,intent:{requestId:string}){
      calls++;
      return {kind:"connector.local_board_counts" as const,version:1 as const,
        requestId:intent.requestId,projectId,operation:"project_board_counts" as const,
        source:"file-backed" as const,
        counts:{tracks:2,vias:3,footprints:4,zones:5,nets:6,shapes:7}};
    }
  };
  const enabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectBoardCountsEnabled:true
  });
  await new Promise<void>(resolve=>enabled.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(enabled.address() as AddressInfo).port;
  const invoke=async(token:string,projectId=id)=>{
    const res=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,"tools/call","get_project_board_counts"),
      body:payload("tools/call",{
        name:"get_project_board_counts",arguments:{project_id:projectId}
      })
    });
    return {status:res.status,text:JSON.stringify(await res.json())};
  };
  try{
    const other=await invoke("test-user-b");
    assert.equal(other.status,200);
    assert.match(other.text,/"available":false/);
    assert.equal(calls,0);
    const granted=await invoke("test-user-a");
    assert.equal(granted.status,200);
    assert.match(granted.text,/"available":true/);
    assert.match(granted.text,/"footprints":4/);
    assert.doesNotMatch(granted.text,/localPath|board\.kicad_pcb/);
    assert.equal(calls,1);
    active=false;
    const revoked=await invoke("test-user-a");
    assert.match(revoked.text,/"available":false/);
    assert.doesNotMatch(revoked.text,/"footprints"/);
    assert.equal(calls,1);
  }finally{
    await new Promise<void>(resolve=>enabled.close(()=>resolve()));
  }
});


test("schematic counts read obeys project grant and hides identifiers",async()=>{
  let calls=0,active=true;
  const scoped:Inventory={
    ...inventory,
    async getProject(owner,client,projectId){
      if(!active)return null;
      return inventory.getProject(owner,client,projectId);
    }
  };
  const relay={
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;},
    prepareOwnerSchematicCounts:(_oauth:TrustedOAuthReadIdentity,_device:string,
      projectId:string)=>({...testPrepared(
        {ownerSub:"user-a",clientId:"test-client",accessTokenIssuedAtSeconds:0},
        mockProject.deviceId,projectId),operation:"project_schematic_counts" as const}),
    async requestSchematicCounts(_oauth:TrustedOAuthReadIdentity,_device:string,
      projectId:string,intent:{requestId:string}){
      calls++;
      return {kind:"connector.local_schematic_counts" as const,version:1 as const,
        requestId:intent.requestId,projectId,operation:"project_schematic_counts" as const,
        counts:{components:5,populated:4,dnp:1,inBom:4}};
    }
  };
  const enabled=createHttpServer(config,scoped,verify,{
    summaryRelay:()=>relay,mcpProjectSchematicCountsEnabled:true
  });
  await new Promise<void>(resolve=>enabled.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(enabled.address() as AddressInfo).port;
  const invoke=async(token:string,projectId=id)=>{
    const res=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,"tools/call","get_project_schematic_counts"),
      body:payload("tools/call",{
        name:"get_project_schematic_counts",arguments:{project_id:projectId}
      })
    });
    return {status:res.status,text:JSON.stringify(await res.json())};
  };
  try{
    const outsider=await invoke("test-user-b");
    assert.equal(outsider.status,200);
    assert.match(outsider.text,/"available":false/);
    assert.equal(calls,0);
    const granted=await invoke("test-user-a");
    assert.equal(granted.status,200);
    assert.match(granted.text,/"available":true/);
    assert.match(granted.text,/"components":5/);
    assert.doesNotMatch(granted.text,/localPath|reference|sheet_file/);
    assert.equal(calls,1);
    active=false;
    const revoked=await invoke("test-user-a");
    assert.match(revoked.text,/"available":false/);
    assert.doesNotMatch(revoked.text,/"components"/);
    assert.equal(calls,1);
  }finally{
    await new Promise<void>(resolve=>enabled.close(()=>resolve()));
  }
});

test("only allowlisted static brand and agent-discovery assets are served",async()=>{
  const known:Array<[string,string]>=[
    ["/favicon.ico","image/x-icon"],
    ["/favicon.svg","image/svg+xml"],
    ["/apple-touch-icon.png","image/png"],
    ["/assets/icon-192.png","image/png"],
    ["/assets/icon-512.png","image/png"],
    ["/site.webmanifest","application/manifest+json"],
    ["/llms.txt","text/plain"],
    ["/llms-full.txt","text/plain"],
    ["/robots.txt","text/plain"],
    ["/sitemap.xml","application/xml"],
    ["/sitemap.md","text/markdown"],
    ["/AGENTS.md","text/markdown"],
    ["/index.md","text/markdown"]
  ];
  for(const [path,mime] of known){
    const reply=await fetch(endpoint+path);
    assert.equal(reply.status,200,path);
    assert.ok((reply.headers.get("content-type")??"").startsWith(mime),path);
    assert.ok((await reply.arrayBuffer()).byteLength>10,path);
    assert.equal(reply.headers.get("x-content-type-options"),"nosniff");
  }
  for(const path of ["/assets/../../config.json","/llms-private.txt","/AGENTS.md/../../secret"]){
    const response=await fetch(endpoint+path,{redirect:"manual"});
    assert.notEqual(response.status,200,path);
  }
});

test("the ChatGPT directory can read the domain token, and only when one is set",async()=>{
  const path="/.well-known/openai-apps-challenge";
  assert.equal((await fetch(endpoint+path)).status,404);
  const site=createHttpServer({...config,openAiAppsChallenge:"example-token-123"},inventory,verify);
  await new Promise<void>(resolve=>site.listen(0,"127.0.0.1",resolve));
  try{
    const address=`http://127.0.0.1:${(site.address() as AddressInfo).port}${path}`;
    const reply=await fetch(address);
    assert.equal(reply.status,200);
    assert.match(reply.headers.get("content-type")??"",/^text\/plain/);
    assert.equal(await reply.text(),"example-token-123");
    assert.equal((await fetch(address,{method:"POST"})).status,404);
  }finally{await new Promise(resolve=>site.close(resolve));}
});

test("the Windows download redirects without an account",async()=>{
  const where="https://github.com/oaslananka/kicad-mcp-pro/releases";
  const site=createHttpServer(config,inventory,verify,{windowsInstaller:()=>Promise.resolve(where)});
  await new Promise<void>(resolve=>site.listen(0,"127.0.0.1",resolve));
  try{
    const reply=await fetch(`http://127.0.0.1:${(site.address() as AddressInfo).port}/download/windows`,{redirect:"manual"});
    assert.equal(reply.status,302);
    assert.equal(reply.headers.get("location"),where);
  }finally{await new Promise(resolve=>site.close(resolve));}
});

test("policy pages need no account and answer directory checks",async()=>{
  for(const path of ["/privacy","/terms","/support"]){
    const reply=await fetch(endpoint+path,{redirect:"manual"});
    assert.equal(reply.status,200,path);
    assert.match(reply.headers.get("content-type")??"",/text\/html/);
    assert.match(reply.headers.get("content-security-policy")??"",/default-src 'none'/);
    assert.equal((await fetch(endpoint+path,{method:"HEAD"})).status,200,path);
    assert.notEqual((await fetch(endpoint+path,{method:"POST"})).status,200,path);
  }
});

test("public homepage supports safe markdown discovery, canonical and privacy",async()=>{
  const htmlReply=await fetch(endpoint+"/",{headers:{"Accept":"text/html"}});
  assert.equal(htmlReply.status,200);
  const html=await htmlReply.text();
  assert.match(html,/<link rel="canonical" href="https:\/\/kicad-mcp-pro\.oaslananka\.dev\/"\/>/);
  assert.match(html,/rel="describedby" href="\/llms.txt"/);
  assert.match(html,/rel="alternate" type="text\/markdown" href="\/index.md"/);
  assert.match(html,/rel="icon" type="image\/png" sizes="32x32" href="\/assets\/favicon-32.png"/);
  assert.doesNotMatch(html,/rel="icon" type="image\/svg\+xml"/);
  assert.match(html,/rel="manifest" href="\/site.webmanifest"/);
  assert.match(htmlReply.headers.get("content-security-policy")??"",/manifest-src 'self'/);
  assert.match(html,/type="application\/ld\+json"/);
  assert.match(html,/Connect your computer/);
  assert.doesNotMatch(html,/Device pairing and local KiCad control are not enabled yet/);
  const mirror=await fetch(endpoint+"/",{headers:{"Accept":"text/markdown"}});
  assert.equal(mirror.status,200);
  assert.match(mirror.headers.get("content-type")??"",/text\/markdown/);
  const content=await mirror.text();
  assert.match(content,/^---\ntitle:/);
  assert.match(content,/\nlast_updated: 2026-12-25\n/);
  assert.match(content,/choose Read or Edit for each project/);
  assert.doesNotMatch(content,/device_credentials|DATABASE_URL|secret value/);
});

test("AI discovery exposes canonical HTML only while retaining separate machine-readable mirrors",async()=>{
  const xmlResponse=await fetch(endpoint+"/sitemap.xml");
  assert.equal(xmlResponse.status,200);
  const sitemap=await xmlResponse.text();
  assert.match(sitemap,/<loc>https:\/\/kicad-mcp-pro\.oaslananka\.dev\/<\/loc>/);
  assert.equal((sitemap.match(/<url>/g)??[]).length,4);
  assert.doesNotMatch(sitemap,/\/index\.md|\/llms\.txt/);

  const agentResponse=await fetch(endpoint+"/AGENTS.md");
  assert.equal(agentResponse.status,200);
  const agentText=await agentResponse.text();
  for(const heading of ["## Installation","## Configuration","## Usage examples"]){
    assert.ok(agentText.includes(heading),heading);
  }
  assert.match(agentText,/projects:read/);
  assert.doesNotMatch(agentText,/Run arbitrary shell commands/);

  const llms=await (await fetch(endpoint+"/llms.txt")).text();
  assert.match(llms,/## Operational boundaries/);
  const boundaries=llms.split("## Operational boundaries")[1]?.split("## Optional")[0]??"";
  assert.doesNotMatch(boundaries,/^\s*-\s/m);
  assert.match(boundaries,/projects:write scope and the owner's Edit choice/);
  // Editing is live: no public text may still call Cloud read-only.
  for(const path of ["/llms.txt","/llms-full.txt","/index.md","/AGENTS.md"]){
    assert.doesNotMatch(await (await fetch(endpoint+path)).text(),/read-only|not available through the currently/i,path);
  }

  const html=await (await fetch(endpoint+"/")).text();
  assert.match(html,/aria-label="KiCad MCP Cloud home"/);
  assert.match(html,/KiCad MCP <small>Cloud<\/small>/);
  assert.match(html,/href="https:\/\/oaslananka\.github\.io\/kicad-mcp-pro\/"/);
  const ld=html.match(/<script type="application\/ld\+json">([^<]+)<\/script>/);
  assert.ok(ld);
  const schema=JSON.parse(ld[1]);
  assert.equal(schema.dateModified,"2026-12-26");
  assert.equal(schema.name,"KiCad MCP Cloud");
  assert.match(schema.headline,/secure project access/);

  const mirror=await fetch(endpoint+"/index.md");
  assert.equal(mirror.status,200);
  assert.match(mirror.headers.get("link")??"",/rel="canonical"/);
  const mirrorText=await mirror.text();
  assert.match(mirrorText,/\nlast_updated: 2026-12-25\n/);
  assert.match(mirrorText,/## Sitemap/);
  assert.match(mirrorText,/\/glossary\//);
  const negotiated=await fetch(endpoint+"/",{headers:{Accept:"text/markdown"}});
  assert.equal(negotiated.status,200);
  assert.match(negotiated.headers.get("link")??"",/rel="canonical"/);
});

test("MCP Apps exposes standards-based UI resource and tool UI metadata", async () => {
  const resourceList = await call("resources/list", {}, "test-user-a");
  assert.equal(resourceList.status, 200);
  const resources = resourceList.data.result?.resources as Array<{ uri: string; mimeType: string; name: string }>;
  assert.ok(Array.isArray(resources));
  const reviewResource = resources.find(r => r.uri === "ui://project-review");
  assert.ok(reviewResource, "Expected ui://project-review resource to be registered");
  assert.equal(reviewResource.mimeType, "text/html;profile=mcp-app");

  const resourceRead = await call("resources/read", { uri: "ui://project-review" }, "test-user-a", "ui://project-review");
  assert.equal(resourceRead.status, 200);
  const contents = resourceRead.data.result?.contents as Array<{ uri: string; mimeType: string; text: string }>;
  assert.ok(Array.isArray(contents) && contents.length > 0);
  assert.equal(contents[0]?.mimeType, "text/html;profile=mcp-app");
  assert.match(contents[0]?.text ?? "", /KiCad Project Review/);
  const meta = (contents[0] as {_meta?:Record<string,unknown>})._meta ?? {};
  assert.match(String(meta["openai/widgetDomain"]), /^https?:\/\/[^/]+$/);
  assert.equal((meta.ui as Record<string,unknown>).domain, undefined);

  const projectCall = await call("tools/call", { name: "get_project", arguments: { project_id: id } }, "test-user-a", "get_project");
  assert.equal(projectCall.status, 200);
  assert.equal(projectCall.data.result?.structuredContent?.project?.id, id);
  assert.match(projectCall.data.result?.content?.[0]?.text, /USB-C Controller/);
  const tools = await call("tools/list");
  assert.equal(tools.data.result.tools.find((tool:{name:string})=>tool.name==="get_project")._meta.ui.resourceUri, "ui://project-review");
  assert.doesNotMatch(contents[0]?.text ?? "", /USB-C Controller/);
  const denied = await call("tools/call", { name:"get_project", arguments:{project_id:id} }, "test-user-b", "get_project");
  assert.equal(denied.data.result?.structuredContent?.found, false);
});


test("signed Connector operations narrow project-scoped Cloud task discovery",async()=>{
  let connected=true;
  let claim:ConnectorCapabilityClaim|null={
    schemaVersion:"1.0.0",catalogRevision:"a".repeat(64),
    operations:["project_summary","project_board_counts"]
  };
  const relay={
    isDeviceConnected:(ownerSub:string,deviceId:string)=>
      connected&&ownerSub==="user-a"&&deviceId===mockProject.deviceId,
    getDeviceCapabilityClaim:(ownerSub:string,deviceId:string)=>
      ownerSub==="user-a"&&deviceId===mockProject.deviceId?claim:null,
    prepareOwnerSummary:testPrepared,
    async requestSummary(){return null;}
  };
  const proxy=createHttpServer(config,inventory,verify,{
    summaryRelay:()=>relay,
    mcpProjectPresenceEnabled:true,
    mcpProjectNativeDrcEnabled:true,
    mcpProjectInspectionEnabled:true,
    mcpProjectBoardCountsEnabled:true,
    mcpProjectSchematicCountsEnabled:true
  });
  await new Promise<void>(done=>proxy.listen(0,"127.0.0.1",done));
  const origin="http://127.0.0.1:"+(proxy.address() as AddressInfo).port;
  const invoke=async(name:string,args:object,token="test-user-a")=>{
    const result=await fetch(origin+"/mcp",{
      method:"POST",headers:headers(token,"tools/call",name),
      body:payload("tools/call",{name,arguments:args})
    });
    assert.equal(result.status,200);
    return ((await result.json()) as any).result.structuredContent;
  };
  try{
    const narrow=await invoke(capabilityCatalogTool,{project_id:id});
    assert.deepEqual(narrow.categories.map((c:{category:string})=>c.category),[
      "project","pcb"
    ]);
    assert.deepEqual(narrow.categories.flatMap(
      (c:{tools:{tool:string}[]})=>c.tools.map(t=>t.tool)
    ),["get_project_presence","get_project_board_counts"]);
    assert.ok(narrow.categories.flatMap(
      (c:{tools:{canExecuteNow:boolean}[]})=>c.tools
    ).every((c:{canExecuteNow:boolean})=>!c.canExecuteNow));
    const denied=await invoke("discover_project_workflow",{
      task:"check_board_drc",project_id:id
    });
    assert.equal(denied.available,false);
    assert.deepEqual(denied.tools,[]);
    assert.equal(denied.reason,"connector_operation_not_supported");
    const board=await invoke("discover_project_workflow",{
      task:"inspect_board",project_id:id
    });
    assert.deepEqual(board.tools,["get_project_board_counts"]);
    const foreign=await invoke(capabilityCatalogTool,{project_id:id},"test-user-b");
    assert.deepEqual(foreign.categories,[]);
    assert.equal(foreign.catalogAvailable,false);
    claim={schemaVersion:"1.0.0",catalogRevision:"b".repeat(64),operations:["run_drc"]};
    const afterChange=await invoke(capabilityCatalogTool,{project_id:id});
    assert.deepEqual(afterChange.categories.map((c:{category:string})=>c.category),[
      "validation"
    ]);
    connected=false;
    const offline=await invoke(capabilityCatalogTool,{project_id:id});
    assert.equal(offline.connectorConnected,false);
    assert.ok(offline.categories.flatMap(
      (c:{tools:{state:string}[]})=>c.tools
    ).every((tool:{state:string})=>tool.state==="device_not_connected"));
    claim=null;connected=true;
    const legacy=await invoke(capabilityCatalogTool,{project_id:id});
    assert.equal(legacy.categories.flatMap((c:{tools:unknown[]})=>c.tools).length,5);
  }finally{
    await new Promise<void>(done=>proxy.close(()=>done()));
  }
});

test("native DRC browser consent POST reaches HTTP router with owner and CSRF checks",async()=>{
  const nativeCalls:string[]=[];
  const deviceId=mockProject.deviceId;
  const deviceManager={
    async list(owner:string){
      return owner==="owner-a"?[{
        id:deviceId,alias:"Test device",enabled:true,revoked:false,
        fingerprint:"a".repeat(64),createdAt:new Date()
      }]:[];
    },
    async listProjects(owner:string){
      return owner==="owner-a"?[{
        id,deviceId,alias:"Disposable PCB",enabled:true,maxMode:"readonly" as const
      }]:[];
    },
    async revokeDevice(){return false;}
  };
  const managed={
    enabledProjectIds:async()=>[id],
    pausedProjectIds:async()=>[],
    nativeOperationsByProject:async()=>[],
    setEnabled:async()=>true,
    setNativeOperation:async(owner:string,device:string,project:string,
      operation:string,enabled:boolean)=>{
      nativeCalls.push([owner,device,project,operation,String(enabled)].join(":"));
      return owner==="owner-a"&&device===deviceId&&project===id&&operation==="run_drc";
    },
    isEnabled:async()=>true
  };
  const mockIdentity={
    handler:async()=>new Response(null,{status:404}),
    $context:Promise.resolve({secret:"test-only-http-browser-csrf-secret-min-32"}),
    api:{getSession:async()=>({
      user:{id:"owner-a"},session:{id:"session-one"}
    })}
  };
  const app=createHttpServer(config,inventory,verify,{
    identity:mockIdentity as never,devices:deviceManager as never,
    managedRead:managed as never,managedNativeReadEnabled:true,
    pairingDevice:{} as never
  });
  await new Promise<void>(resolve=>app.listen(0,"127.0.0.1",resolve));
  const base="http://127.0.0.1:"+(app.address() as AddressInfo).port;
  try{
    const view=await fetch(base+"/projects");
    assert.equal(view.status,200);
    const html=await view.text();
    const form=/<form[^>]*action="\/devices\/projects\/native"[\s\S]*?name="csrf" value="([^"]+)"/.exec(html);
    assert.ok(form,"Owner must see actionable native consent form");
    const cookie=(view.headers.get("set-cookie")??"").split(";")[0];
    assert.ok(cookie,"Native consent requires a bound browser cookie");
    const submit=async(csrf:string,origin=config.publicOrigin)=>fetch(
      base+"/devices/projects/native",{
        method:"POST",redirect:"manual",
        headers:{
          Origin:origin,Cookie:cookie,
          "Content-Type":"application/x-www-form-urlencoded"
        },
        body:new URLSearchParams({
          device_id:deviceId,project_id:id,operation:"run_drc",enabled:"true",csrf
        })
      }
    );
    assert.equal((await submit(form[1]!,"https://untrusted.invalid")).status,403);
    assert.equal((await submit("invalid")).status,403);
    assert.deepEqual(nativeCalls,[],"Wrong-origin and forged-CSRF cannot grant DRC");
    const allowed=await submit(form[1]!);
    assert.equal(allowed.status,303,"Browser form must reach the owner native DRC action");
    assert.equal(allowed.headers.get("location"),"/projects?access=native-on");
    assert.deepEqual(nativeCalls,[
      ["owner-a",deviceId,id,"run_drc","true"].join(":")
    ]);
  }finally{
    await new Promise<void>(resolve=>app.close(()=>resolve()));
  }
});

test("Cloud appearance follows the computer first and changes only via a same-origin bounded preference form",async()=>{
  const landing=await fetch(endpoint+"/");
  assert.match(await landing.text(),/<html lang="en" data-theme="system">/);
  const form=(body:string,origin=config.publicOrigin,contentType="application/x-www-form-urlencoded")=>
    fetch(endpoint+"/appearance",{method:"POST",redirect:"manual",headers:{Origin:origin,"Content-Type":contentType},body});
  for(const theme of ["dark","light","system"]){
    const reply=await form("theme="+theme+"&return_to=%2F");
    assert.equal(reply.status,303);
    assert.equal(reply.headers.get("location"),"/");
    const cookie=reply.headers.get("set-cookie")??"";
    assert.ok(cookie.startsWith("kicad-appearance="+theme+";"));
    assert.match(cookie,/HttpOnly/);
    assert.match(cookie,/SameSite=Lax/);
    const page=await fetch(endpoint+"/",{headers:{Cookie:cookie.split(";")[0]}});
    assert.ok((await page.text()).includes('data-theme="'+theme+'"'));
  }
  const settings=await form("theme=light&return_to=%2Fsettings");
  assert.equal(settings.headers.get("location"),"/settings");
  for(const body of ["theme=invalid&return_to=%2F","theme=dark&theme=light&return_to=%2F",
    "theme=dark&return_to=https%3A%2F%2Fevil.example","theme=dark&return_to=%2F%2Fevil.example",
    "theme=dark&return_to=%2F&extra=1","theme=dark","x".repeat(130)]){
    const response=await form(body);
    assert.equal(response.status,400);
    assert.equal(response.headers.get("set-cookie"),null);
  }
  assert.equal((await form("theme=dark&return_to=%2F","https://foreign.example")).status,403);
  assert.equal((await form("theme=dark&return_to=%2F",config.publicOrigin,"text/plain")).status,415);
  assert.equal((await fetch(endpoint+"/appearance")).status,405);
  assert.equal((await fetch(endpoint+"/appearance",{method:"POST",body:new URLSearchParams({theme:"dark",return_to:"/"})})).status,403);
  for(const cookie of ["kicad-appearance=invalid","kicad-appearance=light; kicad-appearance=dark","other=light"]){
    assert.match(await (await fetch(endpoint+"/",{headers:{Cookie:cookie}})).text(),/data-theme="system"/);
  }
});
