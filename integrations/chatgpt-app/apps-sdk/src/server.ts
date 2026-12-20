/**
 * KiCad MCP ChatGPT App — Remote MCP Server
 *
 * Public-safe read-only project file inspection and report interpretation.
 * Does not establish native KiCad analysis or a remote workstation relay.
 *
 * Also serves 3 UI widgets:
 *   - /widgets/dashboard       — Board overview, layers, component count
 *   - /widgets/project-review  — DRC/ERC issues grouped by severity
 *   - /widgets/manufacturing   — Step-by-step release checklist
 */

import express, { type Request, type Response } from "express";
import rateLimit from "express-rate-limit";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { z } from "zod";
import { closeSync, constants, existsSync, fstatSync, lstatSync, openSync, readFileSync, realpathSync } from "node:fs";
import { readdir } from "node:fs/promises";
import { isAbsolute, join, normalize, relative, resolve, sep } from "node:path";
import { spawn } from "node:child_process";
import { tmpdir } from "node:os";

// ---------------------------------------------------------------------------
// Security — safe workspace resolution and rate limiting
// ---------------------------------------------------------------------------

const ALLOWED_EXTENSIONS = new Set([
  ".kicad_pro", ".kicad_proj", ".kicad_pcb", ".kicad_sch",
  ".zip", ".gz", ".tar",
  ".json",
]);

const RATE_LIMIT_WINDOW_MS = 60_000;
const RATE_LIMIT_MAX_REQUESTS = 120;

/**
 * Optional, deployment-specific roots for uploaded/cached projects.
 *
 * ChatGPT Apps should normally hand this server temp/extracted directories.
 * Production deployments that persist uploads elsewhere can set a platform
 * path-list here (":" on POSIX, ";" on Windows).  The OS temp directory is
 * always allowed so test/upload sandboxes keep working without extra config.
 */
const CONFIGURED_UPLOAD_ROOTS = (process.env.KICAD_MCP_UPLOAD_ROOTS || "")
  .split(process.platform === "win32" ? ";" : ":")
  .map((entry) => entry.trim())
  .filter(Boolean);

type SafeFsPath = string & { readonly __safeFsPath: unique symbol };

function asSafeFsPath(pathValue: string): SafeFsPath {
  return pathValue as SafeFsPath;
}

function canonicalizePath(pathValue: string): string {
  return normalize(resolve(pathValue));
}

function canonicalizeExistingPath(pathValue: string): string {
  return canonicalizePath(realpathSync(pathValue));
}

function allowedWorkspaceRoots(): string[] {
  return [tmpdir(), ...CONFIGURED_UPLOAD_ROOTS]
    .map(canonicalizePath)
    .filter((root) => existsSync(root))
    .map(canonicalizeExistingPath);
}

function isWithinRoot(root: string, candidate: string): boolean {
  const rel = relative(root, candidate);
  return rel === "" || (rel !== "" && !rel.startsWith("..") && !isAbsolute(rel));
}

function assertAllowedRealPath(candidate: string, label: string): SafeFsPath {
  const canonical = canonicalizeExistingPath(candidate);
  const roots = allowedWorkspaceRoots();
  if (roots.some((root) => isWithinRoot(root, canonical))) {
    return asSafeFsPath(canonical);
  }
  throw new Error(`${label}: path is outside allowed upload roots`);
}

/** Recheck the canonical path before every access, including cached paths.
 * Upload storage must not be concurrently writable by untrusted processes.
 * These checks do not provide an OS-level sandbox for hostile directory races.
 */
function assertUnchangedPath(pathValue: SafeFsPath): void {
  if (assertAllowedRealPath(pathValue, "workspace path") !== pathValue) {
    throw new Error("Workspace path has changed");
  }
}

function safeReadUtf8(pathValue: SafeFsPath): string {
  const canonical = assertAllowedRealPath(pathValue, "workspace file");
  if (canonical !== pathValue) throw new Error("Workspace path has changed");
  const root = allowedWorkspaceRoots().find((value) => isWithinRoot(value, canonical));
  if (!root || !canonical.startsWith(root.endsWith(sep) ? root : root + sep)) {
    throw new Error("Workspace file is outside allowed upload roots");
  }
  const before = lstatSync(canonical);
  if (!before.isFile()) throw new Error("Expected a regular project file");
  // On platforms supporting them, reject a final-component link or a
  // blocking special file even if it appeared after the lstat check.
  const flags = process.platform === "win32"
    ? constants.O_RDONLY
    : constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK;
  // The canonical path has passed the immediate root and regular-file checks;
  // the opened descriptor must still match the inspected identity below.
  // eslint-disable-next-line security/detect-non-literal-fs-filename
  const fd = openSync(canonical, flags);
  try {
    const opened = fstatSync(fd);
    if (!opened.isFile() || opened.dev !== before.dev || opened.ino !== before.ino) {
      throw new Error("Project file identity changed");
    }
    // The argument is an opened descriptor with verified regular-file identity,
    // not a request-controlled pathname.
    // eslint-disable-next-line security/detect-non-literal-fs-filename
    return readFileSync(fd, "utf-8");
  } finally {
    closeSync(fd);
  }
}

async function safeReadDir(pathValue: SafeFsPath, notDirectoryMessage = "Expected a project directory") {
  const canonical = assertAllowedRealPath(pathValue, "workspace directory");
  if (canonical !== pathValue) throw new Error("Workspace path has changed");
  const root = allowedWorkspaceRoots().find((value) => isWithinRoot(value, canonical));
  if (!root || (canonical !== root && !canonical.startsWith(root.endsWith(sep) ? root : root + sep))) {
    throw new Error("Workspace directory is outside allowed upload roots");
  }
  // Canonical allowlisted path revalidated immediately above.
  // eslint-disable-next-line security/detect-non-literal-fs-filename
  if (!lstatSync(canonical).isDirectory()) throw new Error(notDirectoryMessage);
  // eslint-disable-next-line security/detect-non-literal-fs-filename
  return readdir(canonical, { withFileTypes: true });
}

function assertPathSegmentSafe(userPath: string, label: string): void {
  if (typeof userPath !== "string" || userPath.length === 0) {
    throw new Error(`${label}: path must be a non-empty string`);
  }
  if (userPath.includes("\u0000")) {
    throw new Error(`${label}: path contains null byte`);
  }
  if (/[%]2[ef]/i.test(userPath) || /[%]5c/i.test(userPath)) {
    throw new Error(`${label}: path contains URL-encoded traversal`);
  }
  if (userPath.replace(/\\/g, "/").split("/").includes("..")) {
    throw new Error(`${label}: directory traversal detected`);
  }
}

/**
 * Resolve a user-supplied project path into an allowlisted workspace path.
 * All file-system operations must use this returned canonical path, not the raw
 * request parameter.  This keeps CodeQL-visible file access anchored under
 * explicit upload roots and blocks arbitrary absolute path reads.
 */
function resolveSafeWorkspacePath(userPath: string, label: string): SafeFsPath {
  assertPathSegmentSafe(userPath, label);

  const roots = allowedWorkspaceRoots();
  if (roots.length === 0) {
    throw new Error(`${label}: no allowed upload roots are available`);
  }

  const candidate = isAbsolute(userPath)
    ? canonicalizePath(userPath)
    : canonicalizePath(join(roots[0], userPath));
  return assertAllowedRealPath(candidate, label);
}

function resolveSafeChild(parent: SafeFsPath, childName: string, label: string): SafeFsPath {
  assertPathSegmentSafe(childName, label);
  assertUnchangedPath(parent);
  const candidate = canonicalizePath(join(parent, childName));
  if (!isWithinRoot(parent, candidate) || candidate === parent) {
    throw new Error(`${label}: child path escapes parent directory`);
  }
  const safe = assertAllowedRealPath(candidate, label);
  if (safe !== candidate || !isWithinRoot(parent, safe)) {
    throw new Error(`${label}: linked project path is not allowed`);
  }
  return safe;
}

function resolveProjectSibling(projectPath: SafeFsPath, extension: string): SafeFsPath | null {
  if (!ALLOWED_EXTENSIONS.has(extension)) {
    throw new Error(`Unsupported KiCad project extension: ${extension}`);
  }
  assertUnchangedPath(projectPath);
  const projectDir = assertAllowedRealPath(resolve(projectPath, ".."), "project directory");
  const sibling = canonicalizePath(projectPath.replace(/\.kicad_pro(?:j)?$/, extension));
  if (!isWithinRoot(projectDir, sibling) || sibling === projectDir) {
    throw new Error("Project sibling path escapes project directory");
  }
  // Missing siblings are represented by null, never branded unchecked paths.
  // Only inspect metadata of a fixed-extension sibling under the revalidated
  // project parent. lstat does not follow a final-component symlink.
  // eslint-disable-next-line security/detect-non-literal-fs-filename
  const info = lstatSync(sibling, { throwIfNoEntry: false });
  if (!info) return null;
  if (!info.isFile()) throw new Error("Expected a regular project sibling");
  const safe = assertAllowedRealPath(sibling, "project sibling");
  if (safe !== sibling || !isWithinRoot(projectDir, safe)) {
    throw new Error("Linked project sibling is not allowed");
  }
  return safe;
}

const analyzeRateLimiter = rateLimit({
  windowMs: RATE_LIMIT_WINDOW_MS,
  limit: RATE_LIMIT_MAX_REQUESTS,
  standardHeaders: "draft-7",
  legacyHeaders: false,
  message: { error: "Too many requests. Please slow down." },
});

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

const PORT = parseInt(process.env.PORT || "8765", 10);
const HOST = process.env.HOST || "0.0.0.0";
const KICAD_MCP_CMD = process.env.KICAD_MCP_CMD || "kicad-mcp-pro";
const STATIC_DIR = resolve(import.meta.dirname, "..", "public");
const APP_PACKAGE = JSON.parse(
  readFileSync(resolve(import.meta.dirname, "..", "package.json"), "utf8"),
) as { version: string };
const APP_NAME = "KiCad MCP Pro";
const APP_VERSION = APP_PACKAGE.version;
const LOCAL_READ_ONLY_ANNOTATIONS = {
  readOnlyHint: true,
  destructiveHint: false,
  idempotentHint: true,
  openWorldHint: false,
} as const;
const OPEN_WORLD_READ_ONLY_ANNOTATIONS = {
  ...LOCAL_READ_ONLY_ANNOTATIONS,
  openWorldHint: true,
} as const;

// ---------------------------------------------------------------------------
// Helpers — KiCad project parsing
// ---------------------------------------------------------------------------

interface KiCadProject {
  name: string;
  path: SafeFsPath;
  boardPath: SafeFsPath | null;
  schematicPath: SafeFsPath | null;
  metadata: Record<string, unknown>;
}

function parseKiCadProj(path: SafeFsPath): Record<string, unknown> {
  const metadata: unknown = JSON.parse(safeReadUtf8(path));
  if (metadata === null || typeof metadata !== "object" || Array.isArray(metadata)) {
    throw new Error("Invalid KiCad project metadata");
  }
  return metadata as Record<string, unknown>;
}

function isProjectFile(name: string): boolean {
  return name.endsWith(".kicad_pro") || name.endsWith(".kicad_proj");
}

async function extractProject(userPath: string, label: string): Promise<SafeFsPath> {
  const dir = resolveSafeWorkspacePath(userPath, label);
  // Directory type and containment are checked together at the enumeration boundary.
  const entries = await safeReadDir(dir, `${label}: path must be a directory`);
  const kicadProj = entries.find((e) => e.isFile() && e.name.endsWith(".kicad_pro"))
    ?? entries.find((e) => e.isFile() && isProjectFile(e.name));
  if (!kicadProj) {
    // Look for any project file inside a subdirectory
    for (const entry of entries) {
      if (entry.isDirectory()) {
        const subdir = resolveSafeChild(dir, entry.name, "nested project directory");
        const sub = await safeReadDir(subdir);
        const nested = sub.find((f) => f.isFile() && f.name.endsWith(".kicad_pro"))
          ?? sub.find((f) => f.isFile() && isProjectFile(f.name));
        if (nested) return resolveSafeChild(subdir, nested.name, "nested project file");
      }
    }
    throw new Error("No .kicad_pro or legacy .kicad_proj file found in directory");
  }
  return resolveSafeChild(dir, kicadProj.name, "project file");
}

function readProject(projPath: SafeFsPath): KiCadProject {
  const name = projPath.replace(/\.kicad_pro(?:j)?$/, "").split(/[/\\]/).pop() || "unknown";
  return {
    name,
    path: projPath,
    boardPath: resolveProjectSibling(projPath, ".kicad_pcb"),
    schematicPath: resolveProjectSibling(projPath, ".kicad_sch"),
    metadata: parseKiCadProj(projPath),
  };
}

// Standalone upload inspection identifies files, not native KiCad state.
// PCB files are S-expressions, not JSON. Never manufacture counts from a
// failed parse or infer ERC/DRC success from file presence.
function projectSummary(project: KiCadProject) {
  return {
    project: project.name,
    boardPresent: project.boardPath !== null,
    schematicPresent: project.schematicPath !== null,
    analysisStatus: "not_evaluated" as const,
    layers: null,
    components: null,
    nets: null,
    tracks: null,
    vias: null,
    ercErrors: null,
    drcErrors: null,
    unrouted: null,
  };
}

// Retain the legacy name lookup only while it is unambiguous. A collision
// stays ambiguous until restart; selecting a directory bypasses name lookup.
const projects = new Map<string, SafeFsPath | null>();

// ---------------------------------------------------------------------------
// Helpers — DRC / ERC report interpretation
// ---------------------------------------------------------------------------

interface ReportSummary {
  errors: number;
  warnings: number;
  issues: Array<{ severity: string; rule: string; description: string }>;
}

function analyzeDrcReport(text: string): ReportSummary {
  const lines = text.split("\n");
  const issues: Array<{ severity: string; rule: string; description: string }> = [];
  let errors = 0;
  let warnings = 0;
  for (const line of lines) {
    const trimmed = line.trim();
    if (/^error|^[✗❌]|violations? found/i.test(trimmed)) errors++;
    else if (/^warn|^⚠|warning/i.test(trimmed)) warnings++;
    // Try to parse structured DRC output
    const ruleMatch = trimmed.match(/\(([\w-]+)\)\s*:\s*(.+)/);
    if (ruleMatch) {
      issues.push({ severity: "error", rule: ruleMatch[1], description: ruleMatch[2] });
    }
  }
  // Fallback: count occurrences
  errors = Math.max(errors, (text.match(/\berror\b/gi) || []).length);
  warnings = Math.max(warnings, (text.match(/\bwarning\b/gi) || []).length);
  return { errors, warnings, issues };
}

function analyzeErcReport(text: string): ReportSummary {
  const issues: Array<{ severity: string; rule: string; description: string }> = [];
  const lines = text.split("\n");
  let errors = 0;
  let warnings = 0;
  for (const line of lines) {
    const trimmed = line.trim();
    if (/^error|^[✗❌]|conflict/i.test(trimmed)) errors++;
    else if (/^warn|^⚠|unconnected|not connected/i.test(trimmed)) warnings++;
    const ruleMatch = trimmed.match(/\(([\w-]+)\)\s*:\s*(.+)/);
    if (ruleMatch) {
      issues.push({ severity: "error", rule: ruleMatch[1], description: ruleMatch[2] });
    }
  }
  errors = Math.max(errors, (text.match(/\berror\b/gi) || []).length);
  warnings = Math.max(warnings, (text.match(/\bwarning\b/gi) || []).length);
  return { errors, warnings, issues };
}

// ---------------------------------------------------------------------------
// Manufacturing readiness checklist
// ---------------------------------------------------------------------------

interface ManufacturingChecklist {
  overall: "reported_checks_passed" | "reported_issues";
  checks: Array<{ name: string; passed: boolean; detail: string }>;
}

function generateReadinessChecklist(drcErrors: number, ercErrors: number, hasBom: boolean, hasGerbers: boolean): ManufacturingChecklist {
  const checks: Array<{ name: string; passed: boolean; detail: string }> = [
    { name: "DRC Clean", passed: drcErrors === 0, detail: drcErrors > 0 ? `${drcErrors} DRC error(s) remaining` : "No DRC errors" },
    { name: "ERC Clean", passed: ercErrors === 0, detail: ercErrors > 0 ? `${ercErrors} ERC error(s) remaining` : "No ERC errors" },
    { name: "BOM Generated", passed: hasBom, detail: hasBom ? "BOM available" : "BOM not generated" },
    { name: "Gerbers Exported", passed: hasGerbers, detail: hasGerbers ? "Gerber files available" : "Gerber files not exported" },
  ];
  const overall = checks.every((c) => c.passed) ? "reported_checks_passed" : "reported_issues";
  return { overall, checks };
}

// ---------------------------------------------------------------------------
// Subprocess bridge to kicad-mcp-pro
// ---------------------------------------------------------------------------

function runKicadMcp(method: string, args: Record<string, unknown>): Promise<string> {
  return new Promise((resolve, reject) => {
    const proc = spawn("uvx", ["kicad-mcp-pro", method, "--json"], {
      stdio: ["pipe", "pipe", "pipe"],
      timeout: 30_000,
    });
    let stdout = "";
    let stderr = "";
    proc.stdout.on("data", (chunk: Buffer) => { stdout += chunk.toString(); });
    proc.stderr.on("data", (chunk: Buffer) => { stderr += chunk.toString(); });
    proc.on("close", (code) => {
      if (code === 0 && stdout) resolve(stdout);
      else reject(new Error(stderr || `Process exited with code ${code}`));
    });
    proc.on("error", (err) => reject(err));
    proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", method, params: args, id: 1 }) + "\n");
    proc.stdin.end();
  });
}

// ---------------------------------------------------------------------------
// Express App + MCP Server
// ---------------------------------------------------------------------------

const app = express();
app.use(express.json({ limit: "50mb" }));

// Serve HTML widgets
app.use("/widgets", express.static(STATIC_DIR));

// Rewrite / to redirect to dashboard
app.get("/", (_req: Request, res: Response) => {
  res.redirect("/widgets/kicad-dashboard.html");
});

// Project upload endpoint (rate-limited, path-safety validated)
app.post("/api/analyze", analyzeRateLimiter, async (req: Request, res: Response) => {
  try {
    const { projectDir } = req.body as { projectDir?: string };
    if (!projectDir) {
      return res.status(400).json({ error: "projectDir is required" });
    }
    const projPath = await extractProject(projectDir, "projectDir");
    const project = readProject(projPath);
    const previous = projects.get(project.name);
    projects.set(project.name, previous === undefined || previous === project.path
      ? project.path : null);
    return res.json(project);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return res.status(400).json({ error: message });
  }
});

// MCP Server
function createMcpServer(): McpServer {
  const mcp = new McpServer({
    name: APP_NAME,
    version: APP_VERSION,
  });

  mcp.registerTool(
    "search_kicad_knowledge",
    {
      annotations: OPEN_WORLD_READ_ONLY_ANNOTATIONS,
      description: "Search KiCad documentation and knowledge base for PCB design topics.",
      inputSchema: {
        query: z.string().describe("Search query (e.g. 'footprint editor', 'differential pair routing')"),
        maxResults: z.number().optional().describe("Maximum results to return"),
      },
    },
    async ({ query }) => {
      try {
        const result = await runKicadMcp("search_kicad_docs", { query });
        return { content: [{ type: "text" as const, text: result }] };
      } catch {
        return {
          content: [{
            type: "text" as const,
            text: `KiCad documentation search for "${query}" — use https://docs.kicad.org for latest docs.`,
          }],
        };
      }
    },
  );

  mcp.registerTool(
    "analyze_uploaded_kicad_project",
    {
      annotations: LOCAL_READ_ONLY_ANNOTATIONS,
      description:
        "Inspect an extracted KiCad project directory containing .kicad_pro, .kicad_pcb and .kicad_sch files. " +
        "Reports file presence. Native board statistics and ERC/DRC are not evaluated by this standalone app.",
      inputSchema: {
        fileId: z.string().describe("Previously registered project name or extracted project directory path"),
      },
    },
    async ({ fileId }) => {
      try {
        const cached = isAbsolute(fileId) ? undefined : projects.get(fileId);
        if (cached === null) {
          return {
            isError: true,
            content: [{type: "text" as const, text: "Project name is ambiguous. Select the explicit extracted project directory."}],
          };
        }
        const project = readProject(cached ?? await extractProject(fileId, "fileId"));
        const summary = projectSummary(project);
        return {
          structuredContent: summary,
          content: [{
            type: "text" as const,
            text: [
              "## Project: " + project.name,
              "- Board: " + (summary.boardPresent ? "Present (not analyzed)" : "N/A"),
              "- Schematic: " + (summary.schematicPresent ? "Present (not analyzed)" : "N/A"),
              "Native board statistics, ERC and DRC: not evaluated. Use the local KiCad MCP server for verified results.",
            ].join("\n"),
          }],
        };
      } catch {
        return {
          isError: true,
          content: [{
            type: "text" as const,
            text: "Project not found or could not be safely inspected. Select an extracted KiCad project directory.",
          }],
        };
      }
    },
  );

  mcp.registerTool(
    "explain_drc_report",
    {
      annotations: LOCAL_READ_ONLY_ANNOTATIONS,
      description:
        "Interpret a DRC (Design Rule Check) report and explain issues. " +
        "Accepts raw report text and returns a structured summary with categorized violations.",
      inputSchema: {
        reportText: z.string().describe("Raw DRC report text"),
      },
    },
    async ({ reportText }) => {
      const { errors, warnings, issues } = analyzeDrcReport(reportText);
      const lines = [
        `## DRC Report Summary`,
        `- **Errors:** ${errors}`,
        `- **Warnings:** ${warnings}`,
        "",
      ];
      if (issues.length > 0) {
        lines.push("### Issues Found");
        for (const issue of issues.slice(0, 20)) {
          lines.push(`- [${issue.severity.toUpperCase()}] \`${issue.rule}\`: ${issue.description}`);
        }
      }
      lines.push(
        "",
        "### Tips",
        "- Check clearance, track width, and via size constraints",
        "- Verify net classes match design requirements",
        "- Ensure all unrouted nets are intentional",
        "- Run `kicad_run_drc` from the KiCad MCP toolset for a fresh check",
      );
      return { content: [{ type: "text" as const, text: lines.join("\n") }] };
    },
  );

  mcp.registerTool(
    "explain_erc_report",
    {
      annotations: LOCAL_READ_ONLY_ANNOTATIONS,
      description:
        "Interpret an ERC (Electrical Rule Check) report and explain issues. " +
        "Accepts raw report text and returns a structured summary.",
      inputSchema: {
        reportText: z.string().describe("Raw ERC report text"),
      },
    },
    async ({ reportText }) => {
      const { errors, warnings, issues } = analyzeErcReport(reportText);
      const lines = [
        `## ERC Report Summary`,
        `- **Errors:** ${errors}`,
        `- **Warnings:** ${warnings}`,
        "",
      ];
      if (issues.length > 0) {
        lines.push("### Issues Found");
        for (const issue of issues.slice(0, 20)) {
          lines.push(`- [${issue.severity.toUpperCase()}] \`${issue.rule}\`: ${issue.description}`);
        }
      }
      lines.push(
        "",
        "### Tips",
        "- Verify power flags on all power nets",
        "- Check pin conflicts and unconnected pins",
        "- Ensure hierarchical labels match across sheets",
        "- Run `kicad_run_erc` from the KiCad MCP toolset for a fresh check",
      );
      return { content: [{ type: "text" as const, text: lines.join("\n") }] };
    },
  );

  mcp.registerTool(
    "generate_manufacturing_readiness_report",
    {
      annotations: LOCAL_READ_ONLY_ANNOTATIONS,
      description:
        "Summarize caller-reported DRC/ERC counts and BOM/Gerber availability. " +
        "Does not independently verify artifacts, run DFM, or authorize manufacturing.",
      inputSchema: {
        drcErrors: z.number().int().nonnegative().max(Number.MAX_SAFE_INTEGER).describe("Reported number of DRC errors"),
        ercErrors: z.number().int().nonnegative().max(Number.MAX_SAFE_INTEGER).describe("Reported number of ERC errors"),
        hasBom: z.boolean().describe("Whether BOM is available"),
        hasGerbers: z.boolean().describe("Whether Gerber files are available"),
        projectName: z.string().optional().describe("Project name"),
      },
    },
    async (input) => {
      const { overall, checks } = generateReadinessChecklist(
        input.drcErrors,
        input.ercErrors,
        input.hasBom,
        input.hasGerbers,
      );
      const header = input.projectName
        ? `## Manufacturing Readiness: ${input.projectName}`
        : "## Manufacturing Readiness Report";
      const statusLine = overall === "reported_checks_passed"
        ? "All four supplied checks are reported as passing."
        : "One or more supplied checks are reported as failing or missing.";
      const lines = [header, "", statusLine, "",
        "**Not independently verified.** DFM, manufacturing gate, and other required artifacts are not evaluated. Human manufacturing approval is still required.",
        "", "### Reported checklist", ""];
      for (const check of checks) {
        const icon = check.passed ? "✅" : "❌";
        lines.push(`| ${icon} | ${check.name} | ${check.detail} |`);
      }
      if (overall === "reported_issues") {
        lines.push(
          "",
          "### Next Steps",
          ...checks.filter((c) => !c.passed).map((c) => `- Fix: ${c.name} — ${c.detail}`),
        );
      }
      return {
        structuredContent: {
          analysisStatus: "reported_only",
          project: input.projectName ?? null,
          drc_ok: input.drcErrors === 0,
          erc_ok: input.ercErrors === 0,
          bom_ok: input.hasBom,
          gerbers_ok: input.hasGerbers,
          dfm_ok: null,
          mfg_ok: null,
          drill_ok: null,
          place_ok: null,
          step_ok: null,
          pdf_ok: null,
        },
        content: [{ type: "text" as const, text: lines.join("\n") }],
      };
    },
  );

  mcp.registerTool(
    "generate_agent_config",
    {
      annotations: LOCAL_READ_ONLY_ANNOTATIONS,
      description: "Generate an MCP configuration snippet for a supported AI coding agent.",
      inputSchema: {
        targetAgent: z
          .enum(["claude-code", "codex", "gemini", "opencode", "cursor", "vscode", "claude-desktop"])
          .describe("Target AI coding agent"),
        mode: z.enum(["readonly", "write"]).optional().describe("Operating mode"),
        transport: z.enum(["stdio", "sse", "streamable-http"]).optional().describe("Transport protocol"),
      },
    },
    async ({ targetAgent, mode = "readonly", transport = "stdio" }) => {
      const env = {
        KICAD_MCP_PROFILE: "readonly",
        KICAD_MCP_OPERATING_MODE: mode,
      };
      const stdioEntry = transport === "stdio"
        ? { command: "uvx", args: ["kicad-mcp-pro"] }
        : { url: process.env.KICAD_MCP_URL || "http://localhost:8412/mcp", env };
      const configs: Record<string, object> = {
        "claude-code": { mcpServers: { kicad: { type: "stdio", ...stdioEntry, env } } },
        codex: { mcp_servers: { kicad: { command: "uvx", args: ["kicad-mcp-pro"], env } } },
        gemini: { mcpServers: { kicad: { ...stdioEntry, env } } },
        opencode: { mcp: { kicad: { type: "local", command: ["uvx", "kicad-mcp-pro"], environment: env } } },
        cursor: { mcpServers: { kicad: { ...stdioEntry, env } } },
        vscode: { servers: { kicad: { type: "stdio", ...stdioEntry, env } } },
        "claude-desktop": { mcpServers: { kicad: { ...stdioEntry, env } } },
      };
      return {
        content: [
          {
            type: "text" as const,
            text: `## Config for ${targetAgent} (${mode}, ${transport})\n\`\`\`json\n${JSON.stringify(configs[targetAgent] || configs["claude-code"], null, 2)}\n\`\`\``,
          },
        ],
      };
    },
  );

  return mcp;
}

async function handleMcpPostRequest(req: Request, res: Response): Promise<void> {
  const server = createMcpServer();
  const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
  try {
    await server.connect(transport);
    await transport.handleRequest(req, res, req.body);
    res.on("close", () => {
      void transport.close();
      void server.close();
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    console.error("Error handling MCP POST request:", message);
    if (!res.headersSent) {
      res.status(500).json({
        jsonrpc: "2.0",
        error: { code: -32603, message: "Internal server error" },
        id: null,
      });
    }
  }
}

app.post("/mcp", async (req: Request, res: Response) => { await handleMcpPostRequest(req, res); });
app.get("/mcp", (_req: Request, res: Response) => {
  res.status(405).json({
    jsonrpc: "2.0",
    error: { code: -32000, message: "Method not allowed." },
    id: null,
  });
});
app.delete("/mcp", (_req: Request, res: Response) => {
  res.status(405).json({
    jsonrpc: "2.0",
    error: { code: -32000, message: "Method not allowed." },
    id: null,
  });
});

// Start server
app.listen(PORT, HOST, () => {
  console.log(`KiCad MCP ChatGPT App running at http://${HOST}:${PORT}`);
  console.log(`  MCP endpoint: http://${HOST}:${PORT}/mcp`);
  console.log(`  Dashboard:    http://${HOST}:${PORT}/widgets/kicad-dashboard.html`);
  console.log(`  Project Review: http://${HOST}:${PORT}/widgets/project-review.html`);
  console.log(`  Manufacturing:  http://${HOST}:${PORT}/widgets/manufacturing-report.html`);
});
