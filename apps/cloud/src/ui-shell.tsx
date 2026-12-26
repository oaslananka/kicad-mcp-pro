import type {ReactNode} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {Icon,type IconName} from "./ui-icons.js";
import {adminNavContext,appearanceContext,appearances,defaultAppearance,type Appearance} from "./appearance.js";

export type PageKind="home"|"sign-in"|"projects"|"consent"|"connections"|"devices"|"notice"|"usage"|"settings"|"admin"|"policy";
type Props=Readonly<{title:string;summary?:string;kind:PageKind;children:ReactNode;navEnabled?:boolean;actions?:ReactNode;userEmail?:string;adminNav?:boolean;
  /** Sends the browser on; for a URL the server has already checked. */
  refresh?:string;
  /** Seconds to wait before `refresh`, so that a short message can be read. */
  refreshSeconds?:number;
  /** Public path of a page that search engines and app directories may show. */
  canonicalPath?:string}>;
const workspacePages=new Set<PageKind>(["projects","connections","devices","usage","settings","admin"]);
export const docsUrl="https://oaslananka.github.io/kicad-mcp-pro/";
export const sourceUrl="https://github.com/oaslananka/kicad-mcp-pro";
const publicDescription="KiCad MCP Cloud connects Claude, ChatGPT and other AI apps to the KiCad projects you choose. KiCad and your files stay on your computer.";
const publicSchema=JSON.stringify({
  "@context":"https://schema.org",
  "@type":"SoftwareApplication",
  name:"KiCad MCP Cloud",
  description:publicDescription,
  headline:"KiCad MCP Cloud — secure project access",
  dateModified:"2026-12-26",
  url:"https://kicad-mcp-pro.oaslananka.dev/",
  applicationCategory:"DeveloperApplication",
  operatingSystem:"Web, Windows, macOS, Linux",
  image:"https://kicad-mcp-pro.oaslananka.dev/assets/icon-512.png",
  author:{"@type":"Organization",name:"KiCad MCP Pro",url:sourceUrl}
});
const navigation:ReadonlyArray<Readonly<{href:string;kind:PageKind;icon:IconName;label:string}>>=[
  {href:"/projects",kind:"projects",icon:"projects",label:"Projects"},
  {href:"/devices",kind:"devices",icon:"devices",label:"Computers"},
  {href:"/connections",kind:"connections",icon:"spark",label:"AI apps"},
  {href:"/usage",kind:"usage",icon:"usage",label:"Activity"},
  {href:"/settings",kind:"settings",icon:"settings",label:"Settings"}
];
function Brand({href}:Readonly<{href:string}>){
  return <a href={href} className="brand" aria-label="KiCad MCP Cloud home">
    <img src="/assets/icon-32.png" srcSet="/assets/icon-32.png 1x, /assets/icon-64.png 2x" alt="" width={26} height={26} decoding="async"/>
    <span>KiCad MCP <small>Cloud</small></span>
  </a>;
}
function WorkspaceNav({kind,adminNav=false,userEmail}:Readonly<{kind:PageKind;adminNav?:boolean;userEmail?:string}>){
  return <div className="sidebar">
    <Brand href="/projects"/>
    <nav className="sidebar-links" aria-label="Workspace">
      {navigation.map(item=><a key={item.href} href={item.href} aria-current={kind===item.kind?"page":undefined}>
        <Icon name={item.icon} size={18}/><span>{item.label}</span></a>)}
      {adminNav?<a href="/admin" className="nav-admin" aria-current={kind==="admin"?"page":undefined}>
        <Icon name="shield" size={18}/><span>Admin</span></a>:null}
    </nav>
    <div className="sidebar-foot">
      {userEmail?<span className="sidebar-account" title={userEmail}>{userEmail}</span>:null}
      <a href={docsUrl} target="_blank" rel="noopener noreferrer">Documentation</a>
      <a href="/support">Support</a>
    </div>
  </div>;
}
export function appearanceLabel(mode:Appearance):string{
  switch(mode){
    case "dark":return "Dark";
    case "light":return "Light";
    case "system":return "Same as my computer";
  }
}
export function AppearancePicker(){
  const selected=appearanceContext.getStore()??defaultAppearance;
  return <form method="post" action="/appearance" className="segmented" aria-label="Appearance">
    <input type="hidden" name="return_to" value="/settings"/>
    {appearances.map(mode=><button key={mode} type="submit" name="theme" value={mode} aria-pressed={selected===mode}>{appearanceLabel(mode)}</button>)}
  </form>;
}
function PublicHeader({kind,navEnabled}:Pick<Props,"kind"|"navEnabled">){
  return <header className="site-header"><div className="header-inner">
    <Brand href="/"/>
    <nav className="public-nav" aria-label="Primary">
      <a href={docsUrl} target="_blank" rel="noopener noreferrer">Documentation</a>
      {navEnabled&&kind!=="sign-in"?<a className="button secondary" href="/projects">Open workspace</a>:null}
    </nav>
  </div></header>;
}
function PublicFooter(){
  return <footer className="site-footer"><div className="footer-inner">
    <span>© KiCad MCP Cloud. An independent open-source project, not affiliated with KiCad.</span>
    <nav aria-label="Policies"><a href="/privacy">Privacy</a><a href="/terms">Terms</a><a href="/support">Support</a>
      <a href={sourceUrl} target="_blank" rel="noopener noreferrer">GitHub</a></nav>
  </div></footer>;
}
function ThemeMeta({appearance}:Readonly<{appearance:Appearance}>){
  return <>
    <meta name="color-scheme" content={appearance==="system"?"light dark":appearance}/>
    {appearance==="system"?<>
      <meta name="theme-color" content="#101315" media="(prefers-color-scheme: dark)"/>
      <meta name="theme-color" content="#f6f7f7" media="(prefers-color-scheme: light)"/>
    </>:<meta name="theme-color" content={appearance==="light"?"#f6f7f7":"#101315"}/>}
  </>;
}
function SearchMeta({kind,summary,canonicalPath}:Pick<Props,"kind"|"summary"|"canonicalPath">){
  let description="Manage KiCad MCP Cloud connections and access.";
  if(kind==="home")description=publicDescription;
  else if(canonicalPath&&summary)description=summary;
  return <>
    <meta name="description" content={description}/>
    <meta name="robots" content={kind==="home"||canonicalPath?"index, follow, max-snippet:-1, max-image-preview:large":"noindex, nofollow"}/>
    {canonicalPath?<link rel="canonical" href={"https://kicad-mcp-pro.oaslananka.dev"+canonicalPath}/>:null}
  </>;
}
export function renderPage({title,summary,kind,children,navEnabled=true,actions,userEmail,adminNav=false,refresh,refreshSeconds=0,canonicalPath}:Props):string{
  const workspace=workspacePages.has(kind);
  const appearance=appearanceContext.getStore()??defaultAppearance;
  adminNav=adminNav||adminNavContext.getStore()===true;
  return "<!doctype html>"+renderToStaticMarkup(
    <html lang="en" data-theme={appearance}><head>
      <meta charSet="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"/>
      {refresh?<meta httpEquiv="refresh" content={refreshSeconds+";url="+refresh}/>:null}
      <ThemeMeta appearance={appearance}/>
      <SearchMeta kind={kind} summary={summary} canonicalPath={canonicalPath}/>
      {kind==="home"?<>
        <link rel="canonical" href="https://kicad-mcp-pro.oaslananka.dev/"/>
        <meta property="og:type" content="website"/>
        <meta property="og:title" content="KiCad MCP Cloud — secure project access"/>
        <meta property="og:description" content={publicDescription}/>
        <meta property="og:image" content="https://kicad-mcp-pro.oaslananka.dev/assets/icon-512.png"/>
        <link rel="alternate" type="text/markdown" href="/index.md"/>
        <link rel="describedby" href="/llms.txt"/>
        <script type="application/ld+json" dangerouslySetInnerHTML={{__html:publicSchema}}/>
      </>:null}
      <link rel="icon" href="/favicon.ico" sizes="any"/>
      <link rel="icon" type="image/png" sizes="32x32" href="/assets/favicon-32.png"/>
      <link rel="icon" type="image/png" sizes="16x16" href="/assets/favicon-16.png"/>
      <link rel="apple-touch-icon" href="/apple-touch-icon.png" sizes="180x180"/>
      <link rel="manifest" href="/site.webmanifest"/>
      <link rel="preload" href="/assets/plex-sans.woff2" as="font" type="font/woff2" crossOrigin="anonymous"/>
      <link rel="stylesheet" href="/assets/ui.css"/><title>{title+" — KiCad MCP Cloud"}</title>
    </head><body className={workspace?"workspace-app":"public-app"}>
      <a href="#main-content" className="skip-link">Skip to content</a>
      {workspace?<WorkspaceNav kind={kind} adminNav={adminNav} userEmail={userEmail}/>:<PublicHeader kind={kind} navEnabled={navEnabled}/>}
      <main id="main-content" className={"page-"+kind}>
        {kind==="home"?null:<div className="page-heading"><div><h1>{title}</h1>{summary?<p>{summary}</p>:null}</div>
          {actions?<div className="page-actions">{actions}</div>:null}</div>}
        {children}
      </main>
      {workspace?null:<PublicFooter/>}
    </body></html>
  );
}
