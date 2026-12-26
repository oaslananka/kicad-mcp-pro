import type {Pool} from "pg";
import {randomUUID} from "node:crypto";
import {connectedProjects,requireProjectRoom,type ProjectLimitLookup} from "./project-limit.js";

const ID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
/** Labels only. Paths and KiCad files are never stored in Cloud. */
export function validProjectAlias(value:string):boolean{
  return value.length>=1&&value.length<=64&&
    /^[\p{L}\p{N}][\p{L}\p{N} ._()\-]*$/u.test(value)&&value.trim()===value;
}


export interface ManagedDevice {
  id:string;
  alias:string;
  enabled:boolean;
  revoked:boolean;
  fingerprint:string;
  createdAt:Date;
}

/** No device credentials, private keys or local project paths are returned. */
export class PgDeviceManagement {
  constructor(private readonly pool:Pool,private readonly projectLimit?:ProjectLimitLookup){}

  async connectedProjects(owner:string):Promise<number>{
    return connectedProjects(this.pool,owner);
  }

  /** For a friendly answer before a folder is chosen. createProject checks again under a lock. */
  async hasProjectRoom(owner:string):Promise<boolean>{
    const limit=await this.projectLimit?.(owner);
    return limit===undefined||await connectedProjects(this.pool,owner)<limit;
  }

  async list(owner:string):Promise<ManagedDevice[]> {
    if(!owner||owner.length>256)return [];
    const result=await this.pool.query<{
      id:string;alias:string;enabled:boolean;revoked:boolean;
      fingerprint:string;created_at:Date;
    }>(
      "SELECT d.id,d.alias,d.enabled,(c.revoked_at IS NOT NULL) AS revoked,"+
      "c.key_fingerprint AS fingerprint,d.created_at FROM devices d "+
      "JOIN device_credentials c ON c.device_id=d.id AND c.owner_sub=d.owner_sub "+
      "WHERE d.owner_sub=$1 ORDER BY d.created_at DESC,d.id LIMIT 100",[owner]);
    return result.rows.map(r=>({
      id:r.id,alias:r.alias,enabled:r.enabled,revoked:r.revoked,
      fingerprint:r.fingerprint,createdAt:r.created_at
    }));
  }

  /** Explicit owner activation. Never reactivate a revoked credential. */
  async enableDevice(owner:string,id:string):Promise<boolean>{
    if(!owner||owner.length>256||!ID.test(id))return false;
    const db=await this.pool.connect();
    try{
      await db.query("BEGIN");
      const row=await db.query(
        "SELECT d.id FROM devices d JOIN device_credentials c "+
        "ON c.device_id=d.id AND c.owner_sub=d.owner_sub "+
        "WHERE d.id=$1 AND d.owner_sub=$2 AND c.revoked_at IS NULL FOR UPDATE OF d,c",[id,owner]);
      if(row.rowCount!==1){await db.query("ROLLBACK");return false;}
      await db.query("UPDATE devices SET enabled=true WHERE id=$1 AND owner_sub=$2",[id,owner]);
      await db.query("COMMIT");
      return true;
    }catch(error){
      await db.query("ROLLBACK");
      throw error;
    }finally{db.release();}
  }

  /**
   * Register metadata only; a local path is never accepted or stored.
   * Throws ProjectLimitReached when the plan of this account has no room left.
   */
  async createProject(owner:string,deviceId:string,alias:string):Promise<string|null>{
    if(!owner||owner.length>256||!ID.test(deviceId)||
      !validProjectAlias(alias))return null;
    const limit=await this.projectLimit?.(owner);
    const db=await this.pool.connect();
    try{
      await db.query("BEGIN");
      const row=await db.query(
        "SELECT d.id FROM devices d JOIN device_credentials c "+
        "ON c.device_id=d.id AND c.owner_sub=d.owner_sub "+
        "WHERE d.id=$1 AND d.owner_sub=$2 AND d.enabled=true AND c.revoked_at IS NULL "+
        "FOR UPDATE OF d,c",[deviceId,owner]);
      if(row.rowCount!==1){await db.query("ROLLBACK");return null;}
      const count=await db.query<{n:number}>(
        "SELECT count(*)::integer AS n FROM projects WHERE device_id=$1 AND owner_sub=$2",
        [deviceId,owner]);
      if((count.rows[0]?.n??100)>=50){await db.query("ROLLBACK");return null;}
      await requireProjectRoom(db,owner,limit);
      const projectId=randomUUID();
      await db.query(
        "INSERT INTO projects(id,owner_sub,device_id,alias,enabled,max_mode) "+
        "VALUES($1,$2,$3,$4,true,'readonly')",[projectId,owner,deviceId,alias]);
      // Adding a project shares it with the apps the owner chooses. It must not start paused.
      await db.query("INSERT INTO connector_managed_read_access(project_id,enabled) VALUES($1,true)",[projectId]);
      await db.query("COMMIT");
      return projectId;
    }catch(error){
      await db.query("ROLLBACK");
      throw error;
    }finally{db.release();}
  }

  async listProjects(owner:string):Promise<Array<{
    id:string;deviceId:string;alias:string;enabled:boolean
  }>>{
    if(!owner||owner.length>256)return [];
    const rows=await this.pool.query<{
      id:string;device_id:string;alias:string;enabled:boolean
    }>(
      "SELECT p.id,p.device_id,p.alias,p.enabled FROM projects p "+
      "WHERE p.owner_sub=$1 ORDER BY p.created_at DESC,p.id LIMIT 100",[owner]);
    return rows.rows.map(row=>({id:row.id,deviceId:row.device_id,
      alias:row.alias,enabled:row.enabled}));
  }

  /** Change a display label, never a path or a KiCad folder on disk. */
  async renameProject(owner:string,id:string,alias:string):Promise<boolean>{
    if(!owner||owner.length>256||!ID.test(id)||!validProjectAlias(alias))return false;
    const rows=await this.pool.query(
      "UPDATE projects SET alias=$3 WHERE id=$1 AND owner_sub=$2 RETURNING id",
      [id,owner,alias]);
    return rows.rowCount===1;
  }

  /** Remove one owner's Cloud project and its dependent grants, not the local KiCad files. */
  async deleteProject(owner:string,id:string):Promise<boolean>{
    if(!owner||owner.length>256||!ID.test(id))return false;
    const result=await this.pool.query(
      "DELETE FROM projects WHERE id=$1 AND owner_sub=$2 RETURNING id",
      [id,owner]
    );
    return result.rowCount===1;
  }

  /**
   * Permanently forget an already-revoked device and all its dependent
   * project, grant, session and credential records. Never delete an active
   * credential: revocation must happen independently first. Device and
   * credential ownership are checked in the same atomic DELETE.
   */
  async deleteRevokedDevice(owner:string,id:string):Promise<boolean>{
    if(!owner||owner.length>256||!ID.test(id))return false;
    const result=await this.pool.query(
      "DELETE FROM devices d USING device_credentials c "+
      "WHERE d.id=$1 AND d.owner_sub=$2 AND c.device_id=d.id "+
      "AND c.owner_sub=d.owner_sub AND c.revoked_at IS NOT NULL RETURNING d.id",
      [id,owner]
    );
    return result.rowCount===1;
  }

  /**
   * Owner-scoped, irreversible revocation and cascading permission fence.
   * This cannot be undone by toggling the device enabled flag later.
   */
  async revokeDevice(owner:string,id:string):Promise<boolean> {
    if(!owner||owner.length>256||!ID.test(id))return false;
    const db=await this.pool.connect();
    try{
      await db.query("BEGIN");
      const existing=await db.query(
        "SELECT d.id FROM devices d JOIN device_credentials c "+
        "ON c.device_id=d.id AND c.owner_sub=d.owner_sub "+
        "WHERE d.id=$1 AND d.owner_sub=$2 FOR UPDATE OF d,c",[id,owner]);
      if(existing.rowCount!==1){await db.query("ROLLBACK");return false;}
      await db.query(
        "UPDATE device_credentials SET revoked_at=COALESCE(revoked_at,clock_timestamp()) "+
        "WHERE device_id=$1 AND owner_sub=$2",[id,owner]);
      await db.query("UPDATE devices SET enabled=false WHERE id=$1 AND owner_sub=$2",[id,owner]);
      await db.query(
        "UPDATE connector_sessions SET state='revoked' "+
        "WHERE device_id=$1 AND owner_sub=$2 AND state IN ('pending','active')",[id,owner]);
      await db.query(
        "UPDATE device_handshake_challenges SET status='revoked' "+
        "WHERE device_id=$1 AND owner_sub=$2 AND status='pending'",[id,owner]);
      await db.query(
        "UPDATE project_client_grants SET enabled=false WHERE owner_sub=$2 "+
        "AND project_id IN (SELECT id FROM projects WHERE device_id=$1 AND owner_sub=$2)",
        [id,owner]);
      await db.query("UPDATE projects SET enabled=false WHERE device_id=$1 AND owner_sub=$2",[id,owner]);
      await db.query("COMMIT");
      return true;
    }catch(error){
      try{await db.query("ROLLBACK");}catch{/* preserve cause */}
      throw error;
    }finally{db.release();}
  }
}
