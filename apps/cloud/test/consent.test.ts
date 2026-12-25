import assert from "node:assert/strict";
import {test} from "node:test";
import {makeSignature} from "better-auth/crypto";
import {consentResponse,type ConsentAccess} from "../src/consent.js";
import type {BrowserIdentity} from "../src/browser.js";

const origin="http://127.0.0.1:8787";
const secret="test-secret-for-signing-mcp-consent-query";
const user={id:"user-one",name:"Owner"};
const calls:{path:string,body:unknown}[]=[];
async function signed(scopes="openid projects:read",clientId="chatgpt-mcp",expired=false,
  callback?:string):Promise<string> {
  const params=new URLSearchParams({
    client_id:clientId,
    scope:scopes,
    exp:String(Math.floor(Date.now()/1000)+(expired?-300:300))
  });
  if(callback)params.set("redirect_uri",callback);
  // Signed OAuth fields are canonically sorted by Better Auth.
  params.sort();
  const signature=await makeSignature(params.toString(),secret);
  params.append("sig",signature);
  return params.toString();
}
function identity(options:{user?:false,client?:false,badRedirect?:true,redirect?:string}={}):BrowserIdentity {
  return {
    $context:Promise.resolve({secret}) as BrowserIdentity["$context"],
    api:{getSession:async()=>options.user===false?null:{user}} as BrowserIdentity["api"],
    handler:async(request:Request)=>{
      const url=new URL(request.url);
      calls.push({path:url.pathname,body:request.method==="POST"?await request.json():null});
      if(url.pathname==="/api/auth/oauth2/public-client") {
        return Response.json(options.client===false?{error:"not_found"}:{
          client_id:url.searchParams.get("client_id"),client_name:'Client <script>alert(1)</script>'
        },{status:options.client===false?404:200});
      }
      if(url.pathname==="/api/auth/oauth2/consent") {
        return Response.json({redirect:true,url:options.badRedirect?"javascript:alert(1)":options.redirect??"https://chatgpt.com/connector/oauth/done"},
          {headers:{"Set-Cookie":"provider-state=verified; HttpOnly; Path=/; SameSite=Lax"}});
      }
      return Response.json({error:"not_found"},{status:404});
    }
  };
}
function get(query:string, cookie=""):Request {
  return new Request(origin+"/consent?"+query,{headers:cookie?{Cookie:cookie}:{}});
}
function post(query:string,csrf:string,cookie:string,decision:string,requestOrigin=origin):Request {
  return new Request(origin+"/consent",{method:"POST",
    headers:{"Content-Type":"application/x-www-form-urlencoded","Origin":requestOrigin,"Cookie":cookie},
    body:new URLSearchParams({oauth_query:query,csrf,decision})
  });
}
/** The page after a decision sends the browser on itself; returns where it goes. */
async function handoff(reply:Response|null|undefined):Promise<string>{
  assert.equal(reply?.status,200);
  assert.equal(reply.headers.get("location"),null);
  const target=/http-equiv="refresh" content="0;url=([^"]+)"/i.exec(await reply.text())?.[1];
  assert.ok(target,"the page does not return to the app by itself");
  return target.replaceAll("&amp;","&");
}
function tokenFrom(body:string):string {
  return /name="csrf" value="([^"]+)"/.exec(body)?.[1]??"";
}
test("consent displays full signed scope with verified session, client and escaped name",async()=>{
  calls.length=0;
  const query=await signed();
  const reply=await consentResponse(get(query),identity(),origin);
  assert.equal(reply?.status,200);
  const body=await reply!.text();
  assert.match(body,/projects:read/);
  assert.match(body,/&lt;script&gt;/);
  assert.equal(body.toLowerCase().includes("<script"),false);
  assert.match(reply!.headers.get("set-cookie")??"",/HttpOnly/);
  assert.match(reply!.headers.get("set-cookie")??"",/SameSite=Strict/);
  assert.equal(calls.filter(c=>c.path.includes("consent")).length,0);
});
test("native browser consent keeps form-action on this origin and accepts only a signed callback",async()=>{
  const callback="https://chatgpt.com/connector_platform_oauth_redirect";
  const query=await signed("openid profile offline_access projects:read","https://chatgpt.com/oauth/client.json",false,callback);
  const response=await consentResponse(get(query),identity(),origin);
  assert.equal(response?.status,200);
  assert.equal(response?.headers.get("referrer-policy"),"same-origin");
  const csp=response?.headers.get("content-security-policy")??"";
  assert.match(csp,/form-action 'self';/);
  assert.match(await response!.text(),/return to <strong>chatgpt\.com<\/strong>/);
  const tampered=query.replace(encodeURIComponent(callback),encodeURIComponent("https://evil.invalid/steal"));
  assert.equal((await consentResponse(get(tampered),identity(),origin))?.status,403);
  const other=await signed("openid projects:read","chatgpt-mcp",false,"javascript:alert(1)");
  const disallowed=await consentResponse(get(other),identity(),origin);
  assert.equal(disallowed?.status,200);
  assert.doesNotMatch(disallowed?.headers.get("content-security-policy")??"",/javascript:/);
});

test("invalid, expired or expanded scope query is rejected before UI",async()=>{
  const original=await signed();
  assert.equal((await consentResponse(get(original.replace("projects%3Aread","projects%3Amanage")),identity(),origin))?.status,403);
  assert.equal((await consentResponse(get(await signed("openid projects:read","chatgpt-mcp",true)),identity(),origin))?.status,403);
  assert.equal((await consentResponse(get(await signed()),identity({client:false}),origin))?.status,403);
  const unmanaged=await signed("openid projects:manage");
  assert.equal((await consentResponse(get(unmanaged),identity(),origin))?.status,403);
  const management=await signed("openid projects:manage","trusted-portal");
  assert.equal((await consentResponse(get(management),identity(),origin,"trusted-portal"))?.status,200);
});
test("consent GET does not authorize without a session",async()=>{
  const response=await consentResponse(get(await signed()),identity({user:false}),origin);
  assert.equal(response?.status,303);
  assert.match(response!.headers.get("location")??"",/^\/sign-in\?/);
});
test("CSRF, cross-origin, wrong session, or tampered query cannot approve",async()=>{
  const query=await signed();
  const auth=identity();
  const view=await consentResponse(get(query),auth,origin);
  const csrf=tokenFrom(await view!.text());
  const cookie=(view!.headers.get("set-cookie")??"").split(";")[0];
  calls.length=0;
  assert.equal((await consentResponse(post(query,csrf,cookie,"approve","https://evil.invalid"),auth,origin))?.status,403);
  assert.equal((await consentResponse(post(query,csrf,"","approve"),auth,origin))?.status,403);
  assert.equal((await consentResponse(post(query,csrf,cookie,"execute"),auth,origin))?.status,400);
  assert.equal((await consentResponse(post(query,csrf,cookie,"approve"),identity({user:false}),origin))?.status,401);
  const another=await signed("profile projects:read");
  assert.equal((await consentResponse(post(another,csrf,cookie,"approve"),auth,origin))?.status,403);
  assert.equal(calls.some(c=>c.path.endsWith("/consent")),false);
});
test("explicit approval and denial call official provider, never issue credentials in Cloud",async()=>{
  const query=await signed();
  const auth=identity();
  const view=await consentResponse(get(query),auth,origin);
  const csrf=tokenFrom(await view!.text());
  const cookie=(view!.headers.get("set-cookie")??"").split(";")[0];
  calls.length=0;
  for(const [decision,accept] of [["approve",true],["deny",false]] as const){
    const reply=await consentResponse(post(query,csrf,cookie,decision),auth,origin);
    assert.equal(await handoff(reply),"https://chatgpt.com/connector/oauth/done");
    assert.equal((calls.at(-1)?.body as {accept:boolean})?.accept,accept);
  }
  const bad=await consentResponse(post(query,csrf,cookie,"approve"),identity({badRedirect:true}),origin);
  assert.equal(bad?.status,502);
});

// Chrome applies form-action to every redirect that follows a form submission, and
// client callbacks redirect onward to origins this server cannot know (Google does).
test("a decision is never answered with an HTTP redirect to the app",async()=>{
  const query=await signed();
  const view=await consentResponse(get(query),identity(),origin);
  const csrf=tokenFrom(await view!.text());
  const cookie=(view!.headers.get("set-cookie")??"").split(";")[0];
  const target='https://app.example/cb?code=one&state="><script>';
  const reply=await consentResponse(post(query,csrf,cookie,"approve"),identity({redirect:target}),origin);
  assert.equal(reply?.headers.get("cache-control"),"no-store");
  assert.equal(reply?.headers.get("referrer-policy"),"no-referrer");
  const cookies=reply!.headers.getSetCookie().join("\n");
  assert.match(cookies,/provider-state=verified/);
  assert.match(cookies,/kicad-consent=;[^\n]*Max-Age=0/);
  const body=await reply!.clone().text();
  assert.equal(body.toLowerCase().includes("<script"),false);
  assert.match(body,/<a href="https:\/\/app\.example\/cb\?code=one&amp;state=%22%3E%3Cscript%3E"/);
  assert.equal(await handoff(reply),new URL(target).href);
});

const alpha="11111111-1111-4111-8111-111111111111";
const beta="22222222-2222-4222-8222-222222222222";
const editScopes="openid projects:read projects:write";
type Listed={id:string;alias:string;enabled:boolean};
function project(id:string,alias="Amplifier",enabled=true):Listed{return {id,alias,enabled};}
function access(projects:Listed[],options:{
  grants?:Array<{projectId:string;clientId:string;maxMode:"readonly"|"write"}>;
  save?:"refused"|"error";
}={}):ConsentAccess{
  return {
    listProjects:async owner=>owner===user.id?projects:[],
    listBrowserGrants:async()=>options.grants??[],
    setBrowserGrant:async(...args)=>{
      calls.push({path:"setBrowserGrant",body:args});
      if(options.save==="error")throw new Error("database unavailable");
      return options.save!=="refused";
    }
  };
}
function radios(body:string,id:string):string[]{
  return (body.match(/<input[^>]*>/g)??[]).filter(tag=>tag.includes(`name="project:${id}"`));
}
function selected(body:string,id:string):string|undefined{
  const tag=radios(body,id).find(candidate=>candidate.includes("checked"));
  return tag?.split('value="')[1]?.split('"')[0];
}
async function view(scopes:string,port:ConsentAccess){
  const query=await signed(scopes,"chatgpt-mcp",false,"https://chatgpt.com/connector/oauth/done");
  const reply=await consentResponse(get(query),identity(),origin,"",port);
  assert.equal(reply?.status,200);
  const body=await reply!.text();
  return {query,body,csrf:tokenFrom(body),cookie:(reply!.headers.get("set-cookie")??"").split(";")[0]};
}
async function submit(scopes:string,port:ConsentAccess,fields:Array<[string,string]>,decision="approve"){
  const form=await view(scopes,port);
  calls.length=0;
  const request=new Request(origin+"/consent",{method:"POST",
    headers:{"Content-Type":"application/x-www-form-urlencoded","Origin":origin,"Cookie":form.cookie},
    body:new URLSearchParams([["oauth_query",form.query],["csrf",form.csrf],["decision",decision],...fields])});
  return consentResponse(request,identity(),origin,"",port);
}
const saves=()=>calls.filter(call=>call.path==="setBrowserGrant").map(call=>call.body);

test("the only project is preselected for editing when the app asked to edit",async()=>{
  const {body}=await view(editScopes,access([project(alpha)]));
  assert.match(body,/Amplifier/);
  assert.equal(selected(body,alpha),"write");
});
test("several projects start off so nothing is shared by accident",async()=>{
  const {body}=await view(editScopes,access([project(alpha),project(beta,"Sensor")]));
  assert.equal(selected(body,alpha),"off");
  assert.equal(selected(body,beta),"off");
});
test("editing cannot be chosen when the app asked only to read",async()=>{
  const {body}=await view("openid projects:read",access([project(alpha)]));
  assert.equal(selected(body,alpha),"readonly");
  const edit=radios(body,alpha).find(tag=>tag.includes('value="write"'));
  assert.match(edit??"",/disabled/);
  assert.match(body,/asked only to read/);
});
test("a saved choice wins over the default",async()=>{
  const grants=[{projectId:alpha,clientId:"chatgpt-mcp",maxMode:"readonly" as const}];
  const {body}=await view(editScopes,access([project(alpha)],{grants}));
  assert.equal(selected(body,alpha),"readonly");
  const other=[{projectId:alpha,clientId:"another-app",maxMode:"readonly" as const}];
  assert.equal(selected((await view(editScopes,access([project(alpha)],{grants:other}))).body,alpha),"write");
});
test("no project yet points to Devices, and a turned-off project offers no choice",async()=>{
  assert.match((await view(editScopes,access([]))).body,/href="\/devices"/);
  const {body}=await view(editScopes,access([project(alpha,"Old board",false),project(beta,"Sensor")]));
  assert.equal(radios(body,alpha).length,0);
  assert.equal(selected(body,beta),"write");
});
test("apps that do not ask for projects get no project choice",async()=>{
  const port=access([project(alpha)]);
  const {body}=await view("openid profile",port);
  assert.equal(radios(body,alpha).length,0);
  assert.equal((await submit("openid profile",port,[[`project:${alpha}`,"readonly"]]))?.status,400);
  assert.deepEqual(calls,[]);
});
test("approval records consent first, then saves the chosen project access",async()=>{
  const reply=await submit(editScopes,access([project(alpha),project(beta,"Sensor")]),
    [[`project:${alpha}`,"write"],[`project:${beta}`,"off"]]);
  assert.equal(await handoff(reply),"https://chatgpt.com/connector/oauth/done");
  assert.deepEqual(calls.filter(call=>!call.path.includes("public-client")).map(call=>call.path),
    ["/api/auth/oauth2/consent","setBrowserGrant"]);
  assert.deepEqual(saves(),[[user.id,alpha,"chatgpt-mcp",true,"write"]]);
});
test("off removes only an access that was saved before",async()=>{
  const grants=[{projectId:alpha,clientId:"chatgpt-mcp",maxMode:"write" as const}];
  await submit(editScopes,access([project(alpha),project(beta,"Sensor")],{grants}),
    [[`project:${alpha}`,"off"],[`project:${beta}`,"off"]]);
  assert.deepEqual(saves(),[[user.id,alpha,"chatgpt-mcp",false,"readonly"]]);
});
test("denying saves no project access",async()=>{
  const reply=await submit(editScopes,access([project(alpha)]),[[`project:${alpha}`,"write"]],"deny");
  assert.equal(await handoff(reply),"https://chatgpt.com/connector/oauth/done");
  assert.deepEqual(saves(),[]);
});
test("malformed or excessive project choices are rejected before consent",async()=>{
  const port=access([project(alpha)]);
  const rejected:Array<[string,Array<[string,string]>]>=[
    ["openid projects:read",[[`project:${alpha}`,"write"]]],
    [editScopes,[["project:not-a-uuid","readonly"]]],
    [editScopes,[["remember","1"]]],
    [editScopes,[[`project:${alpha}`,"manage"]]],
    [editScopes,[[`project:${alpha}`,"off"],[`project:${alpha}`,"write"]]]
  ];
  for(const [scopes,fields] of rejected){
    assert.equal((await submit(scopes,port,fields))?.status,400,JSON.stringify(fields));
    assert.deepEqual(calls.filter(call=>!call.path.includes("public-client")),[]);
  }
});
test("a permission that cannot be saved is reported, with a way back to the app",async()=>{
  for(const save of ["refused","error"] as const){
    const reply=await submit(editScopes,access([project(alpha)],{save}),[[`project:${alpha}`,"write"]]);
    assert.equal(reply?.status,200);
    const body=await reply!.text();
    assert.match(body,/permissions could not be saved/);
    assert.match(body,/href="https:\/\/chatgpt\.com\/connector\/oauth\/done"/);
    assert.match(body,/href="\/connections"/);
    assert.match(reply!.headers.getSetCookie().join(";"),/provider-state=verified/);
  }
});
test("the connection screen shows the product's own icon",async()=>{
  const {body}=await view("openid profile",access([]));
  assert.match(body,/<img[^>]*class="consent-brand-tile"[^>]*src="\/assets\/icon-64\.png"/);
});
