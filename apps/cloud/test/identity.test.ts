import assert from "node:assert/strict";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import { randomBytes } from "node:crypto";
import { createIdentity, isGoogleAccountLinkingKeys } from "../src/identity.js";
import pg from "pg";
import { getMigrations } from "better-auth/db/migration";
import { browserResponse } from "../src/browser.js";

const databaseUrl = process.env.TEST_DATABASE_URL;
function instance(pool?: pg.Pool, fetchMetadata?: Parameters<typeof createIdentity>[4]) {
  return createIdentity({
    publicOrigin: "http://127.0.0.1:8787",
    audience: "http://127.0.0.1:8787/mcp",
    databaseUrl: databaseUrl ?? "postgresql://127.0.0.1:65432/unused"
  }, {
    secret: randomBytes(48).toString("hex"),
    googleId: "placeholder-provider-id", googleSecret: "placeholder-provider-value",
    githubId: "placeholder-provider-id", githubSecret: "placeholder-provider-value"
  },pool,undefined,fetchMetadata);
}

test("identity rejects missing social credentials and key", () => {
  assert.throws(() => createIdentity({
    publicOrigin:"http://127.0.0.1:8787",
    audience:"http://127.0.0.1:8787/mcp", databaseUrl:"not-used"
  }, {secret:"",googleId:"",googleSecret:"",githubId:"",githubSecret:""}));
});

test("one complete OAuth provider permits first login, but partial provider fails closed",()=>{
  const config={
    publicOrigin:"http://127.0.0.1:8787",
    audience:"http://127.0.0.1:8787/mcp",
    databaseUrl:"postgresql://127.0.0.1:65432/unused"
  };
  const secret=randomBytes(48).toString("hex");
  const onlyGithub={secret,googleId:"",googleSecret:"",
    githubId:"fixture-github",githubSecret:"fixture-github-secret"};
  const id=createIdentity(config,onlyGithub);
  assert.equal(Boolean(id.options.socialProviders?.github),true);
  assert.equal(Boolean(id.options.socialProviders?.google),false);
  const onlyGoogle=createIdentity(config,{secret,googleId:"fixture-google",
    googleSecret:"fixture-google-secret",githubId:"",githubSecret:""});
  assert.equal(Boolean(onlyGoogle.options.socialProviders?.google),true);
  assert.equal(Boolean(onlyGoogle.options.socialProviders?.github),false);
  assert.throws(()=>createIdentity(config,{...onlyGithub,googleId:"partial-id"}));
  assert.throws(()=>createIdentity(config,{...onlyGithub,githubSecret:""}));
  assert.throws(()=>createIdentity(config,{...onlyGithub,githubId:"",githubSecret:""}));
});

test("no third-party origin is trusted for redirects or cross-site requests",async()=>{
  const ctx=await instance().$context;
  assert.equal(ctx.isTrustedOrigin("https://www.googleapis.com/keys"),false);
  assert.equal(ctx.isTrustedOrigin("https://www.gstatic.com/keys"),false);
  assert.equal(ctx.isTrustedOrigin("http://127.0.0.1:8787/account"),true);
});

test("Better Auth serves MCP-aware OAuth metadata with PostgreSQL", {skip: !databaseUrl}, async () => {
  const pool = new pg.Pool({connectionString:databaseUrl});
  try {
    // CI must use a disposable PostgreSQL database. No production auto-migration.
    const ddl=await readFile(new URL("../db/003_better_auth.pgsql",import.meta.url),"utf8");
    await pool.query(ddl);
    const identity=instance(pool);
    const migration=await getMigrations(identity.options);
    assert.deepEqual(migration.unsafeChanges, []);
    assert.equal(migration.toBeCreated.length,0);
    assert.equal(migration.toBeAdded.length,0);
    let served=false;
    for(const path of [
      "/.well-known/oauth-authorization-server",
      "/.well-known/oauth-authorization-server/api/auth"
    ]) {
      const response=await identity.handler(new Request("http://127.0.0.1:8787"+path));
      if(response.status===200) {
        const metadata=await response.json() as Record<string,unknown>;
        assert.equal(typeof metadata.authorization_endpoint,"string");
        assert.equal(typeof metadata.token_endpoint,"string");
        assert.equal(metadata.client_id_metadata_document_supported,true);
        served=true;
        break;
      }
    }
    assert.equal(served,true,"issuer-specific authorization metadata must be served");
    const form=await browserResponse(new Request("http://127.0.0.1:8787/auth/start/google",{
      method:"POST",
      headers:{"Origin":"http://127.0.0.1:8787","Content-Type":"application/x-www-form-urlencoded"},
      body:"oauth_query="
    }),identity,"http://127.0.0.1:8787");
    assert.equal(form?.status,303,(await form?.text())??"Authorization response missing");
    assert.equal(new URL(form!.headers.get("location")!).hostname,"accounts.google.com");
    assert.match(form?.headers.get("set-cookie")??"",/HttpOnly/i);
  } finally {
    await pool.end();
  }
});

// Shape of the client metadata document Gemini sends (accountlinking.google.com,
// signing keys published on www.gstatic.com). The client suffix is a placeholder.
const geminiClientId="https://accountlinking.google.com/clientidmetadata/user_bound_provider/fixture-client";
const geminiRedirect="https://oauth-redirect.googleusercontent.com/r/fixture-client";
const geminiMetadata={
  client_id:geminiClientId,
  client_name:"Google",
  redirect_uris:[geminiRedirect],
  token_endpoint_auth_method:"private_key_jwt",
  token_endpoint_auth_signing_alg:"RS256",
  jwks_uri:"https://www.gstatic.com/account-linking/.well-known/client-assertion-signature-verification-key.json",
  grant_types:["authorization_code","refresh_token"],
  response_types:["code"],
  scope:"projects:read projects:write offline_access"
};

test("Gemini's client metadata document reaches sign-in", {skip: !databaseUrl}, async () => {
  const pool = new pg.Pool({connectionString:databaseUrl});
  try {
    // The metadata test above may already have created the tables.
    const present=await pool.query("SELECT to_regclass('public.users') AS users");
    if(!present.rows[0].users) {
      await pool.query(await readFile(new URL("../db/003_better_auth.pgsql",import.meta.url),"utf8"));
    }
    const identity=instance(pool,async url=>{
      assert.equal(String(url),geminiClientId);
      return new Response(JSON.stringify(geminiMetadata),{headers:{"Content-Type":"application/json"}});
    });
    const authorize=new URL("http://127.0.0.1:8787/api/auth/oauth2/authorize");
    authorize.search=new URLSearchParams({
      response_type:"code",client_id:geminiClientId,redirect_uri:geminiRedirect,
      scope:"projects:read projects:write offline_access",
      resource:"http://127.0.0.1:8787/mcp",
      code_challenge:"E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
      code_challenge_method:"S256",state:"fixture-state"
    }).toString();
    const response=await identity.handler(new Request(authorize,{headers:{Accept:"text/html"}}));
    assert.equal(response.status,302,await response.clone().text());
    assert.match(response.headers.get("location")??"",/\/sign-in\?/);
  } finally {
    await pool.end();
  }
});

test("Google's signing keys are allowed only for Google's account linking client",()=>{
  const keys=geminiMetadata.jwks_uri;
  assert.equal(isGoogleAccountLinkingKeys(geminiClientId,keys),true);
  assert.equal(isGoogleAccountLinkingKeys(geminiClientId,"https://www.googleapis.com/oauth2/v3/certs"),true);
  for(const clientId of ["https://attacker.invalid/client",
    "https://accountlinking.google.com.attacker.invalid/client",
    "http://accountlinking.google.com/client","not a url"]) {
    assert.equal(isGoogleAccountLinkingKeys(clientId,keys),false,clientId);
  }
  for(const jwksUri of ["https://attacker.invalid/keys","https://other.gstatic.com/keys",
    "http://www.gstatic.com/keys","https://www.gstatic.com.attacker.invalid/keys","not a url"]) {
    assert.equal(isGoogleAccountLinkingKeys(geminiClientId,jwksUri),false,jwksUri);
  }
});
