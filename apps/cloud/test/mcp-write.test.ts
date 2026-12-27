import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import type {AddressInfo} from "node:net";
import type {Server} from "node:http";
import {createHttpServer} from "../src/http.js";
import type {Config} from "../src/config.js";
import type {Inventory,Project} from "../src/store.js";
import type {Verifier,Actor} from "../src/auth.js";

const config:Config={
  port:0,host:"127.0.0.1",publicOrigin:"http://127.0.0.1",
  issuer:"https://issuer.example",jwksUrl:"https://issuer.example/keys",
  audience:"http://127.0.0.1/mcp",databaseUrl:"postgres://mock",
  allowedOrigins:[],managementClientId:"portal-client"
};
const projectId="22222222-2222-4222-8222-222222222222";
const deviceId="11111111-1111-4111-8111-111111111111";
const sessionId="33333333-3333-4333-8333-333333333333";
const connectionBinding="A".repeat(43);

test("remote editing sends one ticket per granted write and fails closed",async()=>{
  let maxMode:Project["maxMode"]="write";
  let policy=true,reservation=true,relayReplies=true,tokenValid=true;
  let revokeDuringRelay=false,reconnecting=false;
  const sent:Array<{toolName?:string;argumentsJson?:string;proof?:Record<string,unknown>}>=[];
  const stages:string[]=[];

  const project=():Project=>({id:projectId,deviceId,alias:"Mock Board",enabled:true,
    maxMode,available:false,reason:"cloud_read_not_enabled"});
  const inventory:Inventory={
    async listDevices(){return [];},
    async listProjects(sub,client){
      return sub==="user-a"&&client==="test-client"?[project()]:[];
    },
    async getProject(sub,client,id){
      return sub==="user-a"&&client==="test-client"&&id===projectId?project():null;
    },
    async isAccessTokenAllowed(){return tokenValid;}
  };
  const issuedAt=Math.floor(Date.now()/1000);
  const actors:Record<string,Actor>={
    "token-read":{sub:"user-a",clientId:"test-client",
      scopes:new Set(["projects:read"]),issuedAt},
    "token-write":{sub:"user-a",clientId:"test-client",
      scopes:new Set(["projects:read","projects:write"]),issuedAt}
  };
  const verify:Verifier=async token=>{
    if(!(token in actors))throw Error("invalid_token");
    return actors[token]!;
  };
  const relay={
    prepareOwnerSummary:()=>null,requestSummary:async()=>null,
    isDeviceConnected:()=>true,
    getTrustedContext:()=>({deviceId,sessionId,connectionBinding}),
    async requestMcp(_oauth:unknown,_device:string,projId:string,request:{
      requestId:string;method:string;toolName?:string;argumentsJson?:string;
      proof?:Record<string,unknown>;onNotSent?:()=>void;
    }){
      const reply={kind:"connector.mcp_result" as const,version:1 as const,
        requestId:request.requestId,projectId:projId,ok:true};
      if(request.method==="catalog")return {...reply,method:"catalog" as const,
        tools:[{name:"pcb_move_footprint",description:"Move one footprint",
          inputSchema:{type:"object"},accessMode:"write" as const}],nextOffset:null};
      if(reconnecting){request.onNotSent?.();return null;}
      sent.push({toolName:request.toolName,argumentsJson:request.argumentsJson,
        proof:request.proof});
      if(revokeDuringRelay)policy=false;
      if(!relayReplies)return null;
      return {...reply,method:"call" as const,
        result:{isError:false,content:[{type:"text",text:"moved"}]}};
    }
  };
  const writePreflight={
    checkCurrentPolicy:async()=>policy,
    checkPolicyAfterWrite:async()=>policy,
    reserveAuthorizedWrite:async()=>reservation
  } as never;
  const summaryRelay=()=>relay as never;
  const complete={summaryRelay,mcpGenericBridgeEnabled:true,
    mcpProjectWriteEnabled:true,writePreflight,
    onWriteBlocked:(stage:string)=>{stages.push(stage);}};

  const servers={
    enabled:createHttpServer(config,inventory,verify,complete),
    switchedOff:createHttpServer(config,inventory,verify,
      {...complete,mcpProjectWriteEnabled:false}),
    noPolicy:createHttpServer(config,inventory,verify,
      {summaryRelay,mcpGenericBridgeEnabled:true,mcpProjectWriteEnabled:true}),
    noLocalRelay:createHttpServer(config,inventory,verify,
      {...complete,summaryRelay:()=>({...relay,requestMcp:undefined}) as never}),
    withoutGateway:createHttpServer(config,inventory,verify,
      {summaryRelay,mcpProjectWriteEnabled:true,writePreflight})
  };
  const origin=(server:Server)=>"http://127.0.0.1:"+(server.address() as AddressInfo).port;
  const invoke=async({server,token,method,params={},name}:{server:Server;token:string;
    method:string;params?:Record<string,unknown>;name?:string})=>{
    // Not user input: this calls the loopback server that the test itself started.
    // nosemgrep: rules_lgpl_javascript_ssrf_rule-node-ssrf, Semgrep_rules_lgpl_javascript_ssrf_rule-node-ssrf
    const response=await fetch(origin(server)+"/mcp",{method:"POST",headers:{
      Authorization:"Bearer "+token,"Content-Type":"application/json",
      Accept:"application/json, text/event-stream",
      "MCP-Protocol-Version":"2026-07-28","Mcp-Method":method,
      ...(name?{"Mcp-Name":name}:{})
    },body:JSON.stringify({jsonrpc:"2.0",id:1,method,params:{...params,_meta:{
      "io.modelcontextprotocol/clientInfo":{name:"test-client",version:"1.0.0"},
      "io.modelcontextprotocol/protocolVersion":"2026-07-28",
      "io.modelcontextprotocol/clientCapabilities":{}
    }}})});
    const body=await response.text();
    const line=body.split("\n").find(entry=>entry.startsWith("data: "));
    return {status:response.status,data:JSON.parse(line?line.slice(6):body)};
  };
  const move={project_id:projectId,tool_name:"pcb_move_footprint",
    arguments:{reference:"R1",x_mm:10,y_mm:20}};
  const write=(server:Server=servers.enabled,token="token-write")=>
    invoke({server,token,method:"tools/call",
      params:{name:"local_mcp_write",arguments:move},name:"local_mcp_write"});

  try{
    for(const server of Object.values(servers))
      await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));

    // Discovery offers the write scope only with the operator switch, the
    // database policy and a Connector relay that can carry the call.
    for(const [name,ready] of Object.entries({enabled:true,withoutGateway:true,
      switchedOff:false,noPolicy:false,noLocalRelay:false})){
      const server=servers[name as keyof typeof servers];
      const health=await (await fetch(origin(server)+"/health")).json() as
        {nativeWriteReady:boolean};
      assert.equal(health.nativeWriteReady,ready,name);
      const metadata=await (await fetch(origin(server)+"/.well-known/oauth-protected-resource")).json() as {scopes_supported:string[]};
      assert.deepEqual(metadata.scopes_supported,
        ready?["projects:read","projects:write"]:["projects:read"],name);
      // Clients take the 401 scope as authoritative, so a challenge that names
      // only read leaves Edit unavailable on the consent screen.
      const anonymous=await fetch(origin(server)+"/mcp",{method:"POST",body:"{}"});
      assert.equal(anonymous.status,401,name);
      assert.match(anonymous.headers.get("www-authenticate")??"",
        ready?/scope="projects:read projects:write"/:/scope="projects:read"/,name);
    }
    // The single-purpose footprint tool is gone; edits use the local catalog.
    for(const server of [servers.enabled,servers.withoutGateway]){
      const listed=await invoke({server,token:"token-write",method:"tools/list"});
      assert.ok(!listed.data.result.tools.some((tool:{name:string})=>
        tool.name==="pcb_move_footprint"));
    }

    const done=await write();
    assert.notEqual(done.data.result.isError,true);
    assert.equal(done.data.result.structuredContent.success,true);
    assert.equal(sent.length,1);
    const ticket=sent[0]!.proof!;
    assert.deepEqual(ticket,{kind:"connector.mcp_tool_write",version:2,
      requestId:ticket.requestId,deviceId,projectId,sessionId,
      deadlineUnixMs:ticket.deadlineUnixMs,toolName:"pcb_move_footprint",
      argumentsSha256:createHash("sha256").update(sent[0]!.argumentsJson!).digest("hex")});

    // None of these may reach the local Connector.
    // The review card shows the access this app really has, not the saved mode alone.
    for(const [token,access] of [["token-write","edit"],["token-read","read"]] as const){
      const listed=await invoke({token,server:servers.enabled,method:"tools/call",
        params:{name:"list_projects",arguments:{}},name:"list_projects"});
      assert.equal(listed.data.result.structuredContent.projects[0].access,access,token);
    }
    const readToken=await write(servers.enabled,"token-read");
    assert.equal(readToken.data.result.structuredContent.reason,
      "insufficient_scope_write_required");
    maxMode="readonly";
    assert.equal((await write()).data.result.structuredContent.reason,
      "project_edit_permission_required");
    maxMode="write";
    for(const server of [servers.switchedOff,servers.noPolicy]){
      assert.equal((await write(server)).data.result.isError,true);
    }
    assert.deepEqual(stages,[]);
    policy=false;
    assert.equal((await write()).data.result.isError,true);
    assert.equal(stages.at(-1),"policy_denied");
    policy=true;reservation=false;
    assert.equal((await write()).data.result.isError,true);
    assert.equal(stages.at(-1),"reservation_denied");
    reservation=true;
    assert.equal(sent.length,1);

    // After dispatch an unconfirmed result is never reported as success.
    relayReplies=false;
    const silent=await write();
    assert.equal(silent.data.result.isError,true);
    assert.equal(silent.data.result.structuredContent.outcomeUnknown,true);
    assert.equal(silent.data.result.structuredContent.retrySafe,false);
    assert.equal(stages.at(-1),"transport_no_result");
    // A call that never left the server cannot have changed anything.
    reconnecting=true;
    const unsent=await write();
    assert.equal(unsent.data.result.isError,true);
    assert.equal(unsent.data.result.structuredContent.reason,"device_not_connected");
    assert.equal(unsent.data.result.structuredContent.retrySafe,true);
    assert.equal(unsent.data.result.structuredContent.outcomeUnknown,undefined);
    assert.equal(stages.at(-1),"connector_not_ready");
    assert.equal(sent.length,2);
    reconnecting=false;
    relayReplies=true;revokeDuringRelay=true;
    const revoked=await write();
    assert.equal(revoked.data.result.isError,true);
    assert.equal(revoked.data.result.structuredContent.outcomeUnknown,true);
    assert.equal(stages.at(-1),"postgrant_revoked");
    revokeDuringRelay=false;policy=true;
    assert.equal(sent.length,3);

    tokenValid=false;
    assert.equal((await write()).status,401);
    assert.equal(sent.length,3);
  }finally{
    for(const server of Object.values(servers))
      if(server.listening)await new Promise<void>(resolve=>server.close(()=>resolve()));
  }
});
