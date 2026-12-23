import assert from "node:assert/strict";
import {test} from "node:test";
import {parseOwnerAllowlist} from "../src/owner-allowlist.js";
import {isCloudServiceOwner} from "../src/owner-admin.js";
import {renderAdminPage} from "../src/owner-admin-ui.js";
import {browserResponse,type BrowserIdentity} from "../src/browser.js";
import {adminNavContext} from "../src/appearance.js";
import {renderSettings} from "../src/browser-ui.js";
import {createHttpServer} from "../src/http.js";
import type {Config} from "../src/config.js";
import type {Inventory} from "../src/store.js";
import type {AddressInfo} from "node:net";

const origin="https://cloud.example";
const allowlist=parseOwnerAllowlist("owner@example.com");

test("service owner requires a configured allowlist and a verified listed mailbox",()=>{
  assert.equal(isCloudServiceOwner(undefined,"owner@example.com",true),false);
  assert.equal(isCloudServiceOwner(allowlist,"owner@example.com",true),true);
  assert.equal(isCloudServiceOwner(allowlist,"OWNER@example.com",true),true);
  assert.equal(isCloudServiceOwner(allowlist,"owner@example.com",false),false);
  assert.equal(isCloudServiceOwner(allowlist,"other@example.com",true),false);
});

test("admin page lists registered accounts without tokens or secrets",()=>{
  const html=renderAdminPage({
    userEmail:"owner@example.com",
    query:"",
    overview:{users:2,verifiedUsers:1,sessions:3},
    users:[
      {id:"u1",name:"Owner",email:"owner@example.com",emailVerified:true,createdAt:"2026-12-01T00:00:00.000Z",lastSignIn:"2026-12-20T10:00:00.000Z"},
      {id:"u2",name:"<script>x</script>",email:"other@example.com",emailVerified:false,createdAt:"2026-12-02T00:00:00.000Z",lastSignIn:null}
    ]
  });
  assert.match(html,/Registered accounts/);
  assert.match(html,/owner@example.com/);
  assert.match(html,/other@example.com/);
  assert.match(html,/href="\/admin"/);
  assert.match(html,/SERVICE OWNER/);
  assert.match(html,/Last sign-in/);
  assert.match(html,/Visible only to the service owner/);
  assert.doesNotMatch(html,/<script>x<\/script>/);
  assert.doesNotMatch(html,/accessToken|refreshToken|BETTER_AUTH|clientSecret/i);
});

test("admin route is hidden from anonymous visitors and non-owner sessions",async()=>{
  const anonymous=await browserResponse(new Request(origin+"/admin"),{
    handler:async()=>new Response("unused"),
    api:{getSession:async()=>null}
  } as unknown as BrowserIdentity,origin);
  assert.equal(anonymous?.status,303);
  assert.equal(anonymous?.headers.get("location"),"/sign-in");

  const stranger=await browserResponse(new Request(origin+"/admin"),{
    handler:async()=>new Response("unused"),
    api:{getSession:async()=>({user:{id:"u2",email:"other@example.com",emailVerified:true,name:"Other"}})}
  } as unknown as BrowserIdentity,origin,undefined,undefined,undefined,{
    admin:{
      allowlist,
      store:{
        overview:async()=>({users:1,verifiedUsers:1,sessions:1}),
        listUsers:async()=>[],
        account:async()=>({email:"other@example.com",emailVerified:true})
      }
    }
  });
  assert.equal(stranger?.status,404);

  const owner=await browserResponse(new Request(origin+"/admin"),{
    handler:async()=>new Response("unused"),
    api:{getSession:async()=>({user:{id:"u1",email:"owner@example.com",emailVerified:true,name:"Owner"}})}
  } as unknown as BrowserIdentity,origin,undefined,undefined,undefined,{
    admin:{
      allowlist,
      store:{
        overview:async()=>({users:1,verifiedUsers:1,sessions:1}),
        listUsers:async()=>[{id:"u1",name:"Owner",email:"owner@example.com",emailVerified:true,createdAt:"2026-12-01T00:00:00.000Z",lastSignIn:"2026-12-20T10:00:00.000Z"}],
        account:async()=>({email:"owner@example.com",emailVerified:true})
      }
    }
  });
  assert.equal(owner?.status,200);
  assert.match(await owner!.text(),/owner@example.com/);
});

test("workspace settings shows the Admin link only for the service owner",()=>{
  const hidden=renderSettings("owner@example.com");
  assert.doesNotMatch(hidden,/href="\/admin"/);
  const visible=adminNavContext.run(true,()=>renderSettings("owner@example.com"));
  assert.match(visible,/href="\/admin"/);
  assert.match(visible,/SERVICE OWNER/);
});

test("signed-in workspace pages show Admin only for the verified service owner",async()=>{
  const config:Config={
    host:"127.0.0.1",port:0,publicOrigin:"http://127.0.0.1",
    issuer:"https://issuer.example",jwksUrl:"https://issuer.example/keys",
    audience:"http://127.0.0.1/mcp",databaseUrl:"unused",allowedOrigins:[],
    managementClientId:"management"
  };
  const inventory={
    listDevices:async()=>[],listProjects:async()=>[],
    getProject:async()=>null,isAccessTokenAllowed:async()=>false
  } as Inventory;
  const identity=(email:string,verified:boolean)=>({
    handler:async()=>new Response(null,{status:404}),
    api:{getSession:async()=>({user:{id:email,email,emailVerified:verified,name:email}})}
  }) as unknown as BrowserIdentity;
  const store={
    overview:async()=>({users:1,verifiedUsers:1,sessions:1}),
    listUsers:async()=>[],
    account:async(id:string)=>({email:id,emailVerified:id==="owner@example.com"})
  };
  const serve=async(email:string,verified:boolean)=>{
    const server=createHttpServer(config,inventory,async()=>{throw Error("unused");},{
      identity:identity(email,verified),
      ownerAdmin:{allowlist,store}
    });
    await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
    try{
      const port=(server.address() as AddressInfo).port;
      const response=await fetch("http://127.0.0.1:"+port+"/settings",{headers:{Cookie:"session=fixture"}});
      return {status:response.status,html:await response.text()};
    }finally{
      await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
    }
  };
  const owner=await serve("owner@example.com",true);
  assert.equal(owner.status,200);
  assert.match(owner.html,/href="\/admin"/);
  const stranger=await serve("other@example.com",true);
  assert.equal(stranger.status,200);
  assert.doesNotMatch(stranger.html,/href="\/admin"/);
});
