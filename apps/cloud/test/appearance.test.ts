import assert from "node:assert/strict";
import {test} from "node:test";
import {renderLanding,renderSignIn,renderSettings} from "../src/browser-ui.js";
import {renderConsentPage} from "../src/consent-ui.js";
import {appearanceContext,readAppearance,appearanceCookie} from "../src/appearance.js";
import {uiCss} from "../src/ui-styles.js";

test("dark default, explicit light and opt-in system use the shared palette",()=>{
  assert.match(renderLanding(true),/data-theme="dark"/);
  assert.match(uiCss,/:root\[data-theme="light"\]/);
  assert.match(uiCss,/@media\(prefers-color-scheme:light\)\{\s*:root\[data-theme="system"\]/);
  for(const mode of ["dark","light","system"] as const){
    appearanceContext.run(mode,()=>{
      const html=renderLanding(true);
      assert.match(html,new RegExp('data-theme="'+mode+'"'));
      assert.match(html,/aria-label="Appearance"/);
      assert.match(html,new RegExp('<button(?=[^>]*name="theme")(?=[^>]*value="'+mode+'")(?=[^>]*aria-pressed="true")[^>]*>'));
      assert.match(renderSettings(),/name="return_to" value="\/settings"/);
      assert.match(renderSignIn(""),new RegExp('data-theme="'+mode+'"'));
      const consent=renderConsentPage({kind:"notice",message:"Try again"});
      assert.match(consent,new RegExp('data-theme="'+mode+'"'));
      assert.doesNotMatch(consent,/<script/i);
      assert.doesNotMatch(consent,/action="\/appearance"/);
    });
  }
});
test("preference is isolated to its request and HTTPS cookie never changes auth",async()=>{
  const result=await Promise.all([
    appearanceContext.run("light",async()=>{await Promise.resolve();return renderLanding(true)}),
    appearanceContext.run("system",async()=>{await Promise.resolve();return renderLanding(true)})
  ]);
  assert.match(result[0],/data-theme="light"/);
  assert.match(result[1],/data-theme="system"/);
  assert.match(renderLanding(true),/data-theme="dark"/);
  assert.equal(readAppearance(undefined),"dark");
  assert.equal(readAppearance("session=x; kicad-appearance=light"),"light");
  assert.equal(readAppearance("kicad-appearance=light; kicad-appearance=dark"),"dark");
  assert.equal(readAppearance("kicad-appearance=evil"),"dark");
  assert.match(appearanceCookie("dark","https://cloud.example"),/; Secure$/);
  assert.doesNotMatch(appearanceCookie("dark","http://localhost"),/Secure/);
});
