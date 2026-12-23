import assert from "node:assert/strict";
import {randomBytes,randomUUID} from "node:crypto";
import {test} from "node:test";
import pg from "pg";
import {PgAccountLifecycle} from "../src/account-lifecycle.js";
import {PgGrantManagement} from "../src/grants.js";
import {createIdentity} from "../src/identity.js";
import {migrateDatabase} from "../src/migrations.js";
import {PgOwnerAdmin} from "../src/owner-admin.js";

const connectionString=process.env.TEST_DATABASE_URL;
const skip=!connectionString;
const hex=()=>randomBytes(32).toString("hex");

type Fixture={pool:pg.Pool;url:string};
async function withDatabase(action:(fixture:Fixture)=>Promise<void>):Promise<void>{
  const root=new pg.Pool({connectionString});
  const schema="accounts_"+randomBytes(7).toString("hex");
  const target=new URL(connectionString!);
  target.searchParams.set("options","-c search_path="+schema);
  let pool:pg.Pool|undefined;
  try{
    await root.query('CREATE SCHEMA "'+schema+'"');
    pool=new pg.Pool({connectionString:target.toString(),max:8});
    await migrateDatabase(pool,"apply");
    await action({pool,url:target.toString()});
  }finally{
    await pool?.end();
    await root.query('DROP SCHEMA IF EXISTS "'+schema+'" CASCADE');
    await root.end();
  }
}

type Seeded={userId:string;clientId:string;deviceId:string;projectId:string;approvedPairing:string};

async function seedClient(pool:pg.Pool,clientId:string,registrant:string|null):Promise<void>{
  await pool.query(
    'INSERT INTO "oauthClient"("id","clientId","redirectUris","userId","name") VALUES($1,$2,$3,$4,$5)',
    [randomUUID(),clientId,JSON.stringify(["https://client.example/cb"]),registrant,"Client "+clientId]);
}

async function seedConsent(pool:pg.Pool,userId:string,clientId:string):Promise<void>{
  const scopes=JSON.stringify(["projects:read","projects:write"]);
  await pool.query(
    'INSERT INTO "oauthConsent"("id","clientId","userId","scopes","createdAt","updatedAt") VALUES($1,$2,$3,$4,now(),now())',
    [randomUUID(),clientId,userId,scopes]);
  const refresh=randomUUID();
  await pool.query(
    'INSERT INTO "oauthRefreshToken"("id","token","clientId","userId","expiresAt","createdAt","scopes") VALUES($1,$2,$3,$4,now()+interval \'1 day\',now(),$5)',
    [refresh,hex(),clientId,userId,scopes]);
  await pool.query(
    'INSERT INTO "oauthAccessToken"("id","token","clientId","userId","refreshId","expiresAt","createdAt","scopes") VALUES($1,$2,$3,$4,$5,now()+interval \'1 hour\',now(),$6)',
    [randomUUID(),hex(),clientId,userId,refresh,scopes]);
}

async function seedPairing(pool:pg.Pool,owner:string,state:string):Promise<string>{
  const id=randomUUID();
  await pool.query(
    "INSERT INTO pairing_challenges(id,device_alias,device_public_key_der,device_fingerprint,user_code_mac,device_code_mac,created_at,expires_at,state,owner_sub) "+
    "VALUES($1,'Laptop',$2,$3,$4,$5,now(),now()+interval '4 minutes',$6,$7)",
    [id,"k".repeat(44),hex(),hex(),hex(),state,owner]);
  return id;
}

async function seedAccount(pool:pg.Pool,userId:string,email:string):Promise<Seeded>{
  const clientId="client-"+userId,deviceId=randomUUID(),projectId=randomUUID();
  await pool.query('INSERT INTO users("id","name","email","emailVerified") VALUES($1,$2,$3,true)',
    [userId,"Name "+userId,email]);
  await pool.query(
    'INSERT INTO session("id","expiresAt","token","updatedAt","userId") VALUES($1,now()+interval \'1 day\',$2,now(),$3)',
    [randomUUID(),hex(),userId]);
  await pool.query(
    'INSERT INTO account("id","accountId","providerId","userId","updatedAt") VALUES($1,$2,$3,$4,now())',
    [randomUUID(),userId,"google",userId]);
  await seedClient(pool,clientId,userId);
  await seedConsent(pool,userId,clientId);
  await pool.query("INSERT INTO devices(id,owner_sub,alias,enabled) VALUES($1,$2,'Workstation',true)",[deviceId,userId]);
  const consumed=await seedPairing(pool,userId,"consumed");
  await pool.query(
    "INSERT INTO device_credentials(device_id,owner_sub,public_key_der,key_fingerprint,pairing_challenge_id) VALUES($1,$2,$3,$4,$5)",
    [deviceId,userId,"k".repeat(44),hex(),consumed]);
  await pool.query(
    "INSERT INTO projects(id,owner_sub,device_id,alias,enabled,max_mode) VALUES($1,$2,$3,'Board',true,'write')",
    [projectId,userId,deviceId]);
  await pool.query(
    "INSERT INTO project_client_grants(project_id,owner_sub,client_id,enabled,max_mode) VALUES($1,$2,$3,true,'write')",
    [projectId,userId,clientId]);
  await pool.query("INSERT INTO connector_managed_read_access(project_id,enabled) VALUES($1,true)",[projectId]);
  const handshake=randomUUID();
  await pool.query(
    "INSERT INTO device_handshake_challenges(id,device_id,owner_sub,nonce_sha256,created_at,expires_at,status) "+
    "VALUES($1,$2,$3,$4,now(),now()+interval '50 seconds','verified')",[handshake,deviceId,userId,hex()]);
  await pool.query(
    "INSERT INTO connector_sessions(id,device_id,owner_sub,handshake_id,connection_digest,created_at,expires_at,state) "+
    "VALUES($1,$2,$3,$4,$5,now(),now()+interval '4 minutes','active')",[randomUUID(),deviceId,userId,handshake,hex()]);
  await pool.query(
    "INSERT INTO owner_api_tokens(token_hash,owner_sub,label,expires_at) VALUES($1,$2,'cli',now()+interval '1 day')",
    [hex(),userId]);
  await pool.query(
    "INSERT INTO owner_api_cli_requests(request_id,label,owner_sub,state) VALUES($1,'cli',$2,'approved')",
    [randomBytes(32).toString("base64url"),userId]);
  await pool.query("INSERT INTO usage_tool_calls(owner_sub,client_id,tool,status) VALUES($1,$2,'list_projects','success')",
    [userId,clientId]);
  await pool.query(
    "INSERT INTO usage_monthly(owner_sub,period,calls,success) VALUES($1,date_trunc('month',now())::date,1,1)",[userId]);
  await pool.query(
    "INSERT INTO client_grant_audit(owner_sub,actor_client_id,project_id,operation) VALUES($1,'owner-browser',$2,'grant.set')",
    [userId,projectId]);
  await pool.query("INSERT INTO pairing_review_budget(owner_sub,window_started_at,attempts) VALUES($1,now(),1)",[userId]);
  const approvedPairing=await seedPairing(pool,userId,"approved");
  return {userId,clientId,deviceId,projectId,approvedPairing};
}

async function count(pool:pg.Pool,sql:string,value:string):Promise<number>{
  const result=await pool.query<{n:string}>("SELECT count(*)::text AS n FROM "+sql,[value]);
  return Number(result.rows[0]?.n);
}
const now=()=>Math.floor(Date.now()/1000);

test("blocking revokes sessions, tokens, devices and grants of that account only",{skip},async()=>{
  await withDatabase(async({pool,url})=>{
    const target=await seedAccount(pool,"target","target@example.com");
    const other=await seedAccount(pool,"other","other@example.com");
    const inventory=new PgGrantManagement(url,true);
    const lifecycle=new PgAccountLifecycle(pool);
    try{
      assert.equal(await lifecycle.isBlocked(target.userId),false);
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,target.clientId,now()),true);
      assert.equal(await lifecycle.block(target.userId),true);
      assert.equal(await lifecycle.isBlocked(target.userId),true);
      // An already issued JWT is refused, for known and never-seen clients alike.
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,target.clientId,now()),false);
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,"never-seen",now()+60),false);
      for(const table of ['session WHERE "userId"=$1','"oauthConsent" WHERE "userId"=$1',
        '"oauthRefreshToken" WHERE "userId"=$1','"oauthAccessToken" WHERE "userId"=$1',
        "owner_api_tokens WHERE owner_sub=$1 AND revoked_at IS NULL",
        "owner_api_cli_requests WHERE owner_sub=$1",
        "device_credentials WHERE owner_sub=$1 AND revoked_at IS NULL",
        "devices WHERE owner_sub=$1 AND enabled",
        "projects WHERE owner_sub=$1 AND enabled",
        "project_client_grants WHERE owner_sub=$1 AND enabled",
        "connector_sessions WHERE owner_sub=$1 AND state IN ('pending','active')",
        "connector_managed_read_access a JOIN projects p ON p.id=a.project_id WHERE p.owner_sub=$1 AND a.enabled",
        "pairing_challenges WHERE owner_sub=$1 AND state='approved'"]){
        assert.equal(await count(pool,table,target.userId),0,table);
        assert.ok(await count(pool,table,other.userId)>0,"other account lost "+table);
      }
      assert.equal(await lifecycle.isBlocked(other.userId),false);
      assert.equal(await inventory.isAccessTokenAllowed(other.userId,other.clientId,now()),true);
      // The account itself is kept, so the same sign-in cannot create a fresh one.
      assert.equal(await count(pool,'users WHERE "id"=$1',target.userId),1);
      assert.equal(await lifecycle.block("missing"),false);
    }finally{await inventory.close();}
  });
});

test("unblocking restores sign-in but keeps old tokens and devices revoked",{skip},async()=>{
  await withDatabase(async({pool,url})=>{
    const target=await seedAccount(pool,"target","target@example.com");
    const inventory=new PgGrantManagement(url,true);
    const lifecycle=new PgAccountLifecycle(pool);
    try{
      const issuedBefore=now()-30;
      await lifecycle.block(target.userId);
      assert.equal(await lifecycle.unblock(target.userId),true);
      assert.equal(await lifecycle.isBlocked(target.userId),false);
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,"never-seen",issuedBefore),false);
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,"never-seen",now()+2),true);
      assert.equal(await count(pool,"device_credentials WHERE owner_sub=$1 AND revoked_at IS NULL",target.userId),0);
      assert.equal(await lifecycle.unblock(target.userId),false);
    }finally{await inventory.close();}
  });
});

test("erasing removes every owned record and leaves other accounts intact",{skip},async()=>{
  await withDatabase(async({pool,url})=>{
    const target=await seedAccount(pool,"target","target@example.com");
    const other=await seedAccount(pool,"other","other@example.com");
    // A client registered by the erased account and used by someone else.
    await seedClient(pool,"shared-client",target.userId);
    await seedConsent(pool,other.userId,"shared-client");
    const inventory=new PgGrantManagement(url,true);
    const lifecycle=new PgAccountLifecycle(pool);
    try{
      assert.equal(await lifecycle.erase(target.userId),true);
      for(const table of ['users WHERE "id"=$1','session WHERE "userId"=$1','account WHERE "userId"=$1',
        '"oauthConsent" WHERE "userId"=$1','"oauthRefreshToken" WHERE "userId"=$1',
        "devices WHERE owner_sub=$1","projects WHERE owner_sub=$1","device_credentials WHERE owner_sub=$1",
        "pairing_challenges WHERE owner_sub=$1","owner_api_tokens WHERE owner_sub=$1",
        "owner_api_cli_requests WHERE owner_sub=$1","usage_tool_calls WHERE owner_sub=$1",
        "usage_monthly WHERE owner_sub=$1","client_grant_audit WHERE owner_sub=$1",
        "pairing_review_budget WHERE owner_sub=$1",
        "client_token_cutoffs WHERE owner_sub=$1 AND client_id<>'*'"]){
        assert.equal(await count(pool,table,target.userId),0,table);
      }
      // Stateless JWTs of the erased account stay refused.
      assert.equal(await inventory.isAccessTokenAllowed(target.userId,target.clientId,now()),false);
      assert.equal(await count(pool,'"oauthClient" WHERE "clientId"=$1 AND "userId" IS NULL',"shared-client"),1);
      assert.equal(await count(pool,'"oauthConsent" WHERE "userId"=$1 AND "clientId"=\'shared-client\'',other.userId),1);
      assert.equal(await count(pool,"devices WHERE owner_sub=$1",other.userId),1);
      assert.equal(await inventory.isAccessTokenAllowed(other.userId,other.clientId,now()),true);
      assert.equal(await lifecycle.erase(target.userId),false);
    }finally{await inventory.close();}
  });
});

test("a client revocation can never lift the account-wide cutoff",{skip},async()=>{
  await withDatabase(async({pool,url})=>{
    const target=await seedAccount(pool,"target","target@example.com");
    const inventory=new PgGrantManagement(url,true);
    const lifecycle=new PgAccountLifecycle(pool);
    try{
      await lifecycle.block(target.userId);
      await assert.rejects(inventory.revokeClient(target.userId,"*"));
      assert.equal(await lifecycle.isBlocked(target.userId),true);
    }finally{await inventory.close();}
  });
});

test("Better Auth refuses a new session for a blocked account",{skip},async()=>{
  await withDatabase(async({pool})=>{
    await seedAccount(pool,"target","target@example.com");
    const identity=createIdentity(
      {publicOrigin:"https://cloud.example",audience:"https://cloud.example/mcp",databaseUrl:connectionString!},
      {secret:hex(),googleId:"id",googleSecret:"secret",githubId:"",githubSecret:""},pool);
    const {internalAdapter}=await identity.$context;
    const lifecycle=new PgAccountLifecycle(pool);
    await lifecycle.block("target");
    await assert.rejects(internalAdapter.createSession("target"));
    assert.equal(await count(pool,'session WHERE "userId"=$1',"target"),0);
    await lifecycle.unblock("target");
    assert.ok(await internalAdapter.createSession("target"));
    assert.equal(await count(pool,'session WHERE "userId"=$1',"target"),1);
  });
});

test("owner admin reads accurate account metadata",{skip},async()=>{
  await withDatabase(async({pool})=>{
    const target=await seedAccount(pool,"target","target@example.com");
    await seedAccount(pool,"other","other@example.com");
    const admin=new PgOwnerAdmin(pool);
    const lifecycle=new PgAccountLifecycle(pool);
    assert.deepEqual(await admin.overview(),{
      users:2,verifiedUsers:2,blockedUsers:0,sessions:2,devices:2,toolCalls7d:2,toolCalls:2});
    const page=await admin.listUsers({query:"target@",offset:0,limit:25});
    assert.equal(page.total,1);
    assert.equal(page.users[0]?.email,"target@example.com");
    assert.deepEqual(page.users[0]?.providers,["google"]);
    assert.equal(page.users[0]?.devices,1);
    assert.equal(page.users[0]?.toolCalls,1);
    assert.equal(page.users[0]?.blocked,false);
    assert.ok(page.users[0]?.lastSignIn);
    assert.equal((await admin.listUsers({query:"%",offset:0,limit:25})).total,0);
    const second=await admin.listUsers({query:"",offset:1,limit:1});
    assert.equal(second.total,2);
    assert.equal(second.users.length,1);
    const detail=await admin.detail("target");
    assert.equal(detail?.projects,1);
    assert.equal(detail?.toolCalls30d,1);
    assert.equal(detail?.deviceList[0]?.alias,"Workstation");
    assert.equal(detail?.deviceList[0]?.state,"enabled");
    assert.equal(detail?.appList[0]?.name,"Client "+target.clientId);
    assert.equal(detail?.appList[0]?.canWrite,true);
    assert.equal(await admin.detail("missing"),null);
    await lifecycle.block("target");
    assert.equal((await admin.overview()).blockedUsers,1);
    assert.equal((await admin.detail("target"))?.blocked,true);
    assert.equal((await admin.detail("target"))?.deviceList[0]?.state,"revoked");
  });
});
