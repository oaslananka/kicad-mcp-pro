import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {createServer} from "node:http";
import type {AddressInfo} from "node:net";
import {test} from "node:test";
import {chromium} from "playwright";
import {deviceProjectsClient} from "../src/device-projects-client.js";
import {renderProjectsPage} from "../src/projects-ui.js";
import {uiCss} from "../src/ui-styles.js";
import type {Device,Project} from "../src/workspace-view.js";

const deviceId=randomUUID();
const device:Device={id:deviceId,alias:"Studio PC",enabled:true,revoked:false,fingerprint:"fixture",
  createdAt:new Date(),csrf:"csrf",browseCsrf:"csrf",connectionState:"connected"};
const project:Project={id:randomUUID(),deviceId,alias:"Motor controller",enabled:true,managedEnabled:true,
  grantCsrf:"csrf",renameCsrf:"csrf",deleteCsrf:"csrf",managedCsrf:"csrf"};

test("in a real browser the setup continues by itself, and the project options work by keyboard",async()=>{
  let devices:Device[]=[],projects:Project[]=[],checks=0;
  const server=createServer((req,res)=>{
    const url=new URL(req.url??"/","http://127.0.0.1");
    if(url.pathname==="/projects"){
      if(url.searchParams.has("csrf-refresh"))checks++;
      res.writeHead(200,{"content-type":"text/html; charset=utf-8"});
      res.end(renderProjectsPage(devices,undefined,true,{projects,endpoint:"https://cloud.example.test/mcp"}));
    }else if(url.pathname==="/assets/device-projects.js"){
      res.writeHead(200,{"content-type":"text/javascript"});res.end(deviceProjectsClient);
    }else if(url.pathname==="/assets/ui.css"){
      res.writeHead(200,{"content-type":"text/css"});res.end(uiCss);
    }else{res.writeHead(404);res.end();}
  });
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try{
    browser=await chromium.launch({channel:"chrome",headless:true});
    const page=await browser.newPage({viewport:{width:1280,height:900}});
    const step=()=>page.locator(".path").getAttribute("data-next-step");
    await page.clock.install();
    await page.goto("http://127.0.0.1:"+(server.address() as AddressInfo).port+"/projects");
    assert.equal(await step(),"computer");
    const first=page.waitForResponse(response=>response.url().includes("csrf-refresh"));
    await page.clock.runFor(5000);
    await first;
    assert.equal(await step(),"computer","nothing changed, so the page stays as it is");
    devices=[device];
    const reloaded=page.waitForURL("**/projects",{waitUntil:"load"});
    const second=page.waitForResponse(response=>response.url().includes("csrf-refresh"));
    await page.clock.runFor(5000);
    await second;await reloaded;
    await page.locator('.path[data-next-step="project"]').waitFor();
    const settled=checks;
    await page.clock.runFor(20_000);
    assert.equal(checks,settled,"the page does not ask again when the next step is the person's");

    projects=[project];
    await page.reload();
    const options=page.getByRole("button",{name:"Options for Motor controller"});
    await options.focus();
    await page.keyboard.press("Enter");
    const dialog=page.getByRole("dialog",{name:"Motor controller"});
    await dialog.waitFor();
    assert.ok(await dialog.getByRole("button",{name:"Pause"}).isVisible());
    assert.ok(await dialog.getByRole("button",{name:"Remove"}).isVisible());
    await page.keyboard.press("Escape");
    assert.equal(await dialog.isVisible(),false);
    assert.ok(await options.evaluate(button=>button===document.activeElement),"focus returns to the button");
    for(const width of [390,320]){
      await page.setViewportSize({width,height:800});
      await options.click();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),"no overflow at "+width);
      await page.keyboard.press("Escape");
    }
  }finally{
    await browser?.close();
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
});

test("in a real browser, Pause, Resume and the check permission send the chosen state",async()=>{
  const state={paused:false,native:false};
  const posts:Array<Record<string,string>>=[];
  let refreshes=0;
  const server=createServer(async(req,res)=>{
    const url=new URL(req.url??"/","http://127.0.0.1");
    if(req.method==="POST"){
      const chunks:Buffer[]=[];
      for await(const chunk of req)chunks.push(Buffer.from(chunk));
      const fields=Object.fromEntries(new URLSearchParams(Buffer.concat(chunks).toString()));
      posts.push({path:url.pathname,...fields});
      if(url.pathname.endsWith("/managed"))state.paused=fields.enabled==="false";
      else state.native=fields.enabled==="true";
      res.writeHead(303,{location:"/projects"});res.end();
    }else if(url.pathname==="/projects"){
      if(url.searchParams.has("csrf-refresh"))refreshes++;
      const token=String(Date.now())+".fixture-"+refreshes;
      res.writeHead(200,{"content-type":"text/html; charset=utf-8"});
      res.end(renderProjectsPage([device],undefined,true,{endpoint:"https://cloud.example.test/mcp",
        projects:[{...project,managedCsrf:token,nativeCsrf:token,paused:state.paused,
          managedEnabled:!state.paused,nativeEnabled:state.native?["run_drc"]:[]}]}));
    }else if(url.pathname==="/assets/device-projects.js"){
      res.writeHead(200,{"content-type":"text/javascript"});res.end(deviceProjectsClient);
    }else{res.writeHead(404);res.end();}
  });
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try{
    browser=await chromium.launch({channel:"chrome",headless:true});
    const page=await browser.newPage();
    await page.goto("http://127.0.0.1:"+(server.address() as AddressInfo).port+"/projects");
    for(const [button,path,enabled] of [
      ["Turn on","/devices/projects/native","true"],["Turn off","/devices/projects/native","false"],
      ["Pause","/devices/projects/managed","false"],["Resume","/devices/projects/managed","true"]
    ] as const){
      await page.getByRole("button",{name:"Options for Motor controller"}).click();
      await Promise.all([page.waitForNavigation(),
        page.getByRole("dialog").getByRole("button",{name:button,exact:true}).click()]);
      const {csrf,...sent}=posts.at(-1)!;
      assert.match(csrf??"",/fixture-/,"the form sends the refreshed token");
      assert.deepEqual(sent,{path,project_id:project.id,device_id:deviceId,enabled,
        ...(path.endsWith("/native")?{operation:"run_drc"}:{})},button);
    }
  }finally{
    await browser?.close();
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
});
