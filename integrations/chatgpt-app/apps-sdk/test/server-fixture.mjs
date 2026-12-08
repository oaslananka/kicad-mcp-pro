// Keep production startup unchanged; a normal test-only exit flushes V8 coverage.
process.once("disconnect", () => process.exit(0));
await import("../dist/server.js");
