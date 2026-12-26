import assert from "node:assert/strict";
import {generateKeyPairSync,randomBytes,sign} from "node:crypto";
import {test} from "node:test";
import type pg from "pg";
import {PgDeviceManagement} from "../src/device-management.js";
import {redemptionProof} from "../src/device-pairing.js";
import {PgPairingChallenges} from "../src/pairing-store.js";
import {ProjectLimitReached} from "../src/project-limit.js";
import {inIsolatedDatabase} from "./isolated-db.js";

const url=process.env.TEST_DATABASE_URL;
const migrations=["001_inventory.pgsql","002_client_grants.pgsql","007_device_pairing.pgsql","008_device_credentials.pgsql",
  "009_device_handshake.pgsql","010_connector_sessions.pgsql","019_connector_managed_read_access.pgsql",
  "021_connector_managed_native_operations.pgsql"];
const owner="limited-owner";

async function computer(store:PgPairingChallenges,name:string,user=owner){
  const pair=generateKeyPairSync("ed25519");
  const issued=await store.issue(name,pair.publicKey.export({format:"der",type:"spki"}) as Buffer);
  assert.equal(await store.review(issued.id,user,issued.userCode,"approve"),"approved");
  const enrolled=await store.enroll(issued.id,issued.deviceCode,
    sign(null,redemptionProof(issued.id,issued.deviceCode),pair.privateKey),true);
  if(enrolled.kind!=="enrolled")throw new Error("Expected enrollment");
  const id=enrolled.deviceId;
  return {id,register:(alias:string)=>store.registerProject(id,alias,
    sign(null,Buffer.from("kicad-cloud-device-project-v1\0"+id+"\0"+alias),pair.privateKey))};
}
async function setup(db:pg.Pool,limit:{value:number|undefined}){
  const lookups:string[]=[];
  const lookup=async(user:string)=>{lookups.push(user);return limit.value;};
  const store=new PgPairingChallenges(db,randomBytes(32),lookup);
  return {lookups,store,manager:new PgDeviceManagement(db,lookup),
    first:await computer(store,"First PC"),second:await computer(store,"Second PC")};
}

test("the plan limit holds across computers and when projects are added at the same moment",{skip:!url},async()=>{
  await inIsolatedDatabase(url!,migrations,async db=>{
    const {manager,first,second}=await setup(db,{value:2});
    assert.equal(await manager.hasProjectRoom(owner),true);
    const results=await Promise.allSettled([
      manager.createProject(owner,first.id,"A"),manager.createProject(owner,second.id,"B"),
      manager.createProject(owner,first.id,"C"),manager.createProject(owner,second.id,"D")]);
    assert.equal(results.filter(result=>result.status==="fulfilled"&&result.value!==null).length,2);
    for(const result of results)if(result.status==="rejected"){
      assert.ok(result.reason instanceof ProjectLimitReached);
      assert.equal(result.reason.limit,2);
    }
    assert.equal(await manager.connectedProjects(owner),2);
    assert.equal(await manager.hasProjectRoom(owner),false);
    const other=await computer(new PgPairingChallenges(db,randomBytes(32)),"Other PC","other-owner");
    assert.ok(await manager.createProject("other-owner",other.id,"Theirs"),"one account never uses the room of another");
  });
});

test("a computer that adds its own project meets the same limit",{skip:!url},async()=>{
  await inIsolatedDatabase(url!,migrations,async db=>{
    const {manager,lookups,store,first}=await setup(db,{value:1});
    const added=await first.register("Board");
    assert.equal(added.kind,"ok");
    assert.deepEqual(await first.register("Another"),{kind:"limit_reached",limit:1});
    assert.deepEqual(await first.register("Board"),added,"a project that already exists still answers");
    const asked=lookups.length;
    assert.deepEqual(await store.registerProject(first.id,"Forged",randomBytes(64)),{kind:"unavailable"});
    assert.equal(lookups.length,asked,"an unsigned request never reaches the billing service");
    assert.equal(await manager.connectedProjects(owner),1);
  });
});

test("a lower limit keeps every project, and only removing one or no limit makes room",{skip:!url},async()=>{
  await inIsolatedDatabase(url!,migrations,async db=>{
    const limit:{value:number|undefined}={value:3};
    const {manager,first,second}=await setup(db,limit);
    const ids:string[]=[];
    for(const [device,name] of [[first,"A"],[first,"B"],[second,"C"]] as const)
      ids.push((await manager.createProject(owner,device.id,name))!);
    limit.value=2;
    await assert.rejects(manager.createProject(owner,first.id,"D"),ProjectLimitReached);
    assert.equal((await manager.listProjects(owner)).filter(project=>project.enabled).length,3);
    await manager.deleteProject(owner,ids[0]!);
    assert.equal(await manager.hasProjectRoom(owner),false);
    assert.equal(await manager.revokeDevice(owner,second.id),true);
    assert.equal(await manager.connectedProjects(owner),1,"a disconnected computer uses no room");
    assert.ok(await manager.createProject(owner,first.id,"D"));
    limit.value=undefined;
    assert.ok(await manager.createProject(owner,first.id,"E"));
  });
});
