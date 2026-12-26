import assert from "node:assert/strict";
import {randomUUID,timingSafeEqual} from "node:crypto";
import {test} from "node:test";
import type {BrowserIdentity} from "../src/browser.js";
import type {DeviceManagementPort} from "../src/devices.js";
import {devicesResponse} from "../src/devices.js";
import type {LocalFolderPort,NativeFolderSelection} from "../src/connector-ws.js";
import {renderLocalFolderPage} from "../src/local-folder-page.js";
import {validProjectAlias} from "../src/device-management.js";
import {ProjectLimitReached} from "../src/project-limit.js";

const origin="http://127.0.0.1:8787";
const deviceId=randomUUID();
const projectId=randomUUID();
const folderToken="an-opaque-native-token";
function sameFolderToken(a:string,b:string):boolean{
  const left=Buffer.from(a),right=Buffer.from(b);
  return left.length===right.length&&timingSafeEqual(left,right);
}

test("project paths share one serial Connector budget and are not fetched during read-only navigation",async()=>{
  const f=fixture();
  const ids=[randomUUID(),randomUUID()];
  const calls:string[]=[];
  let active=0;
  f.devices.listProjects=async()=>ids.map(id=>({id,deviceId,alias:id,enabled:true}));
  f.folders.getProjectPath=async(user,device,id)=>{
    assert.equal(user,owner);
    assert.equal(device,deviceId);
    active++;
    assert.equal(active,1,"a signed Connector permits only one local RPC at a time");
    await new Promise<void>(resolve=>setImmediate(resolve));
    calls.push(id);
    active--;
    return "C:/Fixtures/"+id+".kicad_pro";
  };
  const response=await f.route("/projects");
  assert.equal(response?.status,200);
  const html=await response!.text();
  for(const id of ids)assert.ok(html.includes("C:/Fixtures/"+id+".kicad_pro"));
  assert.deepEqual(calls,ids);
  await f.route("/projects?csrf-refresh=1");
  await f.route("/devices");
  assert.deepEqual(calls,ids,"refreshing a form or reading Computers must not inspect local paths");
});
const owner="local-dev-owner";
const folderName="\u00C7izim 2026";

function fixture(local=true,selection:NativeFolderSelection={
  status:"selected",folderId:folderToken,name:folderName,
  projects:[{id:folderToken,name:"Design"}]
}){
  let name="";
  let bindings=0;
  let removed=0;
  let chooserCalls=0;
  const identity={
    localDevSandbox:local,
    api:{getSession:async()=>({session:{id:"sandbox-session"},user:{id:owner}})},
    $context:Promise.resolve({secret:"a-secret-of-at-least-32-characters-for-tests"}),
    handler:async()=>new Response(null,{status:404})
  } as unknown as BrowserIdentity;
  const devices:DeviceManagementPort={
    list:async(u)=>u===owner?[{
      id:deviceId,alias:"Device & Lab",enabled:true,revoked:false,
      fingerprint:"d".repeat(64),createdAt:new Date()
    }]:[],
    createProject:async(u,d,alias)=>{
      if(u!==owner||d!==deviceId)return null;
      name=alias;return projectId;
    },
    renameProject:async(u,id,alias)=>{
      if(u!==owner||id!==projectId)return false;
      name=alias;return true;
    },
    deleteProject:async(u,id)=>{
      if(u===owner&&id===projectId){removed++;return true;}
      return false;
    },
    listProjects:async()=>name?[{id:projectId,deviceId,alias:name,enabled:true}]:[],
    revokeDevice:async()=>false
  };
  const listing={folderId:folderToken,name:folderName,parentId:null,project:true,
    more:false,folders:[]};
  const folders:LocalFolderPort={
    supportsBrowse:()=>true, // A compatible signed Connector fixture.
    getProjectPath:async()=>null,
    chooseFolder:async(u,d)=>{
      chooserCalls++;
      return u===owner&&d===deviceId?selection:null;
    },
    listFolder:async(u,d,token)=>{
      if(u!==owner||d!==deviceId)return null;
      if(sameFolderToken(token,folderToken))return listing;
      if(!local&&token==="root")return {
        folderId:"root",name:"This computer",parentId:null,project:false,
        more:false,folders:[{id:folderToken,name:folderName,project:true}]
      };
      return null;
    },
    bindFolder:async(u,d,token,id)=>{
      bindings++;
      return u===owner&&d===deviceId&&sameFolderToken(token,folderToken)&&id===projectId;
    }
  };
  const route=(url:string,request?:Request)=>
    devicesResponse(request??new Request(origin+url),identity,origin,devices,{enrollmentAvailable:true,deviceConnection:()=>true,localFolders:folders});
  return {route,listing,identity,devices,folders,getName:()=>name,
    bindings:()=>bindings,removed:()=>removed,chooserCalls:()=>chooserCalls};
}

function ownerPost(path:string,values:Record<string,string>,cookie:string,
  requestOrigin=origin):Request{
  return new Request(origin+path,{
    method:"POST",headers:{
      Origin:requestOrigin,"Content-Type":"application/x-www-form-urlencoded",
      Cookie:cookie
    },body:new URLSearchParams(values)
  });
}

async function beginSelection(f:ReturnType<typeof fixture>){
  const listing=await f.route("/projects");
  assert.equal(listing?.status,200);
  const html=await listing!.text();
  const csrf=/<form[^>]*action="\/devices\/projects\/browse"[^>]*[\s\S]*?name="csrf" value="([^"]+)"/.exec(html)?.[1];
  assert.ok(csrf);
  const cookie=listing!.headers.get("set-cookie")?.split(";")[0]??"";
  return f.route("/devices/projects/browse",ownerPost("/devices/projects/browse",
    {device_id:deviceId,csrf},cookie));
}

test("selected project confirmation is minimal and escapes the device folder label",()=>{
  const page=renderLocalFolderPage(deviceId,{
    status:"selected",name:"<em>evil</em>",folderId:folderToken,
    projects:[{id:folderToken,name:"Design"}]
  },[{id:folderToken,name:"Design",csrf:"csrf"}]);
  assert.match(page,/The full folder path stays on your computer/);
  assert.match(page,/name="alias"/);
  assert.match(page,/>Add project</);
  assert.match(page,/&lt;em&gt;evil&lt;\/em&gt;/);
  assert.ok(!page.includes("<em>evil</em>"));
  assert.doesNotMatch(page,/folder-browser-list|Choose a location|C:\\Users\\/);
});

test("signed local device picker supplies a default name, then owner confirms registration",async()=>{
  const f=fixture();
  const view=await beginSelection(f);
  assert.equal(view?.status,200);
  assert.equal(f.chooserCalls(),1);
  const text=await view!.text();
  assert.match(text,/The full folder path stays on your computer/);
  assert.match(text,/value="Design"/);
  assert.doesNotMatch(text,/folder-browser-list|C:\\Users\\/);
  const csrf=/name="csrf" value="([^"]+)"/.exec(text)?.[1];
  assert.ok(csrf);
  const cookie=view!.headers.get("set-cookie")?.split(";")[0]??"";
  const selected=await f.route("/devices/projects/select",ownerPost(
    "/devices/projects/select",{device_id:deviceId,folder_id:folderToken,
      alias:folderName,csrf},cookie
  ));
  assert.equal(selected?.status,303);
  assert.equal(f.getName(),folderName);
  assert.equal(f.bindings(),1);
  assert.equal(f.removed(),0);
});

test("a full plan is explained before a folder window opens, and again if the last place was just taken",async()=>{
  const full=fixture();
  full.devices.hasProjectRoom=async()=>false;
  const stopped=await beginSelection(full);
  assert.equal(stopped?.headers.get("location"),"/projects?limit=reached");
  assert.equal(full.chooserCalls(),0);
  assert.match(await (await full.route("/projects?limit=reached"))!.text(),/your plan has no room for another one/);

  const late=fixture();
  late.devices.hasProjectRoom=async()=>true;
  late.devices.createProject=async()=>{throw new ProjectLimitReached(2);};
  const view=await beginSelection(late);
  const csrf=/name="csrf" value="([^"]+)"/.exec(await view!.text())?.[1]??"";
  const refused=await late.route("/devices/projects/select",ownerPost("/devices/projects/select",
    {device_id:deviceId,folder_id:folderToken,alias:"Design",csrf},view!.headers.get("set-cookie")?.split(";")[0]??""));
  assert.equal(refused?.headers.get("location"),"/projects?limit=reached");
  assert.equal(late.bindings(),0);
});

test("only same-origin CSRF-proven POST may open the native picker",async()=>{
  const f=fixture();
  assert.equal((await f.route("/devices/projects/browse?device_id="+deviceId))?.status,303);
  assert.equal(f.chooserCalls(),0);
  const post=ownerPost("/devices/projects/browse",{
    device_id:deviceId,csrf:"bad"
  },"kicad-devices=bad");
  assert.equal((await f.route("/devices/projects/browse",post))?.status,403);
  assert.equal(f.chooserCalls(),0);
  const page=await f.route("/projects");
  const csrf=/<form[^>]*action="\/devices\/projects\/browse"[^>]*[\s\S]*?name="csrf" value="([^"]+)"/.exec(await page!.text())?.[1];
  assert.ok(csrf);
  const cookie=page!.headers.get("set-cookie")?.split(";")[0]??"";
  const forged=ownerPost("/devices/projects/browse",{device_id:deviceId,csrf},
    cookie,"https://attacker.invalid");
  assert.equal((await f.route("/devices/projects/browse",forged))?.status,403);
  assert.equal(f.chooserCalls(),0);
  const live=fixture(false);
  const badProduction=ownerPost("/devices/projects/browse",{
    device_id:deviceId,csrf:"bad"
  },"kicad-devices=bad");
  assert.equal((await live.route("/devices/projects/browse",badProduction))?.status,403);
  assert.equal(live.chooserCalls(),0);
});

test("cancel and invalid folder selection create no project",async()=>{
  for(const status of ["cancelled","invalid"] as const){
    const f=fixture(true,{status});
    const result=await beginSelection(f);
    assert.equal(result?.status,303);
    assert.equal(result?.headers.get("location"),"/projects?picker="+status);
    assert.equal(f.getName(),"");
    assert.equal(f.bindings(),0);
  }
});

test("rename changes only the owner's project display name",async()=>{
  const f=fixture();
  await f.devices.createProject?.(owner,deviceId,"First");
  const get=await f.route("/projects");
  assert.equal(get?.status,200);
  const html=await get!.text();
  const csrf=/<form[^>]*action="\/devices\/projects\/rename"[\s\S]*?name="csrf" value="([^"]+)"/.exec(html)?.[1];
  assert.ok(csrf);
  const cookie=get!.headers.get("set-cookie")?.split(";")[0]??"";
  const renamed=await f.route("/devices/projects/rename",ownerPost(
    "/devices/projects/rename",{project_id:projectId,alias:"Yeni Proje",csrf},cookie
  ));
  assert.equal(renamed?.status,303);
  assert.equal(f.getName(),"Yeni Proje");
  assert.equal(f.bindings(),0);
});

test("project names accept ordinary Unicode folder names, reject markup and traversal",()=>{
  for(const name of ["Motor-Board","\u015Eema 2026","KiCad (Rev A)","Board_1"]){
    assert.equal(validProjectAlias(name),true,name);
  }
  for(const name of ["../secret","<script>","\\device"," A","a/b","","x".repeat(70)]){
    assert.equal(validProjectAlias(name),false,name);
  }
});

test("two .kicad_pro files in one selected folder are separate project choices",()=>{
  const folder={status:"selected" as const,name:"Circuit Family",folderId:"token-A",
    projects:[{id:"token-A",name:"MainBoard"},{id:"token-B",name:"Antenna"}]};
  const html=renderLocalFolderPage(deviceId,folder,[
    {id:"token-A",name:"MainBoard",csrf:"csrf-A"},
    {id:"token-B",name:"Antenna",csrf:"csrf-B"}
  ]);
  assert.match(html,/This folder has 2 KiCad projects/);
  assert.match(html,/MainBoard.kicad_pro/);
  assert.match(html,/Antenna.kicad_pro/);
  assert.equal((html.match(/action="\/devices\/projects\/select"/g)||[]).length,2);
  assert.match(html,/value="token-A"/);
  assert.match(html,/value="token-B"/);
  assert.match(html,/value="MainBoard"/);
  assert.match(html,/value="Antenna"/);
  assert.doesNotMatch(html,/C:\\Users\\|folder-browser-list/);
});

test("production owner opens native Windows folder chooser and saves only chosen folder token",async()=>{
  const f=fixture(false);
  const view=await beginSelection(f);
  assert.equal(view?.status,200);
  assert.equal(f.chooserCalls(),1,"signed production Connector must invoke native directory selection");
  const html=await view!.text();
  assert.match(html,/The full folder path stays on your computer/);
  assert.match(html,new RegExp(folderName));
  assert.doesNotMatch(html,/action="\/devices\/projects\/folders"/);
  assert.doesNotMatch(html,/C:\\Users\\|\.kicad_sch/);
  const select=html.slice(html.indexOf('action="/devices/projects/select"'));
  const proof=/name="csrf" value="([^"]+)"/.exec(select)?.[1];
  assert.ok(proof);
  const cookie=view!.headers.get("set-cookie")?.split(";")[0]??"";
  const result=await f.route("/devices/projects/select",ownerPost(
    "/devices/projects/select",{device_id:deviceId,folder_id:folderToken,
      alias:folderName,csrf:proof},cookie));
  assert.equal(result?.status,303);
  assert.equal(f.bindings(),1);
  assert.equal(f.getName(),folderName);
  assert.equal(f.removed(),0);
});

test("production native dialog cancel never registers a project",async()=>{
  const f=fixture(false,{status:"cancelled"});
  const response=await beginSelection(f);
  assert.equal(response?.status,303);
  assert.equal(response?.headers.get("location"),"/projects?picker=cancelled");
  assert.equal(f.chooserCalls(),1);
  assert.equal(f.bindings(),0);
});

test("obsolete browser folder navigation is unavailable",async()=>{
  const f=fixture(false);
  const request=ownerPost("/devices/projects/folders",
    {device_id:deviceId,folder_id:"root",csrf:"not-valid"},"kicad-devices=bad");
  assert.equal(await f.route("/devices/projects/folders",request),null);
  assert.equal(f.bindings(),0);
});

test("adding a project saves only the access that each app was approved for",async()=>{
  const editor="https://editor.example/client.json",reader="https://reader.example/client.json";
  const add=async(access:ReadonlyArray<readonly [string,string]>,saved=true)=>{
    const f=fixture(false);
    const grants:Array<readonly [string,string,boolean,string|undefined]>=[];
    const identity={...f.identity,api:{...f.identity.api,getOAuthConsents:async()=>[
      {id:"1",userId:owner,clientId:editor,scopes:["projects:read","projects:write"]},
      {id:"2",userId:owner,clientId:reader,scopes:["projects:read"]},
      {id:"3",userId:"somebody-else",clientId:"https://foreign.example/client.json",scopes:["projects:read"]}
    ]}} as unknown as BrowserIdentity;
    const services={enrollmentAvailable:true,deviceConnection:()=>true,localFolders:f.folders,nativeWriteAvailable:true,
      grants:{listBrowserGrants:async()=>[],setBrowserGrant:async(user:string,project:string,client:string,enabled:boolean,mode?:string)=>{
        assert.deepEqual([user,project],[owner,projectId]);
        grants.push([client,project,enabled,mode]);return saved;
      }}} as Parameters<typeof devicesResponse>[4];
    const route=(request:Request)=>devicesResponse(request,identity,origin,f.devices,services);
    const list=await route(new Request(origin+"/projects"));
    const browse=/<form[^>]*action="\/devices\/projects\/browse"[\s\S]*?name="csrf" value="([^"]+)"/.exec(await list!.text())?.[1]??"";
    const view=await route(ownerPost("/devices/projects/browse",{device_id:deviceId,csrf:browse},
      list!.headers.get("set-cookie")?.split(";")[0]??""));
    const html=await view!.text();
    const csrf=/name="csrf" value="([^"]+)"/.exec(html)?.[1]??"";
    const body=new URLSearchParams({device_id:deviceId,folder_id:folderToken,alias:"Board",csrf});
    for(const [client,mode] of access)body.append("access:"+client,mode);
    const reply=await route(new Request(origin+"/devices/projects/select",{method:"POST",headers:{Origin:origin,
      "Content-Type":"application/x-www-form-urlencoded",Cookie:view!.headers.get("set-cookie")?.split(";")[0]??""},body}));
    return {html,status:reply?.status,location:reply?.headers.get("location"),name:f.getName(),
      grants:grants.map(([client,,enabled,mode])=>[client,enabled,mode])};
  };
  const good=await add([[editor,"write"],[reader,"off"]]);
  assert.match(good.html,/name="access:https:\/\/editor\.example\/client\.json"/);
  assert.doesNotMatch(good.html,/foreign\.example/);
  const readerChoice=(good.html.match(/<input[^>]*>/g)??[]).find(tag=>tag.includes("reader.example")&&tag.includes('value="write"'));
  assert.match(readerChoice??"",/disabled/);
  assert.equal(good.location,"/projects?project-added=1");
  assert.deepEqual(good.grants,[[editor,true,"write"]]);
  // A form can name anything: only the server's own approvals count.
  for(const forged of [[reader,"write"],["https://foreign.example/client.json","readonly"],["https://never-connected.example","readonly"]] as const){
    const result=await add([forged]);
    assert.equal(result.location,"/projects?access=incomplete",forged[0]);
    assert.deepEqual(result.grants,[]);
  }
  assert.equal((await add([[editor,"readonly"]],false)).location,"/projects?access=incomplete");
  for(const invalid of [[[editor,"admin"]],[["","write"]],[[editor,"write"],[editor,"off"]],
    Array.from({length:21},(_,index)=>["https://app-"+index+".example","off"] as const)] as ReadonlyArray<ReadonlyArray<readonly [string,string]>>){
    const result=await add(invalid);
    assert.equal(result.status,400);
    assert.equal(result.name,"","a refused form adds no project");
  }
});
