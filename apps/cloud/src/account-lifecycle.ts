import {APIError} from "better-auth/api";
import type {Pool,PoolClient} from "pg";

/**
 * Account-wide blocking and erasure.
 *
 * No extra schema: a block is one `client_token_cutoffs` row for the reserved
 * client id below, dated far in the future. The resource server already reads
 * that table for every bearer token, so signed JWTs stop working at once, and
 * Better Auth refuses new browser sessions while the row is in the future.
 */
export const ACCOUNT_CUTOFF_CLIENT="*";
const BLOCKED_UNTIL="9999-01-01T00:00:00Z";

export type AccountLifecyclePort={
  isBlocked(userId:string):Promise<boolean>;
  block(userId:string):Promise<boolean>;
  unblock(userId:string):Promise<boolean>;
  erase(userId:string):Promise<boolean>;
};

function validId(userId:string):boolean{
  return userId.length>0&&userId.length<=256;
}

/** Take the same per-client locks as client revocation and the issuance fence. */
async function lockClients(db:PoolClient,userId:string):Promise<string[]>{
  const found=await db.query<{client_id:string}>(
    'SELECT "clientId" AS client_id FROM "oauthConsent" WHERE "userId"=$1 '+
    'UNION SELECT "clientId" FROM "oauthRefreshToken" WHERE "userId"=$1 '+
    'UNION SELECT "clientId" FROM "oauthAccessToken" WHERE "userId"=$1 '+
    "UNION SELECT client_id FROM project_client_grants WHERE owner_sub=$1",[userId]);
  const clients=found.rows.map(row=>row.client_id)
    .filter(client=>client!==ACCOUNT_CUTOFF_CLIENT).sort((a,b)=>a.localeCompare(b));
  for(const client of clients){
    await db.query(
      "SELECT pg_advisory_xact_lock(hashtextextended($1 || chr(31) || $2, 48296018))",
      [userId,client]);
  }
  return clients;
}

async function setCutoff(db:PoolClient,userId:string,client:string,until:string|null):Promise<void>{
  await db.query(
    "INSERT INTO client_token_cutoffs(owner_sub,client_id,revoked_at) "+
    "VALUES($1,$2,COALESCE($3::timestamptz,clock_timestamp())) "+
    "ON CONFLICT(owner_sub,client_id) DO UPDATE SET revoked_at=excluded.revoked_at",
    [userId,client,until]);
}

/** Delete every credential a browser, an AI app or the command line holds. */
async function endSessions(db:PoolClient,userId:string):Promise<void>{
  const owned=[userId];
  await db.query('DELETE FROM "oauthAccessToken" WHERE "userId"=$1',owned);
  await db.query('DELETE FROM "oauthRefreshToken" WHERE "userId"=$1',owned);
  await db.query('DELETE FROM "oauthConsent" WHERE "userId"=$1',owned);
  await db.query("DELETE FROM session WHERE \"userId\"=$1",owned);
  await db.query(
    "UPDATE owner_api_tokens SET revoked_at=COALESCE(revoked_at,statement_timestamp()) WHERE owner_sub=$1",owned);
  await db.query("DELETE FROM owner_api_cli_requests WHERE owner_sub=$1",owned);
}

/**
 * Invalidate every way this account can act. Lock order matches the connector
 * read gate (device, session, cutoff, grant) so the two cannot deadlock.
 */
async function revokeAccess(db:PoolClient,userId:string,clients:readonly string[]):Promise<void>{
  const owned=[userId];
  await db.query(
    "UPDATE device_credentials SET revoked_at=COALESCE(revoked_at,clock_timestamp()) WHERE owner_sub=$1",owned);
  await db.query("UPDATE devices SET enabled=false WHERE owner_sub=$1",owned);
  await db.query(
    "UPDATE connector_sessions SET state='revoked' WHERE owner_sub=$1 AND state IN ('pending','active')",owned);
  await db.query(
    "UPDATE device_handshake_challenges SET status='revoked' WHERE owner_sub=$1 AND status='pending'",owned);
  // An approved but unredeemed pairing would otherwise enroll a new device.
  await db.query(
    "UPDATE pairing_challenges SET state='expired' WHERE owner_sub=$1 AND state='approved'",owned);
  for(const client of clients)await setCutoff(db,userId,client,null);
  await setCutoff(db,userId,ACCOUNT_CUTOFF_CLIENT,BLOCKED_UNTIL);
  await db.query("UPDATE project_client_grants SET enabled=false WHERE owner_sub=$1",owned);
  await db.query("UPDATE projects SET enabled=false WHERE owner_sub=$1",owned);
  await db.query(
    "UPDATE connector_managed_read_access SET enabled=false,native_operations='{}',updated_at=now() "+
    "WHERE project_id IN (SELECT id FROM projects WHERE owner_sub=$1)",owned);
  await endSessions(db,userId);
}

/** Children before parents; the account-wide cutoff is deliberately retained. */
const ERASE_STATEMENTS:readonly string[]=[
  // A client registered by this account may be used by others: keep it.
  'UPDATE "oauthClient" SET "userId"=NULL WHERE "userId"=$1',
  "DELETE FROM devices WHERE owner_sub=$1",
  "DELETE FROM pairing_challenges WHERE owner_sub=$1",
  "DELETE FROM device_replacements WHERE owner_sub=$1",
  "DELETE FROM owner_read_webauthn_challenges WHERE owner_sub=$1",
  "DELETE FROM owner_read_passkey_activations WHERE owner_sub=$1",
  "DELETE FROM owner_read_passkey_registrations WHERE owner_sub=$1",
  "DELETE FROM owner_read_passkeys WHERE owner_sub=$1",
  "DELETE FROM owner_read_approvals WHERE owner_sub=$1",
  "DELETE FROM client_grant_audit WHERE owner_sub=$1",
  "DELETE FROM usage_tool_calls WHERE owner_sub=$1",
  "DELETE FROM usage_monthly WHERE owner_sub=$1",
  "DELETE FROM pairing_review_budget WHERE owner_sub=$1",
  "DELETE FROM owner_api_tokens WHERE owner_sub=$1",
  "DELETE FROM client_token_cutoffs WHERE owner_sub=$1 AND client_id<>'*'",
  'DELETE FROM users WHERE "id"=$1'
];

export class PgAccountLifecycle implements AccountLifecyclePort{
  constructor(private readonly pool:Pool){}

  async isBlocked(userId:string):Promise<boolean>{
    if(!validId(userId))return false;
    const result=await this.pool.query<{blocked:boolean}>(
      "SELECT EXISTS (SELECT 1 FROM client_token_cutoffs "+
      "WHERE owner_sub=$1 AND client_id=$2 AND revoked_at>now()) AS blocked",
      [userId,ACCOUNT_CUTOFF_CLIENT]);
    return result.rows[0]?.blocked===true;
  }

  block(userId:string):Promise<boolean>{
    return this.withAccount(userId,(db,clients)=>revokeAccess(db,userId,clients));
  }

  /** Lifts the sign-in block only. Revoked tokens and devices stay revoked. */
  async unblock(userId:string):Promise<boolean>{
    if(!validId(userId))return false;
    const result=await this.pool.query(
      "UPDATE client_token_cutoffs SET revoked_at=clock_timestamp() "+
      "WHERE owner_sub=$1 AND client_id=$2 AND revoked_at>now()",
      [userId,ACCOUNT_CUTOFF_CLIENT]);
    return result.rowCount===1;
  }

  /** Ends browser sessions and app connections. Computers and projects stay. */
  signOutEverywhere(userId:string):Promise<boolean>{
    return this.withAccount(userId,async(db,clients)=>{
      for(const client of clients)await setCutoff(db,userId,client,null);
      await endSessions(db,userId);
    });
  }

  erase(userId:string):Promise<boolean>{
    return this.withAccount(userId,async(db,clients)=>{
      await revokeAccess(db,userId,clients);
      for(const statement of ERASE_STATEMENTS)await db.query(statement,[userId]);
    });
  }

  /** One transaction: either all access is gone or nothing changed. */
  private async withAccount(userId:string,
    work:(db:PoolClient,clients:readonly string[])=>Promise<void>):Promise<boolean>{
    if(!validId(userId))return false;
    const db=await this.pool.connect();
    try{
      await db.query("BEGIN");
      const clients=await lockClients(db,userId);
      const account=await db.query('SELECT 1 FROM users WHERE "id"=$1 FOR UPDATE',[userId]);
      if(account.rowCount!==1){await db.query("ROLLBACK");return false;}
      await work(db,clients);
      await db.query("COMMIT");
      return true;
    }catch(error){
      try{await db.query("ROLLBACK");}catch{/* keep the original error */}
      throw error;
    }finally{db.release();}
  }
}

type SessionSeed={userId?:string};

/** Refuse, and if one slipped through a race remove, sessions of blocked accounts. */
export function accountBlockSessionHooks(lifecycle:PgAccountLifecycle,pool:Pool){
  return {
    before:async(session:SessionSeed):Promise<boolean>=>{
      if(!session.userId||await lifecycle.isBlocked(session.userId))
        throw new APIError("FORBIDDEN",{message:"This account is blocked."});
      return true;
    },
    after:async(session:SessionSeed):Promise<void>=>{
      if(session.userId&&await lifecycle.isBlocked(session.userId))
        await pool.query('DELETE FROM session WHERE "userId"=$1',[session.userId]);
    }
  };
}
