import {AsyncLocalStorage} from "node:async_hooks";

export const appearances=["dark","light","system"] as const;
export type Appearance=typeof appearances[number];
/** Until a person chooses, follow the setting of their computer. */
export const defaultAppearance:Appearance="system";
export const appearanceContext=new AsyncLocalStorage<Appearance>();
export const adminNavContext=new AsyncLocalStorage<boolean>();
const cookieName="kicad-appearance";

function validAppearance(value:string|null|undefined):value is Appearance {
  return value==="dark"||value==="light"||value==="system";
}
export function readAppearance(cookie:string|undefined):Appearance {
  const values=(cookie??"").split(";").map(part=>part.trim())
    .filter(part=>part.startsWith(cookieName+"=")).map(part=>part.slice(cookieName.length+1));
  return values.length===1&&validAppearance(values[0])?values[0]:defaultAppearance;
}
export function appearanceCookie(mode:Appearance,origin:string):string {
  return cookieName+"="+mode+"; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"+
    (origin.startsWith("https://")?"; Secure":"");
}
export function appearanceSelection(body:string):{mode:Appearance;returnTo:"/"|"/settings"}|null {
  if(body.length>128)return null;
  const fields=new URLSearchParams(body);
  const mode=fields.get("theme"),returnTo=fields.get("return_to");
  if([...fields].length!==2||!validAppearance(mode)||(returnTo!=="/"&&returnTo!=="/settings"))return null;
  return {mode,returnTo};
}
