import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync,spawnSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {dirname,resolve} from "node:path";
import {hostname,tmpdir} from "node:os";
import {createHash} from "node:crypto";
import {readFileSync,copyFileSync,mkdirSync,mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {deploymentAddressFixture} from "../scripts/deployment-address-fixture.mjs";
const addresses=deploymentAddressFixture();
const root=resolve(dirname(fileURLToPath(import.meta.url)),"..");
const base={
  KICAD_DEPLOY_TARGET_HOST:hostname(),
  KICAD_DEPLOY_TARGET_ID:process.platform==="linux"?createHash("sha256").update(readFileSync("/etc/machine-id","utf8").trim()).digest("hex"):"",
  PUBLIC_ORIGIN:"https://pcb.example.test",
  OAUTH_ISSUER:"https://pcb.example.test/api/auth",
  OAUTH_JWKS_URL:"https://pcb.example.test/api/auth/jwks",
  OAUTH_AUDIENCE:"https://pcb.example.test/mcp",
  KICAD_DB_PASSWORD:"not-a-secret-test-fixture",
  AUTH_MODE:"builtin",BETTER_AUTH_SECRET:"synthetic-auth-fixture-value-at-least-32-characters",
  GITHUB_CLIENT_ID:"sample-id",GITHUB_CLIENT_SECRET:"not-a-secret-test-fixture",
  KICAD_TUNNEL_NETWORK:"pcb_dedicated_ingress",
  KICAD_TUNNEL_SUBNET:addresses.subnet,KICAD_TUNNEL_APP_IP:addresses.app,TRUSTED_CLOUDFLARED_PEERS:addresses.peer,
  KICAD_CLOUDFLARE_TUNNEL_TOKEN:"not-a-secret-test-fixture"};
const cli=(action,updates={})=>spawnSync(process.execPath,["scripts/portable-config.mjs",action],
  {cwd:root,env:{...base,...updates},encoding:"utf8"});
test("public target and dedicated network are validated without printing secrets",()=>{
  assert.equal(cli("origin").stdout.trim(),base.PUBLIC_ORIGIN);
  assert.equal(cli("network").stdout.trim(),base.KICAD_TUNNEL_NETWORK);
  assert.equal(cli("google").stdout.trim(),"false");
  assert.equal(cli("google",{GOOGLE_CLIENT_ID:"google-test",GOOGLE_CLIENT_SECRET:"dummy"}).stdout.trim(),"true");
  const result=cli("validate");
  assert.equal(result.status,0,result.stderr);
  assert.doesNotMatch(result.stdout, /not-a-secret-test-fixture/);
});
test("fail closed on unsafe or inconsistent deployment config",()=>{
  for(const delta of [
    {PUBLIC_ORIGIN:"http://pcb.example.test"},
    {PUBLIC_ORIGIN:"https://pcb.example.test/with-path"},
    {PUBLIC_ORIGIN:"https://user:pass@pcb.example.test"},
    {OAUTH_AUDIENCE:"https://another.example/mcp"},
    {OAUTH_ISSUER:"https://another.example/api/auth"},
    {AUTH_MODE:"external"},
    {AUTH_MODE:""},
    {BETTER_AUTH_SECRET:"short"},
    {BETTER_AUTH_SECRET:"x".repeat(31)},
    {KICAD_DB_PASSWORD:""},
    {ALLOWED_ORIGINS:"http://insecure.example.test"},
    {ALLOWED_ORIGINS:"https://ok.example.test/prefix"},
    {ALLOWED_ORIGINS:"https://username:pass@ok.example.test"},
    {ALLOWED_ORIGINS:"not-an-origin"},
    {GITHUB_CLIENT_SECRET:""},
    {GOOGLE_CLIENT_ID:"partial-google"},
    {KICAD_TUNNEL_NETWORK:"bad network/name"},
    {KICAD_TUNNEL_SUBNET:addresses.nonPrivateSubnet},{KICAD_TUNNEL_APP_IP:addresses.peer},{TRUSTED_CLOUDFLARED_PEERS:addresses.gateway},{TRUSTED_CLOUDFLARED_PEERS:""},
    {CONNECTOR_WS_ENABLED:"true"},
    {PAIRING_DEVICE_API_ENABLED:"true"},
    {CONNECTOR_MANAGED_READ_ENABLED:"true"},
    {CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true",OWNER_ALLOWED_EMAILS:"owner@example.com"}
  ]) {
    const out=cli("validate",delta);
    assert.notEqual(out.status,0,JSON.stringify(Object.keys(delta)));
    assert.doesNotMatch(out.stderr,/not-a-secret-test-fixture/);
  }
});
test("Doppler configuration fingerprint changes on credential or routing drift without revealing secrets",()=>{
  const baseline=cli("fingerprint");
  assert.equal(baseline.status,0,baseline.stderr);
  assert.match(baseline.stdout.trim(),/^[a-f0-9]{64}$/);
  assert.equal(cli("fingerprint").stdout,baseline.stdout);
  for(const delta of [
    {KICAD_DB_PASSWORD:"different-secret-test-fixture"},
    {BETTER_AUTH_SECRET:"another-synthetic-auth-secret-value-that-is-long"},
    {GITHUB_CLIENT_SECRET:"different-github-client-credential"},
    {KICAD_CLOUDFLARE_TUNNEL_TOKEN:"different-tunnel-credential"},
    {PUBLIC_ORIGIN:"https://new-pcb.example.test",
     OAUTH_ISSUER:"https://new-pcb.example.test/api/auth",
     OAUTH_JWKS_URL:"https://new-pcb.example.test/api/auth/jwks",
     OAUTH_AUDIENCE:"https://new-pcb.example.test/mcp"},
    {MANAGEMENT_CLIENT_ID:"new-owner"},
    {ALLOWED_ORIGINS:"https://client.example.test"},
    {KICAD_TUNNEL_NETWORK:"alternative_ingress"}
  ]){
    const result=cli("fingerprint",delta);
    assert.equal(result.status,0,result.stderr);
    assert.match(result.stdout.trim(),/^[a-f0-9]{64}$/);
    assert.notEqual(result.stdout,baseline.stdout);
    assert.doesNotMatch(result.stdout,/synthetic|fixture|credential|secret|token/i);
  }
  const invalid=cli("fingerprint",{BETTER_AUTH_SECRET:"short"});
  assert.notEqual(invalid.status,0);
  assert.doesNotMatch(invalid.stderr,/synthetic-auth-fixture/);
});
test("new VPS accepts exact 32-character auth secret and HTTPS allowlist",()=>{
  const result=cli("validate",{
    BETTER_AUTH_SECRET:"x".repeat(32),
    ALLOWED_ORIGINS:"https://owner.example.test, https://client.example.test"
  });
  assert.equal(result.status,0,result.stderr);
});
test("remote editing deploys only when sign-in is limited to listed owners",()=>{
  const editing={CONNECTOR_WS_ENABLED:"true",PAIRING_DEVICE_API_ENABLED:"true",
    CONNECTOR_MANAGED_READ_ENABLED:"true",CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true"};
  const open=cli("runtime-fingerprint",editing);
  assert.notEqual(open.status,0);
  assert.match(open.stderr,/NATIVE_WRITE_REQUIRES_OWNER_ALLOWLIST/);
  const owned=cli("runtime-fingerprint",{...editing,OWNER_ALLOWED_EMAILS:"owner@example.com"});
  assert.equal(owned.status,0,owned.stderr);
});
test("open sign-up is an explicit choice that keeps the service owners",()=>{
  const editing={CONNECTOR_WS_ENABLED:"true",PAIRING_DEVICE_API_ENABLED:"true",
    CONNECTOR_MANAGED_READ_ENABLED:"true",CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true"};
  const ownerless=cli("runtime-fingerprint",{...editing,OPEN_SIGN_UP:"true"});
  assert.notEqual(ownerless.status,0);
  assert.match(ownerless.stderr,/OPEN_SIGN_UP_REQUIRES_OWNER_ALLOWLIST/);
  const owner={...editing,OWNER_ALLOWED_EMAILS:"owner@example.com"};
  const typo=cli("runtime-fingerprint",{...owner,OPEN_SIGN_UP:"yes"});
  assert.notEqual(typo.status,0);
  assert.match(typo.stderr,/INVALID_OPEN_SIGN_UP/);
  const open=cli("runtime-fingerprint",{...owner,OPEN_SIGN_UP:"true"});
  assert.equal(open.status,0,open.stderr);
  assert.notEqual(open.stdout,cli("runtime-fingerprint",owner).stdout);
});
test("the domain token is checked and starts a new deployment",()=>{
  const broken=cli("runtime-fingerprint",{OPENAI_APPS_CHALLENGE:"two words"});
  assert.notEqual(broken.status,0);
  assert.match(broken.stderr,/INVALID_OPENAI_APPS_CHALLENGE/);
  const set=cli("runtime-fingerprint",{OPENAI_APPS_CHALLENGE:"example-token-123"});
  assert.equal(set.status,0,set.stderr);
  assert.notEqual(set.stdout,cli("runtime-fingerprint",{}).stdout);
});
test("the review sign-in needs a hash and a near end date before a deployment",()=>{
  const hash="a".repeat(32)+":"+"b".repeat(128);
  const day=offset=>new Date(Date.now()+offset*86_400_000).toISOString().slice(0,10);
  for(const bad of [{REVIEW_SIGN_IN_PASSWORD_HASH:hash},{REVIEW_SIGN_IN_UNTIL:day(5)},
    {REVIEW_SIGN_IN_PASSWORD_HASH:"plain-password",REVIEW_SIGN_IN_UNTIL:day(5)},
    {REVIEW_SIGN_IN_PASSWORD_HASH:hash,REVIEW_SIGN_IN_UNTIL:day(92)}]){
    const result=cli("runtime-fingerprint",bad);
    assert.notEqual(result.status,0);
    assert.match(result.stderr,/INVALID_REVIEW_SIGN_IN/);
    assert.doesNotMatch(result.stderr,/plain-password/);
  }
  const past=cli("runtime-fingerprint",{REVIEW_SIGN_IN_PASSWORD_HASH:hash,REVIEW_SIGN_IN_UNTIL:day(-5)});
  assert.equal(past.status,0,past.stderr);
  const set=cli("runtime-fingerprint",{REVIEW_SIGN_IN_PASSWORD_HASH:hash,REVIEW_SIGN_IN_UNTIL:day(5)});
  assert.equal(set.status,0,set.stderr);
  assert.notEqual(set.stdout,cli("runtime-fingerprint",{}).stdout);
});
test("the billing connection needs an https address and a key, and starts a new deployment",()=>{
  const address="https://billing.example.com/sandbox",key="private-billing-key";
  for(const bad of [{BILLING_SERVICE_URL:address},{BILLING_SERVICE_TOKEN:key},
    {BILLING_SERVICE_URL:"http://billing.example.com",BILLING_SERVICE_TOKEN:key},
    {BILLING_SERVICE_URL:"not an address",BILLING_SERVICE_TOKEN:key}]){
    const result=cli("runtime-fingerprint",bad);
    assert.notEqual(result.status,0);
    assert.match(result.stderr,/INVALID_BILLING_SETTINGS/);
    assert.ok(!result.stderr.includes(key));
  }
  const set=cli("runtime-fingerprint",{BILLING_SERVICE_URL:address,BILLING_SERVICE_TOKEN:key});
  assert.equal(set.status,0,set.stderr);
  assert.notEqual(set.stdout,cli("runtime-fingerprint",{}).stdout);
});
test("named tools deploy only with the settings the app needs to start",()=>{
  const owner={OWNER_ALLOWED_EMAILS:"owner@example.com",CLOUD_MCP_DIRECT_TOOL_PILOT:"true"};
  for(const missing of [{},{CONNECTOR_MANAGED_READ_ENABLED:"true"},
    {CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true"}]){
    const result=cli("runtime-fingerprint",{...owner,...missing});
    assert.notEqual(result.status,0);
    assert.match(result.stderr,/NAMED_TOOLS_REQUIRE_MANAGED_READ_AND_WRITE/);
  }
  const both={CONNECTOR_MANAGED_READ_ENABLED:"true",CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true"};
  const on=cli("runtime-fingerprint",{...owner,...both});
  assert.equal(on.status,0,on.stderr);
  const off=cli("runtime-fingerprint",{...owner,...both,CLOUD_MCP_DIRECT_TOOL_PILOT:"false"});
  assert.equal(off.status,0,off.stderr);
  assert.notEqual(on.stdout,off.stdout);
  const alone=cli("runtime-fingerprint",{...owner,...both,CLOUD_MCP_DIRECT_TOOL_PILOT:"false",
    CLOUD_MCP_PREVIEW_TOOLS:"true"});
  assert.notEqual(alone.status,0);
  assert.match(alone.stderr,/PREVIEW_TOOLS_REQUIRE_NAMED_TOOLS/);
  const preview=cli("runtime-fingerprint",{...owner,...both,CLOUD_MCP_PREVIEW_TOOLS:"true"});
  assert.equal(preview.status,0,preview.stderr);
  assert.notEqual(preview.stdout,on.stdout);
  const extraAlone=cli("runtime-fingerprint",{...owner,...both,CLOUD_MCP_DIRECT_TOOL_PILOT:"false",
    CLOUD_MCP_EXTRA_TOOLS:"true"});
  assert.notEqual(extraAlone.status,0);
  assert.match(extraAlone.stderr,/EXTRA_TOOLS_REQUIRE_NAMED_TOOLS/);
  const search=cli("runtime-fingerprint",{...owner,...both,CLOUD_MCP_EXTRA_TOOLS:"true"});
  assert.equal(search.status,0,search.stderr);
  assert.notEqual(search.stdout,on.stdout);
});
test("editing settings change the deployment fingerprint",()=>{
  const owner={OWNER_ALLOWED_EMAILS:"owner@example.com"};
  const print=delta=>cli("runtime-fingerprint",{...owner,...delta}).stdout.trim();
  const prints=[{},{CONNECTOR_MANAGED_READ_ENABLED:"true"},
    {CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED:"true"}].map(print);
  assert.ok(prints.every(value=>/^[a-f0-9]{64}$/.test(value)));
  assert.equal(new Set(prints).size,prints.length);
});
test("production compose accepts configurable external network and forwards management config",()=>{
  const output=execFileSync("/usr/bin/docker",["compose","-f","infra/compose.production.yml","config","--format","json"],
    {cwd:root,env:{...base,MANAGEMENT_CLIENT_ID:"owner-ui",ALLOWED_ORIGINS:base.PUBLIC_ORIGIN},encoding:"utf8"});
  const config=JSON.parse(output);
  assert.equal(config.networks.tunnel.name,base.KICAD_TUNNEL_NETWORK);
  assert.equal(config.networks.tunnel.external,true);
  assert.equal(config.services.app.networks.tunnel.ipv4_address,addresses.app);
  assert.equal(config.services.app.environment.MANAGEMENT_CLIENT_ID,"owner-ui");
  assert.equal(config.services.app.environment.ALLOWED_ORIGINS,base.PUBLIC_ORIGIN);
  assert.equal(config.services.app.ports,undefined);
  assert.deepEqual(config.services.app.healthcheck.test,["CMD","node","healthcheck.mjs"]);
});
test("managed Cloudflare tunnel is opt-in, bound to dedicated network and publishes no ports",()=>{
  const output=execFileSync("/usr/bin/docker",["compose","-f","infra/compose.cloudflare.yml","config","--format","json"],
    {cwd:root,env:base,encoding:"utf8"});
  const config=JSON.parse(output);
  assert.equal(config.networks.ingress.external,true);
  assert.equal(config.networks.ingress.name,base.KICAD_TUNNEL_NETWORK);
  assert.equal(config.services.cloudflared.environment.TUNNEL_TOKEN,base.KICAD_CLOUDFLARE_TUNNEL_TOKEN);
  assert.equal(config.services.cloudflared.networks.ingress.ipv4_address,base.TRUSTED_CLOUDFLARED_PEERS);
  assert.equal(config.services.cloudflared.ports,undefined);
  assert.equal(config.services.cloudflared.privileged,undefined);
});

test("scoped VPS mode refuses inherited Doppler selection and never echoes secrets",()=>{
  for (const entry of [
    {DOPPLER_TOKEN:"synthetic-token-do-not-use"},
    {DOPPLER_PROJECT:"wrong-project"},
    {DOPPLER_CONFIG:"wrong-config"}
  ]) {
    const result=spawnSync("/usr/bin/bash",["scripts/doppler-runtime.sh","node","--version"],
      {cwd:root,env:{KICAD_DOPPLER_SCOPED:"true",...entry},encoding:"utf8"});
    assert.equal(result.status,2);
    assert.match(result.stderr,/Ambiguous Doppler selection/);
    assert.ok(!Object.values(entry).some(value=>result.stderr.includes(value)));
  }
});
test("token enrollment only runs with an interactive terminal",()=>{
  const result=spawnSync("/usr/bin/bash",["scripts/setup-vps-doppler.sh","test-project","test-config"],
    {cwd:root,env:{},encoding:"utf8",input:"synthetic-token-do-not-use\n"});
  assert.equal(result.status,2);
  assert.match(result.stderr,/Interactive owner TTY required/);
  assert.doesNotMatch(result.stderr,/synthetic-token-do-not-use/);
});

test("protected production watcher keeps selected ingress across deploy and rollback",()=>{
  const validate=(mode)=>spawnSync("/usr/bin/bash",["-c",
    "set -euo pipefail; source scripts/production-compose-files.sh; select_production_compose_files; printf '%s\\n' \"${production_compose_files[@]}\""],
    {cwd:root,env:{...base,KICAD_CLOUD_PRODUCTION_INGRESS:mode},encoding:"utf8"});
  const shared=validate("shared");
  assert.equal(shared.status,0,shared.stderr);
  assert.deepEqual(shared.stdout.trim().split("\n"),
    ["-f","infra/compose.production.yml"]);
  const isolated=validate("isolated");
  assert.equal(isolated.status,0,isolated.stderr);
  assert.deepEqual(isolated.stdout.trim().split("\n"),
    ["-f","infra/compose.production.yml","-f","infra/compose.isolated-ingress.candidate.yml"]);
  for(const mode of ["unreviewed","direct-egress-review"]){
    assert.notEqual(validate(mode).status,0);
  }
});


test("legacy production updates refuse unknown network attachments or restart policy",()=>{
  const verify=(mode,network,inventory,inspectExit="0")=>spawnSync("/usr/bin/bash",["-c",
    'set -euo pipefail; source scripts/production-compose-files.sh; '+
    'docker(){ [[ "$1" == inspect && "$2" == --type && "$3" == container ]] || return 99; printf "%s\n" "$MOCK_INVENTORY"; return "$MOCK_INSPECT_EXIT"; }; '+
    'verify_production_app_topology "$MOCK_NETWORK"'],
    {cwd:root,env:{...base,KICAD_CLOUD_PRODUCTION_INGRESS:mode,MOCK_NETWORK:network,
      MOCK_INVENTORY:inventory,MOCK_INSPECT_EXIT:inspectExit},encoding:"utf8"});
  const database="kicad-cloud_database",shared="fixture-ingress";
  const isolated="kicad_cloud_ingress_private",egress="kicad_cloud_connector_egress";
  const legacy="unless-stopped 0";
  const sharedInventory=[legacy,shared,database].join("\n");
  const isolatedInventory=[legacy,egress,database,isolated].join("\n");
  assert.equal(verify("shared",shared,sharedInventory).status,0);
  assert.equal(verify("isolated",shared,isolatedInventory).status,0);
  for(const [mode,network,inventory,exit] of [
    ["shared",shared,sharedInventory+"\nextra-network"],
    ["shared",shared,[legacy,shared].join("\n")],
    ["shared",shared,isolatedInventory],
    ["isolated",shared,sharedInventory],
    ["isolated",shared,isolatedInventory+"\napp-egress"],
    ["isolated",shared,isolatedInventory.replace(legacy,"no 0")],
    ["shared",shared,sharedInventory.replace(legacy,"always 0")],
    ["shared",shared,sharedInventory.replace(legacy,"unless-stopped 1")],
    ["shared",database,sharedInventory],
    ["shared",shared,sharedInventory,"1"],
    ["direct-egress-review",shared,isolatedInventory],
    ["shared",shared,""]
  ]){
    const result=verify(mode,network,inventory,exit);
    assert.notEqual(result.status,0,JSON.stringify({mode,inventory,exit}));
  }
});

test("deployment is bound to the exact Linux host before any mutation",{skip:process.platform!=="linux"},()=>{
  const result=cli("target");
  assert.equal(result.status,0,result.stderr);
  for(const delta of [{KICAD_DEPLOY_TARGET_HOST:"not-this-host"},{KICAD_DEPLOY_TARGET_ID:"f".repeat(64)},{KICAD_DEPLOY_TARGET_ID:""},{KICAD_TUNNEL_NETWORK:"ops_internal"}]) {
    const invalid=cli("target",delta);
    assert.notEqual(invalid.status,0);
    assert.doesNotMatch(invalid.stderr,/not-a-secret-test-fixture/);
  }
});

test("direct egress review model is separate from production and binds only private ingress",()=>{
  const overlay="infra/compose.direct-egress.review.yml";
  const output=execFileSync("/usr/bin/docker",["compose","--profile","review-only",
    "-f","infra/compose.production.yml","-f","infra/compose.isolated-ingress.candidate.yml",
    "-f",overlay,"config","--format","json"],{cwd:root,env:{...base,
      KICAD_INGRESS_APP_IP:addresses.app,KICAD_INGRESS_PROXY_IP:addresses.peer,
      KICAD_INGRESS_SUBNET:addresses.subnet,KICAD_TUNNEL_TOKEN_FILE:"/tmp/kicad-review-fixture-only",
      TRUSTED_CLOUDFLARED_PEERS:""},encoding:"utf8"});
  const config=JSON.parse(output);
  assert.equal(config.name,"kicad-cloud-direct-egress-review");
  assert.deepEqual(Object.keys(config.services.app.networks).sort(),["app_egress","database","ingress_private"]);
  assert.deepEqual(Object.keys(config.services.cloudflared_kicad.networks).sort(),["connector_egress","ingress_private"]);
  assert.deepEqual(Object.keys(config.services.db.networks),["database"]);
  assert.equal(config.services.app.environment.HOST,addresses.app);
  assert.equal(config.services.app.networks.ingress_private.ipv4_address,addresses.app);
  assert.equal(config.services.cloudflared_kicad.networks.ingress_private.ipv4_address,addresses.peer);
  assert.equal(config.services.app.networks.app_egress.gw_priority,1);
  assert.equal(config.services.cloudflared_kicad.networks.connector_egress.gw_priority,1);
  assert.equal(config.networks.ingress_private.internal,true);
  assert.equal(config.networks.ingress_private.driver_opts["com.docker.network.bridge.gateway_mode_ipv4"],"isolated");
  assert.equal(config.networks.database.internal,true);
  assert.equal(config.networks.app_egress.internal??false,false);
  assert.equal(config.networks.connector_egress.internal??false,false);
  for(const net of Object.values(config.networks)){
    assert.equal(net.external??false,false);
    assert.equal(net.attachable??false,false);
    assert.ok(net.name.startsWith(config.name+"_"));
  }
  assert.equal(config.volumes.production_database.name,config.name+"_production_database");
  for(const service of Object.values(config.services)){
    assert.deepEqual(service.profiles,["review-only"]);
    assert.equal(service.ports,undefined);
    assert.equal(service.restart,"no");
  }
  assert.ok(config.services.app.healthcheck.test.join(" ").includes("process.env.HOST"));
  for(const flag of ["PAIRING_DEVICE_API_ENABLED","CONNECTOR_WS_ENABLED","CONNECTOR_OPERATOR_ONESHOT_ENABLED","CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED"]){
    assert.equal(config.services.app.environment[flag],"false");
  }
  assert.equal(config.services.app.environment.TRUSTED_CLOUDFLARED_PEERS,"");
  assert.equal(config.services.app.environment.AUTH_MODE,"external");
});


// Run the actual watcher and lease launcher against a disposable command
// fixture. No real Docker, Git, Doppler, network or production worktree.
const oldImage="sha256:"+"a".repeat(64);
const newImage="sha256:"+"b".repeat(64);
const nextRevision="c".repeat(40);
function watcherFixture(scenario){
  const directory=mkdtempSync(resolve(tmpdir(),"kcp-watcher-"));
  const cloud=resolve(directory,"apps/cloud"),scripts=resolve(cloud,"scripts");
  const bin=resolve(directory,"bin"),runtime=resolve(directory,"runtime");
  for(const path of [scripts,bin,runtime,resolve(directory,"scripts")])
    mkdirSync(path,{recursive:true,mode:0o700});
  for(const name of ["production-deploy-if-ready.sh","production-compose-files.sh","production-deployment-lease.py"])
    copyFileSync(resolve(root,"scripts",name),resolve(scripts,name));
  const executable=(path,body)=>writeFileSync(path,"#!/usr/bin/bash\nset -eu\n"+body+"\n",{mode:0o700});
  const mockDir=directory;
  writeFileSync(resolve(directory,"scripts/cloud_deploy.py"),
    "import sys\nassert sys.argv[1:]==['--verify-only','--sha','"+nextRevision+"']\n");
  executable(resolve(bin,"git"),[
    'case "$1" in',
    'status|fetch|switch) exit 0;;',
    'remote) echo https://github.com/oaslananka/kicad-mcp-pro.git;;',
    'ls-remote|rev-parse) echo "$FIXTURE_REVISION";;',
    '*) exit 93;; esac'
  ].join("\n"));
  executable(resolve(bin,"node"),[
    'case "$1" in',
    'scripts/read-public-health-revision.mjs) echo old-revision;;',
    'scripts/portable-config.mjs) case "$2" in',
    'target) exit 0;; origin) echo https://fixture.example.test;; google) echo false;;',
    'network) echo fixture-ingress;; runtime-fingerprint) echo fixture-fingerprint;;',
    '*) exit 94;; esac;;',
    'scripts/production-smoke.mjs) [[ "$FIXTURE_SCENARIO" != smoke-fails ]];;',
    '*) exit 95;; esac'
  ].join("\n"));
  executable(resolve(scripts,"doppler-runtime.sh"),'exec "$@"');
  executable(resolve(bin,"sleep"),'exit 0');
  writeFileSync(resolve(directory,"active"),oldImage);
  writeFileSync(resolve(directory,"production"),oldImage);
  executable(resolve(bin,"docker"),[
    'printf "%s\\n" "$*" >> "$FIXTURE_DIR/calls"',
    'case "$1:$2" in',
    'image:inspect) case "$3" in',
    'kicad-mcp-pro-cloud:production) cat "$FIXTURE_DIR/production";;',
    'kicad-mcp-pro-cloud:candidate) echo "$FIXTURE_NEW";;',
    'kicad-mcp-pro-cloud:rollback) exit 1;;',
    '*) exit 96;; esac;;',
    'image:tag) if [[ "$4" == kicad-mcp-pro-cloud:production ]]; then',
    'if [[ "$3" == kicad-mcp-pro-cloud:candidate ]]; then printf "%s" "$FIXTURE_NEW" > "$FIXTURE_DIR/production";',
    'else printf "%s" "$3" > "$FIXTURE_DIR/production"; fi; fi;;',
    'image:rm|build:--pull=false) exit 0;;',
    'compose:-f) if [[ " $* " == *" up "* ]]; then',
    'cat "$FIXTURE_DIR/production" > "$FIXTURE_DIR/active";',
    'if [[ "$FIXTURE_SCENARIO" == compose-fails && "$(cat "$FIXTURE_DIR/production")" == "$FIXTURE_NEW" ]]; then exit 1; fi;',
    'if [[ "$FIXTURE_SCENARIO" == wrong-image && "$(cat "$FIXTURE_DIR/production")" == "$FIXTURE_NEW" ]]; then printf "%s" "$FIXTURE_OLD" > "$FIXTURE_DIR/active"; fi;',
    'fi;;',
    'inspect:--type) if [[ "$5" == *RestartPolicy* ]]; then printf "unless-stopped 0\\nfixture-ingress\\nkicad-cloud_database\\n";',
    'else active=$(cat "$FIXTURE_DIR/active");',
    'if [[ "$FIXTURE_SCENARIO" == inspect-fails && "$active" == "$FIXTURE_NEW" ]]; then exit 1; fi;',
    'if [[ "$FIXTURE_SCENARIO" == rollback-inspect-fails ]]; then exit 1; fi;',
    'if [[ "$FIXTURE_SCENARIO" == unhealthy && "$active" == "$FIXTURE_NEW" ]]; then printf "%s unhealthy\\n" "$active";',
    'else printf "%s healthy\\n" "$active"; fi; fi;;',
    'inspect:kicad-cloud-app-1) active=$(cat "$FIXTURE_DIR/active");',
    'if [[ "$4" == *Health.Status* ]]; then',
    'if [[ "$FIXTURE_SCENARIO" == inspect-fails || "$FIXTURE_SCENARIO" == rollback-inspect-fails ]]; then exit 1; fi; echo healthy;',
    'else echo "$active"; fi;;',
    '*) exit 97;; esac'
  ].join("\n"));
  try {
    const result=spawnSync("/usr/bin/bash",[resolve(scripts,"production-deploy-if-ready.sh")],{
      cwd:cloud,env:{PATH:bin+":/usr/bin:/bin",HOME:mockDir,XDG_RUNTIME_DIR:runtime,
        KICAD_DOPPLER_SCOPED:"true",FIXTURE_DIR:directory,FIXTURE_SCENARIO:scenario,
        FIXTURE_OLD:oldImage,FIXTURE_NEW:newImage,FIXTURE_REVISION:nextRevision},
      encoding:"utf8",timeout:10000});
    return {result,active:readFileSync(resolve(directory,"active"),"utf8"),
      production:readFileSync(resolve(directory,"production"),"utf8"),
      calls:readFileSync(resolve(directory,"calls"),"utf8")};
  } finally {rmSync(directory,{recursive:true,force:true});}
}
for(const scenario of ["inspect-fails","wrong-image","smoke-fails","rollback-inspect-fails","compose-fails","unhealthy"]){
  test("watcher restores prior image on "+scenario,{skip:process.platform!=="linux"},()=>{
    const {result,active,production,calls}=watcherFixture(scenario);
    assert.equal(result.status,1,result.stdout+result.stderr);
    assert.equal(active,oldImage);
    assert.equal(production,oldImage);
    assert.match(calls,/image tag sha256:a{64} kicad-mcp-pro-cloud:production/);
    assert.doesNotMatch(result.stdout,/Successfully deployed/);
    assert.doesNotMatch(calls,/image rm/);
    if(scenario==="unhealthy")
      assert.equal(result.stdout.match(/Waiting for app health/g)?.length,25);

    if(scenario==="rollback-inspect-fails")
      assert.match(result.stderr,/Rollback could not be verified/);
    else
      assert.match(result.stderr,/Previous application image is healthy/);
  });
}
test("watcher accepts exact healthy candidate and verified public smoke",{skip:process.platform!=="linux"},()=>{
  const {result,active,production}=watcherFixture("success");
  assert.equal(result.status,0,result.stdout+result.stderr);
  assert.equal(active,newImage);
  assert.equal(production,newImage);
  assert.match(result.stdout,/Successfully deployed and verified/);
});
