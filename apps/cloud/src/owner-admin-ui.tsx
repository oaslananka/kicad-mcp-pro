import type {ReactNode} from "react";
import {renderPage} from "./ui-shell.js";
import type {OwnerAdminDetail,OwnerAdminOverview,OwnerAdminUser,OwnerAdminUserPage} from "./owner-admin.js";

export const ADMIN_PAGE_SIZE=25;

const dateTime=new Intl.DateTimeFormat("en-GB",{
  day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit",hourCycle:"h23",timeZone:"UTC"
});
const dateOnly=new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});

function format(formatter:Intl.DateTimeFormat,value:string|null,suffix=""):string{
  if(!value)return "Never";
  const date=new Date(value);
  return Number.isNaN(date.getTime())?"Unknown":formatter.format(date)+suffix;
}
const stamp=(value:string|null)=>format(dateTime,value," UTC");
const day=(value:string|null)=>format(dateOnly,value);
const count=(value:number)=>new Intl.NumberFormat("en-US").format(value);
const capitalized=(value:string)=>value.slice(0,1).toUpperCase()+value.slice(1);

const PROVIDER_NAMES:ReadonlyMap<string,string>=new Map([["google","Google"],["github","GitHub"]]);
function providerNames(providers:readonly string[]):string{
  return providers.map(provider=>PROVIDER_NAMES.get(provider)??provider).join(", ")||"None";
}

function Badges({user,owner}:Readonly<{user:OwnerAdminUser;owner:boolean}>){
  return <span className="admin-badges">
    {owner?<span className="status-pill neutral">Owner</span>:null}
    {user.blocked?<span className="status-pill danger">Blocked</span>
      :<span className="status-pill ready">Active</span>}
    {user.emailVerified?null:<span className="status-pill pending">Unverified</span>}
  </span>;
}

function Stat({label,value,note}:Readonly<{label:string;value:number;note:string}>){
  return <article className="admin-stat"><span>{label}</span><strong>{count(value)}</strong><small>{note}</small></article>;
}

export type AdminListInput={
  userEmail?:string;
  query:string;
  page:number;
  overview:OwnerAdminOverview;
  accounts:OwnerAdminUserPage;
  isOwner:(email:string)=>boolean;
  notice?:string;
};

function pageHref(query:string,page:number):string{
  const params=new URLSearchParams();
  if(query)params.set("q",query);
  if(page>1)params.set("page",String(page));
  const search=params.toString();
  return search?"/admin?"+search:"/admin";
}

function Pager({query,page,shown,total}:Readonly<{query:string;page:number;shown:number;total:number}>){
  const first=shown?(page-1)*ADMIN_PAGE_SIZE+1:0;
  const last=shown?first+shown-1:0;
  return <nav className="admin-pager" aria-label="Account pages">
    <span>{first}–{last} of {count(total)}</span>
    <span>
      {page>1?<a className="button secondary" href={pageHref(query,page-1)}>Previous</a>:null}
      {page*ADMIN_PAGE_SIZE<total?<a className="button secondary" href={pageHref(query,page+1)}>Next</a>:null}
    </span>
  </nav>;
}

export function renderAdminPage(input:AdminListInput):string{
  const {overview,accounts}=input;
  return renderPage({
    title:"Admin",
    kind:"admin",
    summary:"Accounts on this deployment. Only service owners can open this page. Tokens, device keys and project files are never shown.",
    userEmail:input.userEmail,
    adminNav:true,
    children:(
      <div className="stack">
        {input.notice?<output className="admin-notice">{input.notice}</output>:null}
        <section className="admin-stats" aria-label="Service totals">
          <Stat label="Accounts" value={overview.users}
            note={count(overview.verifiedUsers)+" verified · "+count(overview.blockedUsers)+" blocked"}/>
          <Stat label="Active sessions" value={overview.sessions} note="Signed-in browsers"/>
          <Stat label="Enrolled devices" value={overview.devices} note="Enabled and not revoked"/>
          <Stat label="Tool calls · 7 days" value={overview.toolCalls7d} note={count(overview.toolCalls)+" all time"}/>
        </section>
        <section className="card" aria-label="Registered accounts">
          <div className="admin-card-head">
            <h2>Registered accounts</h2>
            <form className="admin-search" method="get" action="/admin">
              <input type="search" name="q" defaultValue={input.query} maxLength={120}
                placeholder="Search by email or name" aria-label="Search accounts"/>
              <button className="button secondary" type="submit">Search</button>
            </form>
          </div>
          {accounts.users.length===0?<p className="admin-empty">No registered accounts match this search.</p>:
            <table className="admin-table">
              <thead><tr><th>Account</th><th>Status</th><th className="num">Devices</th>
                <th className="num">Tool calls</th><th>Last sign-in</th><th>Joined</th></tr></thead>
              <tbody>
                {accounts.users.map(user=><tr key={user.id}>
                  <td className="admin-account"><a href={"/admin/account?id="+encodeURIComponent(user.id)}>
                    <strong>{user.name||user.email}</strong><small>{user.email}</small></a></td>
                  <td data-label="Status"><Badges user={user} owner={input.isOwner(user.email)}/></td>
                  <td data-label="Devices" className="num">{count(user.devices)}</td>
                  <td data-label="Tool calls" className="num">{count(user.toolCalls)}</td>
                  <td data-label="Last sign-in" className="when">{stamp(user.lastSignIn)}</td>
                  <td data-label="Joined" className="when">{day(user.createdAt)}</td>
                </tr>)}
              </tbody>
            </table>}
          <Pager query={input.query} page={input.page} shown={accounts.users.length} total={accounts.total}/>
        </section>
      </div>
    )
  });
}

function ConfirmField({email}:Readonly<{email:string}>){
  return <label className="admin-confirm"><span>Type <code>{email}</code> to confirm</span>
    <input type="text" name="confirm" required={true} autoComplete="off" autoCapitalize="none" spellCheck={false}/>
  </label>;
}

function ActionForm({action,id,label,danger=false,children}:Readonly<{
  action:"block"|"unblock"|"delete";id:string;label:string;danger?:boolean;children?:ReactNode}>){
  return <form className="admin-action" method="post" action={"/admin/account/"+action}>
    <input type="hidden" name="id" value={id}/>
    {children}
    <button className={danger?"button danger":"button secondary"} type="submit">{label}</button>
  </form>;
}

function AccountActions({account,owner}:Readonly<{account:OwnerAdminDetail;owner:boolean}>){
  if(owner)return <section className="card" aria-label="Account actions">
    <h2>Account actions</h2>
    <p>This is a service owner account. It cannot be blocked or deleted.</p>
  </section>;
  return <section className="card danger-zone" aria-label="Account actions">
    <h2>Account actions</h2>
    {account.blocked?<div className="admin-action-block">
      <h3>Unblock account</h3>
      <p>Lets this person sign in again. Revoked devices, AI connections and project access stay revoked:
         they have to pair and grant again.</p>
      <ActionForm action="unblock" id={account.id} label="Unblock account"/>
    </div>:<div className="admin-action-block">
      <h3>Block account</h3>
      <p>Stops sign-in and ends every session and token immediately. Paired devices, AI connections and
         project grants are revoked and are not restored by unblocking.</p>
      <ActionForm action="block" id={account.id} label="Block account" danger={true}>
        <ConfirmField email={account.email}/>
      </ActionForm>
    </div>}
    <div className="admin-action-block">
      <h3>Delete account and data</h3>
      <p>Permanently removes this account, its devices, projects, AI connections and activity. This cannot
         be undone, and the person can register again. Block instead to keep them out.</p>
      <ActionForm action="delete" id={account.id} label="Delete permanently" danger={true}>
        <ConfirmField email={account.email}/>
      </ActionForm>
    </div>
  </section>;
}

function DeviceTable({devices}:Readonly<{devices:OwnerAdminDetail["deviceList"]}>){
  if(devices.length===0)return <p className="admin-empty">No paired devices.</p>;
  return <table className="admin-table">
    <thead><tr><th>Device</th><th>Status</th><th>Last seen</th><th>Added</th></tr></thead>
    <tbody>{devices.map((device,index)=><tr key={device.alias+index}>
      <td className="admin-account"><strong>{device.alias}</strong></td>
      <td data-label="Status">
        <span className={"status-pill "+(device.state==="enabled"?"ready":"neutral")}>{capitalized(device.state)}</span>
      </td>
      <td data-label="Last seen">{stamp(device.lastSeenAt)}</td>
      <td data-label="Added">{day(device.createdAt)}</td>
    </tr>)}</tbody>
  </table>;
}

function AppTable({apps}:Readonly<{apps:OwnerAdminDetail["appList"]}>){
  if(apps.length===0)return <p className="admin-empty">No authorized AI apps.</p>;
  return <table className="admin-table">
    <thead><tr><th>App</th><th>Allowed to request</th><th>Connected</th></tr></thead>
    <tbody>{apps.map(app=><tr key={app.clientId}>
      <td className="admin-account"><strong>{app.name}</strong></td>
      <td data-label="Allowed to request">{app.canWrite?"Read and edit":"Read only"}</td>
      <td data-label="Connected">{stamp(app.connectedAt)}</td>
    </tr>)}</tbody>
  </table>;
}

export type AdminDetailInput={
  userEmail?:string;
  account:OwnerAdminDetail;
  owner:boolean;
  notice?:string;
  error?:string;
};

export function renderAdminAccountPage({userEmail,account,owner,notice,error}:AdminDetailInput):string{
  const facts:ReadonlyArray<readonly [string,string]>=[
    ["Sign-in method",providerNames(account.providers)],
    ["Joined",stamp(account.createdAt)],
    ["Last sign-in",stamp(account.lastSignIn)],
    ["Projects",count(account.projects)],
    ["Connected AI apps",count(account.appList.length)],
    ["Tool calls · 30 days",count(account.toolCalls30d)],
    ["Tool calls · all time",count(account.toolCalls)],
    ["Last tool call",stamp(account.lastToolCall)]
  ];
  return renderPage({
    title:"Account details",
    kind:"admin",
    summary:"Account metadata only. Tokens, device keys, project files and tool contents are never shown.",
    userEmail,
    adminNav:true,
    children:(
      <div className="stack">
        <a className="text-link admin-back" href="/admin">← All accounts</a>
        {notice?<output className="admin-notice">{notice}</output>:null}
        {error?<p className="admin-notice error" role="alert">{error}</p>:null}
        <section className="card" aria-label="Account">
          <div className="admin-card-head">
            <div className="admin-identity"><h2>{account.name||account.email}</h2><p>{account.email}</p></div>
            <Badges user={account} owner={owner}/>
          </div>
          <dl className="admin-facts">
            {facts.map(([term,value])=><div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}
          </dl>
        </section>
        <section className="card" aria-label="Devices">
          <h2>Devices</h2>
          <DeviceTable devices={account.deviceList}/>
        </section>
        <section className="card" aria-label="AI apps">
          <h2>Connected AI apps</h2>
          <AppTable apps={account.appList}/>
        </section>
        <AccountActions account={account} owner={owner}/>
      </div>
    )
  });
}

export function renderAccountDeletionPage(input:{email:string;owner:boolean;renewing?:boolean;error?:string}):string{
  return renderPage({
    title:"Delete account",
    kind:"settings",
    summary:"Remove your Cloud account and the data stored with it.",
    userEmail:input.email,
    children:(
      <div className="stack">
        <a className="text-link admin-back" href="/settings">← Settings</a>
        {input.error?<p className="admin-notice error" role="alert">{input.error}</p>:null}
        {input.owner?<section className="card" aria-label="Owner account">
          <h2>Service owner account</h2>
          <p>This account runs the deployment, so it cannot be deleted here.</p>
        </section>:null}
        {input.renewing?<section className="card" aria-label="Active plan">
          <h2>Cancel your plan first</h2>
          <p>Your plan still renews. Cancel it under Manage billing in Settings, so that you are not charged again.
            Then come back here; you do not have to wait until the plan ends.</p>
          <a className="button secondary" href="/settings#plan">Open Settings</a>
        </section>:null}
        {input.owner||input.renewing?null:<section className="card danger-zone" aria-label="Delete account">
          <h2>This cannot be undone</h2>
          <ul>
            <li>You are signed out everywhere and every AI app loses access.</li>
            <li>Paired devices, project registrations, permissions and activity history are removed.</li>
            <li>KiCad projects and files on your computer are not touched.</li>
          </ul>
          <form className="admin-action" method="post" action="/account/delete">
            <ConfirmField email={input.email}/>
            <button className="button danger" type="submit">Delete my account</button>
          </form>
        </section>}
      </div>
    )
  });
}

export function renderAccountDeletedPage():string{
  return renderPage({
    title:"Account deleted",
    kind:"notice",
    children:<section className="card">
      <h2>Your account is gone</h2>
      <p>Your account and its Cloud data were removed. Files on your computer are unchanged.</p>
      <a href="/" className="text-link">Return to the home page</a>
    </section>
  });
}
