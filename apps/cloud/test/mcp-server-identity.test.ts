import test from "node:test";
import assert from "node:assert/strict";
import {createCloudMcpHandler} from "../src/mcp.js";
import type {Inventory} from "../src/store.js";
import type {Actor} from "../src/auth.js";

const inventory:Inventory={async listDevices(){return [];},async listProjects(){return [];},
  async getProject(){return null;},async isAccessTokenAllowed(){return true;}};
const actor:Actor={sub:"user",clientId:"client",scopes:new Set(["projects:read"]),
  issuedAt:Math.floor(Date.now()/1000)};

test("apps are told the product name and icon, not only the package id",async()=>{
  const handler=createCloudMcpHandler(inventory,actor,undefined,undefined,undefined,undefined,
    undefined,undefined,undefined,"https://cloud.example.test/.well-known/oauth-protected-resource");
  try{
    const response=await handler.fetch(new Request("http://localhost/mcp",{method:"POST",
      headers:{"Content-Type":"application/json",Accept:"application/json, text/event-stream"},
      body:JSON.stringify({jsonrpc:"2.0",id:1,method:"initialize",params:{
        protocolVersion:"2025-11-25",capabilities:{},clientInfo:{name:"t",version:"1"}}})}));
    const body=await response.text();
    const line=body.split("\n").find(l=>l.startsWith("data: "));
    const info=JSON.parse(line?line.slice(6):body).result.serverInfo;
    assert.equal(info.name,"kicad-mcp-pro-cloud");
    assert.equal(info.title,"KiCad MCP Pro");
    assert.equal(info.websiteUrl,"https://cloud.example.test");
    assert.deepEqual(info.icons,[{src:"https://cloud.example.test/assets/icon-192.png",
      mimeType:"image/png",sizes:["192x192"]}]);
  }finally{await handler.close();}
});
