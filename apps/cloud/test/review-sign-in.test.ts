import assert from "node:assert/strict";
import {createHash,randomBytes,randomUUID} from "node:crypto";
import {test} from "node:test";
import {hashPassword} from "better-auth/crypto";
import pg from "pg";
import {PgAccountLifecycle} from "../src/account-lifecycle.js";
import {browserResponse} from "../src/browser.js";
import {consentResponse} from "../src/consent.js";
import {createIdentity,identityFromEnvironment} from "../src/identity.js";
import {migrateDatabase} from "../src/migrations.js";
import {isReviewOpen,reviewEmail,reviewSignInFromEnvironment,watchReviewClosing,
  type ReviewSignIn} from "../src/review-sign-in.js";

const connectionString=process.env.TEST_DATABASE_URL;
const skip=!connectionString;
const origin="https://cloud.example";
const email="store-review@cloud.example";
const DAY=86_400_000;
const hash="a".repeat(32)+":"+"b".repeat(128);
const day=(offset:number)=>new Date(Date.now()+offset*DAY).toISOString().slice(0,10);
const secret=randomBytes(48).toString("hex");
const social={googleId:"id",googleSecret:"secret",githubId:"",githubSecret:""};

function build(review?:ReviewSignIn,pool?:pg.Pool,allowed?:ReadonlySet<string>){
  return createIdentity({publicOrigin:origin,audience:origin+"/mcp",
    databaseUrl:connectionString??"postgresql://127.0.0.1:65432/unused"},
  {secret,...social,review},pool??new pg.Pool({allowExitOnIdle:true,
    connectionString:connectionString??"postgresql://127.0.0.1:65432/unused"}),allowed);
}
const open=(passwordHash=hash):ReviewSignIn=>({email,passwordHash,closesAt:Date.now()+DAY});
function submit(password:string,extra:{email?:string;query?:string;origin?:string;body?:string}={}):Request{
  return new Request(origin+"/sign-in/review",{method:"POST",
    headers:{Origin:extra.origin??origin,"Content-Type":"application/x-www-form-urlencoded"},
    body:extra.body??new URLSearchParams({oauth_query:extra.query??"",email:extra.email??email,password}).toString()});
}
const cookieOf=(response:Response)=>response.headers.getSetCookie().map(item=>item.split(";")[0]).join("; ");

test("the review sign-in is off unless both settings are valid",()=>{
  const read=(env:NodeJS.ProcessEnv)=>reviewSignInFromEnvironment(env,origin);
  assert.equal(read({}),undefined);
  assert.equal(read({REVIEW_SIGN_IN_PASSWORD_HASH:"",REVIEW_SIGN_IN_UNTIL:""}),undefined);
  const good={REVIEW_SIGN_IN_PASSWORD_HASH:hash,REVIEW_SIGN_IN_UNTIL:day(10)};
  assert.equal(read(good)?.email,email);
  assert.equal(isReviewOpen(read(good)),true);
  assert.equal(isReviewOpen(undefined),false);
  for(const bad of [{REVIEW_SIGN_IN_UNTIL:""},{REVIEW_SIGN_IN_PASSWORD_HASH:""},
    {REVIEW_SIGN_IN_PASSWORD_HASH:"plain-password"},{REVIEW_SIGN_IN_UNTIL:"2027-02-31"},
    {REVIEW_SIGN_IN_UNTIL:"soon"},{REVIEW_SIGN_IN_UNTIL:day(92)}])
    assert.throws(()=>read({...good,...bad}),/REVIEW_SIGN_IN/);
  assert.throws(()=>read({...good,OWNER_ALLOWED_EMAILS:email}),/must not be a service owner/);
  // A passed date closes the sign-in; it must not stop the service.
  assert.equal(isReviewOpen(read({...good,REVIEW_SIGN_IN_UNTIL:day(-2)})),false);
  // The named day itself is still included.
  assert.equal(isReviewOpen(read({...good,REVIEW_SIGN_IN_UNTIL:day(0)})),true);
});

test("while closed, nothing shows or answers the review sign-in",async()=>{
  const expired:ReviewSignIn={...open(),closesAt:Date.now()-1};
  for(const review of [undefined,expired]){
    const identity=build(review);
    const page=await browserResponse(new Request(origin+"/sign-in"),identity,origin,undefined,{review});
    assert.doesNotMatch(await page!.text(),/reviewer|\/sign-in\/review/);
    assert.equal(await browserResponse(new Request(origin+"/sign-in/review"),identity,origin,undefined,{review}),null);
    assert.equal(await browserResponse(submit("x"),identity,origin,undefined,{review}),null);
    await assert.rejects(identity.api.reviewSignIn({body:{email,password:"x"}}));
  }
});

test("the review sign-in is never a public API route",{skip},async()=>{
  await withDatabase(async pool=>{
    const reply=await build(open(await hashPassword("right-password")),pool).handler(
      new Request(origin+"/api/auth/review-sign-in",{method:"POST",headers:{Origin:origin,"Content-Type":"application/json"},
        body:JSON.stringify({email,password:"right-password"})}));
    assert.equal(reply.status,404);
    assert.equal(await rows(pool,"users"),0);
  });
});

test("the open form refuses other sites, extra fields and unsigned requests",async()=>{
  const review=open(),identity=build(review);
  const send=async(request:Request)=>(await browserResponse(request,identity,origin,undefined,{review}))?.status;
  const page=await browserResponse(new Request(origin+"/sign-in"),identity,origin,undefined,{review});
  assert.match(await page!.text(),/href="\/sign-in\/review"/);
  const form=await browserResponse(new Request(origin+"/sign-in/review"),identity,origin,undefined,{review});
  assert.equal(form?.status,200);
  assert.match(await form!.text(),/type="password"/);
  assert.equal(await send(submit("x",{origin:"https://other.example"})),403);
  assert.equal(await send(submit("x",{query:"client_id=attacker"})),400);
  assert.equal(await send(submit("x",{body:"oauth_query=&email=a&password=b&next=https://other.example"})),400);
  assert.equal(await send(submit("x",{body:"oauth_query=&email=a&email=b&password=c"})),400);
  assert.equal(await send(new Request(origin+"/sign-in/review?client_id=attacker")),400);
});

test("wrong details are refused, and repeated attempts are slowed down",{skip},async()=>{
  await withDatabase(async pool=>{
    const review=open(await hashPassword("right-password")),identity=build(review,pool);
    const send=async(password:string,address=email)=>
      browserResponse(submit(password,{email:address}),identity,origin,undefined,{review});
    const wrong=await send("wrong-password");
    assert.equal(wrong?.status,401);
    assert.equal(wrong?.headers.getSetCookie().length,0);
    // The right password opens no other account.
    assert.equal((await send("right-password","owner@example.com"))?.status,401);
    const statuses=[];
    for(let attempt=0;attempt<20;attempt+=1)statuses.push((await send("wrong-password"))?.status);
    assert.equal(statuses.at(0),401);
    assert.equal(statuses.at(-1),429);
    assert.equal(await rows(pool,"session"),0);
  });
});

async function withDatabase(action:(pool:pg.Pool)=>Promise<void>):Promise<void>{
  const root=new pg.Pool({connectionString});
  const schema="review_"+randomBytes(7).toString("hex");
  const target=new URL(connectionString!);
  target.searchParams.set("options","-c search_path="+schema);
  let pool:pg.Pool|undefined;
  try{
    await root.query('CREATE SCHEMA "'+schema+'"');
    pool=new pg.Pool({connectionString:target.toString(),max:8});
    await migrateDatabase(pool,"apply");
    await action(pool);
  }finally{
    await pool?.end();
    await root.query('DROP SCHEMA IF EXISTS "'+schema+'" CASCADE');
    await root.end();
  }
}
const rows=async(pool:pg.Pool,table:string)=>
  Number((await pool.query<{n:string}>("SELECT count(*)::text AS n FROM "+table)).rows[0]?.n);

test("a reviewer connects an app; closing ends that access and keeps the computer",{skip},async()=>{
  await withDatabase(async pool=>{
    const password="right-password";
    const review=open(await hashPassword(password)),identity=build(review,pool);
    const clientId="review-client",callback="https://client.example/cb";
    await pool.query('INSERT INTO "oauthClient"("id","clientId","redirectUris","name","tokenEndpointAuthMethod",'+
      '"grantTypes","responseTypes","scopes","createdAt","updatedAt") VALUES($1,$2,$3,\'Review app\',\'none\',$4,$5,$6,now(),now())',
      [randomUUID(),clientId,JSON.stringify([callback]),JSON.stringify(["authorization_code","refresh_token"]),
        JSON.stringify(["code"]),JSON.stringify(["projects:read","offline_access"])]);
    // The resource row is seeded when the auth server starts.
    await identity.$context;
    await pool.query('INSERT INTO "oauthClientResource"("id","clientId","resourceId") VALUES($1,$2,$3)',
      [randomUUID(),clientId,origin+"/mcp"]);
    const verifier=randomBytes(32).toString("base64url");
    const authorize=await identity.handler(new Request(origin+"/api/auth/oauth2/authorize?"+new URLSearchParams({
      client_id:clientId,redirect_uri:callback,response_type:"code",scope:"projects:read offline_access",state:"state-1",
      resource:origin+"/mcp",code_challenge_method:"S256",
      code_challenge:createHash("sha256").update(verifier).digest("base64url")}),{headers:{Accept:"text/html"}}));
    const login=new URL(authorize.headers.get("location")??"",origin);
    assert.equal(login.pathname,"/sign-in");
    const query=login.search.slice(1);
    const page=await browserResponse(new Request(login),identity,origin,undefined,{review});
    assert.match(await page!.text(),/\/sign-in\/review\?/);

    const signedIn=await browserResponse(submit(password,{query}),identity,origin,undefined,{review});
    assert.equal(signedIn?.status,303);
    assert.equal(signedIn?.headers.get("location"),"/consent?"+query);
    const cookie=cookieOf(signedIn!);
    const consent=await consentResponse(new Request(origin+"/consent?"+query,{headers:{Cookie:cookie}}),identity,origin);
    assert.equal(consent?.status,200);
    const csrf=/name="csrf" value="([^"]+)"/.exec(await consent!.text())?.[1]??"";
    const decided=await consentResponse(new Request(origin+"/consent",{method:"POST",headers:{Origin:origin,
      Cookie:cookie+"; "+cookieOf(consent!),"Content-Type":"application/x-www-form-urlencoded"},
      body:new URLSearchParams({oauth_query:query,csrf,decision:"approve"})}),identity,origin);
    assert.equal(decided?.status,200);
    const code=/[?&](?:amp;)?code=([^&"]+)/.exec(await decided!.text())?.[1];
    assert.ok(code,"the app must receive an authorization code");
    const token=await identity.handler(new Request(origin+"/api/auth/oauth2/token",{method:"POST",
      headers:{"Content-Type":"application/x-www-form-urlencoded"},
      body:new URLSearchParams({grant_type:"authorization_code",code:decodeURIComponent(code),client_id:clientId,
        redirect_uri:callback,code_verifier:verifier,resource:origin+"/mcp"})}));
    assert.equal(token.status,200);
    assert.equal(await rows(pool,'"oauthRefreshToken"'),1);

    // A second sign-in uses the same account; no provider can be attached to it.
    assert.equal((await browserResponse(submit(password),identity,origin,undefined,{review}))?.headers.get("location"),"/projects");
    assert.equal(await rows(pool,"users"),1);
    const link=await identity.handler(new Request(origin+"/api/auth/link-social",{method:"POST",
      headers:{Origin:origin,Cookie:cookie,"Content-Type":"application/json"},
      body:JSON.stringify({provider:"google",callbackURL:origin+"/settings"})}));
    assert.equal(link.status,403);
    const settings=await browserResponse(new Request(origin+"/settings",{headers:{Cookie:cookie}}),identity,origin,undefined,{review});
    assert.doesNotMatch(await settings!.text(),/Connect Google/);

    const user=(await pool.query<{id:string}>("SELECT id FROM users")).rows[0]!.id;
    const deviceId=randomUUID();
    await pool.query("INSERT INTO devices(id,owner_sub,alias,enabled) VALUES($1,$2,'Demo',true)",[deviceId,user]);
    await pool.query("INSERT INTO users(id,name,email,\"emailVerified\") VALUES('other','Other','other@example.com',true)");
    const {internalAdapter}=await identity.$context;
    await internalAdapter.createSession("other");
    const lifecycle=new PgAccountLifecycle(pool);

    const stillOpen=watchReviewClosing(pool,lifecycle,origin,review);
    await stillOpen.check();
    stillOpen.stop();
    assert.equal(await rows(pool,"session"),3);
    const closing=watchReviewClosing(pool,lifecycle,origin,undefined);
    await closing.check();
    closing.stop();
    assert.equal(await rows(pool,"session WHERE \"userId\"='other'"),1);
    assert.equal(await rows(pool,"session"),1);
    assert.equal(await rows(pool,'"oauthRefreshToken"'),0);
    assert.equal(await rows(pool,"client_token_cutoffs WHERE client_id='review-client'"),1);
    assert.equal(await rows(pool,"devices WHERE enabled"),1);
    assert.equal(await identity.api.getSession({headers:new Headers({Cookie:cookie})}),null);
  });
});

test("the review sign-in never opens an account that belongs to a provider",{skip},async()=>{
  await withDatabase(async pool=>{
    const review=open(await hashPassword("right-password")),identity=build(review,pool);
    await pool.query("INSERT INTO users(id,name,email,\"emailVerified\") VALUES('taken','Taken',$1,true)",[email]);
    await pool.query('INSERT INTO account("id","accountId","providerId","userId","updatedAt") VALUES(\'a\',\'a\',\'google\',\'taken\',now())');
    const reply=await browserResponse(submit("right-password"),identity,origin,undefined,{review});
    assert.equal(reply?.status,401);
    assert.equal(await rows(pool,"session"),0);
  });
});

test("a private service admits the demo account next to its owners only while configured",{skip},async()=>{
  await withDatabase(async pool=>{
    const passwordHash=await hashPassword("right-password");
    const url=new URL(connectionString!);
    url.searchParams.set("options","-c search_path="+(await pool.query("SELECT current_schema() AS s")).rows[0].s);
    const env={BETTER_AUTH_SECRET:secret,GOOGLE_CLIENT_ID:"id",GOOGLE_CLIENT_SECRET:"secret",
      OWNER_ALLOWED_EMAILS:"owner@example.com",REVIEW_SIGN_IN_PASSWORD_HASH:passwordHash,REVIEW_SIGN_IN_UNTIL:day(5)};
    const identity=identityFromEnvironment({publicOrigin:origin,audience:origin+"/mcp",databaseUrl:url.toString()},env);
    try{
      const reply=await browserResponse(submit("right-password"),identity,origin,undefined,
        {review:reviewSignInFromEnvironment(env,origin)});
      assert.equal(reply?.status,303);
      assert.equal(reviewEmail(origin),email);
      const {internalAdapter}=await identity.$context;
      await assert.rejects(internalAdapter.createUser({email:"stranger@example.com",name:"S",emailVerified:true},{method:"test"}));
    }finally{await (identity.options.database as pg.Pool).end();}
  });
});
