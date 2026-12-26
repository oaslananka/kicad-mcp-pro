import assert from "node:assert/strict";

export function assertLandingStructuredData(page,origin){
  assert.equal((page.match(/<script\b/gi)??[]).length,1,
    "Public landing permits only its inert structured data");
  const metadata=/<script type="application\/ld\+json">([\s\S]*?)<\/script>/i.exec(page);
  assert.ok(metadata,"Landing structured data must be inert JSON-LD without extra attributes");
  const schema=JSON.parse(metadata[1]);
  assert.equal(schema["@context"],"https://schema.org");
  assert.equal(schema["@type"],"SoftwareApplication");
  assert.equal(schema.url,origin+"/");
}

// A failed check here rolls a deployment back. Tests run the same checks
// against the current pages, so a redesign cannot break the next deployment.
export function assertLandingPage(page,origin){
  assert.match(page,/KiCad MCP Cloud/);
  assert.match(page,/href="\/sign-in"/,
    "Public overview must link to the enabled sign-in route");
  assertLandingStructuredData(page,origin);
  assert.doesNotMatch(page,/Account access pending/,
    "Public overview must not claim sign-in is disabled");
}
export function assertStylesheet(css){
  assert.match(css,/\.hero\b/,"The stylesheet must style the public overview");
}
export function assertSignInPage(page,googleExpected){
  assert.match(page,/Continue with GitHub/,
    "First login must offer configured GitHub OAuth");
  if(googleExpected)
    assert.match(page,/Continue with Google/,"Configured Google OAuth must be shown");
  else
    assert.doesNotMatch(page,/Continue with Google/,
      "Unconfigured Google OAuth must not be shown");
}
