import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {randomBytes} from "node:crypto";
import {deploymentAddressFixture} from "./deployment-address-fixture.mjs";
const addresses=deploymentAddressFixture();

// This is a fixture-only check. No production Doppler credentials are read.
const fixturePassword=randomBytes(20).toString("hex");
const env={...process.env,
  PATH:"/usr/bin:/bin",
  KICAD_TUNNEL_NETWORK:"fixture_ingress",
  KICAD_TUNNEL_APP_IP:addresses.app,
  KICAD_DB_PASSWORD:fixturePassword,
  PUBLIC_ORIGIN:"https://cloud.example.invalid",
  OAUTH_ISSUER:"https://cloud.example.invalid/api/auth",
  OAUTH_JWKS_URL:"https://cloud.example.invalid/api/auth/jwks",
  OAUTH_AUDIENCE:"https://cloud.example.invalid/mcp",
  CONNECTOR_WS_ENABLED:"false",
  PAIRING_DEVICE_API_ENABLED:"false",
  CONNECTOR_OPERATOR_ONESHOT_ENABLED:"false",
  CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED:"false",
  CONNECTOR_INGRESS_MODE:"cloudflare",
  TRUSTED_CLOUDFLARED_PEERS:""
};
const json=execFileSync("/usr/bin/docker",
  ["compose","-f","infra/compose.production.yml","config","--format","json"],
  {env,encoding:"utf8"});
const config=JSON.parse(json);
assert.deepEqual(Object.keys(config.services).sort((a,b)=>a.localeCompare(b)),["app","db"]);
assert.equal(config.services.app.image,"kicad-mcp-pro-cloud:production");
assert.equal(config.services.app.environment.AUTH_MODE,"external");
assert.equal(config.services.app.environment.CONNECTOR_WS_ENABLED,"false");
assert.equal(config.services.app.environment.PAIRING_DEVICE_API_ENABLED,"false");
assert.equal(config.services.app.environment.CONNECTOR_OPERATOR_ONESHOT_ENABLED,"false");
assert.equal(config.services.app.environment.CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED,"false");
assert.equal(config.services.app.environment.CONNECTOR_INGRESS_MODE,"cloudflare");
assert.equal(config.services.app.environment.TRUSTED_CLOUDFLARED_PEERS,"");
assert.equal(config.services.app.environment.GITHUB_CLIENT_ID,"");
assert.equal(config.services.app.environment.GITHUB_CLIENT_SECRET,"");
assert.equal(config.services.app.environment.GOOGLE_CLIENT_ID,"");
assert.equal(config.services.app.environment.GOOGLE_CLIENT_SECRET,"");
assert.equal(config.services.app.environment.OWNER_ALLOWED_EMAILS,"");
assert.equal(config.services.app.environment.OPEN_SIGN_UP,"false");
// The temporary review sign-in stays off unless the operator sets it.
assert.equal(config.services.app.environment.REVIEW_SIGN_IN_PASSWORD_HASH,"");
assert.equal(config.services.app.environment.REVIEW_SIGN_IN_UNTIL,"");
assert.equal(config.services.app.environment.BILLING_SERVICE_URL,"");
assert.equal(config.services.app.environment.BILLING_SERVICE_TOKEN,"");
assert.equal(config.services.app.environment.CONNECTOR_MANAGED_READ_ENABLED,"false");
assert.equal(config.services.app.environment.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED,"false");
assert.equal(config.services.app.environment.CLOUD_MCP_DIRECT_TOOL_PILOT,"false");
assert.equal(config.services.app.environment.CLOUD_MCP_PREVIEW_TOOLS,"false");
assert.equal(config.services.app.environment.CLOUD_MCP_EXTRA_TOOLS,"false");
// Write tickets need no signing key, so no key material is configured or mounted.
assert.deepEqual(Object.keys(config.services.app.environment).filter(key=>key.startsWith("OFFLINE_")),[]);
assert.deepEqual(config.services.app.volumes??[],[]);
assert.equal(config.volumes?.write_issuer,undefined);
const githubOnlyEnv={
  ...env,
  AUTH_MODE:"builtin",
  BETTER_AUTH_SECRET:randomBytes(48).toString("hex"),
  GITHUB_CLIENT_ID:"fixture-github-client",
  GITHUB_CLIENT_SECRET:randomBytes(32).toString("hex")
};
const configured=JSON.parse(execFileSync("/usr/bin/docker",
  ["compose","-f","infra/compose.production.yml","config","--format","json"],
  {env:githubOnlyEnv,encoding:"utf8"}));
assert.equal(configured.services.app.environment.AUTH_MODE,"builtin");
assert.equal(configured.services.app.environment.GITHUB_CLIENT_ID,githubOnlyEnv.GITHUB_CLIENT_ID);
assert.equal(configured.services.app.environment.GITHUB_CLIENT_SECRET,githubOnlyEnv.GITHUB_CLIENT_SECRET);
assert.equal(configured.services.app.environment.GOOGLE_CLIENT_ID,"");
assert.equal(configured.services.app.environment.GOOGLE_CLIENT_SECRET,"");
assert.equal(configured.services.app.environment.BETTER_AUTH_SECRET,githubOnlyEnv.BETTER_AUTH_SECRET);
const allowlisted=JSON.parse(execFileSync("/usr/bin/docker",
  ["compose","-f","infra/compose.production.yml","config","--format","json"],
  {env:{...githubOnlyEnv,OWNER_ALLOWED_EMAILS:"owner@example.com",OPEN_SIGN_UP:"true"},encoding:"utf8"}));
assert.equal(allowlisted.services.app.environment.OWNER_ALLOWED_EMAILS,"owner@example.com");
assert.equal(allowlisted.services.app.environment.OPEN_SIGN_UP,"true");
const pilotEnv={
  ...githubOnlyEnv,
  CONNECTOR_WS_ENABLED:"true",
  PAIRING_DEVICE_API_ENABLED:"true",
  CONNECTOR_OPERATOR_ONESHOT_ENABLED:"true",
  CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED:"true",
  CONNECTOR_INGRESS_MODE:"cloudflare",
  TRUSTED_CLOUDFLARED_PEERS:addresses.peer,
  CONNECTOR_MANAGED_READ_ENABLED:"true",
  CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true",
  CLOUD_MCP_DIRECT_TOOL_PILOT:"true"
};
const pilot=JSON.parse(execFileSync("/usr/bin/docker",
  ["compose","-f","infra/compose.production.yml","config","--format","json"],
  {env:pilotEnv,encoding:"utf8"}));
assert.equal(pilot.services.app.environment.CONNECTOR_WS_ENABLED,"true");
assert.equal(pilot.services.app.environment.PAIRING_DEVICE_API_ENABLED,"true");
assert.equal(pilot.services.app.environment.CONNECTOR_OPERATOR_ONESHOT_ENABLED,"true");
assert.equal(pilot.services.app.environment.CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED,"true");
assert.equal(pilot.services.app.environment.TRUSTED_CLOUDFLARED_PEERS,
  pilotEnv.TRUSTED_CLOUDFLARED_PEERS);
assert.equal(pilot.services.app.environment.AUTH_MODE,"builtin");
assert.equal(pilot.services.app.environment.CONNECTOR_MANAGED_READ_ENABLED,"true");
assert.equal(pilot.services.app.environment.CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED,"true");
assert.equal(pilot.services.app.environment.CLOUD_MCP_DIRECT_TOOL_PILOT,"true");
assert.equal(pilot.services.app.environment.CLOUD_MCP_PREVIEW_TOOLS,"false");
assert.equal(pilot.services.app.environment.CLOUD_MCP_EXTRA_TOOLS,"false");
assert.equal(config.services.app.environment.PGPASSWORD,fixturePassword);
assert.equal(config.services.app.environment.DATABASE_URL,"postgresql://kicad_cloud@db:5432/kicad_cloud");
assert.equal(config.services.db.environment.POSTGRES_PASSWORD,fixturePassword);
for(const service of Object.values(config.services)) {
  assert.equal(service.ports,undefined,"Production must not publish host ports");
}
assert.equal(config.networks.database.internal,true);
assert.equal(config.networks.tunnel.external,true);
assert.equal(config.networks.tunnel.name,"fixture_ingress");
const health=config.services.app.healthcheck.test;
assert.deepEqual(health,["CMD","node","healthcheck.mjs"]);
// Parse the same healthcheck that the Dockerfile copies into the image.
assert.doesNotThrow(()=>execFileSync(process.execPath,["--check","healthcheck.mjs"],{
  encoding:"utf8",env
}));
console.log("Production Compose topology and healthcheck syntax verified");
