import test from "node:test";
import assert from "node:assert/strict";
import {renderConnectionsPage} from "../src/connections-ui.js";
import {renderSettings} from "../src/browser-ui.js";

const readOnlyApp={id:"one",clientId:"client",csrf:"csrf",name:"Claude",scopes:["openid","projects:read"]};
const editingApp={id:"two",clientId:"other",csrf:"csrf",name:"ChatGPT",scopes:["projects:read","projects:write"]};

test("settings states whether remote editing is available on this server",()=>{
  assert.match(renderSettings("owner@example.com",undefined,false),/Remote project editing is not enabled on this server/);
  const enabled=renderSettings("owner@example.com",undefined,true);
  assert.doesNotMatch(enabled,/not enabled/);
  assert.match(enabled,/Remote project editing is available/);
});

test("a read-only app explains why it cannot edit while the server has editing off",()=>{
  const page=renderConnectionsPage([readOnlyApp],undefined,undefined,false);
  assert.match(page,/This app can only read\. Editing is not enabled on this server\./);
  assert.doesNotMatch(page,/add it again/);
});

test("a read-only app says how to approve editing once the server allows it",()=>{
  const page=renderConnectionsPage([readOnlyApp],undefined,undefined,true);
  assert.match(page,/Remove this connection, add it again in your AI app and approve editing/);
});

test("an app that already approved editing gets no hint",()=>{
  for(const available of [true,false]){
    assert.doesNotMatch(renderConnectionsPage([editingApp],undefined,undefined,available),/This app can only read/);
  }
});
