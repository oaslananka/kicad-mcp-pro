import type {PublicKeyCredentialRequestOptionsJSON} from "@simplewebauthn/server";
import type {OwnerReadApprovalIntent} from "./owner-read-webauthn-issuer.js";

/** Static, isolated issuer-facing review document; NOT a production route. */
export type OwnerReadReview={
  intent:OwnerReadApprovalIntent;
  options:PublicKeyCredentialRequestOptionsJSON;
};
function escapeHtml(s:string):string{
  return s.replace(/[&<>"']/g,c=>({
    "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
  })[c]??c);
}
function literalJson(x:unknown):string{
  return JSON.stringify(x).replace(/[<>&\u2028\u2029]/g,c=>
    "\\u"+c.charCodeAt(0).toString(16).padStart(4,"0"));
}
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

/**
 * Untrusted HTML must never be rendered by the caller. Require the same
 * verified-session owner context as the independent issuer. No user-controlled
 * title, URL, or script is executed. A registration or OAuth login alone is
 * not proof of user-verified approval for this specific request.
 */
export function renderOwnerReadReview(
  review:OwnerReadReview,authenticatedOwner:string,authorityOrigin:string,
  csrf:string
):string{
  const {intent,options}=review;
  const origin=new URL(intent.origin);
  const authority=new URL(authorityOrigin);
  if(!/^[A-Za-z0-9_-]{43}$/.test(csrf))throw Error("Owner review requires session CSRF");
  if(!authenticatedOwner||authenticatedOwner!==intent.ownerSub||
     !UUID.test(intent.requestId)||!UUID.test(intent.deviceId)||
     !UUID.test(intent.projectId)||
     origin.protocol!=="https:"||origin.origin!==intent.origin||
     authority.protocol!=="https:"||authority.origin!==authorityOrigin||
     options.rpId!==authority.hostname||
     options.userVerification!=="required"||
     !/^[A-Za-z0-9_-]{43}$/.test(options.challenge)||
     !Number.isSafeInteger(intent.expiresAtUnixMs)||
     intent.expiresAtUnixMs<=Date.now()||
     intent.expiresAtUnixMs-Date.now()>30_000||
     typeof intent.clientId!=="string"||!intent.clientId||
     intent.clientId.length>1024)throw Error("Invalid owner review scope");
  const data=literalJson({
    requestId:intent.requestId,challenge:options.challenge,
    publicKey:options,origin:authorityOrigin,
    expiresAtUnixMs:intent.expiresAtUnixMs,csrf
  });
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>Approve a KiCad project summary</title>
<style>
:root{color-scheme:dark light;--bg:#0b1117;--surface:#111923;--surface-elev:#182330;--line:#243242;--line-strong:#3b4f66;--text:#f0f6fc;--muted:#8498ad;--accent:#18b8d8;--accent-hover:#3ccce8;--on-accent:#061520;font-family:'IBM Plex Sans',ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}
@media(prefers-color-scheme:light){:root{--bg:#f6f8fa;--surface:#ffffff;--surface-elev:#eef2f6;--line:#d8e1eb;--line-strong:#6e8196;--text:#0f1722;--muted:#526477;--accent:#0369a1;--accent-hover:#075985;--on-accent:#ffffff}}
body{margin:0;background:var(--bg);color:var(--text);padding:24px}
main{max-width:620px;margin:5vh auto;background:var(--surface);padding:32px;border:1px solid var(--line);border-radius:14px}
h1{font-size:1.75rem;margin:12px 0;letter-spacing:-0.03em;font-weight:700}.hint{color:var(--muted);line-height:1.6}
dl{display:grid;grid-template-columns:128px 1fr;gap:12px;line-height:1.4;margin:20px 0}
dt{color:var(--muted);font-weight:600}dd{margin:0;overflow-wrap:anywhere;font-family:'JetBrains Mono','Cascadia Code',ui-monospace,monospace;font-size:0.9em;font-variant-numeric:tabular-nums}
button{font:inherit;border:1px solid transparent;border-radius:8px;min-height:44px;padding:10px 20px;cursor:pointer;font-size:13px;transition:background .15s,border-color .15s}
button:disabled{cursor:not-allowed;opacity:.5}
button:focus-visible{outline:2px solid var(--accent);outline-offset:2px;box-shadow:0 0 0 2px var(--bg),0 0 0 4px var(--accent)}
#approve{background:var(--accent);color:var(--on-accent);font-weight:700}
#approve:hover:not(:disabled){background:var(--accent-hover)}
#deny{background:var(--surface-elev);color:var(--text);border-color:var(--line-strong)}
#deny:hover:not(:disabled){border-color:var(--accent)}
.actions{display:flex;gap:12px;margin-top:25px;flex-wrap:wrap}
#status{margin-top:18px;min-height:1.5em;font-size:13px;color:var(--muted)}
@media(max-width:520px){dl{grid-template-columns:1fr;gap:6px}main{padding:20px}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{transition:none!important;animation:none!important}}
</style></head><body><main>
<p class="hint">KiCad Cloud · Owner approval</p>
<h1>Approve one project summary?</h1>
<p class="hint">You are granting a single metadata-only read. No board contents,
file paths, DRC, ERC or write operations are authorized. This approval
expires within 30 seconds.</p>
<dl>
<dt>Owner</dt><dd id="owner">${escapeHtml(intent.ownerSub)}</dd>
<dt>OAuth client</dt><dd id="client">${escapeHtml(intent.clientId)}</dd>
<dt>Device</dt><dd id="device">${escapeHtml(intent.deviceId)}</dd>
<dt>Project</dt><dd id="project">${escapeHtml(intent.projectId)}</dd>
<dt>Operation</dt><dd id="operation">project_summary (presence flags only)</dd>
<dt>Cloud source</dt><dd id="origin">${escapeHtml(intent.origin)}</dd>
<dt>Approval service</dt><dd id="authority">${escapeHtml(authorityOrigin)}</dd>
<dt>Expires</dt><dd id="expires">${escapeHtml(new Date(intent.expiresAtUnixMs).toISOString())}</dd>
</dl>
<p class="hint">Approve only a request you initiated. Your passkey must verify
you by PIN, fingerprint, or equivalent user verification.</p>
<div class="actions"><button id="approve" type="button">Verify passkey &amp; approve</button>
<button id="deny" type="button">Deny</button></div>
<p id="status" role="status" aria-live="polite">Not approved.</p>
<script id="request-data" type="application/json">${data}</script>
<script defer src="/owner-read/review.js"></script>
</main></body></html>`;
}

export const ownerReadReviewHeaders={
  "Content-Type":"text/html; charset=utf-8",
  "Cache-Control":"no-store",
  "Referrer-Policy":"no-referrer",
  "X-Content-Type-Options":"nosniff",
  "Content-Security-Policy":
    "default-src 'none'; script-src 'self'; style-src 'unsafe-inline';"+
    " base-uri 'none'; frame-ancestors 'none'; form-action 'none'; connect-src 'self'"
} as const;
