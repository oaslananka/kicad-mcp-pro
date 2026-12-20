import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFile, mkdtemp, mkdir, writeFile, symlink, unlink, rm, rename } from "node:fs/promises";
import { tmpdir } from "node:os";
import net from "node:net";
import { request } from "node:http";
import path from "node:path";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { fileURLToPath } from "node:url";

import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function fixtureInlineScript(html) {
  // These checked-in widgets use a single literal, unadorned <script> tag.
  // Refuse malformed fixtures instead of regex-filtering arbitrary HTML tags.
  const openTag = "<script>";
  const start = html.indexOf(openTag);
  assert.notEqual(start, -1, "Widget fixture must contain an inline script");
  const scriptStart = start + openTag.length;
  const end = html.indexOf("</script>", scriptStart);
  assert.notEqual(end, -1, "Widget fixture inline script must be closed");
  return html.slice(scriptStart, end);
}
const EXPECTED_TOOLS = [
  "analyze_uploaded_kicad_project",
  "explain_drc_report",
  "explain_erc_report",
  "generate_agent_config",
  "generate_manufacturing_readiness_report",
  "search_kicad_knowledge",
];
const WIDGETS = [
  "kicad-dashboard.html",
  "project-review.html",
  "manufacturing-report.html",
];

async function freePort() {
  return await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close((error) => error ? reject(error) : resolve(port));
    });
  });
}

async function startServer() {
  const port = await freePort();
  const child = spawn(process.execPath, ["--enable-source-maps", "test/server-fixture.mjs"], {
    cwd: APP_ROOT,
    env: { ...process.env, HOST: "127.0.0.1", PORT: String(port) },
    stdio: ["ignore", "pipe", "pipe", "ipc"],
  });
  let output = "";
  child.stdout.on("data", (chunk) => { output += chunk.toString(); });
  child.stderr.on("data", (chunk) => { output += chunk.toString(); });

  const deadline = Date.now() + 10_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`ChatGPT app exited before startup:\n${output}`);
    }
    try {
      const response = await fetch(`http://127.0.0.1:${port}/`);
      if (response.ok) return { child, port };
    } catch {
      // Startup race; retry until the deadline.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  child.kill();
  throw new Error(`ChatGPT app did not start:\n${output}`);
}

async function stopServer(child) {
  if (child.exitCode !== null || child.signalCode !== null) {
    assert.equal(child.exitCode, 0, "Smoke server exited unexpectedly");
    return;
  }
  const exited = once(child, "exit", { signal: AbortSignal.timeout(3_000) });
  try {
    child.disconnect();
    const [code] = await exited;
    assert.equal(code, 0, "Smoke server must exit normally to flush coverage");
  } catch (error) {
    child.kill();
    throw error;
  }
}

async function connect(port) {
  const client = new Client({ name: "chatgpt-app-smoke", version: "1.0.0" });
  const transport = new StreamableHTTPClientTransport(
    new URL(`http://127.0.0.1:${port}/mcp`),
  );
  await client.connect(transport);
  return client;
}

async function verifyPublicSafeContract(port, packageMetadata) {
  const client = await connect(port);
  try {
    assert.deepEqual(client.getServerVersion(), {
      name: "KiCad MCP Pro",
      version: packageMetadata.version,
    });

    const listed = await client.listTools();
    assert.deepEqual(listed.tools.map((tool) => tool.name).sort(), EXPECTED_TOOLS);
    for (const tool of listed.tools) {
      assert.equal(tool.annotations?.readOnlyHint, true, `${tool.name} must be read-only`);
      assert.equal(tool.annotations?.destructiveHint, false, `${tool.name} must be non-destructive`);
      assert.equal(tool.annotations?.idempotentHint, true, `${tool.name} must be idempotent`);
      assert.equal(
        tool.annotations?.openWorldHint,
        tool.name === "search_kicad_knowledge",
        `${tool.name} open-world annotation drifted`,
      );
    }

    const drc = await client.callTool({
      name: "explain_drc_report",
      arguments: { reportText: "[error] clearance: track too close" },
    });
    const drcText = drc.content?.find((item) => item.type === "text")?.text ?? "";
    assert.match(drcText, /DRC Report Summary/);
    assert.match(drcText, /Errors:\*\* 1/);
  } finally {
    await client.close();
  }

  for (const widget of WIDGETS) {
    const response = await fetch(`http://127.0.0.1:${port}/widgets/${widget}`);
    assert.equal(response.status, 200, `${widget} must be served`);
    const body = await response.text();
    assert.match(body, /<!DOCTYPE html>/i);
    assert.match(body, /postMessage|mcp-tool-result/i);
  }
}

test("public-safe ChatGPT app contract survives process restart", async () => {
  const packageMetadata = JSON.parse(
    await readFile(path.join(APP_ROOT, "package.json"), "utf8"),
  );

  const first = await startServer();
  try {
    await verifyPublicSafeContract(first.port, packageMetadata);
  } finally {
    await stopServer(first.child);
  }

  const second = await startServer();
  try {
    const client = await connect(second.port);
    await client.close();
  } finally {
    await stopServer(second.child);
  }
});

async function analyze(port, projectDir) {
  // Only the port allocated by startServer is variable. No URL comes from
  // the project fixture; the test never follows a redirect.
  assert.ok(Number.isInteger(port) && port > 0 && port <= 65535);
  const body = JSON.stringify({projectDir});
  return new Promise((resolve, reject) => {
    const req = request({
      hostname: "127.0.0.1", port, path: "/api/analyze", method: "POST",
      headers: {"Content-Type": "application/json", "Content-Length": Buffer.byteLength(body)},
      timeout: 5000,
    }, (res) => {
      let response = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => { response += chunk; });
      res.on("error", reject);
      res.on("end", () => resolve({status: res.statusCode, json: () => JSON.parse(response)}));
    });
    req.on("timeout", () => req.destroy(new Error("Local analysis test timed out")));
    req.on("error", reject);
    req.end(body);
  });
}

test("uploaded project analysis stays within the selected project directory", {
  skip: process.platform === "win32" ? "Requires local symlink support" : false,
}, async () => {
  const fixture = await mkdtemp(path.join(tmpdir(), "kcp-app-containment-"));
  const selected = path.join(fixture, "selected");
  const adjacent = path.join(fixture, "adjacent");
  const nested = path.join(fixture, "nested");
  let server;
  let client;
  try {
    await Promise.all([mkdir(selected), mkdir(adjacent), mkdir(nested)]);
    const project = path.join(selected, "sample.kicad_proj");
    const board = path.join(selected, "sample.kicad_pcb");
    const adjacentBoard = path.join(adjacent, "sample.kicad_pcb");
    await writeFile(project, '{"fixture":"selected"}');
    await writeFile(board, '{"footprint":[{},{}]}');
    await writeFile(adjacentBoard, '{"footprint":[{},{},{},{},{},{},{}]}');
    await writeFile(path.join(adjacent, "other.kicad_proj"), '{"fixture":"adjacent"}');
    server = await startServer();
    client = await connect(server.port);
    const valid = await analyze(server.port, selected);
    assert.equal(valid.status, 200);
    assert.equal((await valid.json()).metadata.fixture, "selected");
    const cached = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"sample"}});
    assert.equal(cached.structuredContent.boardPresent, true);
    await unlink(board);
    await symlink(adjacentBoard, board);
    const invalid = await analyze(server.port, selected);
    assert.equal(invalid.status, 400, "A sibling outside the selected directory must not be accepted");
    const stale = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"sample"}});
    assert.equal(stale.isError, true);
    assert.doesNotMatch(stale.content[0].text, /Components:/);
    const direct = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:selected}});
    assert.equal(direct.isError, true);
    assert.doesNotMatch(direct.content[0].text, /Components:/);
    const inner = path.join(nested, "inner");
    await mkdir(inner);
    await symlink(path.join(adjacent, "other.kicad_proj"), path.join(inner, "nested.kicad_proj"));
    assert.equal((await analyze(server.port, nested)).status, 400);
    await unlink(path.join(inner, "nested.kicad_proj"));
    await writeFile(path.join(inner, "nested.kicad_proj"), '{"fixture":"nested"}');
    const regular = await analyze(server.port, nested);
    assert.equal(regular.status, 200);
    const nestedProject = await regular.json();
    assert.equal(nestedProject.metadata.fixture, "nested");
    assert.equal(nestedProject.boardPath, null);
    assert.equal(nestedProject.schematicPath, null);
  } finally {
    if (client) await client.close();
    if (server) await stopServer(server.child);
    await rm(fixture, {recursive: true, force: true});
  }
});

test("ordinary project files and missing siblings remain supported on all platforms", async () => {
  const fixture = await mkdtemp(path.join(tmpdir(), "kcp-app-regular-"));
  let server;
  let client;
  try {
    const project = path.join(fixture, "regular.kicad_proj");
    const board = path.join(fixture, "regular.kicad_pcb");
    await writeFile(project, '{"fixture":"regular"}');
    server = await startServer();
    client = await connect(server.port);
    const invalidDirectory = await analyze(server.port, project);
    assert.equal(invalidDirectory.status, 400);
    assert.equal((await invalidDirectory.json()).error, "projectDir: path must be a directory");
    const invalidDirect = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:project}});
    assert.match(invalidDirect.content[0].text, /not found/);
    assert.doesNotMatch(invalidDirect.content[0].text, /Components:/);
    const missing = await analyze(server.port, fixture);
    assert.equal(missing.status, 200);
    assert.equal((await missing.json()).boardPath, null);
    const cachedMissing = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"regular"}});
    assert.match(cachedMissing.content[0].text, /Board: N\/A/);
    assert.doesNotMatch(cachedMissing.content[0].text, /Components:/);
    const directMissing = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:fixture}});
    assert.equal(directMissing.structuredContent.boardPresent, false);
    await writeFile(board, '{"footprint":[{}],"setup":{"board_thickness":1.6}}');
    assert.equal((await analyze(server.port, fixture)).status, 200);
    const valid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"regular"}});
    assert.equal(valid.structuredContent.boardPresent, true);
    assert.equal(valid.structuredContent.components, null);
    const directValid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:fixture}});
    assert.equal(directValid.structuredContent.boardPresent, true);
    await unlink(board);
    await mkdir(board);
    assert.equal((await analyze(server.port, fixture)).status, 400);
    const invalid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"regular"}});
    assert.doesNotMatch(invalid.content[0].text, /Components:/);
    assert.match(invalid.content[0].text, /not found/);
  } finally {
    if (client) await client.close();
    if (server) await stopServer(server.child);
    await rm(fixture, {recursive:true,force:true});
  }
});

test("a cached project directory cannot be redirected through a directory link", async () => {
  const fixture = await mkdtemp(path.join(tmpdir(), "kcp-app-dir-link-"));
  const selected = path.join(fixture, "selected");
  const adjacent = path.join(fixture, "adjacent");
  let server;
  let client;
  try {
    await Promise.all([mkdir(selected), mkdir(adjacent)]);
    await writeFile(path.join(selected, "directory.kicad_proj"), "{}");
    await writeFile(path.join(selected, "directory.kicad_pcb"), '{"footprint":[{}]}');
    await writeFile(path.join(adjacent, "directory.kicad_pcb"), '{"footprint":[{},{},{}]}');
    server = await startServer();
    client = await connect(server.port);
    assert.equal((await analyze(server.port, selected)).status, 200);
    const valid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"directory"}});
    assert.equal(valid.structuredContent.boardPresent, true);
    await rename(selected, path.join(fixture, "original"));
    await symlink(adjacent, selected, process.platform === "win32" ? "junction" : "dir");
    const stale = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"directory"}});
    assert.match(stale.content[0].text, /not found/);
    assert.doesNotMatch(stale.content[0].text, /Components:/);
  } finally {
    if (client) await client.close();
    if (server) await stopServer(server.child);
    await rm(fixture, {recursive:true,force:true});
  }
});

test("real KiCad project produces explicit unavailable metrics, never fabricated zero counts", async () => {
  const fixture = await mkdtemp(path.join(tmpdir(), "kcp-app-real-project-"));
  const source = path.resolve(APP_ROOT, "../../../packages/kicad-fixtures/fixtures/clean-led-kicad10");
  let server;
  let client;
  try {
    for (const ext of ["kicad_pro", "kicad_pcb", "kicad_sch"]) {
      const name = "clean-led-kicad10." + ext;
      await writeFile(path.join(fixture, name), await readFile(path.join(source, name)));
    }
    server = await startServer();
    client = await connect(server.port);
    const discovered = await analyze(server.port, fixture);
    assert.equal(discovered.status, 200);
    assert.equal((await discovered.json()).name, "clean-led-kicad10");
    for (const fileId of [fixture, "clean-led-kicad10"]) {
      const result = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId}});
      assert.equal(result.isError ?? false, false);
      assert.equal(result.structuredContent.project, "clean-led-kicad10");
      assert.equal(result.structuredContent.boardPresent, true);
      assert.equal(result.structuredContent.schematicPresent, true);
      assert.equal(result.structuredContent.analysisStatus, "not_evaluated");
      assert.equal(result.structuredContent.components, null);
      assert.equal(result.structuredContent.layers, null);
      assert.equal(result.structuredContent.drcErrors, null);
      assert.equal(result.structuredContent.ercErrors, null);
      assert.doesNotMatch(result.content[0].text, /Components: 0|Layers: 0/);
    }
    const metadata = path.join(fixture, "clean-led-kicad10.kicad_pro");
    for (const invalid of ["null", "[]", "{bad"]) {
      await writeFile(metadata, invalid);
      assert.equal((await analyze(server.port, fixture)).status, 400);
      const rejected = await client.callTool({
        name:"analyze_uploaded_kicad_project",arguments:{fileId:"clean-led-kicad10"}
      });
      assert.equal(rejected.isError, true);
      assert.equal(rejected.structuredContent, undefined);
    }
  } finally {
    if (client) await client.close();
    if (server) await stopServer(server.child);
    await rm(fixture, {recursive:true,force:true});
  }
});

test("widget fixture script extraction rejects missing or unclosed tags", () => {
  assert.throws(() => fixtureInlineScript("<div></div>"), /must contain an inline script/);
  assert.throws(() => fixtureInlineScript("<script>only opening"), /must be closed/);
  assert.equal(fixtureInlineScript("<script>const count = 42;</script>"), "const count = 42;");
});

test("dashboard cannot pass missing or invalid check evidence and clears stale metrics", async () => {
  const html = await readFile(new URL("../public/kicad-dashboard.html", import.meta.url), "utf8");
  const script = fixtureInlineScript(html);
  const nodes = new Map();
  const element = () => ({textContent:"",className:"",innerHTML:"",addEventListener(){},appendChild(){}});
  const get = id => { if(!nodes.has(id)) nodes.set(id,element()); return nodes.get(id); };
  const window = {addEventListener(){}};
  window.parent = {postMessage(){assert.fail("Widget must not invoke tools without a selected project");}};
  const context = {window,document:{getElementById:get,createElement:element}};
  runInNewContext(script,context);
  const update = data => context.updateDashboard(data);
  update({project:"verified",components:3,ercErrors:0,drcErrors:0,unrouted:0});
  assert.equal(get("healthBadge").textContent,"PASS");
  for (const invalid of [undefined,null,-1,0.5,"0","invalid"]) {
    update({project:"unverified",ercErrors:invalid,drcErrors:0,unrouted:0});
    assert.notEqual(get("healthBadge").textContent,"PASS");
    assert.doesNotMatch(get("issueList").innerHTML,/badge-ok/);
  }
  update({project:"partial",drcErrors:2});
  assert.equal(get("healthBadge").textContent,"2 ISSUES");
  assert.match(get("qualityStatus").textContent,/Unknown ERC/);
  update("invalid payload");
  assert.equal(get("boardName").textContent,"—");
  assert.equal(get("componentCount").textContent,"—");
});

test("same-named uploads do not silently replace another project's identity", async () => {
  const fixture = await mkdtemp(path.join(tmpdir(), "kcp-app-identity-"));
  let server;
  let client;
  try {
    const a = path.join(fixture, "a");
    const b = path.join(fixture, "b");
    await Promise.all([mkdir(a), mkdir(b)]);
    await writeFile(path.join(a, "same.kicad_pro"), "{}");
    await writeFile(path.join(b, "same.kicad_pro"), "{}");
    await writeFile(path.join(a, "same.kicad_pcb"), "(kicad_pcb)");
    await writeFile(path.join(b, "same.kicad_sch"), "(kicad_sch)");
    server = await startServer();
    client = await connect(server.port);
    const first = await (await analyze(server.port, a)).json();
    const second = await (await analyze(server.port, b)).json();
    assert.equal(first.name, second.name);
    const ambiguous = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"same"}});
    assert.equal(ambiguous.isError, true);
    assert.match(ambiguous.content[0].text,/ambiguous/);
    assert.equal((await analyze(server.port, a)).status, 200);
    const stillAmbiguous = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"same"}});
    assert.equal(stillAmbiguous.isError, true);
    for (const [dir, board, sch] of [[a,true,false],[b,false,true]]) {
      const result = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:dir}});
      assert.equal(result.structuredContent.boardPresent, board);
      assert.equal(result.structuredContent.schematicPresent, sch);
    }
  } finally {
    if (client) await client.close();
    if (server) await stopServer(server.child);
    await rm(fixture, {recursive:true,force:true});
  }
});

test("manufacturing checklist cannot certify release from caller assertions", async () => {
  const server = await startServer();
  const client = await connect(server.port);
  try {
    const args = {drcErrors:0,ercErrors:0,hasBom:true,hasGerbers:true};
    const call = arguments_ => client.callTool({name:"generate_manufacturing_readiness_report",arguments:arguments_});
    const result = await call(args);
    assert.equal(result.isError ?? false,false);
    assert.equal(result.structuredContent.analysisStatus,"reported_only");
    assert.equal(result.structuredContent.mfg_ok,null);
    assert.equal(result.structuredContent.dfm_ok,null);
    assert.equal(result.structuredContent.drill_ok,null);
    assert.equal(result.structuredContent.drc_ok,true);
    assert.equal(result.structuredContent.erc_ok,true);
    assert.doesNotMatch(result.content[0].text,/\*\*Ready for manufacturing\*\*/);
    assert.match(result.content[0].text,/not independently verified/i);
    for (const invalid of [-1,0.5,Number.MAX_SAFE_INTEGER+1]) {
      const denied = await call({...args,drcErrors:invalid});
      assert.equal(denied.isError,true);
    }
    const missing = await call({...args,hasBom:false,ercErrors:2});
    assert.equal(missing.structuredContent.bom_ok,false);
    assert.equal(missing.structuredContent.erc_ok,false);
  } finally {
    await client.close();
    await stopServer(server.child);
  }
});

test("manufacturing widget never certifies production and clears old reported checks on errors", async () => {
  const html = await readFile(new URL("../public/manufacturing-report.html",import.meta.url),"utf8");
  const script = fixtureInlineScript(html);
  const nodes = new Map();
  const get = id => {
    if(!nodes.has(id)) nodes.set(id,{textContent:"",innerHTML:"",className:"",style:{},classList:{toggle(){},add(){}},setAttribute(){},addEventListener(){}});
    return nodes.get(id);
  };
  let onMessage;
  const window = {addEventListener(_name,fn){onMessage=fn;}};
  window.parent={postMessage(){assert.fail("Must not request readiness without inputs");}};
  const context={window,document:{getElementById:get}};
  runInNewContext(script,context);
  context.updateReport({erc_ok:true,drc_ok:true,bom_ok:true,gerbers_ok:true});
  assert.equal(get("completedCount").textContent,"4");
  assert.equal(get("progressBar").value,4);
  assert.equal(get("progressBar").max,10);
  assert.match(html,/<progress[^>]+id="progressBar"/);
  assert.match(get("verdictHeading").textContent,/unverified|incomplete/i);
  context.updateReport({erc_ok:true,drc_ok:true,dfm_ok:true,mfg_ok:true,gerbers_ok:true,drill_ok:true,bom_ok:true,place_ok:true,step_ok:true,pdf_ok:true});
  assert.notEqual(get("verdictHeading").textContent,"Manufacturing Ready");
  assert.match(get("verdictText").textContent,/not independently verified/i);
  onMessage({source:window.parent,data:{type:"mcp-tool-result",result:{isError:true}}});
  assert.equal(get("completedCount").textContent,"0");
  assert.equal(get("progressBar").value,0);
  assert.doesNotMatch(get("qualityGateList").innerHTML,/status-label pass/);
});
