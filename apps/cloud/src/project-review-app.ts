import {
  App,applyDocumentTheme,applyHostFonts,applyHostStyleVariables
} from "@modelcontextprotocol/ext-apps";
import {mountProjectReview} from "./project-review-view.js";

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
const card=mountProjectReview(app,document);
async function connectToHost():Promise<void>{
  try{
    await app.connect();
    applyHostContext(app.getHostContext());
  }catch(error){
    card.unavailable(error);
  }
}
void connectToHost(); // NOSONAR: the bundle is an inline classic script (IIFE); top-level await needs a module script
