import assert from "node:assert/strict";
import {test} from "node:test";
import {renderConsentPage} from "../src/consent-ui.js";
import {renderSettings,renderAccount,renderSignIn} from "../src/browser-ui.js";
import {renderUsagePage} from "../src/usage-ui.js";
import {uiCss} from "../src/ui-styles.js";

const approve=(extra:Record<string,unknown>={})=>renderConsentPage({
  kind:"approve",clientName:"Claude",scopes:["openid","offline_access","projects:read"],
  query:"sig",csrf:"token",...extra} as Parameters<typeof renderConsentPage>[0]);

test("consent page identifies the app, where it returns to, and what is NOT granted",()=>{
  const html=approve({returnTo:"https://claude.ai"});
  assert.match(html,/class="consent-app-tile"[^>]*>C</);
  assert.match(html,/wants to connect to your KiCad MCP Cloud account/);
  assert.match(html,/return to <strong>claude\.ai<\/strong>/);
  assert.match(html,/Project grants are separate/);
  assert.match(html,/href="\/connections"/);
  // Raw scope codes remain available but are subordinate to plain-language titles.
  assert.match(html,/Identify your account/);
  assert.match(html,/<code>projects:read<\/code>/);
  assert.doesNotMatch(html,/style="/,"CSP forbids inline styles");
  assert.doesNotMatch(html,/<script[\s>]/i);
});

test("consent page never trusts a malformed or hostile return target",()=>{
  for(const returnTo of ["javascript:alert(1)","not a url","",undefined]){
    const html=approve({returnTo});
    assert.doesNotMatch(html,/return to <strong>/);
    assert.doesNotMatch(html,/javascript:/);
  }
  const hostile=approve({returnTo:"https://evil.example/<script>alert(1)</script>"});
  assert.doesNotMatch(hostile,/<script[\s>]/i);
});

test("write access is visibly elevated and unknown scopes cannot reach prototype members",()=>{
  const html=renderConsentPage({kind:"approve",clientName:"Claude",
    scopes:["projects:write","constructor","__proto__"],query:"q",csrf:"c"});
  assert.match(html,/consent-perm elevated/);
  assert.equal((html.match(/Additional permission/g)??[]).length,2);
});

test("decision buttons keep their wire contract and deny comes first",()=>{
  const html=approve();
  const deny=html.indexOf('value="deny"');
  const allow=html.indexOf('value="approve"');
  assert.ok(deny>0&&allow>deny,"deny precedes approve in document order");
  assert.match(html,/name="csrf" value="token"/);
  assert.match(html,/name="oauth_query" value="sig"/);
});

test("consent notice keeps a calm, recoverable error state",()=>{
  const html=renderConsentPage({kind:"notice",message:"Try again"});
  assert.match(html,/consent-notice/);
  assert.match(html,/Try again/);
  assert.match(html,/href="\/"/);
});

test("settings lead with security controls and demote appearance",()=>{
  const html=renderSettings("owner@example.com");
  assert.ok(html.indexOf("Account security")<html.indexOf("Appearance settings"),
    "security card precedes the appearance preference");
  assert.match(html,/Paired computers/);
});

test("workspace navigation uses two clear groups instead of four single-link groups",()=>{
  const html=renderAccount("Engineer");
  const labels=[...html.matchAll(/class="sidebar-section-label">([^<]+)</g)].map(m=>m[1]);
  assert.deepEqual(labels,["WORKSPACE","ACCOUNT"]);
  for(const href of ["/devices","/connections","/usage","/settings"])
    assert.ok(html.includes('<a href="'+href+'"'),href+" link is rendered");
});

test("sign in keeps one visible headline and a single accessible page title",()=>{
  const html=renderSignIn("",["github"]);
  assert.equal((html.match(/<h1[\s>]/g)??[]).length,1);
  assert.match(uiCss,/\.page-sign-in \.page-heading\{position:absolute/);
});

test("activity status cards expose their outcome for colour-independent styling",()=>{
  const html=renderUsagePage({summary:{windowDays:30,totalCalls:3,byTool:[],byClient:[],
    byStatus:[{status:"success",count:2},{status:"error",count:1}],byDay:[],firstAt:null,lastAt:null},
    recent:[]});
  assert.match(html,/data-status="success"/);
  assert.match(html,/data-status="error"/);
});

test("premium layer adds depth without dropping accessibility affordances",()=>{
  assert.match(uiCss,/--surface-grad:/);
  assert.match(uiCss,/\.card\.card\{/);
  assert.match(uiCss,/prefers-reduced-motion/);
  assert.match(uiCss,/prefers-contrast:more/);
  assert.match(uiCss,/:focus-visible/);
  assert.doesNotMatch(uiCss,/@import|url\(https?:/i);
  // Light themes must receive the same layer through both selectors.
  assert.match(uiCss,/:root\[data-theme="light"\]\{[^}]*--surface-grad/);
  assert.match(uiCss,/:root\[data-theme="system"\]\{[^}]*--surface-grad/);
});
