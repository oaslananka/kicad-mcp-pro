import assert from "node:assert/strict";
import {test} from "node:test";
import {chromium,type Browser,type BrowserContext,type Page} from "playwright";
import type {AddressInfo} from "node:net";
import {createHttpServer} from "../src/http.js";
import type {Config} from "../src/config.js";
import type {Inventory} from "../src/store.js";
import type {BrowserIdentity} from "../src/browser.js";

test("real browser preserves explicit theme across reload and honors system only when selected",async()=>{
  const config:Config={host:"127.0.0.1",port:0,publicOrigin:"http://127.0.0.1",
    issuer:"https://issuer.example",jwksUrl:"https://issuer.example/keys",
    audience:"http://127.0.0.1/mcp",databaseUrl:"unused",allowedOrigins:[],managementClientId:"fixture"};
  const inventory:Inventory={
    async isAccessTokenAllowed(){return false},
    async listDevices(){return []},async listProjects(){return []},async getProject(){return null}
  };
  const identity={
    handler:async()=>new Response(null,{status:404}),
    api:{getSession:async()=>({user:{name:"Fixture Engineer"}})}
  } as unknown as BrowserIdentity;
  const server=createHttpServer(config,inventory,async()=>{throw new Error("fixture has no tokens")},{identity});
  await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
  const origin="http://127.0.0.1:"+(server.address() as AddressInfo).port;
  config.publicOrigin=origin;
  let browser:Browser|undefined;
  try{
    browser=await chromium.launch({channel:"chrome",headless:true});
    for(const width of [1440,390,320]){
      const context:BrowserContext=await browser.newContext({viewport:{width,height:900},colorScheme:"light",javaScriptEnabled:false});
      const page:Page=await context.newPage();
      await page.goto(origin);
      const theme=()=>page.locator("html").getAttribute("data-theme");
      const background=()=>page.locator("body").evaluate(el=>getComputedStyle(el).backgroundColor);
      const overflow=()=>page.locator("html").evaluate(el=>el.scrollWidth-el.clientWidth);
      assert.equal(await theme(),"dark");
      assert.equal(await background(),"rgb(11, 17, 23)");
      const picker=page.locator(".appearance-picker");
      const choose=async(name:string)=>{
        await picker.locator("summary").click();
        const button=picker.getByRole("button",{name,exact:true});
        assert.ok(await button.isVisible());
        assert.ok(await overflow()<=1,"theme menu must not overflow the viewport");
        await Promise.all([page.waitForNavigation(),button.click()]);
      };
      await choose("Light");
      assert.equal(await theme(),"light");
      assert.equal(await background(),"rgb(246, 248, 250)");
      await page.reload();
      assert.equal(await theme(),"light");
      await page.goto(origin+"/sign-in");
      assert.equal(await theme(),"light");
      await page.goto(origin+"/settings");
      assert.equal(await theme(),"light");
      await choose("System");
      assert.equal(new URL(page.url()).pathname,"/settings");
      assert.equal(await background(),"rgb(246, 248, 250)");
      await page.emulateMedia({colorScheme:"dark"});
      assert.equal(await background(),"rgb(11, 17, 23)");
      await choose("Dark");
      await page.goto(origin);
      await page.emulateMedia({colorScheme:"light"});
      await page.reload();
      assert.equal(await theme(),"dark");
      assert.equal(await background(),"rgb(11, 17, 23)");
      assert.ok(await overflow()<=1,"page must not overflow");
      await context.close();
    }
  }finally{
    await browser?.close();
    await new Promise<void>((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
  }
});
