import assert from "node:assert/strict";
import {test} from "node:test";
import {browserResponse,type BrowserIdentity} from "../src/browser.js";
import type {OwnerAdminDetail,OwnerAdminServices} from "../src/owner-admin.js";
import {parseOwnerAllowlist} from "../src/owner-allowlist.js";

const origin="https://cloud.example";
const allowlist=parseOwnerAllowlist("owner@example.com,second@example.com");
const accounts:Record<string,{email:string;emailVerified:boolean}>={
  owner:{email:"owner@example.com",emailVerified:true},
  second:{email:"second@example.com",emailVerified:true},
  member:{email:"member@example.com",emailVerified:true}
};

function detail(id:string,blocked=false):OwnerAdminDetail{
  return {id,name:"<img src=x>",email:accounts[id]!.email,emailVerified:true,blocked,
    createdAt:"2026-12-01T00:00:00.000Z",lastSignIn:"2026-12-20T10:00:00.000Z",
    providers:["google"],devices:1,toolCalls:7,projects:2,toolCalls30d:3,lastToolCall:null,
    deviceList:[{alias:"Workstation",state:"enabled",lastSeenAt:null,createdAt:"2026-12-02T00:00:00.000Z"}],
    appList:[{name:"Claude",clientId:"abc",canWrite:false,connectedAt:"2026-12-03T00:00:00.000Z"}]};
}

function services(list=allowlist,blocked=false){
  const calls:string[]=[];
  const admin:OwnerAdminServices={
    allowlist:list,
    store:{
      overview:async()=>({users:3,verifiedUsers:3,blockedUsers:0,sessions:2,devices:1,toolCalls7d:4,toolCalls:9}),
      listUsers:async()=>({users:[detail("member",blocked)],total:1}),
      detail:async id=>accounts[id]?detail(id,blocked):null,
      account:async id=>accounts[id]??null
    },
    lifecycle:{
      isBlocked:async()=>blocked,
      block:async id=>{calls.push("block:"+id);return true;},
      unblock:async id=>{calls.push("unblock:"+id);return true;},
      erase:async id=>{calls.push("erase:"+id);return true;}
    }
  };
  return {admin,calls};
}

function identity(userId:string|null):BrowserIdentity{
  return {
    handler:async()=>new Response("unused"),
    api:{getSession:async()=>userId?{session:{id:"s"},user:{id:userId,name:userId,...accounts[userId]}}:null}
  } as unknown as BrowserIdentity;
}

type Options={userId?:string|null;fields?:Record<string,string>;headers?:Record<string,string>;admin:OwnerAdminServices};
async function send(path:string,{userId="owner",fields,headers,admin}:Options):Promise<Response>{
  const request=fields?new Request(origin+path,{method:"POST",
    headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded",...headers},
    body:new URLSearchParams(fields).toString()}):new Request(origin+path);
  const answer=await browserResponse(request,identity(userId),origin,undefined,undefined,undefined,{admin});
  assert.ok(answer,"route not handled: "+path);
  return answer;
}

const actions=[
  ["/admin/account/block",{id:"member",confirm:"member@example.com"},"block:member",303],
  ["/admin/account/unblock",{id:"member"},"unblock:member",303],
  ["/admin/account/delete",{id:"member",confirm:"member@example.com"},"erase:member",303]
] as const;

test("account actions need a signed-in service owner and a first-party POST",async()=>{
  for(const [path,fields] of actions){
    const {admin,calls}=services();
    assert.equal((await send(path,{userId:null,fields,admin})).status,303);
    assert.equal((await send(path,{userId:"member",fields,admin})).status,404);
    assert.equal((await send(path,{fields,admin,headers:{Origin:"https://evil.example"}})).status,403);
    assert.equal((await send(path,{fields,admin,headers:{Origin:""}})).status,403);
    assert.equal((await send(path,{fields,admin,headers:{"Content-Type":"text/plain"}})).status,415);
    const got=await browserResponse(new Request(origin+path),identity("owner"),origin,
      undefined,undefined,undefined,{admin});
    assert.equal(got,null);
    assert.deepEqual(calls,[],path);
  }
});

test("service owner can block, unblock and delete a member account",async()=>{
  for(const [path,fields,expected,status] of actions){
    const {admin,calls}=services(allowlist,path.endsWith("unblock"));
    const answer=await send(path,{fields,admin});
    assert.equal(answer.status,status);
    assert.match(answer.headers.get("location")??"",/^\/admin/);
    assert.deepEqual(calls,[expected]);
  }
});

test("destructive actions require typing the account e-mail",async()=>{
  for(const path of ["/admin/account/block","/admin/account/delete"]){
    const {admin,calls}=services();
    const attempts:Record<string,string>[]=[
      {id:"member"},{id:"member",confirm:""},{id:"member",confirm:"owner@example.com"}];
    for(const fields of attempts){
      const answer=await send(path,{fields,admin});
      assert.equal(answer.status,400);
      assert.match(await answer.text(),/Type the account e-mail/);
    }
    assert.deepEqual(calls,[]);
  }
});

test("service owner accounts, including your own, cannot be blocked or deleted",async()=>{
  for(const path of ["/admin/account/block","/admin/account/delete"]){
    for(const id of ["owner","second"]){
      const {admin,calls}=services();
      const answer=await send(path,{fields:{id,confirm:accounts[id]!.email},admin});
      assert.equal(answer.status,409);
      assert.deepEqual(calls,[]);
    }
  }
  const {admin}=services();
  const own=await (await send("/admin/account?id=owner",{admin})).text();
  assert.doesNotMatch(own,/action="\/admin\/account\/(block|delete)"/);
});

test("account detail shows metadata, escapes names and offers the right actions",async()=>{
  const {admin}=services();
  const html=await (await send("/admin/account?id=member",{admin})).text();
  assert.match(html,/member@example.com/);
  assert.match(html,/Workstation/);
  assert.match(html,/Claude/);
  assert.match(html,/action="\/admin\/account\/block"/);
  assert.match(html,/action="\/admin\/account\/delete"/);
  assert.doesNotMatch(html,/action="\/admin\/account\/unblock"/);
  assert.doesNotMatch(html,/<img src=x>/);
  assert.doesNotMatch(html,/accessToken|refreshToken|clientSecret/i);
  const blocked=await (await send("/admin/account?id=member",{admin:services(allowlist,true).admin})).text();
  assert.match(blocked,/action="\/admin\/account\/unblock"/);
  assert.doesNotMatch(blocked,/action="\/admin\/account\/block"/);
  assert.equal((await send("/admin/account?id=missing",{admin})).status,404);
  assert.equal((await send("/admin/account?id=member",{userId:"member",admin})).status,404);
});

test("signed-in users delete their own account after typing their e-mail",async()=>{
  const {admin,calls}=services();
  assert.equal((await send("/account/delete",{userId:null,admin})).status,303);
  const form=await send("/account/delete",{userId:"member",admin});
  assert.equal(form.status,200);
  assert.match(await form.text(),/action="\/account\/delete"/);
  const wrong=await send("/account/delete",{userId:"member",fields:{confirm:"nope@example.com"},admin});
  assert.equal(wrong.status,400);
  const foreign=await send("/account/delete",{userId:"member",fields:{confirm:"member@example.com"},
    headers:{Origin:"https://evil.example"},admin});
  assert.equal(foreign.status,403);
  // The form carries no account id: it can only ever delete the signed-in account.
  const forged=await send("/account/delete",{userId:"member",fields:{confirm:"member@example.com",id:"owner"},admin});
  assert.equal(forged.status,400);
  assert.deepEqual(calls,[]);
  const done=await send("/account/delete",{userId:"member",fields:{confirm:"Member@example.com "},admin});
  assert.equal(done.status,200);
  assert.deepEqual(calls,["erase:member"]);
  const confirmation=await done.text();
  assert.match(confirmation,/Your account is gone/);
  assert.doesNotMatch(confirmation,/couldn/);
  assert.ok(done.headers.getSetCookie().some(cookie=>/session_token=;.*Max-Age=0/.test(cookie)));
});

test("a service owner cannot delete their own account",async()=>{
  const {admin,calls}=services();
  const form=await (await send("/account/delete",{admin})).text();
  assert.doesNotMatch(form,/action="\/account\/delete"/);
  const answer=await send("/account/delete",{fields:{confirm:"owner@example.com"},admin});
  assert.equal(answer.status,409);
  assert.deepEqual(calls,[]);
  assert.doesNotMatch(await (await send("/settings",{admin})).text(),/href="\/account\/delete"/);
  assert.match(await (await send("/settings",{userId:"member",admin})).text(),/href="\/account\/delete"/);
});

test("account deletion also works where no owner allowlist is configured",async()=>{
  const {admin,calls}=services();
  const open={...admin,allowlist:undefined};
  const done=await send("/account/delete",{userId:"member",fields:{confirm:"member@example.com"},admin:open});
  assert.equal(done.status,200);
  assert.deepEqual(calls,["erase:member"]);
});
