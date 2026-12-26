/** The Windows app is an asset of the server release with the same version. */
export const windowsInstallerVersion="4.39.0"; // x-release-please-version
const releases="https://github.com/oaslananka/kicad-mcp-pro/releases";
export const windowsInstallerUrl=
  `${releases}/download/mcp-server-v${windowsInstallerVersion}/KiCadMcpPro-Setup-${windowsInstallerVersion}.exe`;
const recheckAfterMs=60_000;

/**
 * Resolves where the download button leads. A release builds its installer after
 * the site is already updated; until then people see the release list, which still
 * offers the previous installer, instead of a missing file.
 */
export function createWindowsInstallerLocation(
  request:typeof fetch=fetch,now:()=>number=Date.now
):()=>Promise<string>{
  let published=false;
  let checkedAt=Number.NEGATIVE_INFINITY;
  let pending:Promise<void>|undefined;
  const check=async():Promise<void>=>{
    checkedAt=now();
    try{
      const reply=await request(windowsInstallerUrl,{method:"HEAD",redirect:"manual",signal:AbortSignal.timeout(3_000)});
      published=reply.status===302||reply.status===200;
    }catch{/* GitHub is unreachable; the release list is the safe answer. */}
  };
  return async()=>{
    if(!published&&(pending||now()-checkedAt>=recheckAfterMs)){
      pending??=check().finally(()=>{pending=undefined;});
      await pending;
    }
    return published?windowsInstallerUrl:releases;
  };
}
