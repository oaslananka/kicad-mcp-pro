import http from "node:http";
import {isIPv4} from "node:net";
import {networkInterfaces} from "node:os";

// The deployment requires an in-container readiness probe. Reuse Node itself rather
// than adding curl/wget to the minimal runtime image. PUBLIC_ORIGIN selects
// the expected Host. Probe only the actual local IPv4 listener, never DNS
// or Cloudflare. Legacy wildcard listeners are checked through loopback.
try {
  const expected = new URL(process.env.PUBLIC_ORIGIN ?? "");
  const port = Number(process.env.PORT || "8787");
  const listenHost = process.env.HOST ?? "127.0.0.1";
  const hostname = listenHost === "0.0.0.0" ? "127.0.0.1" : listenHost;
  const local = hostname === "127.0.0.1" || Object.values(networkInterfaces()).some(
    interfaces => interfaces?.some(info => info.family === "IPv4" && info.address === hostname)
  );
  if (!isIPv4(hostname) || !local || !["http:", "https:"].includes(expected.protocol) ||
      !Number.isSafeInteger(port) || port < 1 || port > 65535) {
    process.exitCode = 1;
  } else {
    const request = http.get({
      hostname,
      port,
      path: "/health",
      headers: { Host: expected.host },
      timeout: 3_000,
    }, response => {
      response.resume();
      process.exitCode = response.statusCode === 200 ? 0 : 1;
    });
    request.on("timeout", () => request.destroy(new Error("health timeout")));
    request.on("error", () => { process.exitCode = 1; });
  }
} catch {
  process.exitCode = 1;
}
