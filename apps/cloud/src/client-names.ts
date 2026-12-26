import type {BrowserIdentity} from "./browser.js";
import {clientHostName} from "./workspace-view.js";

/** The name an AI app registered with, or null when the provider does not know one. */
export async function registeredClientName(identity:Pick<BrowserIdentity,"handler">,origin:string,
  clientId:string,cookie:string):Promise<string|null>{
  const reply=await identity.handler(new Request(
    origin+"/api/auth/oauth2/public-client?client_id="+encodeURIComponent(clientId),{headers:{Cookie:cookie}}));
  const meta:unknown=reply.ok?await reply.json():null;
  if(!meta||typeof meta!=="object"||!("client_id" in meta)||meta.client_id!==clientId||
    !("client_name" in meta)||typeof meta.client_name!=="string"||!meta.client_name)return null;
  // Gemini registers as "Google". Say which Google product it is.
  const known=clientHostName(clientId);
  return known.startsWith(meta.client_name+" ")?known:meta.client_name;
}
/** Names for a page. A failed lookup only costs the nicer name, never the page. */
export async function clientNames(identity:Pick<BrowserIdentity,"handler">,origin:string,
  clientIds:ReadonlyArray<string>,cookie:string):Promise<Map<string,string>>{
  const rows=await Promise.all(clientIds.map(async clientId=>{
    let name:string|null=null;
    try{name=await registeredClientName(identity,origin,clientId,cookie);}
    catch{/* The host name below is still correct. */}
    return [clientId,name??clientHostName(clientId)] as const;
  }));
  return new Map(rows);
}
