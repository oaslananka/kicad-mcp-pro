import {APIError,createAuthEndpoint,createAuthMiddleware,getSessionFromCtx} from "better-auth/api";
import {setSessionCookie} from "better-auth/cookies";
import {verifyPassword} from "better-auth/crypto";
import type {BetterAuthPlugin} from "better-auth";
import type {Pool} from "pg";
import {z} from "zod";
import type {PgAccountLifecycle} from "./account-lifecycle.js";
import {parseOwnerAllowlist} from "./owner-allowlist.js";

/**
 * A temporary password sign-in for ONE demo account, used by app-store reviewers
 * who cannot pass the extra checks of Google or GitHub on a new computer.
 *
 * It is off unless both settings below are present, and it closes by itself after
 * the given day. It never creates or opens any other account.
 */
export type ReviewSignIn=Readonly<{email:string;passwordHash:string;closesAt:number}>;

const DAY_MS=86_400_000;
const MAX_DAYS=90;
const ATTEMPTS_PER_MINUTE=20;

/** One fixed address on this service's own host, so no Google or GitHub account can own it. */
export function reviewEmail(publicOrigin:string):string{
  return "store-review@"+new URL(publicOrigin).hostname.toLowerCase();
}

/** Milliseconds at the end of a UTC calendar day, or null when the day does not exist. */
function endOfDay(value:string):number|null{
  if(!/^\d{4}-\d{2}-\d{2}$/.test(value))return null;
  const start=Date.parse(value+"T00:00:00Z");
  if(!Number.isFinite(start)||new Date(start).toISOString().slice(0,10)!==value)return null;
  return start+DAY_MS;
}

/** Undefined when not configured. A partial or malformed setting stops startup. */
export function reviewSignInFromEnvironment(env:NodeJS.ProcessEnv,publicOrigin:string,
  now=Date.now()):ReviewSignIn|undefined{
  const passwordHash=env.REVIEW_SIGN_IN_PASSWORD_HASH??"";
  const until=env.REVIEW_SIGN_IN_UNTIL??"";
  if(!passwordHash&&!until)return undefined;
  if(!/^[a-f0-9]{32}:[a-f0-9]{128}$/.test(passwordHash))
    throw new Error("REVIEW_SIGN_IN_PASSWORD_HASH must be the hash printed by new-review-password.mjs");
  const closesAt=endOfDay(until);
  if(closesAt===null||closesAt-now>(MAX_DAYS+1)*DAY_MS)
    throw new Error("REVIEW_SIGN_IN_UNTIL must be a date like 2027-01-31, at most "+MAX_DAYS+" days ahead");
  const email=reviewEmail(publicOrigin);
  if(parseOwnerAllowlist(env.OWNER_ALLOWED_EMAILS)?.has(email))
    throw new Error("The review account must not be a service owner");
  return {email,passwordHash,closesAt};
}

export function isReviewOpen(review:ReviewSignIn|undefined,now=Date.now()):review is ReviewSignIn{
  return review!==undefined&&now<review.closesAt;
}

/** Limits the cost of password checks. The password itself is random and long. */
function attemptBudget(){
  let windowStart=0,used=0;
  return (now:number):boolean=>{
    if(now-windowStart>=60_000){windowStart=now;used=0;}
    used+=1;
    return used<=ATTEMPTS_PER_MINUTE;
  };
}

export function reviewSignInPlugin(publicOrigin:string,review?:ReviewSignIn){
  const withinBudget=attemptBudget();
  const email=reviewEmail(publicOrigin);
  return {
    id:"review-sign-in",
    endpoints:{
      // Server only: reachable through our own form, never as a public API route.
      reviewSignIn:createAuthEndpoint("/review-sign-in",{
        method:"POST",
        body:z.object({email:z.string().max(254),password:z.string().max(256)}),
        metadata:{SERVER_ONLY:true}
      },async ctx=>{
        if(!isReviewOpen(review))throw new APIError("NOT_FOUND");
        if(!withinBudget(Date.now()))throw new APIError("TOO_MANY_REQUESTS");
        const passwordMatches=await verifyPassword({hash:review.passwordHash,password:ctx.body.password});
        if(!passwordMatches||ctx.body.email.trim().toLowerCase()!==email)
          throw new APIError("UNAUTHORIZED");
        const {internalAdapter}=ctx.context;
        const found=await internalAdapter.findUserByEmail(email,{includeAccounts:true});
        // The demo account has no other way in. Anything else is not the demo account.
        if(found?.accounts.length)throw new APIError("FORBIDDEN");
        const user=found?.user??await internalAdapter.createUser(
          {email,name:"Store review",emailVerified:true},{method:"review-sign-in"});
        const session=await internalAdapter.createSession(user.id);
        await setSessionCookie(ctx,{session,user});
        return ctx.json({ok:true});
      })
    },
    hooks:{
      // A linked provider would keep the demo account open after the review.
      before:[{
        matcher:ctx=>ctx.path==="/link-social",
        handler:createAuthMiddleware(async ctx=>{
          const session=await getSessionFromCtx(ctx);
          if(session?.user.email===email)throw new APIError("FORBIDDEN");
        })
      }]
    }
  } satisfies BetterAuthPlugin;
}

/** Ends every session and app connection of the demo account; its computer stays paired. */
async function endReviewAccess(pool:Pool,lifecycle:PgAccountLifecycle,email:string):Promise<void>{
  const found=await pool.query<{id:string}>('SELECT "id" FROM users WHERE "email"=$1',[email]);
  const userId=found.rows[0]?.id;
  if(userId)await lifecycle.signOutEverywhere(userId);
}

/**
 * Keeps "closed" true for access that was given earlier: checked at startup and
 * every minute, so a passed end date also ends running sessions.
 */
export function watchReviewClosing(pool:Pool,lifecycle:PgAccountLifecycle,
  publicOrigin:string,review?:ReviewSignIn):{check:()=>Promise<void>;stop:()=>void}{
  let closed=false,running=false;
  const check=async():Promise<void>=>{
    if(closed||running||isReviewOpen(review))return;
    running=true;
    try{
      await endReviewAccess(pool,lifecycle,reviewEmail(publicOrigin));
      closed=true;
    }catch{
      process.stderr.write("Review access could not be closed; trying again in a minute\n");
    }finally{running=false;}
  };
  const timer=setInterval(()=>{void check();},60_000);
  timer.unref();
  return {check,stop:()=>clearInterval(timer)};
}
