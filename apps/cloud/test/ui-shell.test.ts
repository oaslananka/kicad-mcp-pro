import assert from "node:assert/strict";
import {test} from "node:test";
import {adminNavContext} from "../src/appearance.js";
import {renderSettings,renderSignIn} from "../src/browser-ui.js";
import {renderConnectionsPage} from "../src/connections-ui.js";
import {renderConsentPage} from "../src/consent-ui.js";
import {renderDevicesPage} from "../src/devices-ui.js";
import {renderLanding} from "../src/landing-ui.js";
import {renderPairingReviewPage} from "../src/pairing-review-ui.js";
import {renderProjectsPage} from "../src/projects-ui.js";
import {renderPage} from "../src/ui-shell.js";
import {uiCss} from "../src/ui-styles.js";
import {renderUsagePage} from "../src/usage-ui.js";

const attack='<script>alert("x")</script>';
const app={id:"fixture",clientId:"client",csrf:"csrf",name:"AI client",scopes:["openid","projects:read"]};
const everyPage=():Record<string,string>=>({
  home:renderLanding(true),
  signIn:renderSignIn("opaque",["github"]),
  signInPairing:renderSignIn("",["github"],true),
  projects:renderProjectsPage([]),
  computers:renderDevicesPage([]),
  apps:renderConnectionsPage([app],undefined,"https://cloud.example.test"),
  activity:renderUsagePage(null,undefined,0),
  settings:renderSettings({identity:"owner@example.test",providers:["google","github"],linked:["github"],deletion:"available"}),
  consent:renderConsentPage({kind:"approve",clientName:"AI client",scopes:["openid","projects:read"],query:"opaque",csrf:"csrf"}),
  pairing:renderPairingReviewPage("csrf"),
  paired:renderPairingReviewPage("csrf",undefined,"approved")
});

test("every page has one title, a skip link, first-party assets and nothing the security policy blocks",()=>{
  for(const [name,html] of Object.entries(everyPage())){
    assert.equal((html.match(/<h1[\s>]/g)??[]).length,1,name);
    assert.match(html,/<main id="main-content"/,name);
    assert.match(html,/href="#main-content" class="skip-link"/,name);
    assert.match(html,/href="\/assets\/ui.css"/,name);
    assert.doesNotMatch(html,/\sstyle="/,name+": inline styles are blocked");
    for(const [,attributes,body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\b[^>]*>/gi)){
      if(attributes.includes("application/ld+json"))continue;
      assert.match(attributes,/src="\/assets\/[a-z-]+\.js"/,name);
      assert.equal(body,"",name+": no inline script");
    }
  }
});

test("the workspace menu reaches every section and marks the current one",()=>{
  for(const [kind,href] of [["projects","/projects"],["devices","/devices"],["connections","/connections"],
    ["usage","/usage"],["settings","/settings"]] as const){
    const html=renderPage({title:"Page",kind,children:null});
    const nav=/<nav class="sidebar-links"[\s\S]*?<\/nav>/.exec(html)?.[0]??"";
    assert.deepEqual([...nav.matchAll(/href="([^"]+)"/g)].map(match=>match[1]),
      ["/projects","/devices","/connections","/usage","/settings"]);
    assert.ok(nav.includes('href="'+href+'" aria-current="page"'),kind);
    assert.equal((nav.match(/aria-current/g)??[]).length,1,kind);
  }
});

test("the signed-in account is shown escaped, and Admin only to the service owner",()=>{
  const html=renderPage({title:"Projects",kind:"projects",children:null,userEmail:attack});
  assert.match(html,/&lt;script&gt;/);
  assert.equal(html.includes(attack),false);
  assert.doesNotMatch(html,/href="\/admin"/);
  assert.match(adminNavContext.run(true,()=>renderPage({title:"Projects",kind:"projects",children:null})),/href="\/admin"/);
});

test("names from users, apps and permissions cannot inject HTML",()=>{
  const consent=renderConsentPage({kind:"approve",clientName:attack,scopes:[attack,"projects:read"],query:"q&a",csrf:"csrf"});
  const pages=[renderSettings({identity:attack}),consent,
    renderConnectionsPage([{...app,name:attack,scopes:[attack]}])];
  for(const html of pages){
    assert.equal(html.includes(attack),false);
    assert.match(html,/&lt;script&gt;/);
  }
  assert.match(consent,/name="oauth_query" value="q&amp;a"/);
});

test("sign-in offers only configured providers and keeps the signed request unchanged",()=>{
  const query="client_id=trusted%26scope=openid%20projects%3Aread";
  const both=renderSignIn(query);
  for(const provider of ["google","github"])assert.ok(both.includes('action="/auth/start/'+provider+'"'));
  assert.ok(both.includes('name="oauth_query" value="'+query+'"'));
  assert.doesNotMatch(both,/<script/);
  const github=renderSignIn("",["github"]);
  assert.match(github,/Continue with GitHub/);
  assert.doesNotMatch(github,/Google/);
  const none=renderSignIn("",[]);
  assert.match(none,/Sign-in is not available right now/);
  assert.match(none,/works without an account/);
  assert.doesNotMatch(none,/action="\/auth\/start\//);
  const pairing=renderSignIn("state=abc%3Adef",["github"],true);
  assert.match(pairing,/Sign in to connect your computer/);
  assert.match(pairing,/src="\/assets\/pairing-login-continuation\.js"/);
});

test("the home page explains Cloud, never claims a connection and links to sign-in only when it works",()=>{
  const open=renderLanding(true),pending=renderLanding(false);
  assert.match(open,/<a class="button primary large" href="\/sign-in">Get started/);
  assert.match(open,/your files stay on your computer/);
  assert.match(open,/You choose the projects, and whether an app may only read or also edit/);
  assert.match(open,/uvx kicad-mcp-pro --transport streamable-http --host 127\.0\.0\.1 --port 3334/);
  assert.match(open,/http:\/\/127\.0\.0\.1:3334\/mcp/);
  assert.doesNotMatch(open,/Online|Connected|quota|pricing/);
  assert.match(pending,/Sign-in is not available yet/);
  assert.doesNotMatch(pending,/href="\/sign-in"/);
  const schema=/<script type="application\/ld\+json">([^<]+)<\/script>/.exec(open)?.[1]??"";
  assert.equal((JSON.parse(schema) as Record<string,unknown>)["@type"],"SoftwareApplication");
});

test("approving an app names it, says where it returns to and keeps raw permissions available",()=>{
  const approve=(extra:Record<string,unknown>)=>renderConsentPage({kind:"approve",clientName:"Claude",
    scopes:["openid","projects:read"],query:"sig",csrf:"token",...extra} as Parameters<typeof renderConsentPage>[0]);
  const html=approve({returnTo:"https://claude.ai"});
  assert.match(html,/<h1>Connect Claude\?<\/h1>/);
  assert.match(html,/you return to <strong>claude\.ai<\/strong>/);
  assert.match(html,/<code>projects:read<\/code>/);
  assert.match(html,/name="csrf" value="token"/);
  const deny=html.indexOf('value="deny"'),allow=html.indexOf('value="approve"');
  assert.ok(deny>0&&allow>deny,"deny comes first");
  assert.match(html,/href="\/connections"/);
  for(const returnTo of ["javascript:alert(1)","not a url","",undefined]){
    const page=approve({returnTo});
    assert.doesNotMatch(page,/you return to/);
    assert.doesNotMatch(page,/javascript:/);
  }
  assert.equal(approve({returnTo:"https://evil.example/"+attack}).includes(attack),false);
});

test("write permission stands out, and unknown permission names never resolve to object properties",()=>{
  const consent=renderConsentPage({kind:"approve",clientName:"Claude",scopes:["projects:write","constructor","__proto__"],query:"q",csrf:"c"});
  assert.match(consent,/consent-perm elevated/);
  assert.equal((consent.match(/Additional permission/g)??[]).length,2);
  const apps=renderConnectionsPage([{...app,scopes:["constructor","__proto__","toString"]}]);
  for(const name of ["constructor","__proto__","toString"])assert.ok(apps.includes('title="'+name+'">'+name+"</li>"),name);
});

test("settings show the account, sign-in methods, appearance, sign-out and where permissions live",()=>{
  const html=renderSettings({identity:"owner@example.test",providers:["google","github"],linked:["google"],deletion:"available",remoteEditing:true});
  assert.match(html,/Signed in as <strong>owner@example\.test<\/strong>/);
  assert.match(html,/action="\/auth\/link\/github"/);
  assert.doesNotMatch(html,/action="\/auth\/link\/google"/);
  assert.match(html,/action="\/sign-out" method="post"/);
  assert.match(html,/action="\/appearance"/);
  assert.match(html,/only when you set it to Edit under Projects/);
  assert.match(html,/href="\/account\/delete"/);
  assert.match(renderSettings(),/Editing is not enabled on this server/);
  assert.doesNotMatch(renderSettings({deletion:"protected"}),/href="\/account\/delete"/);
});

test("the style sheet is first-party and keeps its accessibility rules",()=>{
  assert.doesNotMatch(uiCss,/@import|url\((?!\/assets\/)/i);
  for(const rule of [":focus-visible","prefers-reduced-motion","forced-colors:active","@media(max-width:860px)","@media(max-width:600px)"])
    assert.ok(uiCss.includes(rule),rule);
});

/** WCAG 2.2 relative luminance. */
function luminance(hex:string):number{
  const [r,g,b]=[1,3,5].map(at=>Number.parseInt(hex.slice(at,at+2),16)/255)
    .map(value=>value<=0.04045?value/12.92:((value+0.055)/1.055)**2.4);
  return 0.2126*r+0.7152*g+0.0722*b;
}
function contrast(a:string,b:string):number{
  const [low,high]=[luminance(a),luminance(b)].sort((x,y)=>x-y);
  return (high+0.05)/(low+0.05);
}
test("text and controls have enough contrast in both appearances",()=>{
  const token=(name:string):readonly [string,string]=>{
    const match=new RegExp("--"+name+":light-dark\\((#[0-9a-f]{6}),(#[0-9a-f]{6})\\)").exec(uiCss);
    assert.ok(match,name);
    return [match[1],match[2]];
  };
  for(const mode of [0,1] as const){
    const check=(front:string,back:string,least:number)=>{
      const value=contrast(token(front)[mode],token(back)[mode]);
      assert.ok(value>=least,`${front} on ${back} (${mode?"dark":"light"}): ${value.toFixed(2)}`);
    };
    for(const back of ["bg","surface","raised"])for(const front of ["text","muted","accent"])check(front,back,4.5);
    for(const front of ["good","warn","bad"])check(front,"surface",4.5);
    check("text","accent-soft",4.5);
    check("on-accent","accent-fill",4.5);
    check("control","surface",3);
    check("control","bg",3);
  }
});
