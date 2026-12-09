import type {UsageSummary,UsageEvent,UsageMonthly} from "./usage.js";
import {renderPage} from "./ui-shell.js";
import {Icon} from "./ui-icons.js";

export type UsagePageMetrics={
  summary:UsageSummary;
  recent:UsageEvent[];
};

const statusLabels:Record<UsageEvent["status"],string>={
  success:"Success",denied:"Denied",error:"Error"};

function clientDisplayName(clientId:string):string{
  try{
    const host=new URL(clientId).hostname.toLowerCase();
    if(host==="chatgpt.com")return "ChatGPT";
    if(host==="claude.ai")return "Claude";
    return host;
  }catch{
    return clientId;
  }
}

function statusPillClass(status:UsageEvent["status"]):string{
  if(status==="success")return "ready";
  if(status==="error")return "danger";
  return "pending";
}

function formatDate(iso:string|null):string{
  if(!iso)return "—";
  return iso.slice(0,16).replace("T"," ")+" UTC";
}

function previousPeriod(period:string):string{
  const [year,month]=period.split("-").map(Number) as [number,number];
  return month===1?`${year-1}-12`:`${year}-${String(month-1).padStart(2,"0")}`;
}

function MonthlyCard({monthly}:Readonly<{monthly:UsageMonthly[]}>){
  const current=new Date().toISOString().slice(0,7);
  const byPeriod=new Map(monthly.map(entry=>[entry.period,entry]));
  const now=byPeriod.get(current)?.calls??0;
  const before=byPeriod.get(previousPeriod(current))?.calls??0;
  const peak=Math.max(1,...monthly.map(entry=>entry.calls));
  return (
    <section className="card cloud-usage-month" aria-label="Monthly Cloud calls">
      <div className="month-hero">
        <h2>Calls this month</h2>
        <strong>{now.toLocaleString()}</strong>
        <small>Previous month: {before.toLocaleString()} · UTC calendar months</small>
      </div>
      {monthly.length?<ul className="month-list" aria-label="Calls by month">
        {monthly.map(entry=>(
          <li key={entry.period}>
            <span className="month-label">{entry.period}</span>
            <span className="month-bar" aria-hidden="true">
              <i style={{width:`${Math.max(2,Math.round((entry.calls/peak)*100))}%`}}/>
            </span>
            <span className="month-count">{entry.calls.toLocaleString()}</span>
          </li>
        ))}
      </ul>:null}
    </section>
  );
}

export function renderUsagePage(
  metrics:UsagePageMetrics|null=null,userEmail?:string,allTime?:number,
  monthly?:UsageMonthly[]):string{
  if(!metrics){
    return renderPage({
      title:"Activity",
      kind:"usage",
      eyebrow:"Workspace / Usage",
      summary:"Observed MCP tool-call activity for your account.",
      userEmail,
      children:(
        <div className="page-stack usage-dashboard">
          <section className="card detail-card" aria-label="Usage data unavailable">
            <div className="notice-icon"><Icon name="usage" size={23}/></div>
            <h2>{allTime===0?"0 Cloud tool calls recorded":
              allTime!==undefined?"No Cloud tool calls in the last 30 days":
              "No tool-call activity recorded yet"}</h2>
            <p>{allTime===0?"There are no verified Cloud MCP calls for this account yet.":
              allTime!==undefined?"Older recorded calls remain in your total.":
              "Counts appear once AI clients make verified tool calls through this Cloud account."}
              {" "}Nothing is estimated and no usage limit is implied.</p>
            {allTime!==undefined?<div className="cloud-usage-lifetime">
              <span>All recorded Cloud MCP calls</span><strong>{allTime.toLocaleString()}</strong>
              <small>Since telemetry began, for this account only</small>
            </div>:<p>Cloud telemetry is unavailable or not enabled; counts cannot be verified.</p>}
            {monthly?<MonthlyCard monthly={monthly}/>:null}
            <a className="button secondary" href="/devices">View connected devices</a>
          </section>
        </div>
      )
    });
  }
  const {summary,recent}=metrics;
  const maxDay=Math.max(1,...summary.byDay.map(d=>d.calls));
  const maxTool=Math.max(1,...summary.byTool.map(t=>t.count));
  return renderPage({
    title:"Activity",
    kind:"usage",
    eyebrow:"Workspace / Metrics & Activity",
    summary:"Observed MCP tool-call counts by tool, client and outcome. Observed counts only; nothing is estimated or promised.",
    userEmail,
    children:(
      <div className="page-stack usage-dashboard">
        {allTime!==undefined?<section className="card cloud-usage-lifetime" aria-label="All recorded Cloud calls">
          <span>ALL RECORDED CLOUD MCP CALLS</span>
          <strong>{allTime.toLocaleString()}</strong>
          <small>Verified for this account since telemetry was enabled, not lifetime before tracking</small>
        </section>:<p>All-time Cloud total is unavailable.</p>}
        {monthly?<MonthlyCard monthly={monthly}/>:null}
        <section className="card usage-banner" aria-label="Observed tool calls">
          <div className="usage-banner-content">
            <span className="banner-kicker">OBSERVED TOOL CALLS</span>
            <h2>{summary.totalCalls.toLocaleString()} calls recorded
              {" "}in the last {summary.windowDays} days</h2>
            <p>First observed {formatDate(summary.firstAt)} ·
              {" "}latest {formatDate(summary.lastAt)}</p>
          </div>
          <div className="usage-banner-badge">
            <span className="verified-badge">Measured, not estimated</span>
          </div>
        </section>

        <div className="usage-stats-grid">
          {summary.byStatus.length?summary.byStatus.map(entry=>(
            <section className="card stat-card" key={entry.status} data-status={entry.status}
              aria-label={`${statusLabels[entry.status]} tool calls`}>
              <span className="card-kicker">{statusLabels[entry.status].toUpperCase()}</span>
              <div className="stat-hero">
                <span className="stat-value">{entry.count.toLocaleString()}</span>
              </div>
              <p className="stat-caption">of {summary.totalCalls.toLocaleString()} observed calls.</p>
            </section>
          )):null}
          {!summary.byStatus.length?(
            <section className="card stat-card" aria-label="No calls in window">
              <span className="card-kicker">NO CALLS IN WINDOW</span>
              <div className="stat-hero">
                <span className="stat-value">0</span>
              </div>
              <p className="stat-caption">Nothing was observed in the selected window.</p>
            </section>
          ):null}
        </div>

        <section className="card chart-card" aria-label="Calls over time">
          <div className="chart-header">
            <div>
              <span className="card-kicker">ACTIVITY TIMELINE</span>
              <h2>Calls per day</h2>
              <p className="chart-subtitle">Observed calls, grouped by day (UTC)</p>
            </div>
          </div>
          <div className="chart-container" aria-label="Bar chart of observed calls per day">
            <div className="chart-y-axis" aria-hidden="true">
              <span>{maxDay.toLocaleString()}</span>
              <span>{Math.round(maxDay/2).toLocaleString()}</span>
              <span>0</span>
            </div>
            <div className="chart-bars-wrap">
              <div className="chart-gridlines" aria-hidden="true">
                <div className="gridline"/><div className="gridline"/><div className="gridline"/>
              </div>
              <div className="chart-bars">
                {summary.byDay.map(item=>{
                  const height=item.calls>0?
                    Math.max(6,Math.round((item.calls/maxDay)*160)):3;
                  return (
                    <div className="chart-bar-col" key={item.day}>
                      <div className="bar-track">
                        <div className={item.calls>0?"bar-fill active":"bar-fill empty"}
                          style={{height:`${height}px`}}
                          title={`${item.day}: ${item.calls.toLocaleString()} calls`}/>
                      </div>
                      <span className="bar-label">{item.day.slice(5)}</span>
                    </div>
                  );
                })}
                {!summary.byDay.length?(
                  <div className="chart-bar-col"><div className="bar-track">
                    <div className="bar-fill empty" style={{height:"3px"}}/></div>
                    <span className="bar-label">—</span></div>
                ):null}
              </div>
            </div>
          </div>
        </section>

        <div className="usage-details-grid">
          <section className="card detail-card" aria-label="Tool breakdown">
            <span className="card-kicker">TOOL BREAKDOWN</span>
            <h2>Most used tools</h2>
            <p className="section-description">Observed counts per MCP tool across all connected AI clients.</p>
            <ul className="tool-breakdown-list">
              {summary.byTool.map(item=>(
                <li className="breakdown-item" key={item.tool}>
                  <div className="breakdown-row">
                    <code>{item.tool}</code>
                    <span className="breakdown-count">{item.count} calls</span>
                  </div>
                  <div className="breakdown-bar">
                    <div className="breakdown-fill"
                      style={{width:`${Math.max(2,Math.round((item.count/maxTool)*100))}%`}}/>
                  </div>
                </li>
              ))}
              {!summary.byTool.length?<li className="breakdown-item">
                <span className="breakdown-count">No tool calls in this window.</span>
              </li>:null}
            </ul>
          </section>

          <section className="card detail-card" aria-label="Client breakdown">
            <span className="card-kicker">CLIENT BREAKDOWN</span>
            <h2>Calls by AI client</h2>
            <p className="section-description">Observed counts per OAuth client identity.</p>
            <ul className="tool-breakdown-list">
              {summary.byClient.map(item=>(
                <li className="breakdown-item" key={item.clientId}>
                  <div className="breakdown-row">
                    <span title={item.clientId}>{clientDisplayName(item.clientId)}</span>
                    <span className="breakdown-count">{item.count} calls</span>
                  </div>
                  <div className="breakdown-bar">
                    <div className="breakdown-fill"
                      style={{width:`${Math.max(2,Math.round((item.count/Math.max(...summary.byClient.map(c=>c.count)))*100))}%`}}/>
                  </div>
                </li>
              ))}
              {!summary.byClient.length?<li className="breakdown-item">
                <span className="breakdown-count">No client activity in this window.</span>
              </li>:null}
            </ul>
          </section>
        </div>

        <section className="card detail-card" aria-label="Recent activity">
          <span className="card-kicker">RECENT ACTIVITY</span>
          <h2>Latest tool calls</h2>
          <p className="section-description">Newest observed calls, newest first.</p>
          <ul className="activity-list">
            {recent.map(act=>(
              <li className="activity-item" key={act.id}>
                <div className="activity-meta">
                  <span className="activity-client" title={act.clientId}><Icon name="connections" size={14}/> {clientDisplayName(act.clientId)}</span>
                  <span className="activity-time">{act.at.slice(0,19).replace("T"," ")} UTC</span>
                </div>
                <div className="activity-tool">
                  <code>{act.tool}</code>
                  <span className={"status-pill "+statusPillClass(act.status)}>
                    {act.status==="success"?<Icon name="check" size={12}/>:<Icon name="warning" size={12}/>}
                    {" "}{statusLabels[act.status]}
                  </span>
                </div>
              </li>
            ))}
            {!recent.length?<li className="activity-item">
              <span className="activity-time">No recorded calls in this window.</span>
            </li>:null}
          </ul>
        </section>
      </div>
    )
  });
}
