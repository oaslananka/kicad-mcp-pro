import assert from "node:assert/strict";
import {test} from "node:test";
import {renderLanding,renderSignIn,renderAccount} from "../src/browser-ui.js";
import {renderDevicesPage} from "../src/devices-ui.js";
import {renderConnectionsPage} from "../src/connections-ui.js";
import {uiCss} from "../src/ui-styles.js";

test("home explains Cloud first and keeps the local server one click away",()=>{
 const landing=renderLanding(true);
 const signin=renderSignIn("",["google","github"]);
 const connections=renderConnectionsPage([],undefined,"https://cloud.example.test");
 assert.match(landing,/<details class="setup-faq" id="http-setup">/);
 assert.match(landing,/Set up in four steps/);
 assert.match(landing,/127\.0\.0\.1:3334\/mcp/);
 assert.doesNotMatch(landing+signin,/Tauri|\.dmg|AppImage/i);
 assert.match(signin,/action="\/auth\/start\/github"/);
 assert.match(connections,/https:\/\/cloud\.example\.test\/mcp/);
});
test("unavailable device status has real inset and AI rows have full-size click targets",()=>{
 const html=renderDevicesPage([],undefined,false);
 assert.match(html,/class="card status-card" id="registered-projects"><div class="status-message">/);
 assert.equal((html.match(/class="client-shortcut-link"/g)??[]).length,3);
 assert.match(uiCss,/\.page-devices \.status-card\{padding:var\(--card-padding\)/);
 assert.match(uiCss,/\.client-shortcut-link\{min-height:76px/);
 assert.match(uiCss,/@media\(max-width:560px\)/);
});
test("next action guides true state without manufacturing connectivity",()=>{
 for(const [snapshot,key] of [
  [{devices:0,projects:0,clients:0,grants:0},"pair-device"],
  [{devices:1,projects:0,clients:0,grants:0,onlineDevices:1,projectsOnConnectedDevices:0},"add-project"],
  [{devices:1,projects:1,clients:0,grants:0,onlineDevices:1,projectsOnConnectedDevices:1},"connect-client"],
  [{devices:1,projects:1,clients:1,grants:0,onlineDevices:1,projectsOnConnectedDevices:1},"grant-access"],
  [{devices:1,projects:1,clients:1,grants:1,onlineDevices:1,projectsOnConnectedDevices:1},"review-access"]
 ] as const){
   assert.ok(renderAccount("Engineer",["github"],[],snapshot).includes('data-next-action="'+key+'"'));
 }
});

test("home never links to sign-in while Cloud sign-in is unavailable",()=>{
 const available=renderLanding(true);
 const pending=renderLanding(false);
 assert.match(available,/<a class="button primary" href="\/sign-in">Get started/);
 assert.doesNotMatch(pending,/href="\/sign-in"/);
 assert.match(pending,/Cloud sign-in unavailable/);
});
