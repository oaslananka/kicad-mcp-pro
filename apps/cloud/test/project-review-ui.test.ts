import assert from "node:assert/strict";
import {test} from "node:test";
import {readFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {runInNewContext, Script} from "node:vm";
import {transformSync} from "esbuild";
import {mountProjectReview,type ReviewApp} from "../src/project-review-view.js";
const template=readFileSync(fileURLToPath(new URL("../src/project-review.html",import.meta.url)),"utf8");
const source=(name:string)=>readFileSync(fileURLToPath(new URL(`../src/${name}`,import.meta.url)),"utf8");
const entry=source("project-review-app.ts");
const script=entry+source("project-review-view.ts");

test("portable MCP App presents an accessible, host-adaptive project review",()=>{
  assert.match(template,/<title>KiCad Project Review<\/title>/);
  assert.match(template,/name="viewport"/);
  assert.match(template,/role="status" aria-live="polite"/);
  assert.match(template,/id="details"[^>]*hidden/);
  assert.match(template,/id="project-name"/);
  assert.match(template,/id="project-connection"/);
  assert.match(template,/id="refresh"[^>]*disabled/);
  assert.match(template,/id="check-editor"[^>]*disabled/);
  assert.match(template,/id="editor-status"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(template,/@media\s*\(prefers-color-scheme:\s*light\)/);
  assert.match(template,/--color-text-primary/);
  assert.match(template,/min-height:\s*44px/);
  assert.doesNotMatch(template,/@import|url\(https?:/i);
  assert.match(script,/new App\(/);
  assert.match(script,/\.ontoolresult\s*=/);
  assert.match(script,/\.callServerTool\(/);
  assert.match(script,/onhostcontextchanged/,"host theme, styles and safe areas are honoured");
  assert.match(script,/applyDocumentTheme/);
  assert.match(template,/data-theme="light"/);
  assert.match(template,/--safe-top/);
  assert.doesNotMatch(template,/color-border-default/,"use spec variable names");
  assert.match(script,/\.textContent\s*=/);
  assert.match(script,/"readAttemptReady"\)===true/,"only a ready bridge is offered a check");
  assert.match(script,/mode==="not_advertised"/);
  assert.match(script,/"sessionNativeWriteMode"\)==="advertised"/);
  assert.match(script,/Editing is off for this session/);
  assert.match(script,/choose Edit under Projects/);
  assert.match(script,/name:"get_project_editor_status"/);
  assert.doesNotMatch(script,/name:"local_mcp_read"/);
  assert.doesNotMatch(script,/name:"local_mcp_catalog"/);
  assert.doesNotMatch(script,/name:"local_mcp_write"/);
  assert.doesNotMatch(script,/pcb_move_footprint/);
  assert.match(template,/>Check KiCad<\/button>/);
  assert.match(template,/KiCad MCP Cloud/);
  assert.doesNotMatch(template,/KiCad MCP \? Cloud/);
  assert.match(script,/Update the Connector/);
  assert.doesNotMatch(template,/No PCB content or editing/,"editing exists now");
  assert.doesNotMatch(template,/background-size/,"no decorative grid behind the text");
  assert.doesNotMatch(script,/innerHTML\s*=/);
});

type Snapshot={structuredContent?:unknown};
type ServerCall={name:string;arguments:{project_id:string;tool_name?:string;arguments?:Record<string,unknown>}};
type StubNode={
  disabled:boolean;hidden:boolean;textContent:string;className:string;
  click?:()=>Promise<void>;
  addEventListener:(name:string,fn:()=>void)=>void;
  dataset:Record<string,string>;
  children:StubNode[];replaceChildren:(...next:StubNode[])=>void;
  setAttribute:(key:string,value:string)=>void;attributes:Record<string,string>;
};

// Click handlers start async work; let it finish before asserting.
const settle=()=>new Promise<void>(resolve=>{setImmediate(resolve);});
function stubNode():StubNode{
  const node:StubNode={
    disabled:true,hidden:true,textContent:"",className:"",dataset:{},
    addEventListener(name,fn){if(name==="click")node.click=async()=>{fn();await settle();};},
    children:[],replaceChildren(...next){node.children=next;},
    setAttribute(key,value){node.attributes[key]=value;},attributes:{}
  };
  return node;
}
function createReviewHarness(){
  const ids=["status","details","refresh","check-editor","editor-status",
    "project-name","project-connection","project-access","projects"];
  const nodes=Object.fromEntries(ids.map(id=>[id,stubNode()])) as Record<string,StubNode>;
  const calls:ServerCall[]=[];
  let request:(_call:ServerCall)=>Promise<Snapshot>=async()=>({structuredContent:{available:true,tools:[]}});
  const app={
    ontoolresult:undefined as undefined|((result:Snapshot)=>void),
    async callServerTool(call:ServerCall){
      calls.push(call);
      return await request(call);
    }
  };
  const card=mountProjectReview(app as unknown as ReviewApp,
    {getElementById:(id:string)=>nodes[id],createElement:stubNode} as unknown as Document);
  const project=(mode:"advertised"|"not_advertised"|"unverified")=>({
    structuredContent:{project:{
      id:"22222222-2222-4222-8222-222222222222",
      alias:"Safe temporary board",connectorConnected:true,
      localMcp:{readAttemptReady:true,sessionNativeWriteMode:mode}
    }}
  });
  return {app,card,nodes,calls,project,setRequest(fn:(call:ServerCall)=>Promise<Snapshot>){request=fn;}};
}

test("PCB editor check is available without native write and checks real read-only IPC",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("not_advertised"));
  assert.equal(h.nodes["check-editor"].disabled,false);
  h.setRequest(async()=>({structuredContent:{success:true,local_result:{
    isError:false,structuredContent:{
      kicad:{ipcAvailable:false,livePcbContext:false}
    }
  }}}));
  await h.nodes["check-editor"].click?.();
  assert.equal(h.calls.length,1);
  assert.equal(h.calls[0]?.name,"get_project_editor_status");
  assert.equal(h.calls[0]?.arguments.tool_name,undefined);
  assert.equal(h.calls[0]?.arguments.project_id,"22222222-2222-4222-8222-222222222222");
  assert.match(h.nodes["editor-status"].textContent,/Open this project's board in KiCad/);
  assert.equal(h.nodes["check-editor"].disabled,false);
  assert.equal(h.calls.some(call=>call.name==="local_mcp_catalog"),false);
});

test("PCB Editor status uses only a scoped widget READ without cataloguing WRITE",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("advertised"));
  h.setRequest(async()=>({structuredContent:{success:true,local_result:{
    isError:false,structuredContent:{kicad:{ipcAvailable:true,livePcbContext:true}}
  }}}));
  await h.nodes["check-editor"].click?.();
  assert.equal(h.calls.length,1);
  assert.equal(h.calls[0]?.name,"get_project_editor_status");
  assert.match(h.nodes["editor-status"].textContent,/KiCad has this board open/);
  assert.equal(h.calls.some(call=>call.name==="local_mcp_catalog"||call.name==="local_mcp_write"),false);

  h.app.ontoolresult?.(h.project("not_advertised"));
  await h.nodes["check-editor"].click?.();
  assert.match(h.nodes["editor-status"].textContent,/Editing is off for this session/);
  assert.equal(h.calls.every(call=>call.name==="get_project_editor_status"),true);
  h.setRequest(async()=>{throw Error("secret/private-path");});
  await h.nodes["check-editor"].click?.();
  assert.match(h.nodes["editor-status"].textContent,/Could not check KiCad/);
  assert.doesNotMatch(h.nodes["editor-status"].textContent,/secret/);
});

test("a refused or malformed local engine reply does not claim KiCad readiness",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("advertised"));
  for(const result of [
    {structuredContent:{success:false,local_result:{}}},
    {structuredContent:{success:true,local_result:{isError:true,
      structuredContent:{kicad:{ipcAvailable:true,livePcbContext:true}}}}},
    {structuredContent:{success:true,local_result:{structuredContent:{kicad:{
      ipcAvailable:"yes",livePcbContext:true
    }}}}}
  ]){
    h.setRequest(async()=>result);
    await h.nodes["check-editor"].click?.();
    assert.match(h.nodes["editor-status"].textContent,/Could not check KiCad/);
  }
  assert.equal(h.calls.every(call=>call.name==="get_project_editor_status"),true);
  h.setRequest(async()=>({structuredContent:{
    success:true,local_result:{isError:true,structuredContent:{
      success:false,reason:"local_mcp_read_timeout",
      diagnostics:"PRIVATE_PATH_DO_NOT_RENDER"
    }}
  }}));
  await h.nodes["check-editor"].click?.();
  assert.match(h.nodes["editor-status"].textContent,/KiCad did not answer in time/);
  assert.match(h.nodes["editor-status"].textContent,/Try again/);
  assert.doesNotMatch(h.nodes["editor-status"].textContent,/PRIVATE_PATH|re-pair your device/);
});

test("a revoked project invalidates in-flight PCB editor tool discovery",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("advertised"));
  let finish:(value:Snapshot)=>void=()=>{throw Error("missing resolver");};
  h.setRequest(()=>new Promise<Snapshot>(resolve=>{finish=resolve;}));
  const pending=h.nodes["check-editor"].click?.();
  assert.equal(h.nodes["check-editor"].disabled,true);
  h.app.ontoolresult?.({structuredContent:{}});
  finish({structuredContent:{success:true,local_result:{isError:false,
    structuredContent:{kicad:{ipcAvailable:true,livePcbContext:true}}}}});
  await pending;
  assert.equal(h.nodes["editor-status"].hidden,true);
  assert.equal(h.nodes["check-editor"].disabled,true);
  assert.match(h.nodes["status"].textContent,/Project unavailable/);
});

test("several shared projects are listed and can be switched",async()=>{
  const h=createReviewHarness();
  const entry=(id:string,alias:string,online:boolean,access:"read"|"edit")=>({
    id,alias,connectorConnected:online,access,
    localMcp:{readAttemptReady:online,sessionNativeWriteMode:online?"advertised":"unverified"}});
  h.app.ontoolresult?.({structuredContent:{projects:[
    entry("11111111-1111-4111-8111-111111111111","Offline board",false,"read"),
    entry("22222222-2222-4222-8222-222222222222","Online board",true,"edit")
  ]}});
  assert.doesNotMatch(h.nodes["status"].textContent,/unavailable/i);
  assert.equal(h.nodes["project-name"].textContent,"Online board","an online project first");
  assert.equal(h.nodes["project-access"].textContent,"Read and edit");
  const choices=h.nodes["projects"].children;
  assert.deepEqual(choices.map(choice=>choice.textContent),["Offline board","Online board"]);
  assert.equal(h.nodes["projects"].hidden,false);
  assert.equal(choices[1]?.attributes["aria-pressed"],"true");
  await choices[0]?.click?.();
  assert.equal(h.nodes["project-name"].textContent,"Offline board");
  assert.equal(h.nodes["project-access"].textContent,"Read only");
  assert.equal(h.nodes["check-editor"].disabled,true);
  assert.match(h.nodes["status"].textContent,/offline/i);
});

test("no shared project explains how to share one",()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.({structuredContent:{projects:[]}});
  assert.match(h.nodes["status"].textContent,/No project is shared with this app/);
  assert.equal(h.nodes["details"].hidden,true);
  assert.equal(h.nodes["projects"].hidden,true);
});

test("refresh reloads the granted projects and clears the card when it cannot",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("advertised"));
  h.setRequest(async()=>({structuredContent:{projects:[{
    id:"22222222-2222-4222-8222-222222222222",alias:"Renamed board",connectorConnected:true,
    access:"edit",localMcp:{readAttemptReady:true,sessionNativeWriteMode:"advertised"}}]}}));
  await h.nodes["refresh"].click?.();
  assert.equal(h.calls.at(-1)?.name,"list_projects");
  assert.equal(h.nodes["project-name"].textContent,"Renamed board");
  assert.match(h.nodes["status"].textContent,/backs up the project before each change/);
  h.setRequest(async()=>{throw Error("private transport detail");});
  await h.nodes["refresh"].click?.();
  assert.match(h.nodes["status"].textContent,/Could not refresh/);
  assert.equal(h.nodes["details"].hidden,true);
  assert.equal(h.nodes["project-name"].textContent,"");
});

test("an outdated Connector is named as the thing to update",()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.({structuredContent:{project:{
    id:"22222222-2222-4222-8222-222222222222",connectorConnected:true,
    localMcp:{readAttemptReady:false,state:"connector_mcp_unavailable"}}}});
  assert.match(h.nodes["status"].textContent,/Update the Connector/);
  assert.equal(h.nodes["project-name"].textContent,"Unnamed project");
});

test("a host that cannot show the card records only the error class",async()=>{
  const h=createReviewHarness();
  h.app.ontoolresult?.(h.project("advertised"));
  h.card.unavailable(new TypeError("private host detail"));
  assert.match(h.nodes["status"].textContent,/cannot display the interactive view/);
  assert.equal(h.nodes["status"].dataset.hostError,"TypeError");
  assert.equal(h.nodes["details"].hidden,true);

  // The entry script mounts the view and hands it a failed host connection.
  const reported:unknown[]=[];
  class FailingApp{
    connect(){return Promise.reject(new TypeError("private host detail"));}
    getHostContext(){return undefined;}
  }
  runInNewContext(transformSync(entry,{loader:"ts",format:"cjs"}).code,{
    require(id:string){
      if(id==="@modelcontextprotocol/ext-apps")
        return {App:FailingApp,applyDocumentTheme(){},applyHostStyleVariables(){},applyHostFonts(){}};
      if(id==="./project-review-view.js")
        return {mountProjectReview:()=>({unavailable:(error:unknown)=>{reported.push(error);}})};
      throw new Error("unexpected import");
    },
    document:{}
  });
  await settle();
  assert.equal(reported.length,1);
});

test("generated project review HTML contains valid inline JavaScript",()=>{
  const rendered=readFileSync(fileURLToPath(new URL("../dist/project-review.html",import.meta.url)),"utf8");
  assert.match(rendered,/<title>KiCad Project Review<\/title>/);
  const scriptMatch=rendered.match(/<script>([\s\S]*?)<\/script>/i);
  assert.ok(scriptMatch,"Expected one inline MCP App script");
  assert.equal((rendered.match(/<script\b/gi)||[]).length,1,
    "Bundled script must not inject extra HTML script elements");
  assert.doesNotMatch(rendered,/\/\*__PROJECT_REVIEW_BUNDLE__\*\//,
    "Source marker must be completely replaced");
  assert.doesNotThrow(()=>new Script(scriptMatch[1]),
    "Bundled MCP App JavaScript must parse after HTML template injection");
});
