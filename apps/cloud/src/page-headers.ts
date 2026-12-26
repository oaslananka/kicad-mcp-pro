/** Response headers of every server-rendered browser page. */
export const pageHeaders = {
  "Content-Type":"text/html; charset=utf-8",
  "Cache-Control":"no-store",
  "X-Content-Type-Options":"nosniff",
  // HTML form navigations with no-referrer transmit Origin: null in Chrome;
  // same-origin preserves the verified Origin for first-party OAuth POSTs.
  "Referrer-Policy":"same-origin",
  "Content-Security-Policy":"default-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self' https://github.com https://accounts.google.com; style-src 'self'; font-src 'self'; img-src 'self'; manifest-src 'self'; script-src 'self' https://static.cloudflareinsights.com; connect-src 'self' https://cloudflareinsights.com"
};
