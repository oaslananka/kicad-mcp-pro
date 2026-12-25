import assert from "node:assert/strict";
import {test} from "node:test";
import {renderConsentPage} from "../src/consent-ui.js";
import {renderDevicesPage} from "../src/devices-ui.js";
import {renderConnectionsPage} from "../src/connections-ui.js";
import {renderLanding,renderAccount,renderSignIn} from "../src/browser-ui.js";
import {uiCss} from "../src/ui-styles.js";

test("cloud console presents available features without overstating local KiCad support",()=>{
  const page=renderLanding(false);
  assert.match(page,/KiCad MCP Cloud/);
  assert.match(page,/Account access pending/);
  assert.doesNotMatch(page,/href="\/sign-in"/);
  assert.match(page,/pair a computer with your approval/);
  assert.doesNotMatch(page,/Device pairing and local KiCad control are not enabled yet/);
  assert.doesNotMatch(page,/Connection not enabled/);
  assert.doesNotMatch(page,/Device pairing and local project actions aren't available yet/);
  assert.match(page,/rel="stylesheet" href="\/assets\/ui.css"/);
  const inertSchema=page.match(/<script type="application\/ld\+json">([^<]+)<\/script>/);
  assert.ok(inertSchema,"public product metadata must use inert JSON-LD");
  const parsed=JSON.parse(inertSchema[1]);
  assert.equal(parsed["@type"],"SoftwareApplication");
  assert.doesNotMatch(page.replace(inertSchema[0],""),/<script[\s>]/i);
  assert.match(uiCss,/@media\(max-width:560px\)/);
  assert.match(uiCss, /prefers-reduced-motion/);
  const open=renderLanding(true);
  assert.match(open,/href="\/sign-in"/);
});
test("sign-in presents both providers without altering signed parameters",()=>{
  const value="client_id=trusted%26scope=openid%20projects%3Aread";
  const page=renderSignIn(value);
  assert.match(page,/Continue with Google/);
  assert.match(page,/Continue with GitHub/);
  assert.match(page,/action="\/auth\/start\/google"/);
  assert.match(page,/action="\/auth\/start\/github"/);
  assert.match(page,/name="oauth_query"/);
  assert.match(page,/client_id=trusted%26scope=openid/);
  assert.doesNotMatch(page,/<script[\s>]/i);
});
test("Cloud account access is a real responsive provider-driven journey, not mandatory for local use",()=>{
  const page=renderSignIn("",["google","github"]);
  assert.match(page,/class="auth-stage"/);
  assert.match(page,/Your projects\. Your control\./);
  assert.match(page,/Using KiCad locally never requires a Cloud account/);
  assert.match(page,/Approve the matching device code in your browser/);
  assert.match(page,/Nothing is shared automatically/);
  assert.match(uiCss,/\.auth-stage\{display:grid/);
  assert.match(uiCss,/@media\(max-width:860px\)/);
  const paired=renderSignIn("state=abc%3Adef",["github"],true);
  assert.match(paired,/Approve your computer/);
  assert.match(paired,/name="oauth_query" value="state=abc%3Adef"/);
  assert.match(paired,/src="\/assets\/pairing-login-continuation\.js"/);
  assert.doesNotMatch(paired,/action="\/auth\/start\/google"/);
  const unavailable=renderSignIn("",[]);
  assert.match(unavailable,/Account sign-in is temporarily unavailable/);
  assert.doesNotMatch(unavailable,/action="\/auth\/start\//);
});

test("mobile Cloud sign-in prioritizes real providers over long setup copy",()=>{
  const page=renderSignIn("opaque",["google","github"]);
  assert.match(page,/class="auth-mobile-journey"/);
  assert.match(page,/Next: sign in/);
  assert.match(page,/pair your computer/);
  assert.match(page,/approve project access/);
  assert.match(uiCss,/\.auth-mobile-journey\{display:none\}/);
  assert.match(uiCss,/@media\(max-width:560px\)/);
  assert.match(uiCss,/\.auth-journey\{display:none\}/);
  assert.match(uiCss,/\.auth-mobile-journey\{display:block/);
  assert.match(uiCss,/@media\(max-width:380px\)/);
  assert.match(page,/action="\/auth\/start\/google"/);
  assert.match(page,/action="\/auth\/start\/github"/);
  assert.match(page,/name="oauth_query" value="opaque"/);
});

test("first login presents only the configured provider",()=>{
  const github=renderSignIn("",["github"]);
  assert.match(github,/Continue with GitHub/);
  assert.doesNotMatch(github,/Continue with Google/);
  const google=renderSignIn("",["google"]);
  assert.match(google,/Continue with Google/);
  assert.doesNotMatch(google,/Continue with GitHub/);
});

test("user, client and scope content cannot inject HTML into premium pages",()=>{
  const attack='<script>alert("x")</script>';
  const account=renderAccount(attack);
  const consent=renderConsentPage({kind:"approve",clientName:attack,
    scopes:[attack,"projects:read"],query:"q&a",csrf:"csrf"});
  const connections=renderConnectionsPage([{
    id:"fixture",name:attack,scopes:[attack],clientId:"fixture-client",csrf:"csrf"
  }]);
  assert.match(account,/src="\/assets\/pairing-login-continuation\.js"/);
  for(const page of [account,consent,connections]){
    const safeHtml=page.replace(
      '<script defer="" src="/assets/pairing-login-continuation.js"></script>',"");
    assert.doesNotMatch(safeHtml,/<script[\s>]/i);
    assert.match(page,/&lt;script&gt;/);
    assert.match(page,/href="\/assets\/ui.css"/);
  }
  assert.match(consent,/name="oauth_query" value="q&amp;a"/);
  assert.match(consent,/value="approve"/);
  assert.match(consent,/value="deny"/);
  assert.match(connections,/action="\/connections\/revoke"/);
});

test("signed-in console has real navigation, clear states and readable consent",()=>{
  const account=renderAccount("Engineer");
  assert.match(account,/nav class="sidebar-links" aria-label="Workspace"/);
  assert.match(account,/aria-current="page"/);
  assert.doesNotMatch(account,/Local KiCad connection not enabled/);
  assert.match(account,/Manage connections/);
  const devices=renderDevicesPage([],undefined,false);
  assert.match(devices,/Not enabled/);
  assert.doesNotMatch(devices,/href="\/devices\/pairing"/);
  assert.doesNotMatch(devices,/action="\/devices\/revoke"/);
  const connections=renderConnectionsPage([{id:"one",clientId:"test-client",csrf:"fixture",
    name:"ChatGPT",scopes:["openid","projects:read"]}]);
  assert.match(connections,/1 connected app/);
  assert.match(connections,/Identify your account/);
  assert.match(connections,/title="projects:read"/);
  assert.match(connections,/Remove access/);
  const consent=renderConsentPage({kind:"approve",clientName:"ChatGPT",
    scopes:["openid","projects:read"],query:"sig",csrf:"token"});
  assert.match(consent,/Read approved projects/);
  assert.match(consent,/Project grants are separate/);
  assert.match(consent,/value="approve"/);
  assert.match(consent,/value="deny"/);
  assert.doesNotMatch(consent,/<script[\s>]/i);
  assert.match(uiCss,/\.workspace-sidebar/);
  assert.match(uiCss,/@media\(max-width:560px\)/);
  assert.match(uiCss,/:focus-visible/);
});

test("shared navigation never contradicts a live device or invents an account-wide device state",()=>{
  const device={id:"fixture",alias:"Lab computer",enabled:true,revoked:false,
    fingerprint:"private",createdAt:new Date(),csrf:"csrf",connectionState:"connected" as const};
  const page=renderDevicesPage([device]);
  assert.match(page,/Cloud session active/);
  assert.doesNotMatch(page,/Local KiCad connection not enabled|Local KiCad control not enabled/);
  const overview=renderAccount("Engineer");
  assert.doesNotMatch(overview,/KiCad device execution|Local KiCad connection not enabled/);
  assert.match(overview,/href="\/devices/);
});

test("project shortcut has one destination in empty, unavailable and registered device states",()=>{
  const device={id:"device",alias:"Lab",enabled:true,revoked:false,
    fingerprint:"private",createdAt:new Date(),csrf:"csrf"};
  const pages=[renderDevicesPage([],undefined,false),renderDevicesPage([]),
    renderDevicesPage([device],undefined,true,{projects:[{id:"project",deviceId:"device",alias:"Board",enabled:true}]})];
  for(const page of pages)assert.equal((page.match(/id="registered-projects"/g)??[]).length,1);
  assert.match(renderAccount("Engineer"),/href="\/devices#registered-projects"/);
});

test("unknown permission names cannot resolve inherited object properties",()=>{
  const page=renderConnectionsPage([{id:"one",clientId:"client",csrf:"csrf",name:"Example",
    scopes:["constructor","__proto__","toString"]}]);
  assert.match(page,/title="constructor">constructor<\/span>/);
  assert.match(page,/title="__proto__">__proto__<\/span>/);
  assert.match(page,/title="toString">toString<\/span>/);
});


test("remote MCP host guidance uses configured HTTPS origin and never implies a live KiCad device",()=>{
  const html=renderConnectionsPage([],undefined,"https://cloud.example.test");
  assert.match(html,/https:\/\/cloud\.example\.test\/mcp/);
  assert.match(html,/Setup guides by app/);
  assert.match(html,/Add a custom remote connector/);
  assert.match(html,/href="\/devices"/);
  assert.match(html,/endpoint alone does not grant project access/);
  assert.match(html,/not imply a running KiCad engine/);
  assert.match(html,/help\.openai\.com\/en\/articles\/12584461-connecting-custom-mcp-servers-in-chatgpt/);
  assert.match(html,/support\.claude\.com\/en\/articles\/11175166-get-started-with-custom-connectors-using-remote-mcp/);
  const scripts=[...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script[^>]*>/gi)];
  assert.equal(scripts.length,1);
  assert.equal(scripts[0][1],' src="/assets/copy-value.js" defer=""');
  assert.equal(scripts[0][2],"","only the allowlisted external asset may execute");
  assert.doesNotMatch(html,/api[_-]?key/i);
  assert.match(uiCss,/\.mcp-client-guides/);
  const dev=renderConnectionsPage([],undefined,"http://127.0.0.1:8787");
  assert.match(dev,/not public HTTPS/);
  assert.doesNotMatch(dev,/Open Plugins, choose Add custom MCP server/);
  assert.doesNotMatch(dev,/https:\/\/cloud\.example\.test\/mcp/);
  const noOrigin=renderConnectionsPage([]);
  assert.doesNotMatch(noOrigin,/id="mcp-setup"/);
});

test("configured MCP endpoint in guidance is HTML escaped, no raw attributes injected",()=>{
  const html=renderConnectionsPage([],undefined,"https://example.test/?x=<unsafe>&y=1");
  assert.match(html,/https:\/\/example\.test\/mcp/);
  assert.doesNotMatch(html,/<unsafe>|https:\/\/example\.test\/\?x=/);
});

test("device and project controls show aliases while keeping opaque IDs in forms",()=>{
  const deviceId="11111111-1111-4111-8111-111111111111";
  const projectId="22222222-2222-4222-8222-222222222222";
  const deviceName="Main Lab";
  const html=renderDevicesPage([{id:deviceId,alias:deviceName,enabled:true,revoked:false,
      fingerprint:"secret-test-fingerprint-42",createdAt:new Date(),
      csrf:"device-csrf",projectCsrf:"project-csrf",connectionState:"connected"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"Controller PCB",enabled:true,grantCsrf:"grant-csrf"}],ownerSub:"private-account-id",clients:["authorized-client"]});
  assert.match(html,/>Main Lab</);
  assert.match(html,/>Controller PCB</);
  assert.match(html,/On device: Main Lab/);
  assert.match(html,/Your projects/);
  assert.match(html,/Advanced: local Connector account ID/);
  assert.match(html,/kicad-mcp-pro cloud register-project --owner-sub/);
  assert.match(html,/--device-id 11111111-1111-4111-8111-111111111111/);
  assert.match(html,/--project-id 22222222-2222-4222-8222-222222222222/);
  assert.match(html,/Registration does not enable the Connector/);
  assert.match(html,/<details class="advanced-identity"/);
  assert.doesNotMatch(html,/Credential fingerprint|secret-test-fingerprint-42/);
  assert.doesNotMatch(html,/Registered project IDs/);
  assert.doesNotMatch(html,/<code>22222222-2222-4222-8222-222222222222<\/code>/);
  assert.doesNotMatch(html,/Device: 11111111-1111-4111-8111-111111111111/);
  assert.match(html,/name="project_id" value="22222222-2222-4222-8222-222222222222"/);
  assert.match(html,/name="device_id" value="11111111-1111-4111-8111-111111111111"/);
  assert.match(html,/name="client_id"/);
  assert.match(html,/name="csrf"/);
  const withGrants=renderDevicesPage([{id:deviceId,alias:deviceName,enabled:true,revoked:false,
      fingerprint:"unused",createdAt:new Date(),csrf:"device-csrf"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"Controller PCB",enabled:true,grantCsrf:"grant-csrf"}],clients:[],savedGrants:[{projectId,clientId:"client<svg onload=bad>",maxMode:"readonly"}]});
  assert.match(withGrants,/AI app access/);
  assert.match(uiCss,/\.project-grants li/);
  assert.match(withGrants,/Read only/);
  assert.match(withGrants,/value="off"[^>]*name="access"/);
  assert.match(withGrants,/value="off"/);
  assert.match(withGrants,/client&lt;svg onload=bad&gt;/);
  assert.equal(withGrants.includes("<svg onload=bad>"),false);
  const escaped=renderDevicesPage([{id:deviceId,alias:"<script>device</script>",enabled:true,revoked:false,
      fingerprint:"secret",createdAt:new Date(),csrf:"csrf"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"<svg onload=bad>",enabled:false}]});
  assert.equal(escaped.includes("<svg onload=bad>"),false);
  assert.match(escaped,/&lt;script&gt;device&lt;\/script&gt;/);
  assert.match(escaped,/&lt;svg onload=bad&gt;/);
  // Browsers interpret HTML tag names without case sensitivity: defend against
  // mixed-case spellings without attempting to parse HTML using a regex.
  const mixedCase=renderDevicesPage([{id:deviceId,alias:"<ScRiPt>alert(1)</sCrIpT>",enabled:true,revoked:false,
      fingerprint:"secret",createdAt:new Date(),csrf:"csrf"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"<SVG onload=bad>",enabled:false}]});
  assert.equal(mixedCase.includes("<ScRiPt>"),false);
  assert.equal(mixedCase.includes("<SVG onload=bad>"),false);
  assert.match(mixedCase,/&lt;ScRiPt&gt;alert\(1\)&lt;\/sCrIpT&gt;/);
  assert.match(mixedCase,/&lt;SVG onload=bad&gt;/);
  // Display copyable commands only for safe server-controlled identifiers.
  const risky=renderDevicesPage([{id:deviceId,alias:"Device",enabled:true,revoked:false,
      fingerprint:"x",createdAt:new Date(),csrf:"csrf"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"Project",enabled:true}],ownerSub:"unsafe'$(touch /tmp/not-allowed)"});
  assert.doesNotMatch(risky,/cloud register-project/);
});

test("account snapshots remain factual and make status metrics navigable",()=>{
 const empty=renderAccount("Engineer",["google"],[],{devices:0,projects:0,clients:0,grants:0});
 assert.match(empty,/data-next-action="pair-device"/);
 assert.match(empty,/<div class="metric">0<\/div><div class="metric-label">Paired devices/);
 const ready=renderAccount("Engineer",["google"],[],{devices:1,projects:2,clients:1,grants:1,onlineDevices:1,projectsOnConnectedDevices:2});
 assert.match(ready,/<div class="metric">2<\/div><div class="metric-label">Enabled projects/);
 assert.match(ready,/data-next-action="review-access"/);
 assert.match(ready,/href="\/connections"/);
 assert.match(renderAccount("Engineer"),/Workspace snapshot unavailable/);
});

test("workspace prioritizes recovering an offline Connector without inventing a live connection",()=>{
 const offline=renderAccount("Engineer",["github"],[],{devices:2,projects:2,clients:1,grants:2,onlineDevices:0});
 assert.match(offline,/data-next-action="reconnect-device"/);
 assert.match(offline,/Reconnect a computer/);
 assert.match(offline,/href="\/devices#reconnect-computer"/);
 assert.match(offline,/No paired computers are online/);
 assert.match(offline,/href="\/account"[^>]*>Refresh connection status/);
 const partial=renderAccount("Engineer",["github"],[],{devices:2,projects:1,clients:1,grants:1,onlineDevices:1,projectsOnConnectedDevices:1});
 assert.match(partial,/data-next-action="review-access"/);
 assert.match(partial,/1 of 2 paired computers online/);
 const unknown=renderAccount("Engineer",["github"],[],{devices:1,projects:1,clients:1,grants:1});
 assert.doesNotMatch(unknown,/computers online|computers are online/);
 assert.match(unknown,/data-next-action="check-device-status"/);
 const stranded=renderAccount("Engineer",["github"],[],{devices:2,projects:1,clients:1,grants:1,onlineDevices:1,projectsOnConnectedDevices:0});
 assert.match(stranded,/data-next-action="reconnect-project-device"/);
 assert.match(stranded,/No registered projects are on connected computers/);
 const newOwner=renderAccount("Engineer",["github"],[],{devices:0,projects:0,clients:0,grants:0,onlineDevices:0});
 assert.match(newOwner,/data-next-action="pair-device"/);
});

test("project permission UI names ChatGPT clearly and never offers a duplicate grant",()=>{
  const device={id:"11111111-1111-4111-8111-111111111111",alias:"Lab",
    enabled:true,revoked:false,fingerprint:"f",createdAt:new Date(),
    csrf:"csrf",connectionState:"connected" as const};
  const project={id:"22222222-2222-4222-8222-222222222222",
    deviceId:device.id,alias:"Controller",enabled:true,grantCsrf:"grant"};
  const client="https://chatgpt.com/oauth/client.json";
  const ungranted=renderDevicesPage([device],undefined,true,{projects:[project],clients:[client]});
  assert.match(ungranted,/class="grant-client">ChatGPT<\/span>/);
  assert.match(ungranted,/value="readonly"[^>]*name="access"/);
  const granted=renderDevicesPage([device],undefined,true,{projects:[project],clients:[client],savedGrants:[{projectId:project.id,clientId:client,maxMode:"readonly"}]});
  assert.match(granted,/class="grant-client">ChatGPT<\/span>/);
  assert.match(granted,/value="off"[^>]*name="access"/);
  assert.doesNotMatch(granted,/Choose access for an AI app/);
  assert.doesNotMatch(granted,/>Pair a device</);
});


test("explicit write OAuth consent enables a per-app edit policy toggle, never a real edit claim",()=>{
  const device={id:"11111111-1111-4111-8111-111111111111",alias:"My machine",
    enabled:true,revoked:false,fingerprint:"f",createdAt:new Date(),csrf:"csrf",
    connectionState:"connected" as const};
  const project={id:"22222222-2222-4222-8222-222222222222",deviceId:device.id,
    alias:"Scratch PCB",enabled:true,grantCsrf:"grant"};
  const writer="https://chatgpt.com/oauth/client.json";
  const reader="https://claude.ai/oauth/client.json";
  const base=(grants:ReadonlyArray<{projectId:string;clientId:string;
    maxMode:"readonly"|"write"}>,writers:string[])=>
    renderDevicesPage([device],undefined,true,{projects:[project],clients:[writer,reader],savedGrants:grants,sandboxMode:false,browseEnabled:false,writeClients:writers,nativeWriteAvailable:true});
  const readonly=base([],[]);
  assert.match(readonly,/value="readonly"[^>]*name="access"/);
  assert.match(readonly,/value="write"[^>]*disabled=""[^>]*name="access"/);
  const authorized=base([], [writer]);
  assert.match(authorized,/value="write"[^>]*aria-pressed="false" name="access"/);
  const savedRead=base([{projectId:project.id,clientId:writer,maxMode:"readonly"}],[writer]);
  assert.match(savedRead,/value="readonly"[^>]*name="access"/);
  assert.match(savedRead,/value="write"[^>]*aria-pressed="false" name="access"/);
  const savedWrite=base([{projectId:project.id,clientId:writer,maxMode:"write"}],[writer]);
  assert.match(savedWrite,/Edit permission saved/);
  assert.match(savedWrite,/value="readonly"[^>]*name="access"/);
  assert.match(savedWrite,/value="off"[^>]*name="access"/);
  assert.match(savedWrite,/value="write"[^>]*aria-pressed="true"[^>]*disabled/);
  // A saved Read grant for Claude never gains an Edit option from ChatGPT's consent.
  const other=base([{projectId:project.id,clientId:reader,maxMode:"readonly"}],[writer]);
  const claudeCard=other.match(/<li[^>]*><div class="project-grant-label"><span class="grant-client">Claude[\s\S]*?<\/li>/)?.[0]??"";
  assert.match(claudeCard,/value="readonly"[^>]*name="access"/);
  assert.match(claudeCard,/value="write"[^>]*disabled=""[^>]*name="access"/);
});

test("Devices names Google's account-linking client the way AI connections does",()=>{
  const deviceId="11111111-1111-4111-8111-111111111111";
  const projectId="22222222-2222-4222-8222-222222222222";
  const html=renderDevicesPage([{id:deviceId,alias:"Lab",enabled:true,revoked:false,
      fingerprint:"unused",createdAt:new Date(),csrf:"device-csrf"}],undefined,true,{projects:[{id:projectId,deviceId,alias:"Board",enabled:true,grantCsrf:"grant-csrf"}],
      clients:["https://accountlinking.google.com/oauth-client/metadata.json","https://accountlinking.google.com.example.test/client.json"]});
  assert.match(html,/>Google</);
  assert.doesNotMatch(html,/>accountlinking\.google\.com</);
  // Only the exact host is renamed; a look-alike stays visible as it is.
  assert.match(html,/>accountlinking\.google\.com\.example\.test</);
});
