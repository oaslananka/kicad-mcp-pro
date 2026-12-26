/**
 * Whether the tool on the owner's computer still means what Cloud advertised.
 *
 * The local installation may be older or newer than Cloud, and the library that
 * writes its schemas may word them differently. Only what changes the meaning of
 * this one call counts. The local server validates every value again itself.
 */
type JsonObject=Record<string,unknown>;

/** Text for people. It never changes which values a schema accepts. */
const ANNOTATIONS:ReadonlySet<string>=new Set(["title","description","examples","$comment"]);

function isObject(value:unknown):value is JsonObject{
  return value!==null&&typeof value==="object"&&!Array.isArray(value);
}
function compareText(a:string,b:string):number{
  if(a===b)return 0;
  return a<b?-1:1;
}
/** One text for one JSON value, whatever the order of its keys. */
function canonical(value:unknown):string{
  if(Array.isArray(value))return "["+value.map(canonical).join(",")+"]";
  if(!isObject(value))return value===undefined?"null":JSON.stringify(value);
  return "{"+Object.entries(value).sort(([a],[b])=>compareText(a,b))
    .map(([key,entry])=>JSON.stringify(key)+":"+canonical(entry)).join(",")+"}";
}
/** The schema without its annotations. A property may itself be named "title". */
function meaning(schema:unknown):unknown{
  if(Array.isArray(schema))return schema.map(meaning);
  if(!isObject(schema))return schema;
  const kept:Array<[string,unknown]>=[];
  for(const [key,value] of Object.entries(schema)){
    if(ANNOTATIONS.has(key))continue;
    if((key==="properties"||key==="$defs")&&isObject(value))
      kept.push([key,Object.fromEntries(Object.entries(value).map(([name,entry])=>[name,meaning(entry)]))]);
    else kept.push([key,key==="enum"||key==="const"||key==="default"?value:meaning(value)]);
  }
  return Object.fromEntries(kept);
}
function withoutDefault(schema:unknown):string{
  const reduced=meaning(schema);
  if(!isObject(reduced))return canonical(reduced);
  return canonical(Object.fromEntries(Object.entries(reduced).filter(([key])=>key!=="default")));
}
/** A missing default and a null default both say "not used". */
function defaultOf(schema:unknown):string{
  return canonical(isObject(schema)?schema.default??null:null);
}
function propertiesOf(schema:JsonObject):ReadonlyMap<string,unknown>{
  return new Map(isObject(schema.properties)?Object.entries(schema.properties):[]);
}

export function localToolAccepts(advertised:unknown,local:unknown,args:Readonly<JsonObject>):boolean{
  if(!isObject(advertised)||!isObject(local)||local.type!=="object")return false;
  const expected=propertiesOf(advertised),actual=propertiesOf(local);
  const required:unknown[]=Array.isArray(local.required)?local.required:[];
  if(required.some(name=>typeof name!=="string"||!Object.hasOwn(args,name)))return false;
  for(const [name,schema] of expected){
    const counterpart=actual.get(name);
    // The local server ignores an argument it does not know, so it must know each one sent.
    if(Object.hasOwn(args,name)){
      if(counterpart===undefined||withoutDefault(schema)!==withoutDefault(counterpart))return false;
    }else if(defaultOf(schema)!==defaultOf(counterpart))return false;
  }
  // A newer local option that Cloud has not reviewed cannot be reached through Cloud.
  return Object.keys(args).every(name=>expected.has(name)||!actual.has(name));
}
