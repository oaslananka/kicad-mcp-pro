import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import type {AddressInfo} from "node:net";
import {test} from "node:test";
import {createHttpServer} from "../src/http.js";
import type {BrowserIdentity} from "../src/browser.js";
import type {DeviceManagementPort} from "../src/devices.js";
import type {Config} from "../src/config.js";
import type {Inventory} from "../src/store.js";
import {cliReturnCookie} from "../src/owner-cli-return.js";
import {browserResponse} from "../src/browser.js";

const deviceId=randomUUID(),projectId=randomUUID();
const device={id:deviceId,alias:"Studio PC",enabled:true,revoked:false,
  fingerprint:"fixture",createdAt:new Date(),csrf:"fixture",
  connectionState:"connected" as const};
const project={id:projectId,deviceId,alias:"Motor controller",enabled:true,
  managedEnabled:true};

test("production projects route renders only the signed-in owner's inventory and denies unsigned navigation",async()=>{
  const origin="http://127.0.0.1",owner="project-owner";
  const config:Config={host:"127.0.0.1",port:0,publicOrigin:origin,
    issuer:"https://issuer.test",jwksUrl:"https://issuer.test/jwks",
    audience:origin+"/mcp",databaseUrl:"unused",allowedOrigins:[],managementClientId:"manager"};
  const identity={handler:async()=>new Response(null,{status:404}),
    $context:Promise.resolve({secret:"project-workspace-isolated-session-secret"}),
    api:{getSession:async({headers}:{headers:Headers})=>headers.get("cookie")?.includes("fixture-owner=1")?
      {session:{id:"fixture-session"},user:{id:owner,email:"owner@example.test"}}:null}
  } as unknown as BrowserIdentity;
  const devices:DeviceManagementPort={
    list:async user=>{assert.equal(user,owner);return [device];},
    listProjects:async user=>{assert.equal(user,owner);return [project];},
    revokeDevice:async()=>false
  };
  const inventory={isAccessTokenAllowed:async()=>false,listDevices:async()=>[],
    listProjects:async()=>[],getProject:async()=>null} as Inventory;
  const server=createHttpServer(config,inventory,async()=>{throw Error("unused");},
    {identity,devices,pairingDevice:{} as never});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  const base="http://127.0.0.1:"+(server.address() as AddressInfo).port;
  try{
    const denied=await fetch(base+"/projects",{redirect:"manual"});
    assert.equal(denied.status,303);
    assert.equal(denied.headers.get("location"),"/sign-in");
    const response=await fetch(base+"/projects",{headers:{Cookie:"fixture-owner=1"}});
    assert.equal(response.status,200);
    assert.match(response.headers.get("cache-control")??"",/\bno-store\b/);
    assert.match(response.headers.get("set-cookie")??"",/HttpOnly; SameSite=Strict/);
    const html=await response.text();
    assert.match(html,/<title>Projects/);
    assert.match(html,/Motor controller/);
    assert.match(html,/Studio PC/);
    assert.match(html,/class="sidebar-account" title="owner@example\.test"/);
    assert.match(html,/Status unknown/);
    assert.match(html,/pairing-login-continuation\.js/);
    const requestId="r".repeat(43);
    const cli=await fetch(base+"/projects",{redirect:"manual",headers:{
      Cookie:"fixture-owner=1; "+cliReturnCookie(origin,requestId,600).split(";")[0]}});
    assert.equal(cli.status,303);
    assert.equal(cli.headers.get("location"),"/api/owner/cli/approve?request_id="+requestId);
    assert.match(cli.headers.get("set-cookie")??"",/Max-Age=0/);
  }finally{
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
});

test("social sign-in lands on the projects",async()=>{
  const origin="https://cloud.example.test";
  let callback="";
  const identity={handler:async(request:Request)=>{
    callback=(await request.json() as {callbackURL:string}).callbackURL;
    return Response.json({url:"https://github.com/login/oauth/authorize"});
  }} as BrowserIdentity;
  const response=await browserResponse(new Request(origin+"/auth/start/github",{
    method:"POST",headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded"},
    body:"oauth_query="}),identity,origin);
  assert.equal(response?.status,303);
  assert.equal(callback,origin+"/projects");
});
