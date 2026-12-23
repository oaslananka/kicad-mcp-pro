import type {Pool} from "pg";
import {isOwnerAllowed} from "./owner-allowlist.js";
import type {AccountLifecyclePort} from "./account-lifecycle.js";

export type OwnerAdminUser={
  id:string;
  name:string;
  email:string;
  emailVerified:boolean;
  createdAt:string;
  lastSignIn:string|null;
  providers:string[];
  devices:number;
  toolCalls:number;
  blocked:boolean;
};

export type OwnerAdminDevice={
  alias:string;
  state:"enabled"|"disabled"|"revoked";
  lastSeenAt:string|null;
  createdAt:string;
};

export type OwnerAdminApp={name:string;clientId:string;canWrite:boolean;connectedAt:string};

export type OwnerAdminDetail=OwnerAdminUser&{
  projects:number;
  toolCalls30d:number;
  lastToolCall:string|null;
  deviceList:OwnerAdminDevice[];
  appList:OwnerAdminApp[];
};

export type OwnerAdminOverview={
  users:number;
  verifiedUsers:number;
  blockedUsers:number;
  sessions:number;
  devices:number;
  toolCalls7d:number;
  toolCalls:number;
};

export type OwnerAdminQuery={query:string;offset:number;limit:number};
export type OwnerAdminUserPage={users:OwnerAdminUser[];total:number};

export type OwnerAdminPort={
  overview():Promise<OwnerAdminOverview>;
  listUsers(query:OwnerAdminQuery):Promise<OwnerAdminUserPage>;
  detail(id:string):Promise<OwnerAdminDetail|null>;
  account(id:string):Promise<Pick<OwnerAdminUser,"email"|"emailVerified">|null>;
};

export type OwnerAdminServices={
  allowlist:ReadonlySet<string>|undefined;
  store:OwnerAdminPort;
  lifecycle:AccountLifecyclePort;
};

/** Admin is fail-closed: no allowlist means no service-owner surface. */
export function isCloudServiceOwner(
  allowlist:ReadonlySet<string>|undefined,
  email:string|null|undefined,
  emailVerified:boolean|null|undefined
):boolean{
  return Boolean(allowlist)&&isOwnerAllowed(allowlist,email,emailVerified);
}

type DbTimestamp=Date|string;

function isoStamp(value:DbTimestamp):string{
  return value instanceof Date?value.toISOString():String(value);
}

function optionalIsoStamp(value:DbTimestamp|null):string|null{
  return value==null?null:isoStamp(value);
}

/** Service owner accounts are never a target of blocking or deletion. */
export function isProtectedAccount(
  allowlist:ReadonlySet<string>|undefined,email:string
):boolean{
  return allowlist?.has(email.trim().toLowerCase())===true;
}

type UserRow={
  id:string;name:string;email:string;emailVerified:boolean;
  createdAt:DbTimestamp;lastSignIn:DbTimestamp|null;
  providers:string[]|null;devices:string;toolCalls:string;blocked:boolean;
};

// Metadata only: never tokens, device keys, project paths or tool payloads.
const USER_SELECT=`
  SELECT u.id,u.name,u.email,u."emailVerified",u."createdAt",
    GREATEST(
      (SELECT max(s."updatedAt") FROM session s WHERE s."userId"=u.id),
      (SELECT max(a."updatedAt") FROM account a WHERE a."userId"=u.id)) AS "lastSignIn",
    (SELECT array_agg(DISTINCT a."providerId" ORDER BY a."providerId")
       FROM account a WHERE a."userId"=u.id) AS providers,
    (SELECT count(*)::text FROM devices d
       JOIN device_credentials k ON k.device_id=d.id AND k.owner_sub=d.owner_sub
       WHERE d.owner_sub=u.id AND d.enabled AND k.revoked_at IS NULL) AS devices,
    (SELECT COALESCE(sum(m.calls),0)::text FROM usage_monthly m WHERE m.owner_sub=u.id) AS "toolCalls",
    EXISTS (SELECT 1 FROM client_token_cutoffs c
       WHERE c.owner_sub=u.id AND c.client_id='*' AND c.revoked_at>now()) AS blocked
  FROM users u`;

function userFromRow(row:UserRow):OwnerAdminUser{
  return {
    id:row.id,
    name:row.name,
    email:row.email,
    emailVerified:row.emailVerified===true,
    createdAt:isoStamp(row.createdAt),
    lastSignIn:optionalIsoStamp(row.lastSignIn),
    providers:row.providers??[],
    devices:Number(row.devices),
    toolCalls:Number(row.toolCalls),
    blocked:row.blocked===true
  };
}

export class PgOwnerAdmin implements OwnerAdminPort{
  constructor(private readonly pool:Pool){}

  async overview():Promise<OwnerAdminOverview>{
    const result=await this.pool.query<Record<keyof OwnerAdminOverview,string>>(
      `SELECT
         (SELECT count(*)::text FROM users) AS users,
         (SELECT count(*)::text FROM users WHERE "emailVerified"=true) AS "verifiedUsers",
         (SELECT count(*)::text FROM users u JOIN client_token_cutoffs c ON c.owner_sub=u.id
            WHERE c.client_id='*' AND c.revoked_at>now()) AS "blockedUsers",
         (SELECT count(*)::text FROM session WHERE "expiresAt">now()) AS sessions,
         (SELECT count(*)::text FROM devices d
            JOIN device_credentials k ON k.device_id=d.id AND k.owner_sub=d.owner_sub
            WHERE d.enabled AND k.revoked_at IS NULL) AS devices,
         (SELECT count(*)::text FROM usage_tool_calls
            WHERE occurred_at>now()-interval '7 days') AS "toolCalls7d",
         (SELECT COALESCE(sum(calls),0)::text FROM usage_monthly) AS "toolCalls"`
    );
    const row=result.rows[0];
    return {
      users:Number(row?.users??0),
      verifiedUsers:Number(row?.verifiedUsers??0),
      blockedUsers:Number(row?.blockedUsers??0),
      sessions:Number(row?.sessions??0),
      devices:Number(row?.devices??0),
      toolCalls7d:Number(row?.toolCalls7d??0),
      toolCalls:Number(row?.toolCalls??0)
    };
  }

  async listUsers({query,offset,limit}:OwnerAdminQuery):Promise<OwnerAdminUserPage>{
    const needle=query.trim().slice(0,120);
    const pattern="%"+needle.replaceAll("\\",String.raw`\\`)
      .replaceAll("%",String.raw`\%`).replaceAll("_",String.raw`\_`)+"%";
    const filter=" WHERE $1='' OR u.email ILIKE $2 OR u.name ILIKE $2 OR u.id=$1";
    const size=Math.min(Math.max(Math.trunc(limit)||0,1),100);
    const skip=Math.max(Math.trunc(offset)||0,0);
    const [total,rows]=await Promise.all([
      this.pool.query<{n:string}>("SELECT count(*)::text AS n FROM users u"+filter,[needle,pattern]),
      this.pool.query<UserRow>(USER_SELECT+filter+
        ' ORDER BY u."createdAt" DESC,u.id LIMIT $3 OFFSET $4',[needle,pattern,size,skip])
    ]);
    return {users:rows.rows.map(userFromRow),total:Number(total.rows[0]?.n??0)};
  }

  async detail(id:string):Promise<OwnerAdminDetail|null>{
    const found=await this.pool.query<UserRow>(USER_SELECT+" WHERE u.id=$1",[id]);
    const row=found.rows[0];
    if(!row)return null;
    const [facts,devices,apps]=await Promise.all([
      this.pool.query<{projects:string;recent:string;last:DbTimestamp|null}>(
        `SELECT
           (SELECT count(*)::text FROM projects WHERE owner_sub=$1) AS projects,
           (SELECT count(*)::text FROM usage_tool_calls
              WHERE owner_sub=$1 AND occurred_at>now()-interval '30 days') AS recent,
           (SELECT max(occurred_at) FROM usage_tool_calls WHERE owner_sub=$1) AS last`,[id]),
      this.pool.query<{alias:string;enabled:boolean;revoked:boolean;lastSeenAt:DbTimestamp|null;createdAt:DbTimestamp}>(
        `SELECT d.alias,d.enabled,d.last_seen_at AS "lastSeenAt",d.created_at AS "createdAt",
                (k.device_id IS NULL OR k.revoked_at IS NOT NULL) AS revoked
         FROM devices d LEFT JOIN device_credentials k
           ON k.device_id=d.id AND k.owner_sub=d.owner_sub
         WHERE d.owner_sub=$1 ORDER BY d.created_at DESC LIMIT 100`,[id]),
      this.pool.query<{name:string|null;clientId:string;canWrite:boolean;connectedAt:DbTimestamp}>(
        `SELECT o.name,c."clientId",c.scopes ? 'projects:write' AS "canWrite",c."createdAt" AS "connectedAt"
         FROM "oauthConsent" c LEFT JOIN "oauthClient" o ON o."clientId"=c."clientId"
         WHERE c."userId"=$1 ORDER BY c."createdAt" DESC LIMIT 100`,[id])
    ]);
    return {
      ...userFromRow(row),
      projects:Number(facts.rows[0]?.projects??0),
      toolCalls30d:Number(facts.rows[0]?.recent??0),
      lastToolCall:optionalIsoStamp(facts.rows[0]?.last??null),
      deviceList:devices.rows.map(device=>{
        let state:OwnerAdminDevice["state"]=device.enabled?"enabled":"disabled";
        if(device.revoked)state="revoked";
        return {alias:device.alias,state,
          lastSeenAt:optionalIsoStamp(device.lastSeenAt),createdAt:isoStamp(device.createdAt)};
      }),
      appList:apps.rows.map(app=>({
        name:app.name||app.clientId,clientId:app.clientId,
        canWrite:app.canWrite===true,connectedAt:isoStamp(app.connectedAt)
      }))
    };
  }

  async account(id:string):Promise<Pick<OwnerAdminUser,"email"|"emailVerified">|null>{
    const result=await this.pool.query<{email:string;emailVerified:boolean}>(
      `SELECT email,"emailVerified" FROM users WHERE id=$1`,
      [id]
    );
    const row=result.rows[0];
    return row?{email:row.email,emailVerified:row.emailVerified===true}:null;
  }
}
