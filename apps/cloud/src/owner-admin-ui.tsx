import {renderPage} from "./ui-shell.js";
import type {OwnerAdminOverview,OwnerAdminUser} from "./owner-admin.js";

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
        <section className="overview-tiles" aria-label="Service totals">
          <article className="overview-tile"><span>Accounts</span><strong>{input.overview.users}</strong></article>
          <article className="overview-tile"><span>Verified</span><strong>{input.overview.verifiedUsers}</strong></article>
          <article className="overview-tile"><span>Active sessions</span><strong>{input.overview.sessions}</strong></article>
        </section>
        <section className="card detail-card" aria-label="Registered accounts">
          <h2>Registered accounts</h2>
          <form method="get" action="/admin">
            <label>Search<input type="search" name="q" defaultValue={input.query} maxLength={120}/></label>
            <button className="button secondary" type="submit">Search</button>
          </form>
          {input.users.length===0?<p>No registered accounts match this search.</p>:
            <table>
              <thead><tr><th>Name</th><th>Email</th><th>Verified</th><th>Created</th></tr></thead>
              <tbody>
                {input.users.map(user=><tr key={user.id}>
                  <td>{user.name}</td>
                  <td>{user.email}</td>
                  <td>{user.emailVerified?"Yes":"No"}</td>
                  <td>{user.createdAt.slice(0,16).replace("T"," ")} UTC</td>
                </tr>)}
              </tbody>
            </table>}
        </section>
      </div>
    )
  });
}
