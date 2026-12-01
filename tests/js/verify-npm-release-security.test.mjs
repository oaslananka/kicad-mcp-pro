import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { EventEmitter } from "node:events";
import https from "node:https";
import { Readable } from "node:stream";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import {
  checkNpmPublication,
  packageMetadataUrl,
  packageTarballUrl,
  verifyPublishedNpmDigest,
} from "../../scripts/verify-npm-release.mjs";

const PACKAGE = "kicad-mcp-pro";
const VERSION = "3.33.0";

let registryHandler;
let originalGet;
test.beforeEach(() => {
  originalGet = https.get;
  registryHandler = async () => assert.fail("Unexpected network request");
  https.get = (options, callback) => {
    const request = new EventEmitter();
    queueMicrotask(async () => {
      try {
        assert.equal(options.hostname, "registry.npmjs.org");
        assert.equal(options.port, 443);
        assert.equal(options.agent, false);
        assert.equal(options.rejectUnauthorized, true);
        assert.equal(options.headers["Accept-Encoding"], "identity");
        assert.ok(options.signal instanceof AbortSignal);
        const result = await registryHandler(`https://${options.hostname}${options.path}`, { redirect: "error" });
        const body = result.rawBody ?? (result.json ? Buffer.from(JSON.stringify(await result.json())) : result.arrayBuffer ? Buffer.from(await result.arrayBuffer()) : Buffer.alloc(0));
        const response = Readable.from([body]);
        response.statusCode = result.status;
        response.headers = result.headers ?? {};
        response.complete = result.complete ?? true;
        callback(response);
      } catch (error) {
        request.emit("error", error);
      }
    });
    return request;
  };
});
test.afterEach(() => {
  https.get = originalGet;
});

function registryMetadata(payload, distOverrides = {}) {
  return {
    name: PACKAGE,
    version: VERSION,
    dist: {
      tarball: packageTarballUrl(PACKAGE, VERSION),
      integrity: `sha512-${createHash("sha512").update(payload).digest("base64")}`,
      ...distOverrides,
    },
  };
}

function temporaryDirectory() {
  return mkdtempSync(join(tmpdir(), "kicad-npm-verifier-"));
}

test("tarball URL is derived from canonical package identity", () => {
  assert.equal(
    packageTarballUrl("kicad-mcp-pro", "3.32.0"),
    "https://registry.npmjs.org/kicad-mcp-pro/-/kicad-mcp-pro-3.32.0.tgz",
  );
  assert.equal(
    packageTarballUrl("@oaslananka/kicad-protocol-schemas", "1.4.1"),
    "https://registry.npmjs.org/%40oaslananka/kicad-protocol-schemas/-/kicad-protocol-schemas-1.4.1.tgz",
  );
});

test("package metadata rejects an untrusted registry origin", () => {
  assert.throws(
    () => packageMetadataUrl(PACKAGE, VERSION, "https://attacker.invalid"),
    /trusted npm registry/i,
  );
});

test("published digest verification rejects a cross-origin tarball before fetching it", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  writeFileSync(checksumsPath, `${"0".repeat(64)}  package.tgz\n`);

  const requested = [];
  const originalFetch = registryHandler;
  registryHandler = async (input) => {
    const url = String(input);
    requested.push(url);
    if (requested.length === 1) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          name: PACKAGE,
          version: VERSION,
          dist: { tarball: "https://attacker.invalid/package.tgz" },
        }),
      };
    }
    throw new Error(`unexpected cross-origin fetch: ${url}`);
  };

  try {
    await assert.rejects(
      verifyPublishedNpmDigest({
        packageName: PACKAGE,
        version: VERSION,
        checksumsPath,
        outputDir: join(directory, "out"),
        retries: 1,
        retryDelayMs: 0,
      }),
      /trusted npm registry/i,
    );
    assert.equal(requested.length, 1);
  } finally {
    registryHandler = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("published digest verification retries a temporarily unavailable registry tarball", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("eventually available tarball");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);

  const originalFetch = registryHandler;
  let tarballAttempts = 0;
  registryHandler = async (input) => {
    const url = String(input);
    if (!url.endsWith(".tgz")) {
      return {
        ok: true,
        status: 200,
        json: async () => registryMetadata(payload),
      };
    }
    tarballAttempts += 1;
    if (tarballAttempts === 1) return { ok: false, status: 404 };
    return { ok: true, status: 200, arrayBuffer: async () => payload.buffer };
  };

  try {
    await verifyPublishedNpmDigest({
      packageName: PACKAGE,
      version: VERSION,
      checksumsPath,
      outputDir: join(directory, "out"),
      retries: 2,
      retryDelayMs: 0,
    });
    assert.equal(tarballAttempts, 2);
  } finally {
    registryHandler = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("default retry budget tolerates a registry tarball propagation window longer than six attempts", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("slowly propagated tarball");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);

  const originalFetch = registryHandler;
  let tarballAttempts = 0;
  registryHandler = async (input) => {
    const url = String(input);
    if (!url.endsWith(".tgz")) {
      return {
        ok: true,
        status: 200,
        json: async () => registryMetadata(payload),
      };
    }
    tarballAttempts += 1;
    if (tarballAttempts <= 6) return { ok: false, status: 404 };
    return { ok: true, status: 200, arrayBuffer: async () => payload.buffer };
  };

  try {
    await verifyPublishedNpmDigest({
      packageName: PACKAGE,
      version: VERSION,
      checksumsPath,
      outputDir: join(directory, "out"),
      retryDelayMs: 0,
    });
    assert.equal(tarballAttempts, 7);
  } finally {
    registryHandler = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("basename fallback warning does not log registry-controlled names", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("published tarball bytes");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  local-name.tgz\n`);

  const originalFetch = registryHandler;
  const originalLog = console.log;
  const logs = [];
  let requestNumber = 0;
  registryHandler = async () => {
    requestNumber += 1;
    if (requestNumber === 1) {
      return {
        ok: true,
        status: 200,
        json: async () => registryMetadata(payload, {
          tarball: "https://registry.npmjs.org/kicad-mcp-pro/-/registry-name.tgz",
        }),
      };
    }
    return {
      ok: true,
      status: 200,
      arrayBuffer: async () => payload.buffer,
    };
  };
  console.log = (...args) => logs.push(args.join(" "));

  try {
    await verifyPublishedNpmDigest({
      packageName: PACKAGE,
      version: VERSION,
      checksumsPath,
      outputDir: join(directory, "out"),
      retries: 1,
      retryDelayMs: 0,
    });
    assert.equal(logs.length, 1);
    assert.match(logs[0], /basename differs/i);
    assert.doesNotMatch(logs[0], /local-name|registry-name/i);
  } finally {
    registryHandler = originalFetch;
    console.log = originalLog;
    rmSync(directory, { recursive: true, force: true });
  }
});

for (const [label, mutate, expected] of [
  ["wrong package", (m) => { m.name = "different-package"; }, /package identity/i],
  ["wrong version", (m) => { m.version = "9.9.9"; }, /package identity/i],
  ["missing integrity", (m) => { delete m.dist.integrity; }, /integrity/i],
  ["weak integrity", (m) => { m.dist.integrity = "sha1-" + "A".repeat(28); }, /integrity/i],
  ["wrong SHA-512", (m) => { m.dist.integrity = `sha512-${Buffer.alloc(64).toString("base64")}`; }, /integrity/i],
]) {
  test(`published digest rejects ${label} despite matching local SHA-256`, async () => {
    const directory = temporaryDirectory();
    const payload = new TextEncoder().encode("reviewed tarball bytes");
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    const outputDir = join(directory, "out");
    writeFileSync(checksumsPath, `${createHash("sha256").update(payload).digest("hex")}  kicad-mcp-pro-${VERSION}.tgz\n`);
    const metadata = registryMetadata(payload);
    mutate(metadata);
    const originalFetch = registryHandler;
    registryHandler = async (input) => String(input).endsWith(".tgz")
      ? { ok: true, status: 200, arrayBuffer: async () => payload.buffer }
      : { ok: true, status: 200, json: async () => metadata };
    try {
      await assert.rejects(verifyPublishedNpmDigest({
        packageName: PACKAGE, version: VERSION, checksumsPath, outputDir, retries: 1, retryDelayMs: 0,
      }), expected);
      assert.equal(existsSync(outputDir), false);
    } finally {
      registryHandler = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}

test("verified integrity preserves the historical receipt bytes for retry", async () => {
  const directory = temporaryDirectory();
  const payload = new TextEncoder().encode("reviewed tarball bytes");
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const outputDir = join(directory, "out");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);
  const metadata = registryMetadata(payload);
  const originalFetch = registryHandler;
  registryHandler = async (input) => String(input).endsWith(".tgz")
    ? { ok: true, status: 200, arrayBuffer: async () => payload.buffer }
    : { ok: true, status: 200, json: async () => metadata };
  try {
    await verifyPublishedNpmDigest({packageName: PACKAGE, version: VERSION, checksumsPath, outputDir, retries: 1, retryDelayMs: 0});
    const receipt = readFileSync(join(outputDir, "npm-published-digest.json"), "utf8");
    assert.equal(receipt, `${JSON.stringify({ package: PACKAGE, version: VERSION, tarball: packageTarballUrl(PACKAGE, VERSION), sha256: digest }, null, 2)}\n`);
  } finally {
    registryHandler = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});


for (const [status, expected] of [[404, false], [401, null], [403, null], [429, null], [500, null], [503, null]]) {
  test(`preflight distinguishes registry HTTP ${status} from verified absence`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${"0".repeat(64)}  kicad-mcp-pro-${VERSION}.tgz\n`);
    const originalFetch = registryHandler;
    let requests = 0;
    registryHandler = async (url, options) => {
      requests += 1;
      assert.equal(url, packageMetadataUrl(PACKAGE, VERSION));
      assert.equal(options.redirect, "error");
      return { ok: false, status };
    };
    try {
      const result = checkNpmPublication({ packageName: PACKAGE, version: VERSION, checksumsPath });
      if (expected === null) await assert.rejects(result, /metadata request failed/i);
      else assert.equal(await result, expected);
      assert.equal(requests, 1);
    } finally {
      registryHandler = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}

for (const [label, fault] of [["matching", null], ["different bytes", "digest"], ["missing tarball", "missing"], ["network failure", "network"], ["wrong version", "identity"]]) {
  test(`preflight existing release: ${label}`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    const payload = new TextEncoder().encode("reviewed release bytes");
    const digest = fault === "digest" ? "0".repeat(64) : createHash("sha256").update(payload).digest("hex");
    writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);
    const originalFetch = registryHandler;
    const metadata = registryMetadata(payload);
    if (fault === "identity") metadata.version = "9.9.9";
    registryHandler = async (url) => {
      if (fault === "network") throw new Error("network unavailable");
      if (!String(url).endsWith(".tgz")) return { ok: true, status: 200, json: async () => metadata };
      if (fault === "missing") return { ok: false, status: 404 };
      return { ok: true, status: 200, arrayBuffer: async () => payload.buffer };
    };
    try {
      const result = checkNpmPublication({ packageName: PACKAGE, version: VERSION, checksumsPath });
      if (fault) await assert.rejects(result);
      else assert.equal(await result, true);
    } finally {
      registryHandler = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}


for (const [label, entry] of [
  ["different version", `${"0".repeat(64)}  kicad-mcp-pro-0.0.1.tgz`],
  ["duplicate name", `${"0".repeat(64)}  kicad-mcp-pro-${VERSION}.tgz\n${"0".repeat(64)}  kicad-mcp-pro-${VERSION}.tgz`],
  ["malformed digest", `invalid  kicad-mcp-pro-${VERSION}.tgz`],
]) {
  test(`preflight rejects ${label} before registry access`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${entry}\n`);
    const originalFetch = registryHandler;
    registryHandler = async () => assert.fail("registry must not be accessed");
    try {
      await assert.rejects(checkNpmPublication({
        packageName: PACKAGE, version: VERSION, checksumsPath,
      }), /checksum/i);
    } finally {
      registryHandler = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}


for (const [name, version] of [
  ["https://attacker.invalid", VERSION],
  ["@another/package", VERSION],
  [PACKAGE, "../private"],
  [PACKAGE, "1.2.3\n"],
  [PACKAGE, "1.2.3\r"],
  [PACKAGE, "1.2.3\u2028"],
  [PACKAGE, "1.2.03"],
  [PACKAGE, "1..3"],
  [PACKAGE, "1.2.３"],
  [PACKAGE, "1".repeat(100_000) + ".2.3"],
  [PACKAGE, "1.2.3?redirect=https://attacker.invalid"],
]) {
  test(`post-publish verifier rejects unreviewed identity ${name} ${version.slice(0, 40)}`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${"0".repeat(64)}  package.tgz\n`);
    const originalFetch = registryHandler;
    let requests = 0;
    registryHandler = async () => {
      requests += 1;
      throw new Error("unexpected registry access");
    };
    try {
      await assert.rejects(verifyPublishedNpmDigest({
        packageName: name, version, checksumsPath,
        outputDir: join(directory, "out"), retries: 1,
      }), /reviewed stable npm release identity/i);
      assert.equal(requests, 0);
    } finally {
      registryHandler = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}


for (const [label, response, message] of [
  ["redirect", { status: 302, headers: { location: "https://attacker.invalid" } }, /HTTP|request failed/i],
  ["compressed metadata", { status: 200, headers: { "content-encoding": "gzip" } }, /encoding/i],
  ["oversized metadata", { status: 200, rawBody: Buffer.alloc(4 * 1024 * 1024 + 1) }, /size limit/i],
  ["incomplete metadata", { status: 200, rawBody: Buffer.from("{}"), complete: false }, /incomplete/i],
]) {
  test(`registry transport rejects ${label} without following another destination`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${"0".repeat(64)}  kicad-mcp-pro-${VERSION}.tgz\n`);
    let requests = 0;
    registryHandler = async () => { requests += 1; return response; };
    try {
      await assert.rejects(checkNpmPublication({ packageName: PACKAGE, version: VERSION, checksumsPath }), message);
      assert.equal(requests, 1);
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  });
}
