import type {Pool} from "pg";

/** The number of requests an account may use in one calendar month; undefined while no limit applies. */
export type RequestLimitLookup=(ownerSub:string)=>Promise<number|undefined>;
type RequestCounter=(ownerSub:string)=>Promise<number>;
type RefusedCall=Readonly<{isError:true;content:ReadonlyArray<{type:"text";text:string}>;structuredContent:object}>;

/** These only look something up in Cloud, so an account can always see what it has. */
const NOT_COUNTED=["get_service_status","list_devices","list_projects","get_project","list_project_capabilities",
  "discover_project_workflow","get_project_presence","local_mcp_catalog","get_project_editor_status"];
const day=new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});

/** The first day of the next calendar month in UTC, when counting starts again. */
export function nextMonth(now=new Date()):string{
  return day.format(new Date(Date.UTC(now.getUTCFullYear(),now.getUTCMonth()+1,1)));
}

/** Tools that ran in KiCad this month. A failed or refused request never uses up a plan. */
export async function requestsThisMonth(db:Pick<Pool,"query">,ownerSub:string):Promise<number>{
  const rows=await db.query<{n:number}>(
    "SELECT count(*)::integer AS n FROM usage_tool_calls WHERE owner_sub=$1 AND status='success' "+
    "AND occurred_at>=date_trunc('month',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AND tool<>ALL($2::text[])",
    [ownerSub,NOT_COUNTED]);
  return rows.rows[0]?.n??0;
}

/** Says what happened and what helps. Store rules do not allow it to advertise a plan. */
function refusal(limit:number):RefusedCall{
  const resetsOn=nextMonth();
  const structuredContent={success:false,reason:"monthly_request_limit_reached",limit,resetsOn,retrySafe:false,
    guidance:"Nothing ran. This Cloud account has reached its limit for this month ("+limit+" requests). "+
      "Requests work again on "+resetsOn+". KiCad MCP Pro used directly on the computer, without Cloud, has no limit."};
  return {isError:true,content:[{type:"text",text:JSON.stringify(structuredContent)}],structuredContent};
}

/** Undefined allows the request. Requests already running may pass the limit by a few. */
export class RequestLimit {
  constructor(private readonly limit:RequestLimitLookup,private readonly used:RequestCounter){}

  async refuse(ownerSub:string):Promise<RefusedCall|undefined>{
    const limit=await this.limit(ownerSub);
    if(limit===undefined)return undefined;
    try{return await this.used(ownerSub)>=limit?refusal(limit):undefined;}
    // A counter that cannot be read must not lock anyone out.
    catch{return undefined;}
  }
}

/** Puts the limit in front of the only path that runs a tool on the user's computer. */
export function limitCalls<A extends unknown[]>(call:((...args:A)=>Promise<unknown>)|undefined,
  requests:Pick<RequestLimit,"refuse">|undefined,ownerSub:string):((...args:A)=>Promise<unknown>)|undefined{
  if(!call||!requests)return call;
  return async(...args)=>await requests.refuse(ownerSub)??call(...args);
}
