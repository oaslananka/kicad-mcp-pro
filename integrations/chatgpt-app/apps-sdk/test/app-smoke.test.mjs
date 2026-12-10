import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFile, mkdtemp, mkdir, writeFile, symlink, unlink, rm, rename } from "node:fs/promises";
import { tmpdir } from "node:os";
import net from "node:net";
import { request } from "node:http";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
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
    assert.match(cached.content[0].text, /Components: 2/);
    await unlink(board);
    await symlink(adjacentBoard, board);
    const invalid = await analyze(server.port, selected);
    assert.equal(invalid.status, 400, "A sibling outside the selected directory must not be accepted");
    const stale = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"sample"}});
    assert.match(stale.content[0].text, /not found|Upload a KiCad project archive/);
    assert.doesNotMatch(stale.content[0].text, /Components:/);
    const direct = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:selected}});
    assert.match(direct.content[0].text, /not found/);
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
    assert.match(directMissing.content[0].text, /Board file not found in archive/);
    await writeFile(board, '{"footprint":[{}],"setup":{"board_thickness":1.6}}');
    assert.equal((await analyze(server.port, fixture)).status, 200);
    const valid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:"regular"}});
    assert.match(valid.content[0].text, /Components: 1/);
    assert.match(valid.content[0].text, /Board Thickness: 1\.6mm/);
    const directValid = await client.callTool({name:"analyze_uploaded_kicad_project",arguments:{fileId:fixture}});
    assert.match(directValid.content[0].text, /Components: 1/);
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
    assert.match(valid.content[0].text, /Components: 1/);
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
