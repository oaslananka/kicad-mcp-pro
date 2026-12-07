import assert from "node:assert/strict";
import {test} from "node:test";
import {readStartupMembership,type MembershipRead,type StartupNetwork} from "../src/app-egress-startup-membership.js";

const app="a".repeat(64),proxy="b".repeat(64),db="c".repeat(64),other="d".repeat(64);
const networks:StartupNetwork[]=[
  {name:"ingress",id:"1".repeat(64),members:[app,proxy]},
  {name:"database",id:"2".repeat(64),members:[app,db]},
  {name:"app-out",id:"3".repeat(64),members:[app]},
  {name:"proxy-out",id:"4".repeat(64),members:[proxy]}
];
function fixture(){
  const records=[app,proxy,db,other].map(Id=>({Id,Networks:Object.fromEntries(
    networks.filter(n=>n.members.includes(Id)).map(n=>[n.name,{NetworkID:""}]))}));
  const inventory=networks.map(n=>({Id:n.id,Name:n.name,Containers:{}}));
  const calls:string[][]=[];
  const read:MembershipRead=args=>{
    calls.push(args);
    if(args[0]==="ps")return records.map(r=>r.Id).join("\n")+"\n";
    if(args[0]==="network")return JSON.stringify(inventory.find(n=>n.Id===args.at(-1)));
    return JSON.stringify(records.find(r=>r.Id===args.at(-1)));
  };
  return {records,inventory,calls,read};
}
test("stopped planned attachments are verified even when Docker network members are empty",()=>{
  const f=fixture();
  assert.equal(readStartupMembership(networks,f.read).status,"MEMBERSHIP_VERIFIED");
  assert.ok(f.calls.every(a=>!a.join(" ").includes("Config.Env")));
});
test("unrelated stopped container configured for a target network blocks startup",()=>{
  const f=fixture();
  f.records[3].Networks["app-out"]={NetworkID:""};
  assert.equal(readStartupMembership(networks,f.read).status,"BLOCKED");
});
test("unexpected live endpoint, mismatched network identity and missing attachment block",()=>{
  for(const mutate of [
    (f:ReturnType<typeof fixture>)=>{f.inventory[0].Containers={[other]:{}};},
    (f:ReturnType<typeof fixture>)=>{f.inventory[0].Name="replacement";},
    (f:ReturnType<typeof fixture>)=>{delete f.records[0].Networks.ingress;},
    (f:ReturnType<typeof fixture>)=>{f.records[0].Networks.ingress.NetworkID="9".repeat(64);},
    (f:ReturnType<typeof fixture>)=>{f.records[0].Networks.extra={NetworkID:""};},
    (f:ReturnType<typeof fixture>)=>{f.records.pop();f.records.pop();}
  ]){
    const f=fixture();mutate(f);
    assert.equal(readStartupMembership(networks,f.read).status,"BLOCKED");
  }
});
test("null foreign attachment is rejected and unrelated null data is tolerated",()=>{
  const f=fixture();
  const foreign:Record<string,unknown>=f.records[3].Networks;
  foreign["unrelated"]=null;
  assert.equal(readStartupMembership(networks,f.read).status,"MEMBERSHIP_VERIFIED");
  foreign["app-out"]=null;
  assert.equal(readStartupMembership(networks,f.read).status,"BLOCKED");
});
test("changed container inventory or missing records fails closed",()=>{
  const f=fixture();
  let scans=0;
  const read:MembershipRead=args=>{
    if(args[0]==="ps"&&++scans===2)return [app,proxy,db].join("\n")+"\n";
    return f.read(args);
  };
  assert.equal(readStartupMembership(networks,read).status,"BLOCKED");
  assert.equal(readStartupMembership(networks,()=>{throw new Error("unavailable");}).status,"BLOCKED");
});
test("invalid selectors never invoke Docker",()=>{
  const f=fixture();
  assert.equal(readStartupMembership([...networks,networks[0]],f.read).status,"BLOCKED");
  assert.equal(readStartupMembership(networks.map(n=>({...n,id:"--help"})),f.read).status,"BLOCKED");
  assert.deepEqual(f.calls,[]);
});
