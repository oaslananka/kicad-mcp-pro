import assert from "node:assert/strict";
import {test} from "node:test";
import {clientNames} from "../src/client-names.js";
import {renderUsagePage} from "../src/usage-ui.js";

const gemini="https://accountlinking.google.com/clientidmetadata/fixture";
const claudeCode="https://claude.ai/oauth/claude-code-client-metadata";
const other="https://agent.example.test/client.json";
const registered=new Map([[gemini,"Google"],[claudeCode,"Claude Code"]]);
const identity={handler:async(request:Request)=>{
  const id=new URL(request.url).searchParams.get("client_id")??"";
  return registered.has(id)?Response.json({client_id:id,client_name:registered.get(id)}):new Response(null,{status:404});
}};

test("an app keeps its registered name, and Google's client is called Gemini",async()=>{
  const names=await clientNames(identity,"https://cloud.example.test",[gemini,claudeCode,other],"");
  assert.deepEqual([...names.values()],["Google Gemini","Claude Code","agent.example.test"]);
});

test("Activity names the apps like every other page",()=>{
  const at="2026-12-26T08:00:00.000Z";
  const html=renderUsagePage({names:new Map([[claudeCode,"Claude Code"]]),
    summary:{windowDays:30,totalCalls:1,byTool:[],byStatus:[],byDay:[],firstAt:at,lastAt:at,byClient:[{clientId:claudeCode,count:1}]},
    recent:[{id:1,at,clientId:claudeCode,tool:"run_drc",status:"success"}]});
  assert.equal(html.match(/>Claude Code</g)?.length,2,"in the totals and in the list");
});
