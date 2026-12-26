import {Icon} from "./ui-icons.js";
import {adminNavContext} from "./appearance.js";
import {AppearancePicker,docsUrl,renderPage,sourceUrl} from "./ui-shell.js";

import type {PlanView} from "./billing-browser.js";
import {nextMonth} from "./request-limit.js";

type Provider="google"|"github";
const providerNames:Readonly<Record<Provider,string>>={google:"Google",github:"GitHub"};

function ProviderLogo({provider}:Readonly<{provider:Provider}>){
  if(provider==="github")return <Icon name="github" size={19}/>;
  return <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.51h6.47a5.53 5.53 0 0 1-2.4 3.63v3h3.88c2.27-2.09 3.54-5.17 3.54-8.87Z"/><path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.94-2.91l-3.88-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.72-4.95H1.28v3.1A12 12 0 0 0 12 24Z"/><path fill="#FBBC05" d="M5.28 14.29a7.2 7.2 0 0 1 0-4.58v-3.1H1.28a12 12 0 0 0 0 10.78l4-3.1Z"/><path fill="#EA4335" d="M12 4.76c1.76 0 3.34.61 4.58 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.28 6.61l4 3.1C6.23 6.87 8.88 4.76 12 4.76Z"/></svg>;
}
function SignIn({query,providers,pairing,reviewLink}:Readonly<{query:string;providers:ReadonlyArray<Provider>;pairing:boolean;reviewLink?:string}>){
  return <section className="card auth-card" aria-label="Sign in">
    {providers.map(provider=><form key={provider} action={"/auth/start/"+provider} method="post">
      <input type="hidden" name="oauth_query" value={query}/>
      <button className="button provider" type="submit"><ProviderLogo provider={provider}/> Continue with {providerNames[provider]}</button>
    </form>)}
    {providers.length>0?<p className="hint">By continuing you confirm that you are 18 or over and agree to
      the <a href="/terms">Terms</a> and the <a href="/privacy">Privacy Policy</a>.</p>
      :<output>Sign-in is not available right now. KiCad MCP Pro on your own computer still works without an account.</output>}
    {reviewLink?<p className="hint"><a href={reviewLink}>Sign in as an app-store reviewer</a></p>:null}
    {pairing?<script defer={true} src="/assets/pairing-login-continuation.js"></script>:null}
  </section>;
}
export function renderSignIn(query:string,providers:ReadonlyArray<Provider>=["google","github"],pairing=false,
  reviewLink?:string):string{
  let summary="New here? The same buttons create your account.";
  if(pairing)summary="Then you confirm the code that your computer shows.";
  else if(query)summary="Then you choose what your AI app can do.";
  return renderPage({title:pairing?"Sign in to connect your computer":"Sign in",kind:"sign-in",summary,
    children:<SignIn query={query} providers={providers} pairing={pairing} reviewLink={reviewLink}/>});
}
/** Shown only while the owner has opened the temporary review sign-in. */
export function renderReviewSignIn(query:string,error?:string):string{
  return renderPage({title:"App-store review sign-in",kind:"sign-in",
    summary:"Only for reviewers who received these details in the review form.",
    children:<section className="card auth-card" aria-label="App-store review sign-in">
      {error?<p className="admin-notice error" role="alert">{error}</p>:null}
      <form className="review-form" action="/sign-in/review" method="post">
        <input type="hidden" name="oauth_query" value={query}/>
        <label><span>User name</span><input type="text" name="email" required={true} maxLength={254}
          autoComplete="username" autoCapitalize="none" spellCheck={false}/></label>
        <label><span>Password</span><input type="password" name="password" required={true} maxLength={256}
          autoComplete="current-password"/></label>
        <button className="button primary" type="submit">Sign in</button>
      </form>
      <p className="hint">Everyone else signs in with Google or GitHub on the <a href={"/sign-in"+(query?"?"+query:"")}>sign-in page</a>.</p>
    </section>});
}

export type SettingsView=Readonly<{identity?:string;deletion?:"available"|"protected";remoteEditing?:boolean;
  providers?:ReadonlyArray<Provider>;linked?:ReadonlyArray<Provider>;sandbox?:boolean;plan?:PlanView}>;
function SignInMethods({providers,linked}:Readonly<{providers:ReadonlyArray<Provider>;linked:ReadonlyArray<Provider>}>){
  return <ul className="setting-list">{providers.map(provider=><li key={provider}>
    <span className="setting-name"><ProviderLogo provider={provider}/> {providerNames[provider]}</span>
    {linked.includes(provider)?<span className="status success">Connected</span>
      :<form action={"/auth/link/"+provider} method="post"><button className="button secondary" type="submit">Connect {providerNames[provider]}</button></form>}
  </li>)}</ul>;
}
const day=new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
const amount=(count:number)=>count.toLocaleString("en-US");
/** Prices and what is on sale live on the payment page, never here. */
function PlanCard({plan,used,confirming}:PlanView){
  const {tier,requestLimit,cancelled,expiresAt,upgradeLimit}=plan;
  const ends=cancelled&&expiresAt&&Number.isFinite(Date.parse(expiresAt))?day.format(new Date(expiresAt)):null;
  return <section className="card" id="plan" aria-labelledby="plan-title"><h2 id="plan-title">Plan</h2>
    {confirming?<output className="output-notice">Your payment is being confirmed. This can take a few seconds.
      {" "}<a className="text-link" href="/settings?billing=returned">Check again</a></output>:null}
    <p><strong>{tier==="pro"?"Pro":"Free"}</strong>, with {amount(used)} of {amount(requestLimit)} requests used this month</p>
    {used>=requestLimit?<p>Your AI apps cannot use KiCad through Cloud until {nextMonth()}. Your projects stay as they are,
      and KiCad MCP Pro used directly on your computer has no limit.</p>:null}
    <p className="hint">A request is one tool that an AI app runs in KiCad on your computer, such as a rule check or an edit.
      Failed requests and looking up your projects do not count. Counting starts again on {nextMonth()}.</p>
    {ends?<p className="hint">Cancelled. It stays active until {ends} and does not renew.</p>:null}
    {upgradeLimit===null?null:<><p className="hint">Pro includes {amount(upgradeLimit)} requests a month. You see the prices before you pay.</p>
      <form action="/billing/checkout" method="post">
        <button className="button primary" type="submit">Upgrade to Pro</button></form></>}
    {tier==="pro"?<form action="/billing/portal" method="post">
      <button className="button secondary" type="submit">Manage billing</button></form>:null}
  </section>;
}
function Settings({identity,deletion,remoteEditing=false,providers=[],linked=[],sandbox=false,plan}:SettingsView){
  return <div className="stack">
    {sandbox?<output className="output-notice">Local development workspace. No real sign-in or remote access is active.</output>:null}
    <section className="card" id="sign-in-methods" aria-labelledby="account-title"><h2 id="account-title">Account</h2>
      {identity?<p>Signed in as <strong>{identity}</strong></p>:null}
      {providers.length?<><p className="hint">Connect both, and you can sign in to this account with either one.</p>
        <SignInMethods providers={providers} linked={linked}/></>:null}
      <form action="/sign-out" method="post"><button className="button secondary" type="submit">Sign out</button></form>
    </section>
    {plan?<PlanCard {...plan}/>:null}
    <section className="card" aria-labelledby="appearance-title"><h2 id="appearance-title">Appearance</h2>
      <AppearancePicker/></section>
    <section className="card" aria-labelledby="editing-title"><h2 id="editing-title">Editing</h2>
      <p>{remoteEditing
        ?"An AI app can edit a project only when you set it to Edit under Projects. The app on your computer has its own switch that stops all edits."
        :"Editing is not enabled on this server. AI apps can only read."}</p>
      <a className="text-link" href="/projects">Open Projects</a></section>
    {adminNavContext.getStore()===true?<section className="card phone-only"><h2>Service</h2>
      <a className="button secondary" href="/admin">Open Admin</a></section>:null}
    {deletion?<section className="card" aria-labelledby="delete-title"><h2 id="delete-title">Delete account</h2>
      {deletion==="available"?<><p>Removes your Cloud account, computers, project list, permissions and activity.
        Files on your computer are not touched.</p>
        <a className="button danger" href="/account/delete">Delete account…</a></>
        :<p>This account runs the service. It cannot be deleted here.</p>}</section>:null}
    <nav className="inline-links" aria-label="Help and policies">
      <a href={docsUrl} target="_blank" rel="noopener noreferrer">Documentation</a>
      <a href="/support">Support</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a>
      <a href={sourceUrl} target="_blank" rel="noopener noreferrer">GitHub</a></nav>
  </div>;
}
export function renderSettings(view:SettingsView={}):string{
  return renderPage({title:"Settings",kind:"settings",userEmail:view.identity,children:<Settings {...view}/>});
}
export function renderNotice(title:string,message:string):string{
  return renderPage({title,kind:"notice",children:<section className="card consent-card consent-notice">
    <p>{message}</p><a href="/" className="button secondary">Go to the home page</a></section>});
}
