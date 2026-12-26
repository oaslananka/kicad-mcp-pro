import {renderPage} from "./ui-shell.js";
import {Icon} from "./ui-icons.js";
function renderResult(result:"approved"|"denied"):string {
  if(result==="approved")return renderPage({title:"Computer connected",kind:"notice",
    refresh:"/projects",refreshSeconds:4,
    children:<section className="card consent-card consent-notice">
      <div className="notice-icon good"><Icon name="check" size={22}/></div>
      <p>It comes online in a few seconds. Next, add your KiCad project.</p>
      <a className="button primary" href="/projects">Continue</a>
    </section>});
  return renderPage({title:"Nothing was connected",kind:"notice",
    children:<section className="card consent-card consent-notice">
      <p>You refused the request. If that was a mistake, start again from the KiCad MCP Pro app.</p>
      <a className="button secondary" href="/projects">Open Projects</a>
    </section>});
}
export function renderPairingReviewPage(csrf:string,notice?:string,result?:"approved"|"denied"):string {
  if(result)return renderResult(result);
  return renderPage({title:"Connect this computer",kind:"consent",
    children:<section className="card consent-card" aria-label="Connect a computer">
      {notice?<output className="output-notice">{notice}</output>:null}
      <p id="pairing-start">Start KiCad MCP Pro on the computer you want to connect. It opens this page again with a code.</p>
      <p id="pairing-invalid" role="alert" hidden={true}>This link is incomplete or no longer valid. Start again from the KiCad MCP Pro app.</p>
      <div id="pairing-ready" hidden={true}>
        <p>Does the app on your computer show the same code?</p>
        <p><strong id="pairing-code" className="pairing-code"/></p>
      </div>
      <form action="/devices/pairing/review" method="post">
        <details id="pairing-manual" className="disclosure">
          <summary>Enter the details by hand</summary>
          <label htmlFor="pairing-id-input">Request ID</label>
          <input id="pairing-id-input" name="challenge_id" required={true} maxLength={36} autoComplete="off"/>
          <label htmlFor="pairing-code-input">12-character code</label>
          <input id="pairing-code-input" name="user_code" required={true} minLength={12} maxLength={20} autoComplete="off"/>
        </details>
        <input type="hidden" name="csrf" value={csrf}/>
        <div className="form-actions" id="pairing-actions">
          <button className="button secondary" name="decision" value="deny" type="submit">Deny</button>
          <button className="button primary" name="decision" value="approve" type="submit">The codes match, connect</button>
        </div>
      </form>
      <p className="consent-return"><Icon name="lock" size={15}/> <span>Continue only if you started this on your own computer.
        Connecting a computer does not share any project.</span></p>
      <script defer={true} src="/assets/pairing-review.js"></script>
    </section>});
}
