import assert from "node:assert/strict";
import {test} from "node:test";
import type {AddressInfo} from "node:net";
import {CLOUD_DIRECT_TOOLS} from "../src/cloud-direct-tool-contracts.generated.js";
import type {Config} from "../src/config.js";
import {createHttpServer,type CloudHttpServices} from "../src/http.js";
import {RequestLimit,limitCalls,nextMonth,requestsThisMonth} from "../src/request-limit.js";
import type {Inventory,Project} from "../src/store.js";
import {PgUsage} from "../src/usage.js";
import {inIsolatedDatabase} from "./isolated-db.js";

const url=process.env.TEST_DATABASE_URL;
const tables=["022_usage_and_owner_api.pgsql","025_usage_monthly.pgsql"];
const owner="limited-owner",client="test-client";
const project:Project={id:"22222222-2222-4222-8222-222222222222",deviceId:"11111111-1111-4111-8111-111111111111",
  alias:"Board",enabled:true,maxMode:"readonly",available:false,reason:"cloud_read_not_enabled"};

test("counting starts again on the first day of the next month in UTC",()=>{
  assert.equal(nextMonth(new Date("2026-12-31T23:59:59Z")),"1 January 2027");
  assert.equal(nextMonth(new Date("2027-01-01T00:00:00Z")),"1 February 2027");
});

test("only tools that ran in KiCad this month use up a plan",{skip:!url},async()=>{
  await inIsolatedDatabase(url!,tables,async db=>{
    const usage=new PgUsage(db);
    await usage.record(owner,client,"run_erc","success");
    await usage.record(owner,"other-app","sch_modify_property","success");
    await usage.record(owner,client,"run_erc","error");
    await usage.record(owner,client,"run_drc","denied");
    await usage.record(owner,client,"list_projects","success");
    await usage.record("someone-else",client,"run_erc","success");
    const month="date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'";
    await db.query("INSERT INTO usage_tool_calls(owner_sub,client_id,tool,status,occurred_at) VALUES"+
      "($1,'c','run_erc','success',"+month+"-interval '1 second'),($1,'c','run_erc','success',"+month+")",[owner]);
    assert.equal(await requestsThisMonth(db,owner),3);
    assert.equal(await requestsThisMonth(db,"nobody"),0);
  });
});

test("the limit refuses from the last request on, and never when something is unknown",async()=>{
  const refuse=(limit:number|undefined,used:()=>Promise<number>)=>new RequestLimit(async()=>limit,used).refuse(owner);
  assert.equal(await refuse(3,async()=>2),undefined);
  assert.ok(await refuse(3,async()=>3));
  assert.ok(await refuse(3,async()=>9));
  assert.equal(await refuse(undefined,async()=>9),undefined);
  assert.equal(await refuse(3,async()=>{throw new Error("database down");}),undefined);
  const call=async()=>"ran";
  assert.equal(limitCalls(call,undefined,owner),call);
  assert.equal(limitCalls(undefined,{refuse:async()=>undefined},owner),undefined);
});

type Answer={result:{isError?:boolean;structuredContent:{success?:boolean;projects?:unknown[];local_result?:{structuredContent:Record<string,unknown>}}}};
test("over real HTTP, an app is told about the limit, nothing runs, and projects stay visible",{skip:!url},async()=>{
  await inIsolatedDatabase(url!,tables,async db=>{
    const ran:string[]=[];
    const relay={isDeviceConnected:()=>true,getDeviceCapabilityClaim:()=>null,
      requestMcp:async(_oauth:unknown,_device:string,projectId:string,request:{requestId:string;method:string;toolName?:string})=>{
        const reply={ok:true,requestId:request.requestId,projectId,method:request.method};
        if(request.method!=="catalog"){ran.push(request.toolName!);return {...reply,result:{structuredContent:{success:true}}};}
        return {...reply,nextOffset:null,tools:CLOUD_DIRECT_TOOLS.filter(tool=>tool.name===request.toolName)
          .map(({name,description,inputSchema,accessMode})=>({name,description,inputSchema,accessMode}))};
      }};
    const inventory:Inventory={isAccessTokenAllowed:async()=>true,listDevices:async()=>[],
      listProjects:async()=>[project],getProject:async()=>project};
    const usage=new PgUsage(db);
    const services={usage,summaryRelay:()=>relay,mcpGenericBridgeEnabled:true,mcpDirectToolPilotEnabled:true,
      requestLimit:new RequestLimit(async()=>1,user=>requestsThisMonth(db,user))} as unknown as CloudHttpServices;
    const config:Config={host:"127.0.0.1",port:0,publicOrigin:"http://127.0.0.1",issuer:"https://issuer.example",
      jwksUrl:"https://issuer.example/keys",audience:"http://127.0.0.1/mcp",databaseUrl:"unused",allowedOrigins:[],
      managementClientId:"portal-client"};
    const server=createHttpServer(config,inventory,async()=>({sub:owner,clientId:client,
      scopes:new Set(["projects:read"]),issuedAt:Math.floor(Date.now()/1000)}),services);
    await new Promise<void>(resolve=>server.listen(0,"127.0.0.1",resolve));
    const endpoint="http://127.0.0.1:"+(server.address() as AddressInfo).port+"/mcp";
    const use=async(name:string)=>{
      const answer=await fetch(endpoint,{method:"POST",headers:{"Authorization":"Bearer any","Content-Type":"application/json",
        "Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/call","Mcp-Name":name},
      body:JSON.stringify({jsonrpc:"2.0",id:1,method:"tools/call",params:{name,arguments:{},_meta:{
        "io.modelcontextprotocol/clientInfo":{name:"limit-test",version:"1"},
        "io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}})});
      assert.equal(answer.status,200);
      return (await answer.json() as Answer).result;
    };
    try{
      assert.equal((await use("run_erc")).structuredContent.success,true);
      // The call is counted right after its answer was sent.
      for(let tries=0;tries<50&&await requestsThisMonth(db,owner)<1;tries++)await new Promise(resolve=>setTimeout(resolve,20));
      const refused=await use("run_erc");
      assert.equal(refused.isError,true);
      const reason=refused.structuredContent.local_result!.structuredContent;
      assert.equal(reason.reason,"monthly_request_limit_reached");
      assert.equal(reason.limit,1);
      assert.match(String(reason.guidance),/Nothing ran\..*work again on 1 \w+ \d{4}/);
      assert.doesNotMatch(JSON.stringify(refused.structuredContent),/upgrade|\bpro\b plan|price|billing|https?:/i);
      assert.deepEqual(ran,["run_erc"]);
      assert.equal((await use("list_projects")).structuredContent.projects?.length,1);
    }finally{await new Promise(resolve=>server.close(resolve));}
  });
});
