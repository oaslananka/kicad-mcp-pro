import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {test} from "node:test";
import {renderConnectionsPage} from "../src/connections-ui.js";
import {renderDevicesPage} from "../src/devices-ui.js";
import {nextStep,renderProjectsPage} from "../src/projects-ui.js";
import {workspaceView,type Device,type Project,type WorkspaceOptions} from "../src/workspace-view.js";

const chatgpt="https://chatgpt.com/oauth/client.json",claude="https://claude.ai/oauth/client.json";
const deviceId=randomUUID(),projectId=randomUUID();
const device:Device={id:deviceId,alias:"Studio PC",enabled:true,revoked:false,fingerprint:"private-fingerprint",
  createdAt:new Date(),csrf:"revoke-csrf",browseCsrf:"browse-csrf",connectionState:"connected"};
const project:Project={id:projectId,deviceId,alias:"Motor controller",enabled:true,managedEnabled:true,grantCsrf:"grant-csrf",
  renameCsrf:"rename-csrf",deleteCsrf:"delete-csrf",managedCsrf:"managed-csrf",nativeCsrf:"native-csrf"};
const page=(options:WorkspaceOptions={},devices:Device[]=[device],notice?:string)=>renderProjectsPage(devices,notice,true,options);
/** One access button of one app, as rendered. */
function choice(html:string,client:string,mode:string):string{
  const form=(html.match(/<form\b[^>]*action="\/devices\/projects\/grant"[\s\S]*?<\/form>/g)??[])
    .find(item=>item.includes('name="client_id" value="'+client+'"'));
  assert.ok(form,"no access form for "+client);
  const button=(form.match(/<button\b[^>]*>/g)??[]).find(item=>item.includes('value="'+mode+'"'));
  assert.ok(button,"no "+mode+" button");
  return button;
}

test("the page names the first missing step and never reports readiness too early",()=>{
  const grant={projectId,clientId:chatgpt,maxMode:"readonly" as const};
  const cases:ReadonlyArray<readonly [string,Device[],WorkspaceOptions]>=[
    ["computer",[],{}],
    ["computer",[{...device,revoked:true,enabled:false}],{}],
    ["disabled",[{...device,enabled:false}],{projects:[project]}],
    ["reconnecting",[{...device,connectionState:"disconnected"}],{projects:[project],clients:[chatgpt],reconnecting:true}],
    ["ready",[device],{projects:[project],clients:[chatgpt],savedGrants:[grant],reconnecting:true}],
    ["offline",[{...device,connectionState:"disconnected"}],{projects:[project],clients:[chatgpt],savedGrants:[grant]}],
    ["project",[device],{clients:[chatgpt]}],
    ["app",[device],{projects:[project]}],
    ["access",[device],{projects:[project],clients:[chatgpt]}],
    ["access",[device],{projects:[project],clients:[claude],savedGrants:[grant]}],
    ["ready",[device],{projects:[project],clients:[chatgpt],savedGrants:[grant]}]
  ];
  for(const [step,devices,options] of cases){
    assert.equal(nextStep(workspaceView(devices,true,options)),step);
    assert.ok(page(options,devices).includes('data-next-step="'+step+'"'),step);
  }
});

test("each step offers the action that solves it",()=>{
  const start=page({},[]);
  assert.match(start,/href="\/download\/windows"/);
  assert.match(start,/Copy PowerShell setup command/);
  assert.match(start,/scripts\/install-cloud\.ps1/);
  assert.match(start,/Copy macOS and Linux setup command/);
  assert.match(start,/scripts\/install-cloud\.sh/);
  assert.match(start,/More info<\/strong>, then <strong>Run anyway/);
  assert.match(page({},[{...device,connectionState:"disconnected"}]),/from the Start menu\. Your projects and permissions are kept/);
  assert.match(page(),/action="\/devices\/projects\/browse"[\s\S]*?value="browse-csrf"[\s\S]*?>Add project</);
  const outdated=page({},[{...device,browseCsrf:undefined,browseNeedsUpgrade:true}]);
  assert.match(outdated,/Update KiCad MCP Pro on this computer first/);
  assert.doesNotMatch(outdated,/action="\/devices\/projects\/browse"/);
  assert.match(page({projects:[project],endpoint:"https://cloud.example.test/mcp"}),/https:\/\/cloud\.example\.test\/mcp/);
});

test("a computer that is off or picks up a new project is not called missing or offline",()=>{
  const off=page({projects:[project]},[{...device,enabled:false}]);
  assert.match(off,/Your computer is turned off in Cloud[\s\S]*?href="\/devices"/);
  assert.doesNotMatch(off,/Download for Windows/);
  const loading=page({projects:[project],reconnecting:true},[{...device,connectionState:"disconnected"}]);
  assert.match(loading,/Your computer is loading the new project/);
  assert.doesNotMatch(loading,/is offline|Offline|Start menu/);
});

test("only a project its owner paused is called paused",()=>{
  assert.doesNotMatch(page({projects:[{...project,managedEnabled:false}]}),/Paused/,"no saved switch is not a pause");
  const paused=page({projects:[{...project,managedEnabled:false,paused:true}]});
  assert.match(paused,/class="tag">Paused</);
  assert.match(paused,/Paused for all AI apps/);
  assert.match(paused,/name="enabled" value="true"[\s\S]*?>Resume</);
});

test("several computers ask where to add the project",()=>{
  const html=page({},[device,{...device,id:randomUUID(),alias:"Lab PC",browseCsrf:"second"}]);
  assert.match(html,/On which computer\?/);
  assert.equal((html.match(/action="\/devices\/projects\/browse"/g)??[]).length,2);
});

test("each app has one Off, Read or Edit choice per project, limited to what it was approved for",()=>{
  const html=page({projects:[project],clients:[chatgpt,claude],writeClients:[chatgpt],nativeWriteAvailable:true,
    savedGrants:[{projectId,clientId:chatgpt,maxMode:"readonly"}]});
  assert.match(choice(html,chatgpt,"readonly"),/aria-pressed="true"/);
  assert.doesNotMatch(choice(html,chatgpt,"write"),/disabled/);
  assert.doesNotMatch(choice(html,chatgpt,"off"),/disabled/);
  assert.match(choice(html,claude,"off"),/aria-pressed="true"/);
  assert.doesNotMatch(choice(html,claude,"readonly"),/disabled/);
  assert.match(choice(html,claude,"write"),/disabled/,"one app never gains Edit from another app's approval");
  assert.match(html,/Can only read\. <a href="\/connections">Allow editing/);
  assert.match(html,/aria-label="ChatGPT access to Motor controller"/);
});

test("Edit cannot be chosen while the server has editing off, but a saved choice stays visible",()=>{
  const html=page({projects:[project],clients:[chatgpt],writeClients:[chatgpt],
    savedGrants:[{projectId,clientId:chatgpt,maxMode:"write"}]});
  assert.match(choice(html,chatgpt,"write"),/aria-pressed="true"/);
  assert.doesNotMatch(choice(html,chatgpt,"readonly"),/disabled/);
  assert.match(choice(page({projects:[project],clients:[chatgpt],writeClients:[chatgpt]}),chatgpt,"write"),/disabled/);
});

test("access of a removed app or a disabled project can only be taken away",()=>{
  const savedGrants=[{projectId,clientId:chatgpt,maxMode:"readonly" as const}];
  const removed=page({projects:[project],clients:[],savedGrants});
  assert.match(removed,/Not connected any more/);
  const disabled=page({projects:[{...project,enabled:false}],clients:[chatgpt],writeClients:[chatgpt],nativeWriteAvailable:true,savedGrants});
  assert.match(disabled,/This project is turned off/);
  for(const html of [removed,disabled]){
    assert.doesNotMatch(choice(html,chatgpt,"off"),/disabled/);
    assert.match(choice(html,chatgpt,"write"),/disabled/);
  }
});

test("apps are named by their registration, then by exact known hosts only",()=>{
  const google="https://accountlinking.google.com/oauth-client/metadata.json";
  const lookalike="https://accountlinking.google.com.example.test/client.json";
  const html=page({projects:[project],clients:[google,lookalike,"opaque-id"],clientNames:new Map([["opaque-id","My agent"]])});
  assert.match(html,/>Google Gemini</);
  assert.match(html,/>accountlinking\.google\.com\.example\.test</);
  assert.match(html,/>My agent</);
});

test("project options hold rename, pause, rule totals and removal with their own tokens",()=>{
  const html=page({projects:[project]});
  const dialog=/<dialog[\s\S]*?<\/dialog>/.exec(html)?.[0]??"";
  assert.ok(html.includes('data-open-project-dialog="project-options-'+projectId+'"'));
  for(const [action,token] of [["rename","rename-csrf"],["managed","managed-csrf"],["native","native-csrf"],["delete","delete-csrf"]])
    assert.match(dialog,new RegExp('action="/devices/projects/'+action+'"[\\s\\S]*?value="'+token+'"'),action);
  assert.match(dialog,/The KiCad files on your computer are not deleted/);
  assert.match(html,/src="\/assets\/device-projects\.js"/);
  assert.match(page({projects:[{...project,paused:true}]}),/Paused for all AI apps[\s\S]*?>Resume</);
});

test("names are escaped, and ids, fingerprints and paths are not shown as text",()=>{
  for(const name of ["<svg onload=bad>","<ScRiPt>alert(1)</sCrIpT>"]){
    const options={projects:[{...project,alias:name,localPath:"C:\\Private\\Secret.kicad_pro"}],clients:["client"+name],
      savedGrants:[],ownerSub:"owner"};
    for(const html of [page(options,[{...device,alias:name}]),renderDevicesPage([{...device,alias:name}],undefined,true,options)]){
      assert.equal(html.includes(name),false);
      assert.match(html,/&lt;(svg|ScRiPt)/);
      assert.doesNotMatch(html,/private-fingerprint|Secret\.kicad_pro/);
    }
  }
  assert.match(page({sandboxMode:true,projects:[{...project,localPath:"C:\\Lab\\Main.kicad_pro"}]}),/Main\.kicad_pro/,
    "only the local development workspace shows paths");
});

test("projects are not offered while computers cannot be connected",()=>{
  const html=renderProjectsPage([],undefined,false);
  assert.match(html,/Projects are not available right now/);
  assert.doesNotMatch(html,/Add project|href="\/download\/windows"/);
  const existing=renderProjectsPage([device],undefined,false,{projects:[project],clients:[chatgpt],
    savedGrants:[{projectId,clientId:chatgpt,maxMode:"write"}]});
  assert.doesNotMatch(choice(existing,chatgpt,"off"),/disabled/,"access can always be taken away");
  assert.match(existing,/action="\/devices\/projects\/delete"/);
  const revoked=renderProjectsPage([{...device,revoked:true}],undefined,false,{projects:[project]});
  assert.match(revoked,/New computers cannot be connected right now/);
  assert.doesNotMatch(revoked,/href="\/download\/windows"/);
});

test("computers show their real state and one matching action",()=>{
  const html=renderDevicesPage([device,
    {...device,id:randomUUID(),alias:"Laptop",connectionState:"disconnected"},
    {...device,id:randomUUID(),alias:"Bench",connectionState:undefined},
    {...device,id:randomUUID(),alias:"Old PC",enabled:false,revoked:true,deleteCsrf:"delete-csrf"}]);
  assert.equal((html.match(/<p>Online<\/p>/g)??[]).length,1);
  assert.match(html,/Offline\. Open KiCad MCP Pro on this computer/);
  assert.match(html,/<p>Status unknown<\/p>/);
  assert.match(html,/Disconnected\. It cannot use your account/);
  assert.equal((html.match(/action="\/devices\/revoke"/g)??[]).length,3);
  assert.equal((html.match(/action="\/devices\/delete"/g)??[]).length,1);
  assert.match(html,/id="connect-computer"/);
});

test("without enrollment the page offers no setup but still lets a computer be disconnected",()=>{
  for(const devices of [[],[device]]){
    const html=renderDevicesPage(devices,undefined,false);
    assert.match(html,/New computers cannot be connected here/);
    assert.match(html,/Reinstalling the app does not change that/);
    assert.doesNotMatch(html,/href="\/download\/windows"|install-cloud|id="connect-computer"/);
    assert.equal(html.includes('action="/devices/revoke"'),devices.length>0);
  }
});

test("the manual command appears only for safe values and active computers",()=>{
  const options={projects:[project],ownerSub:"owner"};
  const command="cloud register-project --owner-sub &#x27;owner&#x27; --device-id "+deviceId+" --project-id "+projectId;
  assert.ok(renderDevicesPage([device],undefined,true,options).includes(command));
  assert.doesNotMatch(renderDevicesPage([device],undefined,true,{...options,ownerSub:"unsafe'$(touch /tmp/x)"}),/register-project/);
  assert.doesNotMatch(renderDevicesPage([{...device,revoked:true}],undefined,true,options),/register-project/);
});

const reader={id:"one",clientId:"client",csrf:"csrf",name:"Claude",scopes:["openid","projects:read"]};
test("setup comes first without apps, and connected apps come first afterwards",()=>{
  const origin="https://cloud.example.test";
  const empty=renderConnectionsPage([],undefined,origin);
  assert.match(empty,/Connect your first AI app/);
  assert.ok(empty.includes("<code>"+origin+"/mcp</code>"));
  assert.match(empty,/claude mcp add --transport http kicad https:\/\/cloud\.example\.test\/mcp/);
  assert.match(empty,/href="https:\/\/chatgpt\.com\/plugins"/);
  const connected=renderConnectionsPage([reader],undefined,origin);
  assert.ok(connected.indexOf('id="connected-clients"')<connected.indexOf('id="mcp-setup"'));
  assert.match(connected,/action="\/connections\/revoke"[\s\S]*?name="csrf" value="csrf"/);
});

test("the address is escaped, and a server without HTTPS gives no address",()=>{
  const odd=renderConnectionsPage([],undefined,"https://example.test/?x=<unsafe>&y=1");
  assert.match(odd,/https:\/\/example\.test\/mcp/);
  assert.doesNotMatch(odd,/<unsafe>|\?x=/);
  const local=renderConnectionsPage([],undefined,"http://127.0.0.1:8787");
  assert.match(local,/no public HTTPS address/);
  assert.doesNotMatch(local,/claude mcp add/);
  assert.doesNotMatch(renderConnectionsPage([]),/id="mcp-setup"/);
});

test("a read-only app says why, and how to allow editing once the server has it",()=>{
  assert.match(renderConnectionsPage([reader]),/This app can only read\. Editing is not enabled on this server\./);
  assert.match(renderConnectionsPage([reader],undefined,undefined,true),/remove it here, add it again in your AI app and approve editing/);
  for(const editing of [true,false])
    assert.doesNotMatch(renderConnectionsPage([{...reader,scopes:["projects:write"]}],undefined,undefined,editing),/can only read/);
});
