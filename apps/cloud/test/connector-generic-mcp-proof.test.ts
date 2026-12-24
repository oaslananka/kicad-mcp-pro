import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {createGenericMcpWriteTicket} from "../src/connector-generic-mcp-proof.js";

const deviceId="11111111-1111-4111-8111-111111111111";
const projectId="22222222-2222-4222-8222-222222222222";
const sessionId="33333333-3333-4333-8333-333333333333";
const requestId="44444444-4444-4444-8444-444444444444";
const otherId="55555555-5555-4555-8555-555555555555";
const now=3000000000000;

const binding={
  deviceId,projectId,sessionId,sessionExpiresUnixMs:now+20_000,
  allowedOperations:["mcp_bridge"]
};
const argumentsJson=JSON.stringify({reference:"R2"});
const candidate={kind:"connector.mcp_tool_write",version:2,requestId,
  deviceId,projectId,sessionId,deadlineUnixMs:now+5000,
  toolName:"sch_add_symbol",argumentsJson};

test("a write ticket binds exact args, tool, owner project and device session",()=>{
  const ticket=createGenericMcpWriteTicket(candidate,binding,now);
  assert.ok(ticket);
  // Exactly the fields the local Connector accepts, and nothing else.
  assert.deepEqual(JSON.parse(ticket.toString("utf8")),{
    kind:"connector.mcp_tool_write",version:2,requestId,deviceId,projectId,
    sessionId,deadlineUnixMs:now+5000,toolName:"sch_add_symbol",
    argumentsSha256:createHash("sha256").update(argumentsJson).digest("hex")
  });
  assert.ok(ticket.length<=2048);
});

test("no ticket for a foreign binding, a blocked tool or a stale request",()=>{
  const refused=(changes:object,bound:Parameters<typeof createGenericMcpWriteTicket>[1]=binding)=>
    createGenericMcpWriteTicket({...candidate,...changes},bound,now);
  assert.equal(refused({sessionId:otherId}),null);
  assert.equal(refused({projectId:otherId}),null);
  assert.equal(refused({deviceId:otherId}),null);
  assert.equal(refused({requestId:"not-a-uuid"}),null);
  assert.equal(refused({version:1}),null);
  assert.equal(refused({toolName:"export_manufacturing_package"}),null);
  assert.equal(refused({toolName:"manufacturing_quality_gate"}),null);
  assert.equal(refused({toolName:"check_design_for_manufacture"}),null);
  assert.equal(refused({deadlineUnixMs:now}),null);
  assert.equal(refused({deadlineUnixMs:now+12_000}),null);
  assert.equal(refused({argumentsJson:"[]"}),null);
  assert.equal(refused({argumentsJson:JSON.stringify({text:"é".repeat(20_000)})}),null);
  assert.equal(refused({extra:true}),null);
  assert.equal(refused({},{...binding,allowedOperations:[]}),null);
  assert.equal(refused({},{...binding,sessionExpiresUnixMs:now+1000}),null);
});
