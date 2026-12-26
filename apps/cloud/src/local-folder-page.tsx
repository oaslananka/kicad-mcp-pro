import {renderPage} from "./ui-shell.js";
import type {NativeFolderSelection} from "./connector-ws.js";

export type ProjectChoice = {id:string;name:string;csrf:string};
/** An AI app that is already connected, and the most it may do. */
export type FolderPageApp=Readonly<{clientId:string;name:string;canEdit:boolean}>;

function safeAlias(label:string):string {
  return label.replace(/[^\p{L}\p{N} ._()-]/gu,"_").slice(0,64).trim() || "KiCad project";
}
const MODES=[["off","Off"],["readonly","Read"],["write","Edit"]] as const;

function AppChoice({app,choiceId}:Readonly<{app:FolderPageApp;choiceId:string}>){
  const label="app-"+choiceId+"-"+app.clientId;
  const preset=app.canEdit?"write":"readonly";
  return <li className="access-row"><span className="access-app" id={label}>{app.name}</span>
    <span className="segmented" role="radiogroup" aria-labelledby={label}>{MODES.map(([mode,text])=><label key={mode}>
      <input type="radio" name={"access:"+app.clientId} value={mode} defaultChecked={mode===preset}
        disabled={mode==="write"&&!app.canEdit}/><span>{text}</span></label>)}</span></li>;
}

/** The person chose a folder on their computer. Show the KiCad projects in it,
 * never an absolute path. Nothing is registered or shared before Add. */
export function renderLocalFolderPage(deviceId:string,selection:NativeFolderSelection,
  choices:ReadonlyArray<ProjectChoice>,apps:ReadonlyArray<FolderPageApp>=[]):string{
  if(selection.status!=="selected"||!selection.name||!choices.length)
    throw new Error("Native folder selection is incomplete");
  const single=choices.length===1;
  const folderName=selection.name;
  return renderPage({title:"Add project",kind:"projects",
    summary:single?"Check the name, then add it.":"This folder has "+choices.length+" KiCad projects. Add the one you want.",
    actions:<a className="button secondary" href="/projects">Cancel</a>,
    children:<div className="stack">
      {choices.map(choice=><form className="card folder-select-form" key={choice.id}
        action="/devices/projects/select" method="post" aria-label={"Add "+choice.name}>
        <p className="project-meta"><code>{choice.name+".kicad_pro"}</code> in the folder {folderName}</p>
        <input type="hidden" name="device_id" value={deviceId}/>
        <input type="hidden" name="folder_id" value={choice.id}/>
        <input type="hidden" name="csrf" value={choice.csrf}/>
        <label htmlFor={"alias-"+choice.id}>Name in Cloud</label>
        <input id={"alias-"+choice.id} name="alias" required={true} maxLength={64} autoComplete="off"
          defaultValue={safeAlias(single?folderName:choice.name)}/>
        {apps.length?<><h2>What can your AI apps do with it?</h2>
          <ul className="access-list">{apps.map(app=><AppChoice key={app.clientId} app={app} choiceId={choice.id}/>)}</ul>
          <p className="hint">You can change this at any time. Your computer saves a backup before every edit.</p></>:null}
        <button className="button primary" type="submit">Add project</button>
      </form>)}
      <p className="hint">The full folder path stays on your computer.</p>
    </div>
  });
}
