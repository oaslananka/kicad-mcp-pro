import {renderPage} from "./ui-shell.js";
import type {OwnerAdminOverview,OwnerAdminUser} from "./owner-admin.js";

function stamp(value:string|null|undefined):string{
  return value?value.slice(0,16).replace("T"," ")+" UTC":"Never";
}

export function renderAdminPage(input:{
  userEmail?:string;
  query:string;
  overview:OwnerAdminOverview;
  users:OwnerAdminUser[];
}):string{
  return renderPage({
    title:"Admin",
    kind:"admin",
    eyebrow:"Service owner",
    summary:"Registered Cloud accounts for this deployment. Tokens, device keys and project files are not shown.",
    userEmail:input.userEmail,
    adminNav:true,
    children:(
      <div className="page-stack">
        <section className="card detail-card" aria-label="Owner access">
          <h2>Visible only to the service owner</h2>
          <p>This page lists account metadata for the operator of this Cloud. Other signed-in users cannot open it, and the Admin link is omitted from their workspace.</p>
        </section>
        <section className="overview-tiles" aria-label="Service totals">
          <article className="overview-tile"><span>Accounts</span><strong>{input.overview.users}</strong></article>
          <article className="overview-tile"><span>Verified</span><strong>{input.overview.verifiedUsers}</strong></article>
          <article className="overview-tile"><span>Active sessions</span><strong>{input.overview.sessions}</strong></article>
        </section>
        <section className="card detail-card" aria-label="Registered accounts">
          <h2>Registered accounts</h2>
          <form method="get" action="/admin">
            <label>Search<input type="search" name="q" defaultValue={input.query} maxLength={120} placeholder="Search by email or name"/></label>
            <button className="button secondary" type="submit">Search</button>
          </form>
          {input.users.length===0?<p>No registered accounts match this search.</p>:
            <table>
              <thead><tr><th>Name</th><th>Email</th><th>Verified</th><th>Last sign-in</th><th>Created</th></tr></thead>
              <tbody>
                {input.users.map(user=><tr key={user.id}>
                  <td>{user.name}</td>
                  <td>{user.email}</td>
                  <td>{user.emailVerified?"Yes":"No"}</td>
                  <td>{stamp(user.lastSignIn)}</td>
                  <td>{stamp(user.createdAt)}</td>
                </tr>)}
              </tbody>
            </table>}
        </section>
      </div>
    )
  });
}
