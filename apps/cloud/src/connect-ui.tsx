import type {ReactNode} from "react";
import {CopyValue} from "./copy-value.js";
import {Icon} from "./ui-icons.js";

const CLOUD_WINDOWS_INSTALL =
  "irm https://raw.githubusercontent.com/oaslananka/kicad-mcp-pro/main/scripts/install-cloud.ps1 | iex";
const CLOUD_POSIX_INSTALL =
  "curl -fsSL https://raw.githubusercontent.com/oaslananka/kicad-mcp-pro/main/scripts/install-cloud.sh | bash";

function OutLink({href,children}:Readonly<{href:string;children:ReactNode}>){
  return <a className="text-link" href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

type Tab=Readonly<{id:string;label:string;panel:ReactNode}>;
/** Tabs without a script: radio buttons decide which panel the style sheet shows. */
function Tabs({name,legend,tabs}:Readonly<{name:string;legend:string;tabs:ReadonlyArray<Tab>}>){
  return <fieldset className="tabs"><legend className="visually-hidden">{legend}</legend>
    {tabs.map((tab,index)=><label className="tab" key={tab.id}>
      <input type="radio" name={name} value={tab.id} defaultChecked={index===0}/><span>{tab.label}</span></label>)}
    {tabs.map(tab=><div className="tab-panel" key={tab.id}>{tab.panel}</div>)}
  </fieldset>;
}

/** Everything one computer needs. Windows has an app; the other systems use one command. */
export function ComputerSetup(){
  const windows=<>
    <a className="button primary" href="/download/windows"><Icon name="download" size={17}/> Download for Windows</a>
    <ol className="steps">
      <li>Open the downloaded file. Windows may warn you, because the app is not signed yet:
        choose <strong>More info</strong>, then <strong>Run anyway</strong>.</li>
      <li>The app opens and shows a code. Your browser opens too: check that the codes match and approve.</li>
      <li>Your computer appears here. Then add a project.</li>
    </ol>
    <details className="disclosure"><summary>Use PowerShell instead</summary>
      <CopyValue value={CLOUD_WINDOWS_INSTALL} label="PowerShell setup command"/>
      <p className="hint">This also repairs an older installation that does not start.
        {" "}<OutLink href="https://github.com/oaslananka/kicad-mcp-pro/blob/main/scripts/install-cloud.ps1">Read the script</OutLink></p>
    </details>
  </>;
  const posix=<>
    <p>Run this in a terminal. It installs or updates the program and connects this computer.</p>
    <CopyValue value={CLOUD_POSIX_INSTALL} label="macOS and Linux setup command"/>
    <p className="hint">Keep the terminal open while you work.
      {" "}<OutLink href="https://github.com/oaslananka/kicad-mcp-pro/blob/main/scripts/install-cloud.sh">Read the script</OutLink></p>
  </>;
  return <Tabs name="computer-setup" legend="Your computer" tabs={[
    {id:"windows",label:"Windows",panel:windows},
    {id:"posix",label:"macOS or Linux",panel:posix}]}/>;
}

/** The address and the exact clicks for each AI app. */
export function AppSetup({endpoint}:Readonly<{endpoint:string|null}>){
  if(!endpoint)return <p>This server has no public HTTPS address, so AI apps on the internet cannot reach it.
    KiCad MCP Pro on your own computer still works without an account.</p>;
  const address=<CopyValue value={endpoint} label="connection address"/>;
  const approve=<li>Sign in here when the app asks, and choose what it can do with each project.</li>;
  return <Tabs name="app-setup" legend="Your AI app" tabs={[
    {id:"claude",label:"Claude",panel:<>{address}<ol className="steps">
      <li>Open <OutLink href="https://claude.ai/customize/connectors">Connectors in Claude</OutLink>.</li>
      <li>Choose <strong>Add</strong>, then <strong>Add custom connector</strong>, and paste the address.</li>
      {approve}</ol></>},
    {id:"chatgpt",label:"ChatGPT",panel:<>{address}<ol className="steps">
      <li>Open <OutLink href="https://chatgpt.com/plugins">Plugins in ChatGPT</OutLink>.</li>
      <li>Choose <strong>+</strong>, then <strong>Add custom MCP server</strong>, and paste the address.</li>
      {approve}
      <li>In a new chat, type <strong>@</strong> and pick KiCad.</li></ol></>},
    {id:"claude-code",label:"Claude Code",panel:<>
      <CopyValue value={"claude mcp add --transport http kicad "+endpoint} label="Claude Code command"/>
      <ol className="steps"><li>Run the command in a terminal.</li>
        <li>Start Claude Code, type <code>/mcp</code> and sign in to <strong>kicad</strong>.</li>{approve}</ol></>},
    {id:"other",label:"Other apps",panel:<>{address}<p>Any AI app that supports remote MCP servers with sign-in works.
      Add the address as a custom connector, also called an MCP server.</p>
      <p className="hint">For Gemini CLI, see the
        {" "}<OutLink href="https://geminicli.com/docs/tools/mcp-server/">Gemini CLI guide</OutLink>.</p></>}
  ]}/>;
}
