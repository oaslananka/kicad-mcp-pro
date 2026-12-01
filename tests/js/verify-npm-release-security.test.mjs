import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (input) => {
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
    globalThis.fetch = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("published digest verification retries a temporarily unavailable registry tarball", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("eventually available tarball");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);

  const originalFetch = globalThis.fetch;
  let tarballAttempts = 0;
  globalThis.fetch = async (input) => {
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
    globalThis.fetch = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("default retry budget tolerates a registry tarball propagation window longer than six attempts", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("slowly propagated tarball");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  kicad-mcp-pro-${VERSION}.tgz\n`);

  const originalFetch = globalThis.fetch;
  let tarballAttempts = 0;
  globalThis.fetch = async (input) => {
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
    globalThis.fetch = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});

test("basename fallback warning does not log registry-controlled names", async () => {
  const directory = temporaryDirectory();
  const checksumsPath = join(directory, "SHA256SUMS.txt");
  const payload = new TextEncoder().encode("published tarball bytes");
  const digest = createHash("sha256").update(payload).digest("hex");
  writeFileSync(checksumsPath, `${digest}  local-name.tgz\n`);

  const originalFetch = globalThis.fetch;
  const originalLog = console.log;
  const logs = [];
  let requestNumber = 0;
  globalThis.fetch = async () => {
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
    globalThis.fetch = originalFetch;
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
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (input) => String(input).endsWith(".tgz")
      ? { ok: true, status: 200, arrayBuffer: async () => payload.buffer }
      : { ok: true, status: 200, json: async () => metadata };
    try {
      await assert.rejects(verifyPublishedNpmDigest({
        packageName: PACKAGE, version: VERSION, checksumsPath, outputDir, retries: 1, retryDelayMs: 0,
      }), expected);
      assert.equal(existsSync(outputDir), false);
    } finally {
      globalThis.fetch = originalFetch;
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
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (input) => String(input).endsWith(".tgz")
    ? { ok: true, status: 200, arrayBuffer: async () => payload.buffer }
    : { ok: true, status: 200, json: async () => metadata };
  try {
    await verifyPublishedNpmDigest({packageName: PACKAGE, version: VERSION, checksumsPath, outputDir, retries: 1, retryDelayMs: 0});
    const receipt = readFileSync(join(outputDir, "npm-published-digest.json"), "utf8");
    assert.equal(receipt, `${JSON.stringify({ package: PACKAGE, version: VERSION, tarball: packageTarballUrl(PACKAGE, VERSION), sha256: digest }, null, 2)}\n`);
  } finally {
    globalThis.fetch = originalFetch;
    rmSync(directory, { recursive: true, force: true });
  }
});


for (const [status, expected] of [[404, false], [401, null], [403, null], [429, null], [500, null], [503, null]]) {
  test(`preflight distinguishes registry HTTP ${status} from verified absence`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${"0".repeat(64)}  kicad-mcp-pro-${VERSION}.tgz\n`);
    const originalFetch = globalThis.fetch;
    let requests = 0;
    globalThis.fetch = async (url, options) => {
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
      globalThis.fetch = originalFetch;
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
    const originalFetch = globalThis.fetch;
    const metadata = registryMetadata(payload);
    if (fault === "identity") metadata.version = "9.9.9";
    globalThis.fetch = async (url) => {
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
      globalThis.fetch = originalFetch;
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
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => assert.fail("registry must not be accessed");
    try {
      await assert.rejects(checkNpmPublication({
        packageName: PACKAGE, version: VERSION, checksumsPath,
      }), /checksum/i);
    } finally {
      globalThis.fetch = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}


for (const [name, version] of [
  ["https://attacker.invalid", VERSION],
  ["@another/package", VERSION],
  [PACKAGE, "../private"],
  [PACKAGE, "1.2.3?redirect=https://attacker.invalid"],
]) {
  test(`post-publish verifier rejects unreviewed identity ${name} ${version}`, async () => {
    const directory = temporaryDirectory();
    const checksumsPath = join(directory, "SHA256SUMS.txt");
    writeFileSync(checksumsPath, `${"0".repeat(64)}  package.tgz\n`);
    const originalFetch = globalThis.fetch;
    let requests = 0;
    globalThis.fetch = async () => {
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
      globalThis.fetch = originalFetch;
      rmSync(directory, { recursive: true, force: true });
    }
  });
}
