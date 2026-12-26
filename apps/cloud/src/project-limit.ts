import type {Pool,PoolClient} from "pg";

/** The number of projects an account may connect; undefined while no limit applies. */
export type ProjectLimitLookup=(ownerSub:string)=>Promise<number|undefined>;

/** Applies to new projects only: a lower limit never removes or pauses an existing one. */
export class ProjectLimitReached extends Error {
  constructor(readonly limit:number){super("PROJECT_LIMIT_REACHED");}
}

/** Projects on computers that were disconnected for good do not use up a plan. */
export async function connectedProjects(db:Pick<Pool,"query">,ownerSub:string):Promise<number>{
  const rows=await db.query<{n:number}>(
    "SELECT count(*)::integer AS n FROM projects p JOIN device_credentials c "+
    "ON c.device_id=p.device_id AND c.owner_sub=p.owner_sub "+
    "WHERE p.owner_sub=$1 AND c.revoked_at IS NULL",[ownerSub]);
  return rows.rows[0]?.n??0;
}

/**
 * Call inside the transaction that adds the project. The lock makes additions of one
 * account wait for each other, so two at once cannot both take the last place.
 */
export async function requireProjectRoom(db:PoolClient,ownerSub:string,limit:number|undefined):Promise<void>{
  if(limit===undefined)return;
  await db.query("SELECT pg_advisory_xact_lock(hashtextextended($1,48296019))",[ownerSub]);
  if(await connectedProjects(db,ownerSub)>=limit)throw new ProjectLimitReached(limit);
}
