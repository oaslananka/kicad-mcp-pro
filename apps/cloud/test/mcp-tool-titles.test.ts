import test from "node:test";
import assert from "node:assert/strict";
import {createCloudMcpHandler} from "../src/mcp.js";
import type {Inventory} from "../src/store.js";
import type {Actor} from "../src/auth.js";

// Connector directories require a human-readable title and a read/write hint
// on every tool, in whichever configuration the deployment runs.
const inventory:Inventory={
  async listDevices(){return [];},
  async listProjects(){return [];},
  async getProject(){return null;},
  async isAccessTokenAllowed(){return true;}
};
const actor:Actor={
  sub:"user",clientId:"client",scopes:new Set(["projects:read","projects:write"]),
  issuedAt:Math.floor(Date.now()/1000)
};
const none=async()=>null;
const catalog=async()=>({tools:[],nextOffset:null});
const call=async()=>({isError:false});

type Listed={name:string;title?:string;description?:string;annotations?:{title?:string;readOnlyHint?:boolean;destructiveHint?:boolean}};

async function listTools(generic:boolean,directTools:boolean):Promise<Listed[]>{
  const handler=createCloudMcpHandler(
    inventory,actor,none,none,none,none,none,undefined,undefined,undefined,
    generic?catalog:undefined,generic?call:undefined,directTools);
  try{
    const response=await handler.fetch(new Request("http://localhost/mcp",{
      method:"POST",headers:{
        "Content-Type":"application/json","Accept":"application/json, text/event-stream",
        "MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/list"
      },
      body:JSON.stringify({jsonrpc:"2.0",id:1,method:"tools/list",params:{_meta:{
        "io.modelcontextprotocol/clientInfo":{name:"title-test",version:"1"},
        "io.modelcontextprotocol/protocolVersion":"2026-07-28",
        "io.modelcontextprotocol/clientCapabilities":{}
      }}})
    }));
    const body=await response.text();
    const data=body.split("\n").find(line=>line.startsWith("data: "));
    return JSON.parse(data?data.slice(6):body).result.tools as Listed[];
  }finally{await handler.close();}
}

for(const [mode,generic,directTools] of [
  ["named tools",true,true],["generic bridge",true,false],["read pilots only",false,false]
] as const){
  test(`every tool has a title and a safety hint (${mode})`,async()=>{
    const tools=await listTools(generic,directTools);
    assert.ok(tools.length>0);
    assert.deepEqual(tools.filter(tool=>!tool.title?.trim()).map(tool=>tool.name),[]);
    assert.deepEqual(tools.filter(tool=>typeof tool.annotations?.readOnlyHint!=="boolean"||
      typeof tool.annotations?.destructiveHint!=="boolean").map(tool=>tool.name),[]);
    assert.deepEqual(tools.filter(tool=>tool.annotations?.title!==tool.title).map(tool=>tool.name),[]);
    const titles=tools.map(tool=>tool.title);
    assert.equal(new Set(titles).size,titles.length,"titles must be distinct");
  });
}

// The Claude directory does not accept descriptions that direct the model or
// send it to other tools. A description says what its own tool does.
test("published descriptions name no other tool and give no orders",async()=>{
  const tools=await listTools(true,true);
  for(const tool of tools){
    const texts=JSON.stringify([tool.description,(tool as {inputSchema?:unknown}).inputSchema]);
    const others=tools.map(other=>other.name).filter(name=>name!==tool.name&&texts.includes(name));
    assert.deepEqual(others,[],tool.name);
    assert.doesNotMatch(texts,/\b(always|never|you must|you should|use it to|use this|call the|call again)\b/i,tool.name);
  }
});
