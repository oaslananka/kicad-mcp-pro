// Render the project card for the store listings: only the card, no chat around
// it, from the built page and the public demo project. Reads no account.
// Usage, after `npm run build`: node scripts/render-listing-screenshots.mjs
import {mkdir,readFile} from "node:fs/promises";
import {createServer} from "node:http";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";

const card=await readFile(new URL("../dist/project-review.html",import.meta.url),"utf8");
const output=fileURLToPath(new URL("../../../docs/assets/cloud-listing/",import.meta.url));
const ready={readAttemptReady:true,sessionNativeWriteMode:"advertised"};
const demo={id:"demo-1",alias:"led-indicator",connectorConnected:true,access:"edit",localMcp:ready};
const reference={id:"demo-2",alias:"esp32-c3-breakout",connectorConnected:true,access:"read",localMcp:ready};
const boardOpen={success:true,local_result:{structuredContent:{kicad:{ipcAvailable:true,livePcbContext:true}}}};
const shots=[
  {file:"projects.png",projects:[demo]},
  {file:"board-open.png",projects:[demo],click:"Check KiCad",wait:"KiCad has this board open."},
  {file:"read-only.png",projects:[demo,reference],click:reference.alias,wait:"Read only"}
];

// The smallest MCP Apps host: answer the handshake, then hand over one result.
function host({projects,editor}){
  const frame=document.querySelector("iframe");
  const send=message=>{frame.contentWindow.postMessage({jsonrpc:"2.0",...message},location.origin);};
  const answers={
    "ui/initialize":params=>({
      protocolVersion:params.protocolVersion,hostCapabilities:{serverTools:{}},
      hostInfo:{name:"listing-screenshots",version:"1.0.0"},hostContext:{theme:"light",displayMode:"inline"}
    }),
    "tools/call":()=>({content:[],structuredContent:editor})
  };
  addEventListener("message",({data,source})=>{
    if(source!==frame.contentWindow)return;
    if(data.method==="ui/notifications/initialized")
      send({method:"ui/notifications/tool-result",params:{content:[],structuredContent:{projects}}});
    if(data.id!==undefined&&answers[data.method])send({id:data.id,result:answers[data.method](data.params)});
  });
  frame.src="/card";
}

const pages={
  "/":"<!doctype html><title>Card</title><style>body{margin:0}iframe{border:0;width:620px;height:900px}</style><iframe></iframe>",
  "/card":card
};
const server=createServer((request,response)=>{
  const page=pages[request.url];
  response.writeHead(page?200:404,{"Content-Type":"text/html; charset=utf-8"}).end(page);
});
await new Promise(resolve=>{server.listen(0,"127.0.0.1",resolve);});
const browser=await chromium.launch();
try{
  await mkdir(output,{recursive:true});
  // Two device pixels for each CSS pixel: the stores ask for at least 1000 px.
  const context=await browser.newContext({viewport:{width:620,height:900},deviceScaleFactor:2,colorScheme:"light"});
  for(const {file,projects,click,wait} of shots){
    const page=await context.newPage();
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.evaluate(host,{projects,editor:boardOpen});
    const view=page.frameLocator("iframe");
    await view.getByText(projects[0].alias).first().waitFor();
    if(click){
      await view.getByRole("button",{name:click}).click();
      await view.getByText(wait).waitFor();
    }
    await view.locator("main").screenshot({path:join(output,file)});
    await page.close();
  }
}finally{
  await browser.close();
  server.close();
}
