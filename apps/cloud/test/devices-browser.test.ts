import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {test} from "node:test";
import {devicesResponse,type DeviceManagementPort} from "../src/devices.js";
import type {BrowserIdentity} from "../src/browser.js";

const origin="http://127.0.0.1:8787";
function fixture(user:string|null="owner-a"){
  const ownId=randomUUID(),otherId=randomUUID();
  const calls:string[]=[];
  const device={
    id:ownId,alias:"<script>malicious()</script> & Lab",
    enabled:true,revoked:false,fingerprint:"a".repeat(64),createdAt:new Date()
  };
  const identity={
    $context:Promise.resolve({secret:"test-only-device-secret-at-least-32-characters"}),
    api:{getSession:async()=>user?{session:{id:"browser-session-a"},user:{id:user}}:null},
    handler:async()=>new Response(null,{status:404})
  } as unknown as BrowserIdentity;
  const devices:DeviceManagementPort={
    async list(owner){
      calls.push("list:"+owner);
      return owner==="owner-a"?[device]:[];
    },
    async revokeDevice(owner,id){
      calls.push("revoke:"+owner+":"+id);
      return owner==="owner-a"&&id===ownId;
    }
  };
  return {identity,devices,ownId,otherId,calls};
}
async function view(f:ReturnType<typeof fixture>){
  return devicesResponse(new Request(origin+"/devices"),f.identity,origin,f.devices);
}
function csrf(html:string):string{
  return /name="csrf" value="([^"]+)"/.exec(html)?.[1]??"";
}
function submit(id:string,token:string,state:string,providedOrigin=origin,extra?:string){
  const payload=new URLSearchParams({device_id:id,csrf:token});
  if(extra)payload.append(extra,"injected");
  return new Request(origin+"/devices/revoke",{
    method:"POST",headers:{
      Origin:providedOrigin,"Content-Type":"application/x-www-form-urlencoded",
      Cookie:state
    },body:payload
  });
}
test("device owner listing requires a browser session and escapes device metadata",async()=>{
  const anonymous=await view(fixture(null));
  assert.equal(anonymous?.status,303);
  assert.equal(anonymous?.headers.get("location"),"/sign-in");
  const f=fixture();
  const page=await view(f);
  assert.equal(page?.status,200);
  const html=await page!.text();
  assert.match(html,/&lt;script&gt;/);
  assert.doesNotMatch(html,/<script>malicious/);
  assert.match(html,/<p>Status unknown<\/p>/);
  assert.match(page!.headers.get("set-cookie")??"",/HttpOnly; SameSite=Strict/);
  assert.doesNotMatch(html,/secret|private_key|public_key_der/);
  assert.deepEqual(f.calls,["list:owner-a"]);
});
test("authenticated devices page reports only actual owner-bound connector sessions",async()=>{
  const f=fixture();
  const checks:string[]=[];
  const connected=(owner:string,device:string)=>{
    checks.push(owner+":"+device);
    return owner==="owner-a"&&device===f.ownId;
  };
  const page=await devicesResponse(new Request(origin+"/devices"),f.identity,origin,f.devices,{enrollmentAvailable:true,deviceConnection:connected});
  assert.equal(page?.status,200);
  const html=await page!.text();
  assert.match(html,/<p>Online<\/p>/);
  assert.deepEqual(checks,["owner-a:"+f.ownId]);
  const offline=await devicesResponse(new Request(origin+"/devices"),f.identity,origin,f.devices,{enrollmentAvailable:true,deviceConnection:()=>false});
  const offlineHtml=await offline!.text();
  assert.match(offlineHtml,/href="\/download\/windows"/);
  assert.doesNotMatch(offlineHtml,/kicad-mcp-pro cloud (connect|reconnect|repair)/);
  assert.doesNotMatch(offlineHtml,/Run kicad-mcp-pro remote to connect/);
  const anonymous=fixture(null);
  let called=false;
  const unauthenticated=await devicesResponse(new Request(origin+"/devices"),anonymous.identity,origin,anonymous.devices,{enrollmentAvailable:true,deviceConnection:()=>{called=true;return true;}});
  assert.equal(unauthenticated?.status,303);
  assert.equal(called,false,"anonymous view must never query any device connection");
  const other=fixture("owner-b");
  const outsider=await devicesResponse(new Request(origin+"/devices"),other.identity,origin,other.devices,{enrollmentAvailable:true,deviceConnection:()=>{called=true;return true;}});
  assert.equal(outsider?.status,200);
  assert.doesNotMatch(await outsider!.text(),/<p>Online<\/p>/);
  assert.equal(called,false,"foreign account cannot enumerate ready sockets");
});

test("valid owner-bound CSRF revokes exactly the selected device",async()=>{
  const f=fixture();
  const response=await view(f);
  const token=csrf(await response!.text());
  const cookie=(response!.headers.get("set-cookie")??"").split(";")[0];
  const revoked=await devicesResponse(
    submit(f.ownId,token,cookie),f.identity,origin,f.devices);
  assert.equal(revoked?.status,303);
  assert.equal(revoked?.headers.get("location"),"/devices?revoked=1");
  assert.deepEqual(f.calls,["list:owner-a","revoke:owner-a:"+f.ownId]);
});
test("only a revoked owner's device exposes an independent, CSRF-protected permanent removal",async()=>{
  const f=fixture();
  const removed:string[]=[];
  const devices:DeviceManagementPort={...f.devices,
    async deleteRevokedDevice(owner,id){
      removed.push(owner+":"+id);
      return owner==="owner-a"&&id===f.ownId;
    },
    async list(owner){
      const rows=await f.devices.list(owner);
      return rows.map(row=>({...row,revoked:true,enabled:false}));
    }
  };
  const viewPage=await devicesResponse(new Request(origin+"/devices"),
    f.identity,origin,devices);
  assert.equal(viewPage?.status,200);
  const html=await viewPage!.text();
  assert.match(html,/>Remove computer</);
  const token=/<form action="\/devices\/delete" method="post">[\s\S]*?name="csrf" value="([^"]+)"/.exec(html)?.[1];
  assert.ok(token);
  const session=(viewPage!.headers.get("set-cookie")??"").split(";")[0];
  const makeRequest=(id:string,csrf:string,src=origin)=>{
    return new Request(origin+"/devices/delete",{
      method:"POST",
      headers:{Origin:src,"Content-Type":"application/x-www-form-urlencoded",Cookie:session},
      body:new URLSearchParams({device_id:id,csrf})
    });
  };
  assert.equal((await devicesResponse(makeRequest(f.ownId,token!,"https://attacker.invalid"),
    f.identity,origin,devices))?.status,403);
  assert.equal((await devicesResponse(makeRequest(f.otherId,token!),
    f.identity,origin,devices))?.status,403);
  assert.equal((await devicesResponse(makeRequest(f.ownId,"fake"),
    f.identity,origin,devices))?.status,403);
  const outsider=fixture("owner-b");
  assert.equal((await devicesResponse(makeRequest(f.ownId,token!),
    outsider.identity,origin,devices))?.status,403);
  assert.deepEqual(removed,[]);
  const result=await devicesResponse(makeRequest(f.ownId,token!),
    f.identity,origin,devices);
  assert.equal(result?.status,303);
  assert.equal(result?.headers.get("location"),"/devices?deleted=1");
  assert.deepEqual(removed,["owner-a:"+f.ownId]);
  const normal=fixture();
  const activePage=await view(normal);
  const activeHtml=await activePage!.text();
  assert.doesNotMatch(activeHtml,/action="\/devices\/delete"/);
  assert.equal((await devicesResponse(makeRequest(f.ownId,token!),
    f.identity,origin,{...devices,deleteRevokedDevice:async()=>false}))?.status,404);
});

test("cross-origin, malformed form, expired-cookie, forged identity and wrong device fail",async()=>{
  const f=fixture(),r=await view(f);
  const token=csrf(await r!.text()),cookie=(r!.headers.get("set-cookie")??"").split(";")[0];
  assert.equal((await devicesResponse(submit(f.ownId,token,cookie,"https://evil.invalid"),f.identity,origin,f.devices))?.status,403);
  assert.equal((await devicesResponse(submit(f.ownId,token,""),f.identity,origin,f.devices))?.status,403);
  assert.equal((await devicesResponse(submit(f.otherId,token,cookie),f.identity,origin,f.devices))?.status,403);
  assert.equal((await devicesResponse(submit(f.ownId,token,cookie,origin,"extra"),f.identity,origin,f.devices))?.status,400);
  const fakeUser=fixture("owner-b");
  assert.equal((await devicesResponse(submit(f.ownId,token,cookie),fakeUser.identity,origin,f.devices))?.status,403);
  assert.deepEqual(f.calls,["list:owner-a"]);
});
test("backend errors fail closed, unknown device identity remains indistinguishable",async()=>{
  const f=fixture();
  const response=await view(f);
  const token=csrf(await response!.text()),cookie=(response!.headers.get("set-cookie")??"").split(";")[0];
  const other:DeviceManagementPort={list:f.devices.list,
    revokeDevice:async()=>false};
  const denied=await devicesResponse(submit(f.ownId,token,cookie),f.identity,origin,other);
  assert.equal(denied?.status,404);
  const failing:DeviceManagementPort={list:f.devices.list,
    revokeDevice:async()=>{throw new Error("db disconnected");}};
  const failure=await devicesResponse(submit(f.ownId,token,cookie),f.identity,origin,failing);
  assert.equal(failure?.status,503);
  assert.doesNotMatch(await failure!.text(),/db disconnected/);
});
test("pre-enrollment production schema renders a disabled page without leaking database errors",async()=>{
  const f=fixture();
  const pending:DeviceManagementPort={...f.devices,
    list:async()=>{throw Object.assign(new Error('relation "device_credentials" does not exist'),{code:"42P01"});}
  };
  const response=await devicesResponse(new Request(origin+"/devices"),f.identity,origin,pending);
  assert.equal(response?.status,200);
  const html=await response!.text();
  assert.match(html,/New computers cannot be connected here/);
  assert.doesNotMatch(html,/Review device pairing|device_credentials|relation.*does not exist/);
  assert.doesNotMatch(html,/<form action="\/devices\/revoke"/);
  const broken:DeviceManagementPort={...f.devices,
    list:async()=>{throw new Error("database disconnected - sensitive detail");}
  };
  const error=await devicesResponse(new Request(origin+"/devices"),f.identity,origin,broken);
  assert.equal(error?.status,503);
  assert.doesNotMatch(await error!.text(),/sensitive detail/);
});

test("no device manager cannot mutate devices",async()=>{
  const f=fixture(),r=await view(f);
  const token=csrf(await r!.text()),cookie=(r!.headers.get("set-cookie")??"").split(";")[0];
  assert.equal((await devicesResponse(submit(f.ownId,token,cookie),f.identity,origin))?.status,503);
});

test("schema-ready inventory remains disabled without explicitly enabled device pairing",async()=>{
  const empty=fixture("owner-b");
  const gated=await devicesResponse(new Request(origin+"/devices"),empty.identity,origin,empty.devices,{enrollmentAvailable:false});
  assert.equal(gated?.status,200);
  const html=await gated!.text();
  assert.match(html,/New computers cannot be connected here/);
  assert.doesNotMatch(html,/href="\/devices\/pairing"/);
  assert.doesNotMatch(html,/action="\/devices\/revoke"/);
  // Existing users must retain credential-revocation even if new enrollment
  // is disabled. Do not hide live devices behind a feature flag.
  const existing=fixture();
  const response=await devicesResponse(new Request(origin+"/devices"),existing.identity,origin,existing.devices,{enrollmentAvailable:false});
  assert.equal(response?.status,200);
  const detail=await response!.text();
  assert.match(detail,/action="\/devices\/revoke"/);
  assert.doesNotMatch(detail,/href="\/devices\/pairing"/);
});

test("owner-managed Connector On/Off stays session-bound and CSRF protected",async()=>{
  const f=fixture();
  const project=randomUUID();
  const requests:Array<{owner:string;device:string;project:string;enabled:boolean}>=[];
  let enabled=false;
  const devices:DeviceManagementPort={...f.devices,
    listProjects:async()=>[{id:project,deviceId:f.ownId,alias:"PCB demo",enabled:true}]
  };
  const managed={
    enabledProjectIds:async(owner:string)=>owner==="owner-a"&&enabled?[project]:[],
    pausedProjectIds:async(owner:string)=>owner==="owner-a"&&!enabled?[project]:[],
    isEnabled:async()=>enabled,
    nativeOperationsByProject:async()=>[],
    setNativeOperation:async()=>false,
    setEnabled:async(owner:string,device:string,id:string,setting:boolean)=>{
      requests.push({owner,device,project:id,enabled:setting});
      if(owner!=="owner-a"||device!==f.ownId||id!==project)return false;
      enabled=setting;return true;
    }
  };
  const get=()=>devicesResponse(new Request(origin+"/projects"),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed});
  const first=await get();
  assert.equal(first?.status,200);
  const html=await first!.text();
  assert.match(html,/Paused for all AI apps/);
  const token=/action="\/devices\/projects\/managed"[\s\S]*?name="csrf" value="([^"]+)"/.exec(html)?.[1]??"";
  assert.ok(token);
  const cookie=(first!.headers.get("set-cookie")??"").split(";")[0];
  const submit=(setting:boolean,submittedToken=token,submittedOrigin=origin)=>{
    return new Request(origin+"/devices/projects/managed",{
      method:"POST",
      headers:{Origin:submittedOrigin,"Content-Type":"application/x-www-form-urlencoded",Cookie:cookie},
      body:new URLSearchParams({project_id:project,device_id:f.ownId,
        enabled:String(setting),csrf:submittedToken})
    });
  };
  assert.equal((await devicesResponse(submit(true,token,"https://evil.invalid"),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed}))?.status,403);
  assert.equal((await devicesResponse(submit(true,"invalid"),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed}))?.status,403);
  assert.equal(requests.length,0);
  const enabledReply=await devicesResponse(submit(true),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed});
  assert.equal(enabledReply?.status,303);
  assert.equal(enabledReply?.headers.get("location"),"/projects?access=reads-on");
  assert.equal(requests.length,1);
  assert.deepEqual(requests[0],{owner:"owner-a",device:f.ownId,project,enabled:true});
  const refreshed=await get();
  assert.match(await refreshed!.text(),/Shared with your AI apps/);
  const offToken=/action="\/devices\/projects\/managed"[\s\S]*?name="csrf" value="([^"]+)"/
    .exec(await (await get())!.text())?.[1]??"";
  const newest=await get();
  const newestToken=/action="\/devices\/projects\/managed"[\s\S]*?name="csrf" value="([^"]+)"/
    .exec(await newest!.text())?.[1]??"";
  const newestCookie=(newest!.headers.get("set-cookie")??"").split(";")[0];
  const offRequest=new Request(origin+"/devices/projects/managed",{
    method:"POST",headers:{Origin:origin,"Content-Type":"application/x-www-form-urlencoded",Cookie:newestCookie},
    body:new URLSearchParams({project_id:project,device_id:f.ownId,
      enabled:"false",csrf:newestToken})
  });
  assert.ok(offToken&&newestToken);
  const disabledReply=await devicesResponse(offRequest,f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed});
  assert.equal(disabledReply?.status,303);
  assert.equal(disabledReply?.headers.get("location"),"/projects?access=reads-off");
  assert.equal(requests.at(-1)?.enabled,false);
});

test("a project has an explicit owner-only permanent removal, separate from app access",async()=>{
  const f=fixture(),project=randomUUID(),removed:string[]=[];
  const devices:DeviceManagementPort={...f.devices,
    listProjects:async()=>[{id:project,deviceId:f.ownId,alias:"PCB demo",enabled:true}],
    deleteProject:async(owner,id)=>{
      removed.push(owner+":"+id);
      return owner==="owner-a"&&id===project;
    }
  };
  const first=await devicesResponse(new Request(origin+"/projects"),f.identity,origin,devices);
  assert.equal(first?.status,200);
  const html=await first!.text();
  assert.match(html,/Remove from Cloud/);
  assert.match(html,/The KiCad files on your computer are not deleted/);
  const token=/<form[^>]*action="\/devices\/projects\/delete"[\s\S]*?name="csrf" value="([^"]+)"/
    .exec(html)?.[1]??"";
  assert.ok(token,"remove project action has its own CSRF");
  const cookie=(first!.headers.get("set-cookie")??"").split(";")[0];
  const post=(id:string,proof=token,src=origin,extra?:string)=>{
    const data=new URLSearchParams({project_id:id,csrf:proof});
    if(extra)data.append("extra","1");
    return new Request(origin+"/devices/projects/delete",{method:"POST",
      headers:{Origin:src,"Content-Type":"application/x-www-form-urlencoded",Cookie:cookie},
      body:data});
  };
  assert.equal((await devicesResponse(post(project,token,"https://evil.invalid"),
    f.identity,origin,devices))?.status,403);
  assert.equal((await devicesResponse(post(project,"bad"),f.identity,origin,devices))?.status,403);
  assert.equal((await devicesResponse(post(randomUUID()),f.identity,origin,devices))?.status,403);
  assert.equal((await devicesResponse(post(project,token,origin,"extra"),
    f.identity,origin,devices))?.status,400);
  assert.equal((await devicesResponse(post(project),fixture("owner-b").identity,
    origin,devices))?.status,403);
  assert.deepEqual(removed,[]);
  const success=await devicesResponse(post(project),f.identity,origin,devices);
  assert.equal(success?.status,303);
  assert.equal(success?.headers.get("location"),"/projects?project-removed=1");
  assert.deepEqual(removed,["owner-a:"+project]);
  assert.equal((await devicesResponse(post(project),f.identity,origin,
    {...devices,deleteProject:async()=>false}))?.status,404);
});

test("native Cloud diagnostic consent is explicit, owner-scoped and CSRF protected",async()=>{
  const f=fixture();
  const project=randomUUID(),attempts:string[]=[];
  let drcEnabled=false;
  const devices:DeviceManagementPort={...f.devices,
    async listProjects(owner){return owner==="owner-a"?[{
      id:project,deviceId:f.ownId,alias:"Sample",enabled:true,
      maxMode:"readonly" as const
    }]:[];}
  };
  const managed={
    enabledProjectIds:async(owner:string)=>owner==="owner-a"?[project]:[],
    pausedProjectIds:async()=>[],
    nativeOperationsByProject:async(owner:string)=>owner==="owner-a"?[{
      projectId:project,operations:drcEnabled?["run_drc"]:[] as string[]
    }]:[],
    setEnabled:async()=>true,
    setNativeOperation:async(owner:string,device:string,id:string,operation:string,enabled:boolean)=>{
      attempts.push(operation+":"+enabled);
      if(owner!=="owner-a"||device!==f.ownId||id!==project||operation!=="run_drc")return false;
      drcEnabled=enabled;return true;
    },
    isEnabled:async()=>true
  };
  const page=await devicesResponse(new Request(origin+"/projects"),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true});
  assert.equal(page?.status,200);
  const html=await page!.text();
  assert.match(html,/Board rule check totals/);
  assert.match(html,/action="\/devices\/projects\/native"/);
  const nativeForm=/<form[^>]*action="\/devices\/projects\/native"[\s\S]*?name="csrf" value="([^"]+)"/.exec(html);
  assert.ok(nativeForm,"Dedicated native consent form must have a new anti-CSRF token");
  const cookie=(page!.headers.get("set-cookie")??"").split(";")[0];
  const request=(operation:string,csrf:string,enabled=true,from=origin)=>
    new Request(origin+"/devices/projects/native",{
      method:"POST",
      headers:{Origin:from,"Content-Type":"application/x-www-form-urlencoded",Cookie:cookie},
      body:new URLSearchParams({
        project_id:project,device_id:f.ownId,operation,csrf,enabled:String(enabled)
      })
    });
  assert.equal((await devicesResponse(request("run_drc",nativeForm[1]!,true,
    "https://attacker.invalid"),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true}))?.status,403);
  assert.equal((await devicesResponse(request("write_board",nativeForm[1]!),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true}))?.status,400);
  assert.equal((await devicesResponse(request("project_board_counts",nativeForm[1]!),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true}))?.status,400);
  assert.doesNotMatch(html,/name="operation" value="project_board_counts"/,
    "Unimplemented local diagnostics must not appear as actionable controls");
  assert.deepEqual(attempts,[]);
  const success=await devicesResponse(request("run_drc",nativeForm[1]!),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true});
  assert.equal(success?.status,303);
  assert.equal(success?.headers.get("location"),"/projects?access=native-on");
  assert.deepEqual(attempts,["run_drc:true"]);
  const disabled=await devicesResponse(request("run_drc",nativeForm[1]!,false),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:true});
  assert.equal(disabled?.status,303);
  assert.deepEqual(attempts,["run_drc:true","run_drc:false"]);
  const absent=await devicesResponse(request("run_drc",nativeForm[1]!),f.identity,origin,devices,{enrollmentAvailable:true,managedRead:managed as never,nativeReadEnabled:false});
  assert.equal(absent?.status,405,"Production native switch is absent unless explicitly enabled");
});
