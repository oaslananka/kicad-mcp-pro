import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {createWindowsInstallerLocation,windowsInstallerUrl,windowsInstallerVersion} from "../src/windows-installer.js";

const releases="https://github.com/oaslananka/kicad-mcp-pro/releases";
function github(status:()=>number){
  const calls:string[]=[];
  const request=((url:string,init:RequestInit)=>{
    calls.push(String(init.method)+" "+url);
    const code=status();
    return code===0?Promise.reject(new Error("offline")):Promise.resolve(new Response(null,{status:code}));
  }) as unknown as typeof fetch;
  return {calls,request};
}

test("the download is the installer of the released version",()=>{
  const project=readFileSync(new URL("../../../pyproject.toml",import.meta.url),"utf8");
  assert.equal(windowsInstallerVersion,/^version = "([^"]+)"/m.exec(project)?.[1]);
  const setup=readFileSync(new URL("../../../packaging/windows/installer.iss",import.meta.url),"utf8");
  assert.match(setup,/OutputBaseFilename=KiCadMcpPro-Setup-\{#AppVersion\}/);
  assert.ok(windowsInstallerUrl.endsWith(`/mcp-server-v${windowsInstallerVersion}/KiCadMcpPro-Setup-${windowsInstallerVersion}.exe`));
});

test("a published installer is checked once",async()=>{
  const {calls,request}=github(()=>302);
  const location=createWindowsInstallerLocation(request);
  assert.deepEqual(await Promise.all([location(),location()]),[windowsInstallerUrl,windowsInstallerUrl]);
  assert.equal(await location(),windowsInstallerUrl);
  assert.deepEqual(calls,["HEAD "+windowsInstallerUrl]);
});

test("a missing installer leads to the release list and is checked again later",async()=>{
  let status=404;
  let time=0;
  const {calls,request}=github(()=>status);
  const location=createWindowsInstallerLocation(request,()=>time);
  assert.equal(await location(),releases);
  time=59_000;
  assert.equal(await location(),releases);
  assert.equal(calls.length,1);
  status=0;
  time=60_000;
  assert.equal(await location(),releases);
  status=302;
  time=120_000;
  assert.equal(await location(),windowsInstallerUrl);
  assert.equal(calls.length,3);
});
