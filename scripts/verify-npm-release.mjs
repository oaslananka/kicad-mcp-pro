#!/usr/bin/env node
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import https from "node:https";
import { basename, join } from "node:path";
import { argv, exit } from "node:process";
import { setTimeout as sleep } from "node:timers/promises";
import { pathToFileURL } from "node:url";

const DEFAULT_REGISTRY_URL = "https://registry.npmjs.org";
const DEFAULT_RETRIES = 36;
const DEFAULT_RETRY_DELAY_MS = 10_000;
const TRUSTED_REGISTRY_ORIGIN = new URL(DEFAULT_REGISTRY_URL).origin;
const MISSING_VERSION = Symbol("verified missing version");
const RELEASE_PACKAGES = new Set([
  "kicad-mcp-pro",
  "@oaslananka/kicad-protocol-schemas",
]);

function requireReleaseIdentity(packageName, version) {
  if (
    !RELEASE_PACKAGES.has(packageName) ||
    typeof version !== "string" ||
    version.length > 32 ||
    !/^[0-9]+\.[0-9]+\.[0-9]+$/.test(version)
  ) {
    throw new Error("Expected a reviewed stable npm release identity");
  }
}

function parseArgs(args) {
  const parsed = new Map();
  for (let index = 0; index < args.length; index += 2) {
    parsed.set(args[index], args[index + 1]);
  }
  return parsed;
}

function required(args, key) {
  const value = args.get(key);
  if (!value) throw new Error(`Missing required argument ${key}`);
  return value;
}

export function readChecksums(path) {
  const entries = new Map();
  for (const line of readFileSync(path, "utf8").split(/\r?\n/)) {
    if (!line.trim()) continue;
    const [digest, ...nameParts] = line.trim().split(/\s+/);
    const name = nameParts.join(" ");
    if (entries.has(name)) throw new Error("Duplicate npm checksum entry");
    entries.set(name, digest);
  }
  return entries;
}

function sha256(buffer) {
  return createHash("sha256").update(buffer).digest("hex");
}

// The authority is fixed, not parsed from a caller-controlled URL. Only the
// two canonical package/version paths are accepted at the transport boundary.
const REGISTRY_PATH = /^\/(?:kicad-mcp-pro|%40oaslananka%2Fkicad-protocol-schemas)\/[0-9]+\.[0-9]+\.[0-9]+$|^\/(?:kicad-mcp-pro\/-\/kicad-mcp-pro|%40oaslananka\/kicad-protocol-schemas\/-\/kicad-protocol-schemas)-[0-9]+\.[0-9]+\.[0-9]+\.tgz$/;
const MAX_METADATA_BYTES = 4 * 1024 * 1024;
const MAX_TARBALL_BYTES = 32 * 1024 * 1024;

function registryGet(path, maxBytes) {
  if (!REGISTRY_PATH.test(path) || path.length > 160) {
    throw new Error("Unreviewed npm registry path");
  }
  return new Promise((resolve, reject) => {
    const request = https.get({
      hostname: "registry.npmjs.org",
      port: 443,
      path,
      agent: false,
      rejectUnauthorized: true,
      signal: AbortSignal.timeout(30_000),
      headers: { "Accept-Encoding": "identity" },
    }, (response) => {
      response.on("error", reject);
      if (response.statusCode !== 200) {
        response.destroy();
        resolve({ status: response.statusCode, body: Buffer.alloc(0) });
        return;
      }
      if ((response.headers["content-encoding"] ?? "identity") !== "identity") {
        response.destroy();
        reject(new Error("Unexpected npm registry content encoding"));
        return;
      }
      let size = 0;
      const chunks = [];
      response.on("data", (chunk) => {
        size += chunk.length;
        if (size > maxBytes) {
          response.destroy(new Error("npm registry response exceeds size limit"));
          return;
        }
        chunks.push(chunk);
      });
      response.on("aborted", () => reject(new Error("Incomplete npm registry response")));
      response.on("end", () => {
        if (!response.complete) {
          reject(new Error("Incomplete npm registry response"));
          return;
        }
        resolve({ status: 200, body: Buffer.concat(chunks, size) });
      });
    });
    request.on("error", reject);
  });
}

async function fetchJson(packageName, version, allowMissing = false) {
  requireReleaseIdentity(packageName, version);
  const path = `/${encodeURIComponent(packageName)}/${version}`;
  const { status, body } = await registryGet(path, MAX_METADATA_BYTES);
  if (allowMissing && status === 404) return MISSING_VERSION;
  if (status !== 200) {
    throw new Error(`npm registry metadata request failed: ${status}`);
  }
  return JSON.parse(body.toString("utf8"));
}

async function fetchBytes(packageName, version) {
  requireReleaseIdentity(packageName, version);
  const path = new URL(packageTarballUrl(packageName, version)).pathname;
  const { status, body } = await registryGet(path, MAX_TARBALL_BYTES);
  if (status !== 200) {
    throw new Error(`npm registry tarball request failed: ${status}`);
  }
  return body;
}

function trustedRegistryBase(registryUrl) {
  if (
    registryUrl !== DEFAULT_REGISTRY_URL &&
    registryUrl !== `${DEFAULT_REGISTRY_URL}/`
  ) {
    throw new Error("Release verification requires the trusted npm registry");
  }
  return DEFAULT_REGISTRY_URL;
}

function validatePublishedTarballMetadata(rawUrl) {
  let tarball;
  try {
    tarball = new URL(rawUrl);
  } catch {
    throw new Error("npm metadata returned an invalid tarball URL");
  }
  if (
    tarball.protocol !== "https:" ||
    tarball.origin !== TRUSTED_REGISTRY_ORIGIN ||
    tarball.username ||
    tarball.password ||
    tarball.search ||
    tarball.hash ||
    !tarball.pathname.endsWith(".tgz")
  ) {
    throw new Error("npm tarball URL must use the trusted npm registry");
  }
}

export function packageMetadataUrl(
  packageName,
  version,
  registryUrl = DEFAULT_REGISTRY_URL,
) {
  const trustedRegistry = trustedRegistryBase(registryUrl);
  return `${trustedRegistry}/${encodeURIComponent(packageName)}/${encodeURIComponent(version)}`;
}

export function packageTarballUrl(packageName, version) {
  const packageParts = packageName.split("/");
  const tarballBaseName = packageParts.at(-1);
  if (!tarballBaseName || packageParts.length > 2) {
    throw new Error("Invalid npm package name for release verification");
  }
  const packagePath = packageParts.map(encodeURIComponent).join("/");
  return (
    `${DEFAULT_REGISTRY_URL}/${packagePath}/-/` +
    `${encodeURIComponent(tarballBaseName)}-${encodeURIComponent(version)}.tgz`
  );
}

async function retry(task, attempts, delayMs) {
  let lastError;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      return await task(); // NOSONAR: sequential retry loop
    } catch (error) {
      lastError = error;
      if (attempt < attempts) await sleep(delayMs); // NOSONAR: sequential retry loop
    }
  }
  throw lastError;
}

function resolveExpectedChecksum(checksums, tarballName) {
  const direct = checksums.get(tarballName);
  if (direct !== undefined) {
    return direct;
  }
  const tarballEntries = [...checksums.entries()].filter(([name]) =>
    name.endsWith(".tgz"),
  );
  if (tarballEntries.length === 0) {
    throw new Error("No .tgz entry found in checksums file");
  }
  if (tarballEntries.length > 1) {
    throw new Error(
      "Published tarball did not match the checksums file and multiple .tgz entries exist",
    );
  }
  console.log(
    "[warn] tarball basename differs; matching the sole .tgz entry by digest",
  );
  return tarballEntries[0][1];
}

async function verifyTarball({
  metadata,
  packageName,
  version,
  expected,
  retries,
  retryDelayMs,
}) {
  if (metadata?.name !== packageName || metadata?.version !== version) {
    throw new Error("npm registry package identity mismatch");
  }
  const rawTarballUrl = metadata?.dist?.tarball;
  if (!rawTarballUrl) throw new Error("npm metadata has no tarball URL");
  validatePublishedTarballMetadata(rawTarballUrl);
  const integrity = metadata.dist.integrity;
  if (
    typeof integrity !== "string" ||
    !/^sha512-[A-Za-z0-9+/]{86}==$/.test(integrity)
  ) {
    throw new Error("npm metadata requires canonical SHA-512 integrity");
  }

  const tarball = await retry(
    () => fetchBytes(packageName, version),
    retries,
    retryDelayMs,
  );
  const actual = sha256(tarball);
  if (expected !== actual) {
    throw new Error("Published npm tarball sha256 mismatch");
  }

  const actualIntegrity = `sha512-${createHash("sha512").update(tarball).digest("base64")}`;
  if (integrity !== actualIntegrity) {
    throw new Error("Published npm tarball integrity mismatch");
  }

  return { tarball, actual };
}

// An unavailable registry is not proof that a version can be published.
// This read-only preflight returns false only for a canonical version GET 404.
export async function checkNpmPublication({ packageName, version, checksumsPath }) {
  requireReleaseIdentity(packageName, version);
  const localName = `${packageName.replace(/^@/, "").replace("/", "-")}-${version}.tgz`;
  const checksums = readChecksums(checksumsPath);
  const expected = checksums.get(localName);
  if (checksums.size !== 1 || !/^[0-9a-f]{64}$/.test(expected ?? "")) {
    throw new Error("Invalid reviewed npm SHA-256 checksum for exact release");
  }
  const metadata = await fetchJson(packageName, version, true);
  if (metadata === MISSING_VERSION) return false;
  await verifyTarball({
    metadata,
    packageName,
    version,
    expected,
    retries: 1,
    retryDelayMs: 0,
  });
  return true;
}

export async function verifyPublishedNpmDigest({
  packageName,
  version,
  checksumsPath,
  outputDir = "release-assets/npm-verify",
  registryUrl = DEFAULT_REGISTRY_URL,
  retries = DEFAULT_RETRIES,
  retryDelayMs = DEFAULT_RETRY_DELAY_MS,
}) {
  requireReleaseIdentity(packageName, version);
  trustedRegistryBase(registryUrl);
  const checksums = readChecksums(checksumsPath);
  const metadata = await retry(
    () => fetchJson(packageName, version),
    retries,
    retryDelayMs,
  );
  const tarballUrl = packageTarballUrl(packageName, version);
  const tarballName = basename(new URL(tarballUrl).pathname);
  const expected = resolveExpectedChecksum(checksums, tarballName);
  const { tarball, actual } = await verifyTarball({
    metadata,
    packageName,
    version,
    expected,
    retries,
    retryDelayMs,
  });

  mkdirSync(outputDir, { recursive: true });
  writeFileSync(join(outputDir, tarballName), tarball);
  writeFileSync(
    join(outputDir, "npm-published-digest.json"),
    `${JSON.stringify({ package: packageName, version, tarball: tarballUrl, sha256: actual }, null, 2)}\n`,
  );
}

async function main() {
  const args = parseArgs(argv.slice(2));
  if (args.get("--preflight") === "true") {
    const published = await checkNpmPublication({
      packageName: required(args, "--package"),
      version: required(args, "--version"),
      checksumsPath: required(args, "--checksums"),
    });
    console.log(String(published));
    return;
  }
  await verifyPublishedNpmDigest({
    packageName: required(args, "--package"),
    version: required(args, "--version"),
    checksumsPath: required(args, "--checksums"),
    outputDir: args.get("--output-dir") ?? "release-assets/npm-verify",
    registryUrl: args.get("--registry") ?? DEFAULT_REGISTRY_URL,
    retries: Number(args.get("--retries") ?? DEFAULT_RETRIES),
    retryDelayMs: Number(
      args.get("--retry-delay-ms") ?? DEFAULT_RETRY_DELAY_MS,
    ),
  });
}

if (argv[1] && import.meta.url === pathToFileURL(argv[1]).href) {
  try {
    await main();
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    exit(1);
  }
}
