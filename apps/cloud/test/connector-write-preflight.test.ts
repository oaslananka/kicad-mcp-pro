import assert from "node:assert/strict";
import {generateKeyPairSync,randomBytes,randomUUID,sign} from "node:crypto";
import {test} from "node:test";
import {inIsolatedDatabase} from "./isolated-db.js";
import {PgPairingChallenges} from "../src/pairing-store.js";
import {redemptionProof} from "../src/device-pairing.js";
import {PgConnectorSessions,connectorSessionProof} from "../src/connector-session.js";
import {PgConnectorWritePreflight} from "../src/connector-write-preflight.js";
import type {Actor} from "../src/auth.js";
import type {TrustedConnectorContext} from "../src/connector-read-gate.js";

const url=process.env.TEST_DATABASE_URL;
const migrations=[
  "001_inventory.pgsql","002_client_grants.pgsql","005_token_cutoff.pgsql",
  "007_device_pairing.pgsql","008_device_credentials.pgsql",
  "009_device_handshake.pgsql","010_connector_sessions.pgsql","019_connector_managed_read_access.pgsql",
  "020_connector_write_proof_reservations.pgsql"
];

test("remote write preflight fails closed until owner, project, client, scopes and live connector all opt in",
  {skip:!url},async()=>{
  await inIsolatedDatabase(url!,migrations,async db=>{
    const owner="owner-write-preflight",clientId="editor-ai";
    const keys=generateKeyPairSync("ed25519");
    const pairing=new PgPairingChallenges(db,randomBytes(32));
    const pending=await pairing.issue("Disposable write preflight",
      keys.publicKey.export({format:"der",type:"spki"}) as Buffer);
    assert.equal(await pairing.review(pending.id,owner,pending.userCode,"approve"),"approved");
    const enrolled=await pairing.enroll(pending.id,pending.deviceCode,
      sign(null,redemptionProof(pending.id,pending.deviceCode),keys.privateKey));
    assert.equal(enrolled.kind,"enrolled");
    if(enrolled.kind!=="enrolled")return;
    const deviceId=enrolled.deviceId;
    await db.query("UPDATE devices SET enabled=true WHERE id=$1",[deviceId]);
    const sessionStore=new PgConnectorSessions(db);
    const challenge=await sessionStore.issue(owner,deviceId);
    assert.equal(challenge.kind,"issued");
    if(challenge.kind!=="issued")return;
    const signature=sign(null,connectorSessionProof(challenge.sessionId,
      challenge.challengeId,deviceId,challenge.nonce,challenge.binding),keys.privateKey);
    assert.equal((await sessionStore.activate(owner,deviceId,challenge.sessionId,
      challenge.nonce,challenge.binding,signature)).kind,"active");
    const projectId=randomUUID(),foreignProjectId=randomUUID();
    await db.query("INSERT INTO projects(id,owner_sub,device_id,alias,enabled) "+
      "VALUES($1,$3,$4,'Board A',true),($2,$3,$4,'Board B',true)",
      [projectId,foreignProjectId,owner,deviceId]);
    const scope=new Set(["projects:read","projects:write"]);
    const actor:Actor={sub:owner,clientId,scopes:scope,issuedAt:Math.floor(Date.now()/1000)-30};
    const connection:TrustedConnectorContext={
      deviceId,sessionId:challenge.sessionId,connectionBinding:challenge.binding
    };
    const gate=new PgConnectorWritePreflight(db);
    const check=(identity:Actor=actor,conn:TrustedConnectorContext=connection,project:string=projectId)=>
      gate.checkCurrentPolicy(identity,conn,project);
    const reserve=(requestId:string,identity:Actor=actor,
      conn:TrustedConnectorContext=connection,project=projectId,deadline=Date.now()+5_000)=>
      gate.reserveAuthorizedWrite(identity,conn,project,requestId,deadline);
    // Before explicit owner opt-in, the request must not even be consumed.
    const unapproved=randomUUID();
    assert.equal(await reserve(unapproved),false);
    assert.equal((await db.query("SELECT count(*)::integer AS n "+
      "FROM connector_write_proof_reservations")).rows[0]?.n,0);
    assert.equal(await check(),false);
    await db.query("INSERT INTO project_client_grants "+
      "(project_id,owner_sub,client_id,enabled,max_mode) VALUES($1,$2,$3,true,'readonly')",
      [projectId,owner,clientId]);
    assert.equal(await check(),false);
    await db.query("UPDATE projects SET max_mode='write' WHERE id=$1",[projectId]);
    assert.equal(await check(),false);
    await db.query("UPDATE project_client_grants SET max_mode='write' WHERE project_id=$1",[projectId]);
    assert.equal(await check(),true);
    const once=randomUUID();
    const parallel=await Promise.all(Array.from({length:8},()=>reserve(once)));
    assert.equal(parallel.filter(Boolean).length,1,
      "policy checking and one-use reservation must be atomic across workers");
    assert.equal(await reserve(once),false);
    assert.equal(await reserve(once,actor,{...connection,sessionId:randomUUID()}),false);
    assert.equal(await reserve(randomUUID(),{...actor,scopes:new Set(["projects:read"])}),false);
    assert.equal(await reserve(randomUUID(),actor,connection,foreignProjectId),false);
    assert.equal(await reserve(randomUUID(),actor,connection,projectId,Date.now()-1_000),false);
    assert.equal(await reserve(randomUUID(),actor,connection,projectId,Date.now()+30_000),false);
    assert.equal(await reserve("bad-uuid"),false);
    assert.equal((await db.query("SELECT count(*)::integer AS n "+
      "FROM connector_write_proof_reservations")).rows[0]?.n,1,
      "denied commands must not consume a replay reservation");
    assert.equal(await check({...actor,scopes:new Set(["projects:read"])}),false);
    assert.equal(await check({...actor,scopes:new Set(["projects:write"])}),false);
    assert.equal(await check({...actor,clientId:"ungranted-ai"}),false);
    assert.equal(await check({...actor,sub:"another-owner"}),false);
    assert.equal(await check(actor,connection,foreignProjectId),false);
    assert.equal(await check(actor,connection,"../../etc/passwd"),false);
    assert.equal(await check({...actor,issuedAt:Math.floor(Date.now()/1000)+120}),false);
    assert.equal(await check(actor,{...connection,connectionBinding:randomBytes(32).toString("base64url")}),false);
    assert.equal(await check(actor,{...connection,sessionId:randomUUID()}),false);
    await db.query("UPDATE project_client_grants SET enabled=false WHERE project_id=$1",[projectId]);
    assert.equal(await check(),false);
    assert.equal(await reserve(randomUUID()),false,
      "disabled project-client grant cannot reserve a write");
    await db.query("UPDATE project_client_grants SET enabled=true WHERE project_id=$1",[projectId]);
    await db.query("UPDATE projects SET enabled=false WHERE id=$1",[projectId]);
    assert.equal(await check(),false);
    assert.equal(await reserve(randomUUID()),false,
      "disabled project cannot reserve a write");
    await db.query("UPDATE projects SET enabled=true WHERE id=$1",[projectId]);
    await db.query("UPDATE projects SET max_mode='readonly' WHERE id=$1",[projectId]);
    assert.equal(await check(),false);
    await db.query("UPDATE projects SET max_mode='write' WHERE id=$1",[projectId]);
    assert.equal(await check(),true);
    await db.query("INSERT INTO connector_managed_read_access(project_id,enabled) VALUES($1,false)",[projectId]);
    assert.equal(await check(),false,"a paused project cannot be edited");
    assert.equal(await reserve(randomUUID()),false);
    await db.query("UPDATE connector_managed_read_access SET enabled=true WHERE project_id=$1",[projectId]);
    assert.equal(await check(),true);
    await db.query("INSERT INTO client_token_cutoffs(owner_sub,client_id,revoked_at) "+
      "VALUES($1,$2,clock_timestamp()-interval '15 seconds')",[owner,clientId]);
    assert.equal(await check(),false,"revoked old token cannot edit despite an existing grant");
    assert.equal(await reserve(randomUUID()),false,
      "revoked OAuth token cannot reserve a new write command");
    const refreshed={...actor,issuedAt:Math.floor(Date.now()/1000)-2};
    assert.equal(await check(refreshed),true);
    assert.equal(await reserve(randomUUID(),refreshed),true);
    await db.query("UPDATE connector_sessions SET state='expired' WHERE id=$1",
      [challenge.sessionId]);
    assert.equal(await check(refreshed),false);
    assert.equal(await reserve(randomUUID(),refreshed),false,
      "inactive Connector session cannot reserve a write");
    await db.query("UPDATE connector_sessions SET state='active' WHERE id=$1",
      [challenge.sessionId]);
    assert.equal(await check(refreshed),true);
    await db.query("UPDATE connector_sessions SET "+
      "created_at=created_at-interval '6 minutes',"+
      "expires_at=expires_at-interval '6 minutes' WHERE id=$1",[challenge.sessionId]);
    assert.equal(await check(refreshed),false);
    await db.query("UPDATE connector_sessions SET "+
      "created_at=created_at+interval '6 minutes',"+
      "expires_at=expires_at+interval '6 minutes' WHERE id=$1",[challenge.sessionId]);
    assert.equal(await check(refreshed),true);
    const after=(identity:Actor=refreshed,conn:TrustedConnectorContext=connection)=>
      gate.checkPolicyAfterWrite(identity,conn,projectId);
    const sessionState=(state:string)=>db.query(
      "UPDATE connector_sessions SET state=$2 WHERE id=$1",[challenge.sessionId,state]);
    for(const state of ["closed","expired"]){
      await sessionState(state);
      assert.equal(await check(refreshed),false);
      assert.equal(await reserve(randomUUID(),refreshed),false);
      assert.equal(await after(),true,
        `a session that ended as ${state} does not hide a finished edit`);
    }
    assert.equal(await after(refreshed,
      {...connection,connectionBinding:randomBytes(32).toString("base64url")}),false);
    assert.equal(await after(refreshed,{...connection,sessionId:randomUUID()}),false);
    assert.equal(await after({...refreshed,clientId:"ungranted-ai"}),false);
    assert.equal(await after(actor),false,"a revoked token gets no answer");
    await sessionState("revoked");
    assert.equal(await after(),false,"a revoked session gets no answer");
    await sessionState("closed");
    await db.query("UPDATE project_client_grants SET enabled=false WHERE project_id=$1",[projectId]);
    assert.equal(await after(),false,"a grant withdrawn during the edit hides its answer");
    await db.query("UPDATE project_client_grants SET enabled=true WHERE project_id=$1",[projectId]);
    await sessionState("active");
    assert.equal(await check(refreshed),true);
    assert.equal(await pairing.revokeDevice(owner,deviceId),true);
    assert.equal(await check(refreshed),false,"revoked device always blocks writes");
    assert.equal(await after(),false,"a revoked device gets no answer");
    assert.equal(await reserve(randomUUID(),refreshed),false,
      "revoked device can never reserve write commands");
  });
});

test("write reservation fails closed if the database is unavailable",async()=>{
  const absent={connect:async()=>{throw new Error("database unavailable");}} as never;
  const gate=new PgConnectorWritePreflight(absent);
  const actor:Actor={
    sub:"offline-owner",clientId:"offline-ai",
    scopes:new Set(["projects:read","projects:write"]),
    issuedAt:Math.floor(Date.now()/1000)
  };
  const conn:TrustedConnectorContext={
    deviceId:randomUUID(),sessionId:randomUUID(),
    connectionBinding:randomBytes(32).toString("base64url")
  };
  assert.equal(await gate.reserveAuthorizedWrite(
    actor,conn,randomUUID(),randomUUID(),Date.now()+5_000),false);
});
