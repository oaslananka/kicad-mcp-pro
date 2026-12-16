import assert from "node:assert/strict";
import {test} from "node:test";
import {readStartupHardening} from "../src/app-egress-hardening.js";

const targets={app:"a".repeat(64),proxy:"b".repeat(64),database:"c".repeat(64)};
function fixture(){
  const records=Object.values(targets).map(Id=>({Id,Host:{
    Privileged:false,PublishAllPorts:false,PortBindings:{},ReadonlyRootfs:true,
    CapAdd:null as string[]|null,CapDrop:["ALL"],SecurityOpt:["no-new-privileges:true"],
    PidMode:"",IpcMode:"private",UTSMode:"",Devices:[],DeviceRequests:null,
    NetworkMode:"candidate",DeviceCgroupRules:null,CgroupnsMode:"private",UsernsMode:""
  }}));
  const calls:string[][]=[];
  return {records,calls,read:(args:string[])=>{
    calls.push(args);
    return records.find(r=>r.Id===args.at(-1));
  }};
}
test("exact workload identity and minimum hardening are observed without environment reads",()=>{
  const f=fixture();
  f.records[2].Host.ReadonlyRootfs=false;
  f.records[2].Host.CapDrop=[];
  assert.deepEqual(readStartupHardening(targets,f.read),{status:"HARDENING_VERIFIED"});
  assert.equal(f.calls.length,3);
  for(const args of f.calls)assert.doesNotMatch(args.join(" "),/Config.Env|Mounts|Logs/);
});
test("unsafe host isolation, publication or capabilities block the application and proxy",()=>{
  for(const change of [
    {Privileged:true},{PublishAllPorts:true},{PortBindings:{"8787/tcp":[{}]}},
    {ReadonlyRootfs:false},{CapAdd:["NET_ADMIN"]},{CapDrop:[]},{SecurityOpt:[]},
    {SecurityOpt:["no-new-privileges:true","seccomp=unconfined"]},
    {PidMode:"host"},{IpcMode:"host"},{UTSMode:"host"},{NetworkMode:"host"},
    {NetworkMode:"container:other"},{Devices:[{}]},{DeviceRequests:[{}]}
  ]){
    for(const index of [0,1]){
      const f=fixture();Object.assign(f.records[index].Host,change);
      assert.equal(readStartupHardening(targets,f.read).status,"BLOCKED");
    }
  }
});
test("database can retain image defaults but not host sharing or published ports",()=>{
  for(const change of [{Privileged:true},{PublishAllPorts:true},{PidMode:"host"},
    {SecurityOpt:[]},{Devices:[{}]},{NetworkMode:"container:other"}]){
    const f=fixture();Object.assign(f.records[2].Host,change);
    assert.equal(readStartupHardening(targets,f.read).status,"BLOCKED");
  }
});
test("untrusted incomplete records and wrong identities fail closed",()=>{
  const f=fixture();
  assert.equal(readStartupHardening(targets,()=>null).status,"BLOCKED");
  assert.equal(readStartupHardening(targets,()=>f.records[0]).status,"BLOCKED");
  assert.equal(readStartupHardening(targets,args=>({Id:args.at(-1),Host:{}})).status,"BLOCKED");
  assert.equal(readStartupHardening({...targets,proxy:targets.app},f.read).status,"BLOCKED");
});

test("Docker bare no-new-privileges and explicit true are equivalent, false is rejected",()=>{
  const f=fixture();
  f.records[0].Host.SecurityOpt=["no-new-privileges"];
  assert.equal(readStartupHardening(targets,f.read).status,"HARDENING_VERIFIED");
  f.records[0].Host.SecurityOpt=["no-new-privileges:false"];
  assert.equal(readStartupHardening(targets,f.read).status,"BLOCKED");
});

test("unreviewed device rules and host namespace overrides block every workload",()=>{
  for(const change of [
    {DeviceCgroupRules:["c 1:3 rwm"]},{DeviceCgroupRules:undefined},
    {CgroupnsMode:"host"},{CgroupnsMode:undefined},
    {UsernsMode:"host"},{UsernsMode:undefined}
  ]){
    for(const record of [0,1,2]){
      const f=fixture();Object.assign(f.records[record].Host,change);
      assert.equal(readStartupHardening(targets,f.read).status,"BLOCKED");
    }
  }
});
