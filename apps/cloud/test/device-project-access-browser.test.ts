import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {createServer} from "node:http";
import {test} from "node:test";
import {chromium} from "playwright";
import {renderProjectsPage} from "../src/projects-ui.js";
import {deviceProjectsClient} from "../src/device-projects-client.js";
import {uiCss} from "../src/ui-styles.js";

test("browser changes one project's app access in one click and refreshes stale forms safely",async()=>{
  const deviceId=randomUUID(),projectId=randomUUID();
  const chatgpt="https://chatgpt.com/oauth/client.json";
  const claude="https://claude.ai/oauth/client.json";
  const device={id:deviceId,alias:"Owner computer",enabled:true,revoked:false,
    fingerprint:"fixture",createdAt:new Date(),csrf:"device",connectionState:"connected" as const};
  let saved:"off"|"readonly"|"write"="off",writeConsent=true,refreshes=0;
  let csrf="stale";
  const posts:Array<Record<string,string>>=[];
  const server=createServer(async(req,res)=>{
    const url=new URL(req.url??"/","http://127.0.0.1");
    if(req.method==="GET"&&url.pathname==="/projects"){
      if(url.searchParams.has("csrf-refresh")){
        refreshes++;
        csrf=String(Date.now())+".fixture-"+refreshes;
      }
      const html=renderProjectsPage([device],undefined,true,{
        projects:[{id:projectId,deviceId,alias:"Scratch PCB",enabled:true,grantCsrf:csrf}],
        clients:[chatgpt,claude],writeClients:writeConsent?[chatgpt]:[],
        savedGrants:saved==="off"?[]:[{projectId,clientId:chatgpt,maxMode:saved}],
        nativeWriteAvailable:true
      });
      res.writeHead(200,{"content-type":"text/html; charset=utf-8"});res.end(html);return;
    }
    if(req.method==="GET"&&url.pathname==="/assets/device-projects.js"){
      res.writeHead(200,{"content-type":"text/javascript"});res.end(deviceProjectsClient);return;
    }
    if(req.method==="GET"&&url.pathname==="/assets/ui.css"){
      res.writeHead(200,{"content-type":"text/css"});res.end(uiCss);return;
    }
    if(req.method==="POST"&&url.pathname==="/devices/projects/grant"){
      const chunks:Buffer[]=[];
      for await(const chunk of req)chunks.push(Buffer.from(chunk));
      const fields=Object.fromEntries(new URLSearchParams(Buffer.concat(chunks).toString()));
      posts.push(fields);
      if(fields.csrf!==csrf||fields.project_id!==projectId||fields.client_id!==chatgpt||
        !["off","readonly","write"].includes(fields.access)||
        (fields.access==="write"&&!writeConsent)){
        res.writeHead(403);res.end();return;
      }
      saved=fields.access as typeof saved;
      res.writeHead(303,{location:"/projects"});res.end();return;
    }
    res.writeHead(404);res.end();
  });
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try{
    const address=server.address();
    assert.ok(address&&typeof address!=="string");
    browser=await chromium.launch({channel:"chrome",headless:true});
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    await page.goto("http://127.0.0.1:"+address.port+"/projects");
    const app=page.getByRole("form",{name:"ChatGPT access to Scratch PCB"});
    const other=page.getByRole("form",{name:"Claude access to Scratch PCB"});
    assert.equal(await app.getByRole("button",{name:"Off",exact:true}).getAttribute("aria-pressed"),"true");
    assert.equal(await other.getByRole("button",{name:"Edit",exact:true}).isDisabled(),true);
    for(const [name,access] of [["Edit","write"],["Read","readonly"],["Off","off"]]){
      const before=posts.length;
      await Promise.all([
        page.waitForNavigation(),
        app.getByRole("button",{name,exact:true}).click()
      ]);
      assert.equal(posts.length,before+1);
      assert.deepEqual(posts.at(-1),{project_id:projectId,client_id:chatgpt,csrf,access});
      assert.equal(await app.getByRole("button",{name,exact:true}).getAttribute("aria-pressed"),"true");
    }
    assert.equal(refreshes,3);
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    assert.ok(await app.getByRole("button",{name:"Edit",exact:true}).isVisible());
    // Scope disappears in another session while the stale page is still open.
    writeConsent=false;
    await app.getByRole("button",{name:"Edit",exact:true}).click();
    await app.getByRole("alert").waitFor();
    assert.equal(posts.length,3,"never submit a stale choice after scope revocation");
    assert.equal(saved,"off");
    assert.equal(refreshes,4);
  }finally{
    await browser?.close();
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
});
