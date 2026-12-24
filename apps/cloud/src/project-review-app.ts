import {
  App,applyDocumentTheme,applyHostFonts,applyHostStyleVariables
} from "@modelcontextprotocol/ext-apps";

type ToolSnapshot={structuredContent?:unknown};
type SharedProject={id:string;alias?:unknown;connectorConnected?:unknown;access?:unknown;localMcp?:unknown};
function isProject(value:unknown):value is SharedProject{
  return Boolean(value)&&typeof value==="object"&&"id" in (value as object)&&
    typeof (value as SharedProject).id==="string"&&(value as SharedProject).id!=="";
}
function title(project:SharedProject):string{
  return (typeof project.alias==="string"&&project.alias.trim())||"Unnamed project";
}

const app=new App({name:"KiCad Project Review",version:"1.0.0"});
type HostContext=NonNullable<ReturnType<App["getHostContext"]>>;
// The host owns theme, typography, safe areas and display mode (MCP Apps
// 2026-01-26 host context). Apply them without touching any project data.
function applyHostContext(ctx:HostContext|undefined):void{
  if(!ctx)return;
  if(ctx.theme)applyDocumentTheme(ctx.theme);
  if(ctx.styles?.variables)applyHostStyleVariables(ctx.styles.variables);
  if(ctx.styles?.css?.fonts)applyHostFonts(ctx.styles.css.fonts);
  const root=document.documentElement;
  if(ctx.displayMode)root.dataset.displayMode=ctx.displayMode;
  const inset=ctx.safeAreaInsets;
  if(inset){
    root.style.setProperty("--safe-top",inset.top+"px");
    root.style.setProperty("--safe-right",inset.right+"px");
    root.style.setProperty("--safe-bottom",inset.bottom+"px");
    root.style.setProperty("--safe-left",inset.left+"px");
  }
}
app.onhostcontextchanged=ctx=>{applyHostContext({...app.getHostContext(),...ctx} as HostContext);};
const status=document.getElementById("status") as HTMLParagraphElement;
const details=document.getElementById("details") as HTMLElement;
const refresh=document.getElementById("refresh") as HTMLButtonElement;
const checkEditor=document.getElementById("check-editor") as HTMLButtonElement;
const editorStatus=document.getElementById("editor-status") as HTMLParagraphElement;
const name=document.getElementById("project-name") as HTMLElement;
const connection=document.getElementById("project-connection") as HTMLElement;
// Named so static analysis does not read the DOM type as raw markup.
type Panel=HTMLElement;
const access=document.getElementById("project-access") as Panel;
const switcher=document.getElementById("projects") as Panel;
let projects:SharedProject[]=[];
let projectId:string|undefined;
let projectGeneration=0;
let nativeWriteAdvertised=false;

function statusText(project:SharedProject,mcp:object|null,canAttemptRead:boolean,online:boolean):string{
  if(canAttemptRead){
    const session=(mcp??{}) as {sessionNativeWriteMode?:unknown};
    if(session.sessionNativeWriteMode==="not_advertised")
      return "Connected. Editing is off for this session, so the assistant can only read this project.";
    if(session.sessionNativeWriteMode==="advertised")
      return project.access==="edit"
        ?"Connected. Your computer backs up the project before each change."
        :"Connected. To allow changes, choose Edit under Devices.";
    return "Connected. The assistant can read this project.";
  }
  if(mcp&&"state" in mcp&&mcp.state==="connector_mcp_unavailable")
    return "Update the Connector on your computer to use this project.";
  return online
    ?"Your computer is online. KiCad has not been checked yet."
    :"Your computer is offline. Start the Connector to use this project.";
}
function render(project:SharedProject):void{
  projectGeneration++;
  editorStatus.hidden=true;
  editorStatus.textContent="";
  projectId=project.id;
  name.textContent=title(project);
  const online=project.connectorConnected===true;
  connection.textContent=online?"Online":"Offline";
  connection.className="value "+(online?"connected":"disconnected");
  access.textContent=project.access==="edit"?"Read and edit":"Read only";
  access.className="value "+(project.access==="edit"?"edit":"read");
  details.hidden=false;
  refresh.disabled=false;
  const mcp=project.localMcp&&typeof project.localMcp==="object"?project.localMcp:null;
  const canAttemptRead=Boolean(mcp&&"readAttemptReady" in mcp&&mcp.readAttemptReady===true);
  nativeWriteAdvertised=Boolean(mcp&&"sessionNativeWriteMode" in mcp&&
    mcp.sessionNativeWriteMode==="advertised");
  checkEditor.disabled=!canAttemptRead;
  status.textContent=statusText(project,mcp,canAttemptRead,online);
  renderSwitcher();
}
function renderSwitcher():void{
  switcher.hidden=projects.length<2;
  switcher.replaceChildren(...(projects.length<2?[]:projects.map(project=>{
    const choice=document.createElement("button");
    choice.type="button";
    choice.textContent=title(project);
    choice.setAttribute("aria-pressed",String(project.id===projectId));
    choice.addEventListener("click",()=>{render(project);});
    return choice;
  })));
}
function clear(message:string):void{
  projectGeneration++;
  projectId=undefined;
  nativeWriteAdvertised=false;
  details.hidden=true;
  editorStatus.hidden=true;
  editorStatus.textContent="";
  checkEditor.disabled=true;
  refresh.disabled=true;
  name.textContent="";
  connection.textContent="";
  access.textContent="";
  status.textContent=message;
  renderSwitcher();
}
function show(result:ToolSnapshot):void {
  // Server-owned structuredContent is authoritative; never infer a grant
  // from cached iframe state or render tool-supplied HTML.
  const content=result.structuredContent;
  const list=content&&typeof content==="object"&&"projects" in content
    &&Array.isArray(content.projects)?content.projects
    :content&&typeof content==="object"&&"project" in content?[content.project]:undefined;
  projects=(list??[]).filter(isProject);
  const selected=projects.find(project=>project.id===projectId)
    ??projects.find(project=>project.connectorConnected===true)??projects.at(0);
  if(selected){render(selected);return;}
  clear(list&&list.length===0
    ?"No project is shared with this app. Set one to Read or Edit under Devices."
    :"Project unavailable. Your access may have been removed.");
}
app.ontoolresult=show;
checkEditor.addEventListener("click",async()=>{
  const requestedProject=projectId;
  if(!requestedProject||checkEditor.disabled)return;
  const generation=projectGeneration;
  checkEditor.disabled=true;
  editorStatus.hidden=false;
  editorStatus.textContent="Checking KiCad…";
  try{
    const probe=await app.callServerTool({
      name:"get_project_editor_status",
      arguments:{project_id:requestedProject}
    });
    if(projectGeneration!==generation||projectId!==requestedProject)return;
    const data=probe.structuredContent;
    const local=data&&typeof data==="object"&&"local_result" in data
      ?data.local_result:undefined;
    const info=local&&typeof local==="object"&&"structuredContent" in local
      ?local.structuredContent:undefined;
    const kicad=info&&typeof info==="object"&&"kicad" in info
      ?info.kicad:undefined;
    if(data&&typeof data==="object"&&"success" in data&&data.success===true&&
      local&&typeof local==="object"&&"isError" in local&&local.isError===true&&
      info&&typeof info==="object"&&"reason" in info&&
      info.reason==="local_mcp_read_timeout"){
      editorStatus.textContent="KiCad did not answer in time. It may still be starting. Try again.";
      return;
    }
    if(!data||typeof data!=="object"||!("success" in data)||data.success!==true||
      !local||typeof local!=="object"||("isError" in local&&local.isError===true)||
      !kicad||typeof kicad!=="object"||
      !("ipcAvailable" in kicad)||typeof kicad.ipcAvailable!=="boolean"||
      !("livePcbContext" in kicad)||typeof kicad.livePcbContext!=="boolean"){
      editorStatus.textContent="Could not check KiCad. Make sure the Connector is running.";
      return;
    }
    if(!kicad.ipcAvailable||!kicad.livePcbContext){
      editorStatus.textContent="KiCad PCB Editor was not found. Open this project's board in KiCad, then check again.";
      return;
    }
    if(!nativeWriteAdvertised){
      editorStatus.textContent="KiCad has this board open. Editing is off for this session.";
      return;
    }
    editorStatus.textContent="KiCad has this board open.";
  }catch{
    if(projectGeneration===generation&&projectId===requestedProject)
      editorStatus.textContent="Could not check KiCad. Make sure the Connector is running.";
  }finally{
    if(projectGeneration===generation&&projectId===requestedProject)
      checkEditor.disabled=false;
  }
});
refresh.addEventListener("click",async()=>{
  if(!projectId)return;
  projectGeneration++;
  refresh.disabled=true;
  checkEditor.disabled=true;
  editorStatus.hidden=true;
  status.textContent="Checking current access…";
  try{show(await app.callServerTool({name:"list_projects",arguments:{}}));}
  catch{
    projects=[];
    clear("Could not refresh. Check your connection and project access.");
  }
});
async function connectToHost():Promise<void>{
  try{
    await app.connect();
    applyHostContext(app.getHostContext());
  }catch(error){
    projects=[];
    clear("This host cannot display the interactive view. Use the text tool result instead.");
    // Only the error class is recorded; messages can carry host-specific detail.
    status.dataset.hostError=error instanceof Error?error.name:"unknown";
  }
}
void connectToHost(); // NOSONAR: the bundle is an inline classic script (IIFE); top-level await needs a module script
