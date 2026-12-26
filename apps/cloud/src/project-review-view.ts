// The project review card: what the inline MCP App shows and does with a tool
// result. It takes the app and the document as arguments so that tests run this
// source directly.
import type {App} from "@modelcontextprotocol/ext-apps";

export type ReviewApp=Pick<App,"ontoolresult"|"callServerTool">;
type ToolSnapshot={structuredContent?:unknown};
type SharedProject={id:string;alias?:unknown;connectorConnected?:unknown;access?:unknown;localMcp?:unknown};
// Aliases keep static analysis from reading DOM type names as raw markup.
type Panel=HTMLElement;
type Control=HTMLButtonElement;

const CHECK_FAILED="Could not check KiCad. Make sure the Connector is running.";

// Own properties only, so a tool result can never answer through a prototype.
function field(value:unknown,key:string):unknown{
  return value&&typeof value==="object"?Object.getOwnPropertyDescriptor(value,key)?.value:undefined;
}
function isProject(value:unknown):value is SharedProject{
  const id=field(value,"id");
  return typeof id==="string"&&id!=="";
}
function title(project:SharedProject):string{
  return (typeof project.alias==="string"&&project.alias.trim())||"Unnamed project";
}
function sharedProjects(content:unknown):unknown[]|undefined{
  const list=field(content,"projects");
  if(Array.isArray(list))return list;
  const single=field(content,"project");
  return single===undefined?undefined:[single];
}
function statusText(project:SharedProject,online:boolean):string{
  const mcp=project.localMcp;
  if(field(mcp,"readAttemptReady")===true){
    const mode=field(mcp,"sessionNativeWriteMode");
    if(mode==="not_advertised")
      return "Connected. Editing is off for this session, so the assistant can only read this project.";
    if(mode!=="advertised")
      return "Connected. The assistant can read this project.";
    return project.access==="edit"
      ?"Connected. Your computer backs up the project before each change."
      :"Connected. To allow changes, choose Edit under Projects.";
  }
  if(field(mcp,"state")==="connector_mcp_unavailable")
    return "Update the Connector on your computer to use this project.";
  return online
    ?"Your computer is online. KiCad has not been checked yet."
    :"Your computer is offline. Start the Connector to use this project.";
}
// Words for one read-only editor probe. Anything incomplete or refused is a
// failed check, never a claim that KiCad is ready.
function editorMessage(data:unknown,editing:boolean):string{
  const local=field(data,"local_result");
  const info=field(local,"structuredContent");
  const succeeded=field(data,"success")===true;
  const refused=field(local,"isError")===true;
  if(succeeded&&refused&&field(info,"reason")==="local_mcp_read_timeout")
    return "KiCad did not answer in time. It may still be starting. Try again.";
  const kicad=field(info,"kicad");
  const ipc=field(kicad,"ipcAvailable");
  const board=field(kicad,"livePcbContext");
  if(!succeeded||refused||typeof ipc!=="boolean"||typeof board!=="boolean")return CHECK_FAILED;
  if(!ipc||!board)
    return "KiCad PCB Editor was not found. Open this project's board in KiCad, then check again.";
  return editing?"KiCad has this board open.":"KiCad has this board open. Editing is off for this session.";
}

class ProjectReview{
  private readonly status:Panel;
  private readonly details:Panel;
  private readonly refresh:Control;
  private readonly checkEditor:Control;
  private readonly editorStatus:Panel;
  private readonly name:Panel;
  private readonly connection:Panel;
  private readonly access:Panel;
  private readonly switcher:Panel;
  private projects:SharedProject[]=[];
  private projectId:string|undefined;
  private generation=0;
  private editing=false;

  constructor(private readonly app:ReviewApp,private readonly page:Document){
    const panel=(id:string)=>page.getElementById(id) as Panel;
    this.status=panel("status");
    this.details=panel("details");
    this.refresh=panel("refresh") as Control;
    this.checkEditor=panel("check-editor") as Control;
    this.editorStatus=panel("editor-status");
    this.name=panel("project-name");
    this.connection=panel("project-connection");
    this.access=panel("project-access");
    this.switcher=panel("projects");
    app.ontoolresult=result=>{this.show(result);};
    this.checkEditor.addEventListener("click",()=>{void this.checkKicad();});
    this.refresh.addEventListener("click",()=>{void this.reload();});
  }

  unavailable(error:unknown):void{
    this.projects=[];
    this.clear("This host cannot display the interactive view. Use the text tool result instead.");
    // Only the error class is recorded; messages can carry host-specific detail.
    this.status.dataset.hostError=error instanceof Error?error.name:"unknown";
  }

  private show(result:ToolSnapshot):void{
    // Server-owned structuredContent is authoritative; never infer a grant
    // from cached iframe state or render tool-supplied markup.
    const list=sharedProjects(result.structuredContent);
    this.projects=(list??[]).filter(isProject);
    const selected=this.projects.find(project=>project.id===this.projectId)
      ??this.projects.find(project=>project.connectorConnected===true)??this.projects.at(0);
    if(selected){this.render(selected);return;}
    this.clear(list?.length===0
      ?"No project is shared with this app. Set one to Read or Edit under Projects."
      :"Project unavailable. Your access may have been removed.");
  }

  private render(project:SharedProject):void{
    this.generation++;
    this.editorStatus.hidden=true;
    this.editorStatus.textContent="";
    this.projectId=project.id;
    this.name.textContent=title(project);
    const online=project.connectorConnected===true;
    this.connection.textContent=online?"Online":"Offline";
    this.connection.className="value "+(online?"connected":"disconnected");
    const edit=project.access==="edit";
    this.access.textContent=edit?"Read and edit":"Read only";
    this.access.className="value "+(edit?"edit":"read");
    this.details.hidden=false;
    this.refresh.disabled=false;
    this.editing=field(project.localMcp,"sessionNativeWriteMode")==="advertised";
    this.checkEditor.disabled=field(project.localMcp,"readAttemptReady")!==true;
    this.status.textContent=statusText(project,online);
    this.renderSwitcher();
  }

  private renderSwitcher():void{
    const several=this.projects.length>1;
    this.switcher.hidden=!several;
    this.switcher.replaceChildren(...(several?this.projects:[]).map(project=>{
      const choice=this.page.createElement("button");
      choice.type="button";
      choice.textContent=title(project);
      choice.setAttribute("aria-pressed",String(project.id===this.projectId));
      choice.addEventListener("click",()=>{this.render(project);});
      return choice;
    }));
  }

  private clear(message:string):void{
    this.generation++;
    this.projectId=undefined;
    this.editing=false;
    this.details.hidden=true;
    this.editorStatus.hidden=true;
    this.editorStatus.textContent="";
    this.checkEditor.disabled=true;
    this.refresh.disabled=true;
    this.name.textContent="";
    this.connection.textContent="";
    this.access.textContent="";
    this.status.textContent=message;
    this.renderSwitcher();
  }

  private async checkKicad():Promise<void>{
    const requested=this.projectId;
    if(!requested||this.checkEditor.disabled)return;
    const generation=this.generation;
    this.checkEditor.disabled=true;
    this.editorStatus.hidden=false;
    this.editorStatus.textContent="Checking KiCad…";
    let message=CHECK_FAILED;
    try{
      const probe=await this.app.callServerTool({name:"get_project_editor_status",arguments:{project_id:requested}});
      message=editorMessage(probe.structuredContent,this.editing);
    }catch{
      // The default message already says the check failed.
    }
    // A newer result or selection owns the card now.
    if(this.generation!==generation||this.projectId!==requested)return;
    this.editorStatus.textContent=message;
    this.checkEditor.disabled=false;
  }

  private async reload():Promise<void>{
    if(!this.projectId)return;
    this.generation++;
    this.refresh.disabled=true;
    this.checkEditor.disabled=true;
    this.editorStatus.hidden=true;
    this.status.textContent="Checking current access…";
    try{
      this.show(await this.app.callServerTool({name:"list_projects",arguments:{}}));
    }catch{
      this.projects=[];
      this.clear("Could not refresh. Check your connection and project access.");
    }
  }
}

export function mountProjectReview(app:ReviewApp,page:Document):{unavailable(error:unknown):void}{
  return new ProjectReview(app,page);
}
