import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {test} from "node:test";
import type {Pool} from "pg";
import {matchToolCalls,PgUsage} from "../src/usage.js";
import {migrationFiles} from "../src/migrations.js";
import {renderUsagePage} from "../src/usage-ui.js";
import {inIsolatedDatabase} from "./isolated-db.js";

const databaseUrl=process.env.TEST_DATABASE_URL;

const req=(id:number,tool:string)=>({jsonrpc:"2.0",id,method:"tools/call",params:{name:tool,arguments:{}}});
const ok=(id:number)=>({jsonrpc:"2.0",id,result:{content:[]}});

test("metering counts every tools/call in a JSON-RPC batch exactly once",()=>{
  const calls=matchToolCalls(
    JSON.stringify([req(1,"list_projects"),req(2,"get_project"),
      {jsonrpc:"2.0",id:3,method:"tools/list"},{jsonrpc:"2.0",method:"notifications/initialized"}]),
    JSON.stringify([ok(2),{jsonrpc:"2.0",id:1,error:{code:-32602,message:"bad"}},
      {jsonrpc:"2.0",id:3,result:{tools:[]}}]));
  assert.deepEqual(calls,[
    {tool:"list_projects",status:"denied"},
    {tool:"get_project",status:"success"}]);
});

test("metering keeps the single-request contract and never guesses unmatched calls",()=>{
  assert.deepEqual(matchToolCalls(JSON.stringify(req(7,"list_projects")),JSON.stringify(ok(7))),
    [{tool:"list_projects",status:"success"}]);
  assert.deepEqual(matchToolCalls(JSON.stringify(req(7,"list_projects")),JSON.stringify(ok(8))),[]);
  assert.deepEqual(matchToolCalls("not json",JSON.stringify(ok(1))),[]);
  assert.deepEqual(matchToolCalls(JSON.stringify(req(1,"bad name!")),JSON.stringify(ok(1))),[]);
  const duplicate=JSON.stringify([req(1,"a"),req(1,"b")]);
  assert.deepEqual(matchToolCalls(duplicate,JSON.stringify([ok(1)])),[],
    "duplicate request ids are ambiguous and record nothing");
});

test("metering reads the same response from an event stream",()=>{
  const event=(message:unknown,end="\n")=>"event: message"+end+"data: "+JSON.stringify(message)+end+end;
  const progress={jsonrpc:"2.0",method:"notifications/progress",params:{progress:1}};
  const failed={jsonrpc:"2.0",id:7,result:{isError:true,content:[]}};
  const request=JSON.stringify(req(7,"run_drc"));
  assert.deepEqual(matchToolCalls(request,event(progress)+event(ok(7))),[{tool:"run_drc",status:"success"}]);
  assert.deepEqual(matchToolCalls(request,event(failed,"\r\n")),[{tool:"run_drc",status:"error"}]);
  assert.deepEqual(matchToolCalls(request,": keep-alive\n\n"+event(ok(8))+"data: broken\n\n"),[]);
  assert.deepEqual(matchToolCalls(request,event(ok(7))+event(ok(7))),[],"two answers to one call are ambiguous");
});

test("metering bounds the number of calls attributed from one batch",()=>{
  const many=Array.from({length:80},(_,i)=>req(i+1,"list_projects"));
  const out=Array.from({length:80},(_,i)=>ok(i+1));
  assert.equal(matchToolCalls(JSON.stringify(many),JSON.stringify(out)).length,50);
});

type Captured={sql:string;params:unknown[]};
function fakePool(rows:unknown[]=[]):{pool:Pool;seen:Captured[]}{
  const seen:Captured[]=[];
  const pool={query:async(sql:string,params:unknown[])=>{seen.push({sql,params});return {rows,rowCount:rows.length};}};
  return {pool:pool as unknown as Pool,seen};
}

test("each recorded call also advances a durable monthly counter in one statement",async()=>{
  const {pool,seen}=fakePool();
  await new PgUsage(pool).record("owner-a","client-a","list_projects","success");
  assert.equal(seen.length,1,"one atomic statement, never two round trips");
  assert.match(seen[0]!.sql,/INSERT INTO usage_tool_calls/);
  assert.match(seen[0]!.sql,/INSERT INTO usage_monthly/);
  assert.match(seen[0]!.sql,/ON CONFLICT\s*\(owner_sub,\s*period\)/);
  assert.deepEqual(seen[0]!.params,["owner-a","client-a","list_projects","success"]);
});

test("calls are still recorded when the monthly counter migration is not applied yet",async()=>{
  const seen:Captured[]=[];
  const pool={query:async(sql:string,params:unknown[])=>{
    seen.push({sql,params});
    if(sql.includes("usage_monthly"))throw Object.assign(new Error('relation "usage_monthly" does not exist'),{code:"42P01"});
    return {rows:[],rowCount:1};
  }};
  await new PgUsage(pool as unknown as Pool).record("owner-a","client-a","list_projects","success");
  assert.equal(seen.length,2,"falls back to the plain call row exactly once");
  assert.match(seen[1]!.sql,/^INSERT INTO usage_tool_calls/);
  assert.doesNotMatch(seen[1]!.sql,/usage_monthly/);
  // Any other database failure is swallowed without a second attempt.
  const failing:Captured[]=[];
  const broken={query:async(sql:string,params:unknown[])=>{failing.push({sql,params});throw Object.assign(new Error("down"),{code:"57P01"});}};
  await new PgUsage(broken as unknown as Pool).record("owner-a","client-a","list_projects","success");
  assert.equal(failing.length,1);
});

test("monthly history is owner-scoped, bounded and newest first",async()=>{
  const {pool,seen}=fakePool([
    {period:"2026-12",calls:"40",success:"30",denied:"6",error:"4"},
    {period:"2026-11",calls:"12",success:"12",denied:"0",error:"0"}]);
  const usage=new PgUsage(pool);
  assert.deepEqual(await usage.monthly("owner-a",6),[
    {period:"2026-12",calls:40,success:30,denied:6,error:4},
    {period:"2026-11",calls:12,success:12,denied:0,error:0}]);
  assert.deepEqual(seen[0]!.params,["owner-a",6]);
  assert.deepEqual(await usage.monthly("",6),[]);
  assert.deepEqual(await usage.monthly("owner-a",0),[]);
  assert.deepEqual(await usage.monthly("owner-a",61),[]);
  assert.equal(seen.length,1,"invalid input never reaches the database");
});

test("the monthly counter migration backfills history and adds no entitlement column",async()=>{
  assert.ok(migrationFiles.includes("025_usage_monthly.pgsql"));
  const sql=(await readFile(new URL("../db/025_usage_monthly.pgsql",import.meta.url),"utf8"))
    .split(/\r?\n/).filter(line=>!line.trim().startsWith("--")).join(" ");
  assert.match(sql,/CREATE TABLE IF NOT EXISTS usage_monthly/);
  assert.match(sql,/PRIMARY KEY\s*\(owner_sub,\s*period\)/);
  assert.match(sql,/INSERT INTO usage_monthly[\s\S]+FROM usage_tool_calls/,"existing rows are rolled up");
  assert.doesNotMatch(sql,/quota|allowance|entitle|plan|price|billing|limit\s+\w+\s+(int|bigint)/i);
});

test("usage page shows this month and recent months without implying limits or pricing",()=>{
  const summary={windowDays:30,totalCalls:12,byTool:[{tool:"list_projects",count:12}],
    byClient:[{clientId:"https://claude.ai",count:12}],byStatus:[{status:"success" as const,count:12}],
    byDay:[{day:"2026-12-09",calls:12}],firstAt:"2026-12-01T00:00:00.000Z",lastAt:"2026-12-09T10:00:00.000Z"};
  const html=renderUsagePage({summary,recent:[]},"a@example.com",52,[
    {period:"2026-12",calls:12,success:12,denied:0,error:0},
    {period:"2026-11",calls:40,success:38,denied:1,error:1}]);
  assert.match(html,/<dt>This month<\/dt>/);
  assert.match(html,/December 2026/);
  assert.match(html,/<dt>Last month<\/dt>/);
  assert.doesNotMatch(html,/billing|pricing|upgrade|subscription|\bpaid\b|\bplan\b|remaining/i);
});

test("monthly counters match the call log, survive pruning and stay owner-scoped",{skip:!databaseUrl},async()=>{
  await inIsolatedDatabase(databaseUrl!,["022_usage_and_owner_api.pgsql","025_usage_monthly.pgsql"],async db=>{
    const usage=new PgUsage(db);
    await db.query("INSERT INTO usage_tool_calls(owner_sub,client_id,tool,status,occurred_at) VALUES('owner-a','c','list_projects','success','2026-10-31T23:59:59Z')");
    await usage.record("owner-a","c","list_projects","success");
    await usage.record("owner-a","c","list_projects","denied");
    await usage.record("owner-b","c","list_projects","error");
    const live=await usage.monthly("owner-a",6);
    assert.equal(live.reduce((n,m)=>n+m.calls,0),2,"only calls recorded through record() are counted live");
    assert.ok(live.every(m=>m.calls===m.success+m.denied+m.error));
    await db.query("DELETE FROM usage_tool_calls");
    assert.equal((await usage.monthly("owner-a",6)).reduce((n,m)=>n+m.calls,0),2,"pruning call rows never lowers the counters");
    assert.equal((await usage.monthly("owner-b",6)).reduce((n,m)=>n+m.calls,0),1);
  });
});
