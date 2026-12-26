import { betterAuth } from "better-auth";
import { jwt } from "better-auth/plugins";
import { mcp } from "@better-auth/mcp";
import { cimd } from "@better-auth/cimd";
import { fetchClientMetadataResource } from "@better-auth/cimd/node";
import pg from "pg";
import {captureOAuthProviderError} from "./oauth-error.js";
import type { Config } from "./config.js";
import { ownerAllowlistHooks, signInAllowlist } from "./owner-allowlist.js";
import { reviewSignInFromEnvironment, reviewSignInPlugin, type ReviewSignIn } from "./review-sign-in.js";
import { accountBlockSessionHooks, PgAccountLifecycle } from "./account-lifecycle.js";

export type IdentitySecrets = {
  secret: string;
  googleId: string;
  googleSecret: string;
  githubId: string;
  githubSecret: string;
  /** Temporary store-review access; absent means off. */
  review?: ReviewSignIn;
};

function identityHooks(database:pg.Pool,allowedEmails?:ReadonlySet<string>){
  const block=accountBlockSessionHooks(new PgAccountLifecycle(database),database);
  const allowlist=allowedEmails?ownerAllowlistHooks(allowedEmails):undefined;
  return {
    ...(allowlist?{user:allowlist.user}:{}),
    session:{create:{
      before:async(...args:Parameters<NonNullable<typeof allowlist>["session"]["create"]["before"]>)=>{
        if(allowlist)await allowlist.session.create.before(...args);
        return block.before(args[0]);
      },
      after:block.after
    }}
  };
}

// Gemini's client metadata lives on accountlinking.google.com, but Google
// publishes its signing keys on another origin. Allow that pair only: a global
// trusted origin would also be accepted for redirects and cross-site requests.
const GOOGLE_KEY_ORIGINS = new Set(["https://www.gstatic.com","https://www.googleapis.com"]);
export function isGoogleAccountLinkingKeys(clientId: string, jwksUri: string): boolean {
  return URL.canParse(clientId) && URL.canParse(jwksUri) &&
    new URL(clientId).origin === "https://accountlinking.google.com" &&
    GOOGLE_KEY_ORIGINS.has(new URL(jwksUri).origin);
}

// Use Better Auth as a FIRST-PARTY issuer; an external OAuth provider is not
// stacked on top of this. Resource, OAuth client and user identities are distinct.
export function createIdentity(
  config: Pick<Config, "publicOrigin" | "audience" | "databaseUrl">,
  credentials: IdentitySecrets,
  pool?: pg.Pool,
  allowedEmails?: ReadonlySet<string>,
  // Tests replace the network fetch of client metadata documents.
  fetchMetadata: typeof fetchClientMetadataResource = fetchClientMetadataResource
) {
  const googleConfigured=Boolean(credentials.googleId&&credentials.googleSecret);
  const githubConfigured=Boolean(credentials.githubId&&credentials.githubSecret);
  if (credentials.secret.length < 32 || (!googleConfigured&&!githubConfigured) ||
      Boolean(credentials.googleId)!==Boolean(credentials.googleSecret) ||
      Boolean(credentials.githubId)!==Boolean(credentials.githubSecret)) {
    throw new Error("Identity requires a secret and at least one complete social OAuth provider");
  }
  const database=pool ?? new pg.Pool({
    connectionString: config.databaseUrl,
    max: 5,
    connectionTimeoutMillis: 3000
  });
  return betterAuth({
    baseURL: config.publicOrigin,
    secret: credentials.secret,
    database,
    onAPIError:{
      onError(error){
        captureOAuthProviderError(error);
        // Never expose provider exception details or OAuth credentials in logs.
        if(!error || typeof error!=="object" || !("status" in error)){
          // The SQL fence denial is expected after user-initiated revoke.
          if(!(error && typeof error==="object" && "code" in error &&
            error.code==="23514" && "message" in error &&
            error.message==="oauth_client_revoked")) {
            console.error("OAuth provider request failed");
          }
        }
      }
    },
    // Blocked accounts never get a session. In an optional private deployment
    // only listed, verified e-mail addresses may also create an account or a
    // session; unset keeps sign-in unrestricted.
    databaseHooks:identityHooks(database,allowedEmails),
    emailAndPassword: { enabled: false },
    user: { modelName: "users" },
    socialProviders: {
      ...(googleConfigured?{google:{
        clientId:credentials.googleId,clientSecret:credentials.googleSecret
      }}:{}),
      ...(githubConfigured?{github:{
        clientId:credentials.githubId,clientSecret:credentials.githubSecret
      }}:{})
    },
    account: {
      encryptOAuthTokens: true,
      accountLinking: {
        enabled: true,
        disableImplicitLinking: true
      }
    },
    plugins: [
      jwt({
        jwks: {
          keyPairConfig: { alg: "RS256" },
          rotationInterval: 60 * 60 * 24 * 30,
          gracePeriod: 60 * 60 * 24 * 30
        }
      }),
      mcp({
        resource: config.audience,
        loginPage: "/sign-in",
        consentPage: "/consent",
        scopes: ["openid", "profile", "offline_access", "projects:read", "projects:write", "projects:manage"]
      }),
      cimd({
        fetchClientMetadataResource: fetchMetadata,
        metadataProfile: "mcp-2026-07-28",
        isCrossOriginJwksUriAllowed: ({clientId,jwksUri}) =>
          isGoogleAccountLinkingKeys(clientId,jwksUri)
      }),
      reviewSignInPlugin(config.publicOrigin,credentials.review)
    ]
  });
}
export type Identity = ReturnType<typeof createIdentity>;

export function identityFromEnvironment(
  config: Pick<Config, "publicOrigin" | "audience" | "databaseUrl">,
  env: NodeJS.ProcessEnv = process.env
): Identity {
  const review = reviewSignInFromEnvironment(env, config.publicOrigin);
  const allowed = signInAllowlist(env);
  return createIdentity(config, {
    secret: env.BETTER_AUTH_SECRET ?? "",
    googleId: env.GOOGLE_CLIENT_ID ?? "",
    googleSecret: env.GOOGLE_CLIENT_SECRET ?? "",
    githubId: env.GITHUB_CLIENT_ID ?? "",
    githubSecret: env.GITHUB_CLIENT_SECRET ?? "",
    review
  }, undefined, allowed && review ? new Set([...allowed, review.email]) : allowed);
}


// Explicit opt-in until first-party login, consent, and real OAuth issuance
// are proven end to end with registered Google/GitHub clients.
export function configuredIdentity(
  config: Config,
  env: NodeJS.ProcessEnv = process.env
): Identity | undefined {
  const mode = env.AUTH_MODE ?? "external";
  if (mode === "external") return undefined;
  if (mode !== "builtin") throw new Error("AUTH_MODE must be external or builtin");
  if (config.issuer !== config.publicOrigin + "/api/auth" ||
      config.jwksUrl !== config.publicOrigin + "/api/auth/jwks") {
    throw new Error("Built-in OAuth issuer and JWKS must match this public origin");
  }
  return identityFromEnvironment(config, env);
}
