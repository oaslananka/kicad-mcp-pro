import assert from "node:assert/strict";
import {test} from "node:test";
import {renderToStaticMarkup} from "react-dom/server";
import {PolicyNotice} from "../src/policy-notice.js";
import {publicAsset} from "../src/public-assets.js";
import {renderPublicPage} from "../src/public-pages.js";
import {renderSignIn,renderSettings} from "../src/browser-ui.js";
import {renderLanding} from "../src/landing-ui.js";
import {uiCss} from "../src/ui-styles.js";

const paths=["/privacy","/terms","/support"] as const;

test("policy pages are finished texts that search engines and directories may read",()=>{
  for(const path of paths){
    const html=renderPublicPage(path)??"";
    assert.match(html,/<meta name="robots" content="index, follow/,path);
    assert.ok(html.includes('<link rel="canonical" href="https://kicad-mcp-pro.oaslananka.dev'+path+'"/>'),path);
    const article=/<article[^>]*>(.*)<\/article>/s.exec(html)?.[1]??"";
    assert.ok(article.length>1000,path);
    // No draft placeholder and no Markdown that the renderer did not understand.
    assert.doesNotMatch(article,/\[|\]|\*\*|`|^\||Draft|@@/m,path);
  }
});

test("each policy is also served as the Markdown it is written in",()=>{
  for(const path of paths){
    const asset=publicAsset(path+".md");
    assert.equal(asset?.contentType,"text/markdown; charset=utf-8",path);
    assert.ok((asset?.body.length??0)>1000,path);
  }
});

test("only the listed paths are policy pages",()=>{
  for(const path of ["/","/privacy/","/constructor","/__proto__","/toString","/legal/privacy.md"])
    assert.equal(renderPublicPage(path),null,path);
});

test("the policies state the decided terms and no unproven promise",()=>{
  const privacy=renderPublicPage("/privacy")??"";
  const terms=renderPublicPage("/terms")??"";
  for(const html of [privacy,terms]){
    assert.match(html,/26 December 2026/);
    assert.match(html,/18 or over/);
  }
  assert.match(terms,/governed by the law of Türkiye/);
  // The live pages load this counter, so the policy must name it.
  assert.match(privacy,/Cloudflare Web Analytics/);
  assert.doesNotMatch(privacy,/no [^.<]*(analytics|tracking)/i);
  assert.doesNotMatch(renderPublicPage("/support")??"",/within \d+ (day|hour)/i);
});

test("the policies name the payment provider and state no price, plan name or limit",()=>{
  const privacy=renderPublicPage("/privacy")??"",terms=renderPublicPage("/terms")??"";
  for(const html of [privacy,terms]){
    assert.match(html,/Polar Software, Inc\./);
    assert.doesNotMatch(html,/[$€]\s?\d|\bPro\b plan|\d+ projects/);
  }
  assert.match(privacy,/href="https:\/\/polar\.sh\/legal\/privacy"/);
  assert.match(terms,/href="https:\/\/polar\.sh\/legal\/checkout-buyer-terms"/);
  assert.match(terms,/renews for the same period/);
  assert.doesNotMatch(terms,/currently free of charge/);
});

test("a changed policy is announced for a limited time, with the date that the policies show",()=>{
  const shown=renderToStaticMarkup(PolicyNotice({now:Date.UTC(2026,11,27)}));
  const date=/changed\s+on (\d+ \w+ \d{4})/.exec(shown)?.[1]??"missing";
  assert.ok((renderPublicPage("/privacy")??"").includes(date),date);
  assert.ok((renderPublicPage("/terms")??"").includes(date),date);
  assert.match(shown,/href="\/terms".*href="\/privacy"/s);
  assert.equal(PolicyNotice({now:Date.UTC(2027,0,26)}),null);
});

test("policies can be reached before and after signing in",()=>{
  for(const html of [renderLanding(true),renderSignIn(""),renderSettings({identity:"owner@example.test"})]){
    assert.match(html,/href="\/privacy"/);
    assert.match(html,/href="\/terms"/);
  }
  assert.match(renderSignIn(""),/18 or over and agree to/);
});

type DeployChecks=Readonly<{
  assertLandingPage:(page:string,origin:string)=>void;
  assertStylesheet:(css:string)=>void;
  assertSignInPage:(page:string,googleExpected:boolean)=>void;
}>;
test("the current pages pass the checks that decide whether a deployment stays",async()=>{
  const checks=await import(new URL("../scripts/production-page-check.mjs",import.meta.url).href) as DeployChecks;
  checks.assertLandingPage(renderLanding(true),"https://kicad-mcp-pro.oaslananka.dev");
  checks.assertStylesheet(uiCss);
  checks.assertSignInPage(renderSignIn(""),true);
  checks.assertSignInPage(renderSignIn("",["github"]),false);
  assert.throws(()=>checks.assertStylesheet(".button{}"));
  assert.throws(()=>checks.assertSignInPage(renderSignIn("",["github"]),true));
});
