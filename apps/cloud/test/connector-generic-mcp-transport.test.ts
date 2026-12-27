import assert from "node:assert/strict";
import test from "node:test";
import {createServer} from "node:http";
import type {AddressInfo} from "node:net";
import {randomUUID} from "node:crypto";
import {WebSocket} from "ws";
import {attachConnectorWebSocket,mcpRequestBudget,mcpSessionNeededMs,mcpTimeoutDisposition}
  from "../src/connector-ws.js";

const deviceId="11111111-1111-4111-8111-111111111111";
const projectId="22222222-2222-4222-8222-222222222222";
const owner="owner-one";

function message(ws:WebSocket):Promise<any>{
  return new Promise((resolve,reject)=>{
    const t=setTimeout(()=>{reject(new Error("socket_response_timeout"));},6_000);
    ws.once("message",data=>{
      clearTimeout(t);
      try{resolve(JSON.parse(data.toString()));}catch(e){reject(e);}
    });
  });
}
async function send(ws:WebSocket,body:object){
  const next=message(ws);
  ws.send(JSON.stringify(body));
  return next;
}
test("generic MCP discovery tolerates cold local startup and leaves signed writes time to finish",()=>{
  assert.deepEqual(mcpRequestBudget({method:"catalog"}),{
    timeoutMs:30_000,minSessionRemainingMs:31_000
  });
  assert.deepEqual(mcpRequestBudget({method:"catalog",proof:{}}),{
    timeoutMs:11_000,minSessionRemainingMs:12_000
  });
  assert.deepEqual(mcpRequestBudget({method:"call"}),{
    timeoutMs:30_000,minSessionRemainingMs:31_000
  });
  for(const toolName of ["run_drc","run_erc","validate_design","project_quality_gate",
    "project_get_next_action","get_courtyard_violations","get_unconnected_nets",
    "sch_check_power_flags"]){
    assert.deepEqual(mcpRequestBudget({method:"call",toolName}),{
      timeoutMs:75_000,minSessionRemainingMs:76_000
    },toolName);
  }
  assert.deepEqual(mcpRequestBudget({
    method:"call",toolName:"sch_add_symbol",proof:{kind:"signed"}
  }),{
    timeoutMs:30_000,minSessionRemainingMs:31_000
  });
  for(const toolName of ["pcb_sync_from_schematic","route_apply_candidate",
    "pcb_refill_zones","pcb_add_copper_file"]){
    assert.deepEqual(mcpRequestBudget({
      method:"call",toolName,proof:{kind:"signed"}
    }),{
      timeoutMs:75_000,minSessionRemainingMs:76_000
    },toolName);
  }
  assert.deepEqual(mcpRequestBudget({
    method:"call",toolName:"pcb_apply_edit_group",proof:{kind:"signed"}
  }),{
    timeoutMs:30_000,minSessionRemainingMs:31_000
  });
});

test("a lookup leaves enough session time for the call that follows it",()=>{
  assert.equal(mcpSessionNeededMs({method:"catalog",toolName:"pcb_move_footprint"}),46_000);
  for(const toolName of ["run_drc","pcb_sync_from_schematic"])
    assert.equal(mcpSessionNeededMs({method:"catalog",toolName}),91_000,toolName);
  // Without a named tool no call follows, and a call needs only its own time.
  assert.equal(mcpSessionNeededMs({method:"catalog"}),31_000);
  assert.equal(mcpSessionNeededMs({method:"call",toolName:"run_drc"}),76_000);
});

test("only already-authorized read-only MCP timeouts may reconnect",()=>{
  assert.deepEqual(mcpTimeoutDisposition({method:"catalog"}),
    {code:1013,reason:"read_timeout"});
  assert.deepEqual(mcpTimeoutDisposition({method:"call"}),
    {code:1013,reason:"read_timeout"});
  assert.deepEqual(mcpTimeoutDisposition({method:"call",proof:{kind:"signed"}}),
    {code:1008,reason:"policy"});
  assert.deepEqual(mcpTimeoutDisposition({method:"call",proof:{}}),
    {code:1008,reason:"policy"});
});

test("signed owner WS acknowledges cold-start catalog and slow read calls",
{timeout:45_000},async()=>{
  const server=createServer((_request,response)=>{response.writeHead(404);response.end();});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  const port=(server.address() as AddressInfo).port;
  const challengeId=randomUUID(),nonce=randomUUID();
  const sessionId=randomUUID(),sessionChallenge=randomUUID();
  const attached=attachConnectorWebSocket(server,{
    publicOrigin:"http://127.0.0.1:"+port,
    sourceOf:()=>"127.0.0.1",
    proofs:{
      issue:async (_owner:string,id:string)=>({kind:"issued" as const,
        challengeId,deviceId:id,nonce,expiresAtMs:Date.now()+30_000}),
      verify:async (_owner:string,id:string)=>({kind:"verified" as const,deviceId:id}),
      cancel:async()=>undefined
    } as never,
    connections:{
      begin:async()=>({kind:"issued" as const,sessionId,deviceId,
        challengeId:sessionChallenge,nonce,binding:"A".repeat(43),
        expiresAtMs:Date.now()+30_000}),
      activate:async()=>true,
      disconnect:async()=>undefined,
      authorizeOutgoingSummary:async()=>true
    } as never,
    // Managed sessions allow serial catalog and tool calls on one signed WS.
    managedGrant:{isEnabled:async()=>true} as never
  });
  let ws:WebSocket|undefined;
  try{
    ws=new WebSocket("ws://127.0.0.1:"+port+"/api/v1/connector/ws",
      {perMessageDeflate:false});
    await new Promise<void>((resolve,reject)=>{
      ws!.once("open",resolve);ws!.once("error",reject);
    });
    const hello=await send(ws,{kind:"device.hello",version:1,
      ownerSub:owner,deviceId,mcpBridge:1,
      catalog:{schemaVersion:"1.0.0",catalogRevision:"a".repeat(64),
        operations:["mcp_bridge"]}});
    assert.equal(hello.kind,"device.challenge");
    const proof=await send(ws,{kind:"device.proof",version:1,
      signature:"A".repeat(86)});
    assert.equal(proof.kind,"connector.session_challenge");
    const ready=await send(ws,{kind:"connector.session_proof",version:1,
      signature:"A".repeat(86)});
    assert.equal(ready.kind,"connector.ready");
    assert.equal(attached.isDeviceConnected(owner,deviceId),true);
    const oauth={ownerSub:owner,clientId:"client",
      accessTokenIssuedAtSeconds:Math.floor(Date.now()/1000)};
    const requestId=randomUUID();
    const called=attached.requestMcp(oauth,deviceId,projectId,
      {requestId,method:"catalog",offset:0,toolName:"kicad_get_version"});
    const wire=await message(ws);
    assert.equal(wire.kind,"connector.mcp_request");
    assert.equal(wire.request.projectId,projectId);
    assert.equal(wire.request.method,"catalog");
    assert.equal(wire.request.toolName,"kicad_get_version");
    assert.equal(wire.sequence,1);
    // A live KiCad Windows worker took ~17s to start and activate the project.
    // The previous 11s catalog watchdog closed an otherwise valid session.
    await new Promise<void>(resolve=>setTimeout(resolve,18_000));
    const ack=await send(ws,{kind:"connector.mcp_result",version:1,
      sequence:wire.sequence,
      result:{kind:"connector.mcp_result",version:1,
        requestId,projectId,method:"catalog",ok:true,tools:[{
          name:"kicad_get_version",description:"Read installed tool",
          inputSchema:{type:"object",properties:{}},accessMode:"readonly"
        }],nextOffset:null}});
    assert.equal(ack.kind,"connector.mcp_ack");
    assert.equal(ack.requestId,requestId);
    const result=await called;
    assert.equal(result?.tools?.[0]?.name,"kicad_get_version");
    assert.equal(result?.nextOffset,null);
    // The local KiCad worker may start a native CLI DRC after its own startup.
    // A valid read completion after the original 11s deadline must not drop
    // the owner's already-authenticated Connector session.
    const slowId=randomUUID();
    const slowCall=attached.requestMcp(oauth,deviceId,projectId,{
      requestId:slowId,method:"call",toolName:"run_drc",argumentsJson:"{}"
    });
    const slowWire=await message(ws);
    assert.equal(slowWire.sequence,2);
    assert.equal(slowWire.request.method,"call");
    await new Promise<void>(resolve=>setTimeout(resolve,12_000));
    const slowAck=await send(ws,{kind:"connector.mcp_result",version:1,
      sequence:slowWire.sequence,
      result:{kind:"connector.mcp_result",version:1,
        requestId:slowId,projectId,method:"call",ok:true,
        result:{isError:false,content:[{type:"text",text:"DRC report"}]}}});
    assert.equal(slowAck.kind,"connector.mcp_ack");
    assert.equal(slowAck.requestId,slowId);
    assert.equal((await slowCall)?.ok,true);
    assert.equal(attached.isDeviceConnected(owner,deviceId),true);
  }finally{
    ws?.terminate();
    await attached.close();
    await new Promise<void>(resolve=>server.close(()=>resolve()));
  }
});

test("read-only MCP timeout keeps the signed Connector recoverable with fresh proof",
{timeout:45_000},async()=>{
  const server=createServer((_request,response)=>{response.writeHead(404);response.end();});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  const port=(server.address() as AddressInfo).port;
  let signedBegins=0;
  const relay=attachConnectorWebSocket(server,{
    publicOrigin:"http://127.0.0.1:"+port,sourceOf:()=>"127.0.0.1",
    proofs:{
      issue:async()=>({kind:"issued" as const,challengeId:randomUUID(),
        deviceId,nonce:randomUUID(),expiresAtMs:Date.now()+30_000}),
      verify:async()=>({kind:"verified" as const,deviceId}),
      cancel:async()=>undefined
    } as never,
    connections:{
      begin:async()=>{signedBegins++;return {kind:"issued" as const,
        sessionId:randomUUID(),deviceId,challengeId:randomUUID(),
        nonce:randomUUID(),binding:"A".repeat(43),expiresAtMs:Date.now()+30_000};},
      activate:async()=>true,disconnect:async()=>undefined,
      authorizeOutgoingSummary:async()=>true
    } as never,managedGrant:{isEnabled:async()=>true} as never
  });
  const sockets:WebSocket[]=[];
  async function signIn():Promise<WebSocket>{
    const ws=new WebSocket("ws://127.0.0.1:"+port+"/api/v1/connector/ws",
      {perMessageDeflate:false});
    sockets.push(ws);
    await new Promise<void>((resolve,reject)=>{
      ws.once("open",resolve);ws.once("error",reject);
    });
    assert.equal((await send(ws,{kind:"device.hello",version:1,
      ownerSub:owner,deviceId,mcpBridge:1,
      catalog:{schemaVersion:"1.0.0",catalogRevision:"a".repeat(64),
        operations:["mcp_bridge"]}})).kind,"device.challenge");
    assert.equal((await send(ws,{kind:"device.proof",version:1,
      signature:"A".repeat(86)})).kind,"connector.session_challenge");
    assert.equal((await send(ws,{kind:"connector.session_proof",version:1,
      signature:"A".repeat(86)})).kind,"connector.ready");
    assert.equal(relay.isDeviceConnected(owner,deviceId),true);
    return ws;
  }
  const oauth={ownerSub:owner,clientId:"client",
    accessTokenIssuedAtSeconds:Math.floor(Date.now()/1000)};
  try{
    const ws=await signIn();
    const closed=new Promise<number>(resolve=>ws.once("close",code=>resolve(code)));
    const slow=relay.requestMcp(oauth,deviceId,projectId,{
      requestId:randomUUID(),method:"catalog",offset:0,toolName:"kicad_get_version"
    });
    const wire=await message(ws);
    assert.equal(wire.request.method,"catalog");
    // The owner-native operation stalls. No result and no speculative retry.
    assert.equal(await slow,null);
    assert.equal(await closed,1013,"trusted READ timeout is retryable, not an owner reapproval");
    assert.equal(relay.isDeviceConnected(owner,deviceId),false);
    assert.equal(signedBegins,1,"no silent replay or reauthentication by the Cloud");
    // A new signed connection can independently reauthenticate and serve
    // a fresh request; no response from the expired socket is reused.
    const renewed=await signIn();
    assert.equal(signedBegins,2);
    const id=randomUUID();
    const call=relay.requestMcp(oauth,deviceId,projectId,{
      requestId:id,method:"catalog",offset:0,toolName:"kicad_get_version"
    });
    const next=await message(renewed);
    const ack=await send(renewed,{kind:"connector.mcp_result",version:1,
      sequence:next.sequence,
      result:{kind:"connector.mcp_result",version:1,
        requestId:id,projectId,method:"catalog",ok:true,
        tools:[{name:"kicad_get_version",description:"version",
          inputSchema:{type:"object",properties:{}},accessMode:"readonly"}],
        nextOffset:null}});
    assert.equal(ack.kind,"connector.mcp_ack");
    assert.equal((await call)?.tools?.[0]?.name,"kicad_get_version");

    // 80 seconds are left: enough for a short call, not for a design rule check.
    const now=performance.now.bind(performance);
    const lateBy=now()+220_000;
    performance.now=()=>now()+220_000;
    try{
      assert.ok(performance.now()>=lateBy);
      let notSent=0;
      const expired=new Promise<number>(resolve=>renewed.once("close",code=>resolve(code)));
      const long={requestId:randomUUID(),toolName:"run_drc",argumentsJson:"{}",
        onNotSent:()=>{notSent++;}};
      assert.equal(await relay.requestMcp(oauth,deviceId,projectId,
        {...long,method:"catalog",offset:0}),null);
      assert.equal(notSent,1,"the caller learns that nothing was sent");
      assert.equal(await expired,1000,"the Connector renews an expired session at once");
      assert.equal(relay.isDeviceConnected(owner,deviceId),false);
      assert.equal(await relay.requestMcp(oauth,deviceId,projectId,
        {...long,method:"call"}),null);
      assert.equal(notSent,2);
    }finally{performance.now=now;}
  }finally{
    sockets.forEach(ws=>ws.terminate());
    await relay.close();
    await new Promise<void>(resolve=>server.close(()=>resolve()));
  }
});
