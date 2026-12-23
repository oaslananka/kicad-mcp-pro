import {renderPage,Landing,SignIn,Account,Notice,SettingsHome} from "./ui-shell.js";
export function renderLanding(identityEnabled:boolean){
  return renderPage({title:"KiCad MCP Cloud",kind:"home",navEnabled:identityEnabled,
    eyebrow:"Cloud workspace",summary:"Connect an AI assistant, pair a computer with your approval and choose the KiCad projects you share.",
    children:<Landing identityEnabled={identityEnabled}/>});
}
export function renderSignIn(query:string,providers:ReadonlyArray<"google"|"github">=["google","github"],pairing=false){
  return renderPage({title:"Sign in",kind:"sign-in",eyebrow:"Account access",
    summary:"Use an account to manage AI connections and permissions.",
    children:<SignIn query={query} providers={providers} pairing={pairing}/>});
}
export function renderAccount(name:string,
  providers:ReadonlyArray<"google"|"github">=["google","github"],
  linked:ReadonlyArray<"google"|"github">=[],
  snapshot?:{devices:number;projects:number;clients:number;grants:number;onlineDevices?:number;projectsOnConnectedDevices?:number},
  email?:string,localDevSandbox=false,observedTotal?:number){
  return renderPage({title:"Workspace overview",kind:"account",eyebrow:"Workspace / Overview",
    summary:"Your account, connected AI apps, and device availability in one place.",
    userEmail:email||(name.includes("@")?name:undefined),
    children:<>{localDevSandbox?<output className="setup-next-step">
      <strong>Local development workspace</strong>
      <span>Sandbox account on this computer only. No real Cloud login, OAuth consent, remote access or device pairing is active.</span>
    </output>:null}<Account name={name} providers={providers} linked={linked} snapshot={snapshot}
      observedTotal={observedTotal}/></>});
}
export function renderNotice(title:string,message:string){
  return renderPage({title,kind:"notice",eyebrow:"Account access",children:<Notice message={message}/>});
}

export function renderSettings(identity?:string,deletion?:"available"|"protected",remoteEditing=false){
  return renderPage({title:"Security settings",kind:"settings",eyebrow:"Workspace / Security",
    summary:"One place to review your account, connected computers and AI permissions.",
    userEmail:identity,children:<SettingsHome identity={identity} deletion={deletion} remoteEditing={remoteEditing}/>});
}
