import type {Pool} from "pg";
import {isOwnerAllowed} from "./owner-allowlist.js";

export type OwnerAdminUser={
  id:string;
  name:string;
  email:string;
  emailVerified:boolean;
  createdAt:string;
  lastSignIn:string|null;
};

export type OwnerAdminOverview={
  users:number;
  verifiedUsers:number;
  sessions:number;
};

export type OwnerAdminPort={
  overview():Promise<OwnerAdminOverview>;
  listUsers(query?:string):Promise<OwnerAdminUser[]>;
  account(id:string):Promise<Pick<OwnerAdminUser,"email"|"emailVerified">|null>;
};

export type OwnerAdminServices={
  allowlist:ReadonlySet<string>|undefined;
  store:OwnerAdminPort;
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

export class PgOwnerAdmin implements OwnerAdminPort{
  constructor(private readonly pool:Pool){}

  async overview():Promise<OwnerAdminOverview>{
    const result=await this.pool.query<{users:string;verified:string;sessions:string}>(
      `SELECT
         (SELECT count(*)::text FROM users) AS users,
         (SELECT count(*)::text FROM users WHERE "emailVerified"=true) AS verified,
         (SELECT count(*)::text FROM session WHERE "expiresAt">now()) AS sessions`
    );
    const row=result.rows[0];
    return {
      users:Number(row?.users??0),
      verifiedUsers:Number(row?.verified??0),
      sessions:Number(row?.sessions??0)
    };
  }

  async listUsers(query=""):Promise<OwnerAdminUser[]>{
    const needle=query.trim().slice(0,120);
    const result=needle
      ?await this.pool.query<{id:string;name:string;email:string;emailVerified:boolean;createdAt:DbTimestamp;lastSignIn:DbTimestamp|null}>(
        `SELECT u.id,u.name,u.email,u."emailVerified",u."createdAt",
                (SELECT max(s."updatedAt") FROM session s WHERE s."userId"=u.id) AS "lastSignIn"
         FROM users u
         WHERE u.email ILIKE $1 OR u.name ILIKE $1
         ORDER BY u."createdAt" DESC
         LIMIT 100`,
        ["%"+needle.replaceAll("%",String.raw`\%`).replaceAll("_",String.raw`\_`)+"%"]
      )
      :await this.pool.query<{id:string;name:string;email:string;emailVerified:boolean;createdAt:DbTimestamp;lastSignIn:DbTimestamp|null}>(
        `SELECT u.id,u.name,u.email,u."emailVerified",u."createdAt",
                (SELECT max(s."updatedAt") FROM session s WHERE s."userId"=u.id) AS "lastSignIn"
         FROM users u
         ORDER BY u."createdAt" DESC
         LIMIT 100`
      );
    return result.rows.map(row=>({
      id:row.id,
      name:row.name,
      email:row.email,
      emailVerified:row.emailVerified===true,
      createdAt:isoStamp(row.createdAt),
      lastSignIn:optionalIsoStamp(row.lastSignIn)
    }));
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
