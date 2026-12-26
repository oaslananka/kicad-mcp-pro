import assert from "node:assert/strict";
import {test} from "node:test";
import {CLOUD_DIRECT_TOOLS} from "../src/cloud-direct-tool-contracts.generated.js";
import {localToolAccepts} from "../src/tool-contract-compatibility.js";

type Schema=Record<string,unknown>;
const text={type:"string",title:"Text"},flag=(value:unknown)=>({type:"boolean",default:value});
const optional={anyOf:[{type:"string"},{type:"null"}],default:null,title:"Optional"};
const schema=(properties:Schema,required:string[]=[]):Schema=>
  ({type:"object",title:"Arguments",properties,...(required.length?{required}:{})});

/** The same schema as a newer MCP library writes it: without the generated titles. */
function withoutTitles(value:unknown,isPropertyMap=false):unknown{
  if(Array.isArray(value))return value.map(entry=>withoutTitles(entry));
  if(value===null||typeof value!=="object")return value;
  return Object.fromEntries(Object.entries(value).filter(([key])=>isPropertyMap||key!=="title")
    .map(([key,entry])=>[key,withoutTitles(entry,key==="properties")]));
}

test("every named tool works with a computer whose library writes no titles",()=>{
  for(const tool of CLOUD_DIRECT_TOOLS){
    const advertised=tool.inputSchema as unknown as Schema;
    const local=withoutTitles(advertised) as Schema;
    assert.notDeepEqual(local,advertised,tool.name);
    const required=(advertised.required??[]) as string[];
    const args=Object.fromEntries(required.map(name=>[name,"x"]));
    assert.equal(localToolAccepts(advertised,local,args),true,tool.name);
    const all=Object.fromEntries(Object.keys(advertised.properties as Schema).map(name=>[name,"x"]));
    assert.equal(localToolAccepts(advertised,local,all),true,tool.name+" with every option");
  }
});

test("a property that is named like an annotation still counts",()=>{
  const advertised=schema({title:text},["title"]);
  assert.equal(localToolAccepts(advertised,schema({title:{type:"string"}},["title"]),{title:"A"}),true);
  assert.equal(localToolAccepts(advertised,schema({title:{type:"number"}},["title"]),{title:"A"}),false);
  assert.equal(localToolAccepts(advertised,schema({}),{title:"A"}),false);
});

test("an older or newer computer serves the calls it understands",()=>{
  const advertised=schema({name:text,note:optional},["name"]);
  const older=schema({name:text},["name"]);
  assert.equal(localToolAccepts(advertised,older,{name:"A"}),true);
  assert.equal(localToolAccepts(advertised,older,{name:"A",note:"B"}),false,"it would ignore the option silently");
  const newer=schema({name:text,note:optional,force:flag(false)},["name"]);
  assert.equal(localToolAccepts(advertised,newer,{name:"A",note:"B"}),true);
  assert.equal(localToolAccepts(advertised,newer,{name:"A",force:true}),false,"an option Cloud has not reviewed");
  assert.equal(localToolAccepts(advertised,schema({name:text,unit:text},["name","unit"]),{name:"A"}),false);
});

test("a different default is a different call unless the option is sent",()=>{
  const advertised=schema({dry_run:flag(true)});
  for(const local of [schema({dry_run:flag(false)}),schema({})]){
    assert.equal(localToolAccepts(advertised,local,{}),false);
  }
  assert.equal(localToolAccepts(advertised,schema({dry_run:flag(false)}),{dry_run:true}),true);
});

test("a changed range or type and a malformed schema are refused",()=>{
  const advertised=schema({count:{type:"integer",minimum:1,maximum:5}},["count"]);
  assert.equal(localToolAccepts(advertised,schema({count:{maximum:5,minimum:1,type:"integer"}},["count"]),{count:2}),true);
  assert.equal(localToolAccepts(advertised,schema({count:{type:"integer",minimum:1,maximum:9}},["count"]),{count:2}),false);
  for(const local of [null,[],"object",{},{type:"array"}])
    assert.equal(localToolAccepts(schema({}),local,{}),false);
  assert.equal(localToolAccepts(schema({}),{type:"object",required:[1]},{}),false);
});
