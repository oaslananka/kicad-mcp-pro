import assert from "node:assert/strict";
import {test} from "node:test";
import {mkdtempSync,writeFileSync,lstatSync,renameSync,symlinkSync,rmSync,realpathSync,linkSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {readReviewedWorkload,reviewedCreationEnvironment,captureReviewedBindSource,type WorkloadExpectation} from "../src/app-egress-workload-attestation.js";

const id="a".repeat(64),image="sha256:"+"b".repeat(64);
const execution={entrypoint:["docker-entrypoint.sh"],command:["node","dist/main.js"],workingDirectory:"/app",environment:["NODE_ENV=production","FIXTURE_TOKEN=synthetic=only"]};
const expected:WorkloadExpectation={image,user:"node",mounts:[],tmpfs:{"/tmp":"noexec,nosuid,size=32m"},execution};
function fixture(running=false){
  const record={
    Id:id,Image:image,User:"node",Mounts:[] as object[],
    Entrypoint:execution.entrypoint,Cmd:execution.command,WorkingDir:execution.workingDirectory,Env:[...execution.environment],
    Tmpfs:{"/tmp":"noexec,nosuid,size=32m"},
    State:{Status:running?"running":"created",Running:running,Paused:false,Restarting:false,Dead:false,Pid:running?123:0},
    Restart:{Name:"no",MaximumRetryCount:0}
  };
  return {record,read:(args:string[])=>{
    assert.equal(args.at(-1),id);
    assert.deepEqual(args.slice(0,4),["inspect","--type","container","--format"]);
    assert.ok(args[4].includes("Env"));
    return record;
  }};
}
test("reviewed creation environment retains values, honors explicit overrides and rejects ambiguity",()=>{
  assert.deepEqual(reviewedCreationEnvironment(
    ["NODE_ENV=production","FIXTURE_TOKEN=synthetic=only"],
    ["--cap-drop","ALL","--env","NODE_ENV=development","--env","SAFE=1=2"]),
    ["NODE_ENV=development","FIXTURE_TOKEN=synthetic=only","SAFE=1=2"]);
  for(const [defaults,options] of [
    [["NODE_ENV=production","NODE_ENV=production"],[]],
    [["NODE_ENV"],[]],[["=value"],[]],[["NODE_ENV=production\0bad"],[]],
    [["NODE_ENV=production"],["--env","SAFE=1","--env","SAFE=2"]],
    [["NODE_ENV=production"],["--env","INVALID"]],
    [["NODE_ENV=production"],["--env"]],
  ] as [string[],string[]][]) {
    assert.throws(()=>reviewedCreationEnvironment(defaults,options),/^(Error: )?(INVALID|DUPLICATE)_FIXTURE_ENVIRONMENT$/);
  }
});
test("exact stopped and running image, user, mount and restart observations pass",()=>{
  for(const running of [false,true]){
    const f=fixture(running);
    assert.equal(readReviewedWorkload(id,expected,running,f.read).status,"WORKLOAD_VERIFIED");
    assert.equal(readReviewedWorkload(id,expected,!running,f.read).status,"BLOCKED");
  }
});
test("mismatched identity, unsafe runtime state or unexpected mounts block",()=>{
  for(const change of [
    {Id:"c".repeat(64)},{Image:"sha256:"+"d".repeat(64)},{User:"root"},
    {Mounts:[{Type:"bind",Source:"/etc",Destination:"/etc",RW:false}]},
    {Tmpfs:{}},{Tmpfs:{"/tmp":"size=32m"}},
    {Restart:{Name:"always",MaximumRetryCount:0}}
  ]){
    const f=fixture();
    Object.assign(f.record,change);
    assert.equal(readReviewedWorkload(id,expected,false,f.read).status,"BLOCKED");
  }
  for(const change of [{Paused:true},{Restarting:true},{Dead:true},{Pid:0},{Status:"exited"}]){
    const f=fixture(true);Object.assign(f.record.State,change);
    assert.equal(readReviewedWorkload(id,expected,true,f.read).status,"BLOCKED");
  }
});
test("named local volumes are bound to exact source and destination",()=>{
  const mount={type:"volume" as const,name:"review-db",source:"/var/lib/docker/volumes/review-db/_data",
    destination:"/var/lib/postgresql/data",rw:true};
  const f=fixture();
  const plan={...expected,mounts:[mount]};
  const actual={Type:"volume",Name:mount.name,Source:mount.source,Destination:mount.destination,RW:true,Driver:"local"};
  f.record.Mounts=[actual];
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"WORKLOAD_VERIFIED");
  for(const change of [{Source:"/other"},{Name:"foreign"},{Driver:"nfs"},{RW:false},{Destination:"/tmp"}]){
    f.record.Mounts=[{...actual,...change}];
    assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
  }
});
test("optional mount and tmpfs fields do not authorize unexpected attachments",()=>{
  const plan={...expected,tmpfs:{}};
  const f=fixture();
  Object.assign(f.record,{Mounts:null,Tmpfs:null});
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"WORKLOAD_VERIFIED");
  assert.equal(readReviewedWorkload(id,expected,false,f.read).status,"BLOCKED");
  const g=fixture();
  g.record.Mounts=[{Type:"tmpfs",Destination:"/tmp"}];
  assert.equal(readReviewedWorkload(id,expected,false,g.read).status,"WORKLOAD_VERIFIED");
  g.record.Mounts.push({Type:"tmpfs",Destination:"/tmp"});
  assert.equal(readReviewedWorkload(id,expected,false,g.read).status,"BLOCKED");
});
test("unknown IDs and unavailable observations fail closed",()=>{
  assert.equal(readReviewedWorkload("--help",expected,false,()=>{assert.fail("unexpected inspect");}).status,"BLOCKED");
  assert.equal(readReviewedWorkload(id,expected,false,()=>{throw Error("private error");}).status,"BLOCKED");
});

test("read-only bind mount identity is exact and writable or shared binds fail",{skip:process.platform!=="linux"},t=>{
  const dir=mkdtempSync(join(realpathSync(tmpdir()),"kcp-bind-"));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const source=join(dir,"fixture");writeFileSync(source,"synthetic",{mode:0o400});
  const info=lstatSync(source,{bigint:true});
  const identity={device:String(info.dev),inode:String(info.ino),uid:Number(info.uid),gid:Number(info.gid),mode:Number(info.mode),size:String(info.size),mtimeNs:String(info.mtimeNs),ctimeNs:String(info.ctimeNs)};
  assert.deepEqual(captureReviewedBindSource(source),identity);
  const f=fixture(),mount={type:"bind" as const,source,identity,
    destination:"/run/secrets/tunnel",rw:false as const};
  const plan={...expected,mounts:[mount]};
  const actual={Type:"bind",Source:mount.source,Destination:mount.destination,RW:false,Propagation:"rprivate"};
  f.record.Mounts=[actual];
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"WORKLOAD_VERIFIED");
  for(const change of [{RW:true},{Source:"/foreign"},{Propagation:"rshared"}]){
    f.record.Mounts=[{...actual,...change}];
    assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
  }
  f.record.Mounts=[actual];
  assert.equal(readReviewedWorkload(id,{...plan,mounts:[mount,mount]},false,f.read).status,"BLOCKED");
  linkSync(source,source+".link");
  assert.equal(captureReviewedBindSource(source),null);
  rmSync(source+".link");
  assert.equal(captureReviewedBindSource(source)?.inode,identity.inode);
  // Removing a hardlink changes ctime: the old reviewed metadata must be stale.
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
  renameSync(source,source+".old");writeFileSync(source,"synthetic",{mode:0o400});
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
  assert.equal(captureReviewedBindSource(source+"/../fixture"),null);
  rmSync(source);symlinkSync(source+".old",source);
  assert.equal(captureReviewedBindSource(source),null);
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
  rmSync(source);assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
});

test("malformed mount records, invalid digests and writable bind expectations fail closed",()=>{
  const f=fixture();
  for(const value of [null,1,{}, {Destination:42}]){
    assert.equal(readReviewedWorkload(id,expected,false,()=>({...f.record,Mounts:[value]})).status,"BLOCKED");
  }
  for(const image of ["sha256:"+ "g".repeat(64),"sha256:"+ "b".repeat(65),"sha256:"+"b".repeat(64)+"\n"]){
    assert.equal(readReviewedWorkload(id,{...expected,image},false,()=>{assert.fail("unexpected inspect");}).status,"BLOCKED");
  }
  const mount={type:"bind" as const,source:"/review/file",destination:"/run/secrets/tunnel",rw:true,identity:{device:"0",inode:"0",uid:0,gid:0,mode:0,size:"0",mtimeNs:"0",ctimeNs:"0"}};
  const plan={...expected,mounts:[mount]};
  f.record.Mounts=[{Type:"bind",Source:mount.source,Destination:mount.destination,RW:true,Propagation:"rprivate"}];
  assert.equal(readReviewedWorkload(id,plan,false,f.read).status,"BLOCKED");
});

test("the same image with a changed entrypoint, command or working directory is rejected",()=>{
  for(const running of [false,true]){
    const f=fixture(running);
    for(const change of [
      {Entrypoint:["node"]},{Cmd:["node","other.js"]},{Cmd:["dist/main.js","node"]},
      {WorkingDir:"/tmp"},{Cmd:undefined},{Entrypoint:null},{WorkingDir:null}
    ]){
      assert.equal(readReviewedWorkload(id,expected,running,()=>({...f.record,...change})).status,"BLOCKED");
    }
  }
});
test("empty entrypoint or command must be explicitly reviewed, not missing metadata",()=>{
  const f=fixture();
  const plan={...expected,execution:{entrypoint:[],command:["node","dist/main.js"],workingDirectory:"",environment:execution.environment}};
  assert.equal(readReviewedWorkload(id,plan,false,()=>({...f.record,Entrypoint:null,WorkingDir:""})).status,"WORKLOAD_VERIFIED");
  assert.equal(readReviewedWorkload(id,plan,false,()=>({...f.record,Entrypoint:undefined,WorkingDir:""})).status,"BLOCKED");
  assert.equal(readReviewedWorkload(id,plan,false,()=>({...f.record,Entrypoint:null,WorkingDir:null})).status,"WORKLOAD_VERIFIED");
  assert.equal(readReviewedWorkload(id,plan,false,()=>({...f.record,Entrypoint:null,WorkingDir:undefined})).status,"BLOCKED");
});


test("exact environment is order-independent and rejects missing, extra, altered or duplicate keys",()=>{
  const f=fixture();
  assert.equal(readReviewedWorkload(id,expected,false,()=>({...f.record,Env:[...execution.environment].reverse()})).status,"WORKLOAD_VERIFIED");
  for(const Env of [undefined,null,[],["NODE_ENV=production"],
    ["NODE_ENV=development","FIXTURE_TOKEN=synthetic=only"],
    [...execution.environment,"UNREVIEWED=1"], [...execution.environment,"NODE_ENV=production"],
    ["NODE_ENV=production","FIXTURE_TOKEN"], ["NODE_ENV=production",42],
    ["NODE_ENV=production","=synthetic=only"]]){
    assert.equal(readReviewedWorkload(id,expected,false,()=>({...f.record,Env})).status,"BLOCKED");
  }
  assert.equal(readReviewedWorkload(id,{...expected,execution:{...execution,environment:["NODE_ENV=production","NODE_ENV=production"]}},false,f.read).status,"BLOCKED");
});
