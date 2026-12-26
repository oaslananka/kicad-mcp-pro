import assert from "node:assert/strict";
import {test} from "node:test";
import {renderSignIn,renderSettings} from "../src/browser-ui.js";
import {renderLanding} from "../src/landing-ui.js";
import {renderConsentPage} from "../src/consent-ui.js";
import {appearanceContext,readAppearance,appearanceCookie} from "../src/appearance.js";
import {uiCss} from "../src/ui-styles.js";

test("the computer decides until a person chooses dark or light",()=>{
  assert.match(renderLanding(true),/data-theme="system"/);
  assert.match(uiCss,/:root\{\s*color-scheme:light dark/);
  for(const mode of ["light","dark"])assert.ok(uiCss.includes('[data-theme="'+mode+'"]{color-scheme:'+mode+"}"));
  for(const mode of ["dark","light","system"] as const){
    appearanceContext.run(mode,()=>{
      const html=renderLanding(true);
      assert.ok(html.includes('data-theme="'+mode+'"'));
      const settings=renderSettings();
      assert.match(settings,/aria-label="Appearance"/);
      assert.ok([...settings.matchAll(/<button\b[^>]*>/g)].some(([button])=>
        button.includes('name="theme"')&&
        button.includes('value="'+mode+'"')&&
        button.includes('aria-pressed="true"')));
      assert.match(settings,/name="return_to" value="\/settings"/);
      assert.ok(renderSignIn("").includes('data-theme="'+mode+'"'));
      const consent=renderConsentPage({kind:"notice",message:"Try again"});
      assert.ok(consent.includes('data-theme="'+mode+'"'));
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
  assert.match(renderLanding(true),/data-theme="system"/);
  assert.equal(readAppearance(undefined),"system");
  assert.equal(readAppearance("session=x; kicad-appearance=light"),"light");
  assert.equal(readAppearance("kicad-appearance=light; kicad-appearance=dark"),"system");
  assert.equal(readAppearance("kicad-appearance=evil"),"system");
  assert.match(appearanceCookie("dark","https://cloud.example"),/; Secure$/);
  assert.doesNotMatch(appearanceCookie("dark","http://localhost"),/Secure/);
});
