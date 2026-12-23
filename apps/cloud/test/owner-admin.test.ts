import assert from "node:assert/strict";
import {test} from "node:test";
import {parseOwnerAllowlist} from "../src/owner-allowlist.js";
import {isCloudServiceOwner,type OwnerAdminServices,type OwnerAdminUser} from "../src/owner-admin.js";
import {renderAdminPage} from "../src/owner-admin-ui.js";
import {browserResponse,type BrowserIdentity} from "../src/browser.js";
import {adminNavContext} from "../src/appearance.js";
import {renderSettings} from "../src/browser-ui.js";

const origin="https://cloud.example";
const allowlist=parseOwnerAllowlist("owner@example.com");

test("service owner requires a configured allowlist and a verified listed mailbox",()=>{
  assert.equal(isCloudServiceOwner(undefined,"owner@example.com",true),false);
  assert.equal(isCloudServiceOwner(allowlist,"owner@example.com",true),true);
  assert.equal(isCloudServiceOwner(allowlist,"OWNER@example.com",true),true);
  assert.equal(isCloudServiceOwner(allowlist,"owner@example.com",false),false);
  assert.equal(isCloudServiceOwner(allowlist,"other@example.com",true),false);
});

const overview={users:2,verifiedUsers:1,blockedUsers:1,sessions:3,devices:4,toolCalls7d:5,toolCalls:6};
const user=(id:string,email:string,extra:Partial<OwnerAdminUser>={}):OwnerAdminUser=>({
  id,name:id,email,emailVerified:true,createdAt:"2026-12-01T00:00:00.000Z",
  lastSignIn:"2026-12-20T10:00:00.000Z",providers:["google"],devices:0,toolCalls:0,blocked:false,...extra
});
const store=(users:OwnerAdminUser[],account:{email:string;emailVerified:boolean}):OwnerAdminServices=>({
  allowlist,
  store:{
    overview:async()=>overview,
    listUsers:async()=>({users,total:users.length}),
    detail:async()=>null,
    account:async()=>account
  },
  lifecycle:{
    isBlocked:async()=>false,block:async()=>false,unblock:async()=>false,erase:async()=>false
  }
});

test("admin page lists registered accounts without tokens or secrets",()=>{
  const html=renderAdminPage({
    userEmail:"owner@example.com",
    query:"",
    page:1,
    overview,
    accounts:{total:2,users:[
      user("u1","owner@example.com"),
      user("u2","other@example.com",{name:"<script>x</script>",emailVerified:false,lastSignIn:null,blocked:true})
    ]},
    isOwner:email=>email==="owner@example.com"
  });
  assert.match(html,/Registered accounts/);
  assert.match(html,/owner@example.com/);
  assert.match(html,/other@example.com/);
  assert.match(html,/href="\/admin"/);
  assert.match(html,/SERVICE OWNER/);
  assert.match(html,/Last sign-in/);
  assert.match(html,/Only service owners can open this page/);
  assert.match(html,/1 verified · 1 blocked/);
  assert.match(html,/>Blocked</);
  assert.match(html,/>Unverified</);
  assert.match(html,/>Never</);
  assert.doesNotMatch(html,/<script>x<\/script>/);
  assert.doesNotMatch(html,/accessToken|refreshToken|BETTER_AUTH|clientSecret/i);
});

test("admin list paginates and keeps the search in page links",()=>{
  const html=renderAdminPage({
    query:"a b",page:2,overview,isOwner:()=>false,
    accounts:{total:60,users:Array.from({length:25},(_,index)=>user("u"+index,"u"+index+"@example.com"))}
  });
  assert.match(html,/26(<!-- -->)?–(<!-- -->)?50/);
  assert.match(html,/href="\/admin\?q=a\+b"/);
  assert.match(html,/href="\/admin\?q=a\+b&amp;page=3"/);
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
    admin:store([],{email:"other@example.com",emailVerified:true})
  });
  assert.equal(stranger?.status,404);

  const owner=await browserResponse(new Request(origin+"/admin"),{
    handler:async()=>new Response("unused"),
    api:{getSession:async()=>({user:{id:"u1",email:"owner@example.com",emailVerified:true,name:"Owner"}})}
  } as unknown as BrowserIdentity,origin,undefined,undefined,undefined,{
    admin:store([user("u1","owner@example.com")],{email:"owner@example.com",emailVerified:true})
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
