import assert from "node:assert/strict";
import { test } from "node:test";
import { randomBytes } from "node:crypto";
import { createIdentity, identityFromEnvironment } from "../src/identity.js";
import { isOwnerAllowed, parseOwnerAllowlist } from "../src/owner-allowlist.js";
import { isCloudServiceOwner } from "../src/owner-admin.js";

const config = {
  publicOrigin: "https://cloud.example",
  audience: "https://cloud.example/mcp",
  databaseUrl: "postgresql://127.0.0.1:65432/unused"
};
const secrets = () => ({
  secret: randomBytes(48).toString("hex"),
  googleId: "fixture-google", googleSecret: "fixture-google-secret",
  githubId: "", githubSecret: ""
});

test("an unset or blank allowlist keeps sign-in unrestricted", () => {
  assert.equal(parseOwnerAllowlist(undefined), undefined);
  assert.equal(parseOwnerAllowlist(""), undefined);
  assert.equal(parseOwnerAllowlist("   "), undefined);
});

test("allowlist entries are trimmed, lower-cased and de-duplicated", () => {
  const list = parseOwnerAllowlist(" Owner@Example.com ,owner@example.com,second@example.org");
  assert.deepEqual([...(list ?? [])].sort(), ["owner@example.com", "second@example.org"]);
});

test("a malformed allowlist fails closed instead of opening sign-in", () => {
  assert.throws(() => parseOwnerAllowlist("owner@example.com,not-an-email"));
  assert.throws(() => parseOwnerAllowlist("*"));
  assert.throws(() => parseOwnerAllowlist("@example.com"));
  assert.throws(() => parseOwnerAllowlist(",,"));
});

test("only verified, exactly listed e-mail addresses are allowed", () => {
  const list = parseOwnerAllowlist("owner@example.com");
  assert.equal(isOwnerAllowed(list, "OWNER@example.com", true), true);
  assert.equal(isOwnerAllowed(list, "owner@example.com", false), false);
  assert.equal(isOwnerAllowed(list, "owner@example.com.evil.invalid", true), false);
  assert.equal(isOwnerAllowed(list, "other@example.com", true), false);
  assert.equal(isOwnerAllowed(list, "", true), false);
  assert.equal(isOwnerAllowed(list, undefined, true), false);
  assert.equal(isOwnerAllowed(undefined, "anyone@example.com", false), true);
});

// The session hook also asks the database whether the account is blocked.
function fakeDatabase(blocked = false) {
  return {
    query: async () => ({ rows: [{ blocked }], rowCount: 1 }),
    connect: async () => { throw new Error("unused"); }
  } as never;
}

test("without an allowlist the identity only refuses blocked accounts", async () => {
  const open = createIdentity(config, secrets(), fakeDatabase());
  assert.equal(open.options.databaseHooks?.user, undefined);
  assert.equal(await open.options.databaseHooks?.session?.create?.before?.({ userId: "u" } as never, undefined as never), true);
  const blocked = createIdentity(config, secrets(), fakeDatabase(true));
  await assert.rejects(
    async () => blocked.options.databaseHooks!.session!.create!.before!({ userId: "u" } as never, undefined as never),
    /blocked/i
  );
});

test("user creation hook rejects accounts that are not on the allowlist", async () => {
  const id = createIdentity(config, secrets(), undefined, parseOwnerAllowlist("owner@example.com"));
  const before = id.options.databaseHooks?.user?.create?.before;
  assert.equal(typeof before, "function");
  const ok = await before!({ email: "owner@example.com", emailVerified: true, name: "Owner" } as never);
  assert.notEqual(ok, false);
  await assert.rejects(
    async () => before!({ email: "stranger@example.com", emailVerified: true, name: "S" } as never),
    /not permitted/i
  );
  await assert.rejects(
    async () => before!({ email: "owner@example.com", emailVerified: false, name: "O" } as never),
    /not permitted/i
  );
});

test("session hook blocks sign-in of an already registered stranger", async () => {
  const id = createIdentity(config, secrets(), fakeDatabase(), parseOwnerAllowlist("owner@example.com"));
  const before = id.options.databaseHooks?.session?.create?.before;
  assert.equal(typeof before, "function");
  const users: Record<string, { email: string; emailVerified: boolean }> = {
    owner: { email: "owner@example.com", emailVerified: true },
    stranger: { email: "stranger@example.com", emailVerified: true }
  };
  const ctx = {
    context: { internalAdapter: { findUserById: async (userId: string) => users[userId] ?? null } }
  };
  assert.notEqual(await before!({ userId: "owner" } as never, ctx as never), false);
  await assert.rejects(async () => before!({ userId: "stranger" } as never, ctx as never), /not permitted/i);
  await assert.rejects(async () => before!({ userId: "missing" } as never, ctx as never), /not permitted/i);
  await assert.rejects(async () => before!({ userId: "owner" } as never), /not permitted/i);
});

test("environment wiring enables the allowlist and rejects a malformed value at startup", () => {
  const env = {
    BETTER_AUTH_SECRET: randomBytes(48).toString("hex"),
    GOOGLE_CLIENT_ID: "fixture-google", GOOGLE_CLIENT_SECRET: "fixture-google-secret",
    OWNER_ALLOWED_EMAILS: "owner@example.com"
  };
  const id = identityFromEnvironment(config, env);
  assert.equal(typeof id.options.databaseHooks?.user?.create?.before, "function");
  assert.throws(() => identityFromEnvironment(config, { ...env, OWNER_ALLOWED_EMAILS: "bad" }));
});

test("open sign-up admits everyone but keeps the owner list valid and limited", () => {
  const env = {
    BETTER_AUTH_SECRET: randomBytes(48).toString("hex"),
    GOOGLE_CLIENT_ID: "fixture-google", GOOGLE_CLIENT_SECRET: "fixture-google-secret",
    OWNER_ALLOWED_EMAILS: "owner@example.com"
  };
  const open = identityFromEnvironment(config, { ...env, OPEN_SIGN_UP: "true" });
  assert.equal(open.options.databaseHooks?.user?.create?.before, undefined);
  for (const closed of ["false", "", "TRUE", "yes", undefined]) {
    const limited = identityFromEnvironment(config, { ...env, OPEN_SIGN_UP: closed });
    assert.equal(typeof limited.options.databaseHooks?.user?.create?.before, "function");
  }
  assert.throws(() => identityFromEnvironment(config,
    { ...env, OPEN_SIGN_UP: "true", OWNER_ALLOWED_EMAILS: "bad" }));
  const owners = parseOwnerAllowlist(env.OWNER_ALLOWED_EMAILS);
  assert.equal(isCloudServiceOwner(owners, "owner@example.com", true), true);
  assert.equal(isCloudServiceOwner(owners, "stranger@example.com", true), false);
});
