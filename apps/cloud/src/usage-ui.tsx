import type {UsageSummary,UsageEvent,UsageMonthly} from "./usage.js";
import {renderPage} from "./ui-shell.js";
import {clientLabel} from "./workspace-view.js";

export type UsagePageMetrics={
  summary:UsageSummary;
  recent:UsageEvent[];
  /** Names the apps registered. Without one the host name is shown. */
  names?:ReadonlyMap<string,string>;
};
const statusLabels:Readonly<Record<UsageEvent["status"],string>>={success:"Done",denied:"Refused",error:"Failed"};
const count=(value:number)=>value.toLocaleString("en-US");
const calls=(value:number)=>value===1?"1 request":count(value)+" requests";

function previousPeriod(period:string):string{
  const [year,month]=period.split("-").map(Number) as [number,number];
  return month===1?`${year-1}-12`:`${year}-${String(month-1).padStart(2,"0")}`;
}
function monthName(period:string):string{
  return new Intl.DateTimeFormat("en-GB",{month:"long",year:"numeric",timeZone:"UTC"}).format(new Date(period+"-01T00:00:00Z"));
}
/** Sizes are SVG attributes: the page's content security policy blocks inline styles. */
function Bar({value,max}:Readonly<{value:number;max:number}>){
  return <svg className="bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true">
    <rect className="bar-rail" width="100" height="6"/>
    <rect className="bar-value" width={Math.max(value>0?1:0,Math.round(value/Math.max(1,max)*100))} height="6"/></svg>;
}
function Totals({monthly,allTime}:Readonly<{monthly?:UsageMonthly[];allTime?:number}>){
  const current=new Date().toISOString().slice(0,7);
  const byPeriod=new Map((monthly??[]).map(entry=>[entry.period,entry.calls]));
  const rows:ReadonlyArray<readonly [string,number|undefined]>=[
    ["This month",monthly?byPeriod.get(current)??0:undefined],
    ["Last month",monthly?byPeriod.get(previousPeriod(current))??0:undefined],
    ["All time",allTime]];
  return <dl className="totals">{rows.map(([label,value])=><div key={label}><dt>{label}</dt>
    <dd>{value===undefined?"Not available":count(value)}</dd></div>)}</dl>;
}
function Months({monthly}:Readonly<{monthly?:UsageMonthly[]}>){
  if(!monthly||monthly.length<2)return null;
  const max=Math.max(...monthly.map(entry=>entry.calls));
  return <section className="card" aria-labelledby="months"><h2 id="months">By month</h2>
    <ul className="breakdown">{monthly.map(entry=><li key={entry.period}>
      <span>{monthName(entry.period)}</span><span className="num">{count(entry.calls)}</span><Bar value={entry.calls} max={max}/></li>)}</ul></section>;
}
/** The last 30 days, including the days without a request. */
function dailySeries(byDay:UsageSummary["byDay"],days:number):Array<{day:string;calls:number}>{
  const known=new Map(byDay.map(entry=>[entry.day.slice(0,10),entry.calls]));
  const last=byDay.reduce((latest,entry)=>entry.day>latest?entry.day:latest,new Date().toISOString().slice(0,10)).slice(0,10);
  const end=Date.parse(last+"T00:00:00Z");
  return Array.from({length:days},(_,index)=>{
    const day=new Date(end-(days-1-index)*86_400_000).toISOString().slice(0,10);
    return {day,calls:known.get(day)??0};
  });
}
function DailyChart({summary}:Readonly<{summary:UsageSummary}>){
  const series=dailySeries(summary.byDay,Math.min(90,Math.max(7,summary.windowDays)));
  const max=Math.max(1,...series.map(entry=>entry.calls));
  const label=(day:string)=>new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"short",timeZone:"UTC"}).format(new Date(day+"T00:00:00Z"));
  const first=series[0].day,end=series[series.length-1].day;
  return <section className="card" aria-labelledby="daily"><h2 id="daily">Last {summary.windowDays} days</h2>
    <p className="hint">{calls(summary.totalCalls)}. The busiest day had {count(max)}.</p>
    <svg className="chart" viewBox={"0 0 "+series.length*10+" 100"} preserveAspectRatio="none" role="img"
      aria-label={"Requests per day from "+label(first)+" to "+label(end)}>
      {series.map((entry,index)=>{
        const height=entry.calls>0?Math.max(3,Math.round(entry.calls/max*96)):1;
        return <rect key={entry.day} className={entry.calls>0?"bar-value":"bar-rail"} x={index*10+1.5} width="7" y={100-height} height={height}>
          <title>{label(entry.day)+": "+calls(entry.calls)}</title></rect>;
      })}</svg>
    <div className="chart-axis" aria-hidden="true"><span>{label(first)}</span><span>{label(end)}</span></div></section>;
}
type Row=Readonly<{key:string;label:string;count:number;code?:boolean}>;
function Breakdown({id,title,rows}:Readonly<{id:string;title:string;rows:ReadonlyArray<Row>}>){
  const max=Math.max(1,...rows.map(row=>row.count));
  return <section className="card" aria-labelledby={id}><h2 id={id}>{title}</h2>
    {rows.length?<ul className="breakdown">{rows.map(row=><li key={row.key} title={row.key}>
      {row.code?<code>{row.label}</code>:<span>{row.label}</span>}<span className="num">{count(row.count)}</span><Bar value={row.count} max={max}/></li>)}</ul>
      :<p className="hint">Nothing in this period.</p>}</section>;
}
function Recent({recent,names}:Readonly<{recent:UsageEvent[];names:ReadonlyMap<string,string>}>){
  return <section className="card" aria-labelledby="recent"><h2 id="recent">Latest requests</h2>
    {recent.length?<table className="table"><thead><tr><th scope="col">Time (UTC)</th><th scope="col">App</th>
      <th scope="col">Tool</th><th scope="col">Result</th></tr></thead>
      <tbody>{recent.map(event=><tr key={event.id}><td data-label="Time (UTC)">{event.at.slice(0,16).replace("T"," ")}</td>
        <td data-label="App" title={event.clientId}>{clientLabel(event.clientId,names)}</td><td data-label="Tool"><code>{event.tool}</code></td>
        <td data-label="Result"><span className={"status "+event.status}>{statusLabels[event.status]}</span></td></tr>)}</tbody></table>
      :<p className="hint">Nothing in this period.</p>}</section>;
}
function emptyText(allTime?:number):readonly [string,string]{
  if(allTime===undefined)return ["Activity is not available right now","Nothing is wrong with your projects. Try again later."];
  if(allTime===0)return ["No requests yet","When an AI app uses one of your projects, you see it here."];
  return ["No requests in the last 30 days","Older requests still count in the total above."];
}
export function renderUsagePage(metrics:UsagePageMetrics|null=null,userEmail?:string,allTime?:number,
  monthly?:UsageMonthly[]):string{
  const summary="What your AI apps asked for. Only the tool name, the app, the time and the result are stored.";
  if(!metrics){
    const [title,text]=emptyText(allTime);
    return renderPage({title:"Activity",kind:"usage",summary,userEmail,children:<div className="stack">
      {allTime===undefined?null:<Totals monthly={monthly} allTime={allTime}/>}
      <section className="card"><h2>{title}</h2><p>{text}</p>
        <a className="button secondary" href="/projects">Open Projects</a></section>
      <Months monthly={monthly}/></div>});
  }
  const {summary:data,recent,names=new Map<string,string>()}=metrics;
  const failed=data.byStatus.filter(entry=>entry.status!=="success");
  return renderPage({title:"Activity",kind:"usage",summary,userEmail,children:<div className="stack">
    <Totals monthly={monthly} allTime={allTime}/>
    <DailyChart summary={data}/>
    {failed.length?<ul className="status-line" aria-label="Requests without a result">{failed.map(entry=><li key={entry.status} data-status={entry.status}>
      <span className={"status "+entry.status}>{statusLabels[entry.status]}</span> {count(entry.count)}</li>)}</ul>:null}
    <div className="columns">
      <Breakdown id="tools" title="Most used tools" rows={data.byTool.map(item=>({key:item.tool,label:item.tool,count:item.count,code:true}))}/>
      <Breakdown id="apps" title="By app" rows={data.byClient.map(item=>({key:item.clientId,label:clientLabel(item.clientId,names),count:item.count}))}/>
    </div>
    <Recent recent={recent} names={names}/>
    <Months monthly={monthly}/>
  </div>});
}
