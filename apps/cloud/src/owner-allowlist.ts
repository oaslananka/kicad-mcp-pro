import { APIError } from "better-auth/api";

/** Characters that never belong in one exact mailbox: whitespace, list separators, wildcards. */
const FORBIDDEN = /[\s,*]/;

/**
 * Exact, plausible mailbox: one local part, one "@", and a dotted domain with no
 * empty label. No wildcards, bare domains or display names. Linear-time by
 * construction (no regular expression with nested or overlapping quantifiers).
 */
function isExactMailbox(value: string): boolean {
  if (FORBIDDEN.test(value)) return false;
  const at = value.indexOf("@");
  if (at < 1 || at !== value.lastIndexOf("@")) return false;
  const labels = value.slice(at + 1).split(".");
  return labels.length >= 2 && labels.every(label => label.length > 0);
}

/**
 * Parse OWNER_ALLOWED_EMAILS. Unset or blank leaves sign-in unrestricted (the
 * historical behaviour). A value that is present but malformed throws, so a typo
 * can never silently widen access.
 */
export function parseOwnerAllowlist(raw: string | undefined): ReadonlySet<string> | undefined {
  if (raw === undefined || raw.trim() === "") return undefined;
  const entries = raw.split(",").map(item => item.trim().toLowerCase());
  if (entries.some(item => !isExactMailbox(item))) {
    throw new Error("OWNER_ALLOWED_EMAILS must be a comma-separated list of exact e-mail addresses");
  }
  return new Set(entries);
}

/**
 * Who may sign in. OPEN_SIGN_UP=true admits everyone
 * while OWNER_ALLOWED_EMAILS keeps naming the service owners. Any other value
 * keeps sign-in limited to that list.
 */
export function signInAllowlist(env: NodeJS.ProcessEnv): ReadonlySet<string> | undefined {
  const owners = parseOwnerAllowlist(env.OWNER_ALLOWED_EMAILS);
  return env.OPEN_SIGN_UP === "true" ? undefined : owners;
}

/** Without an allowlist everyone is allowed; with one only a verified, listed address is. */
export function isOwnerAllowed(
  allowlist: ReadonlySet<string> | undefined,
  email: string | null | undefined,
  emailVerified: boolean | null | undefined
): boolean {
  if (!allowlist) return true;
  return emailVerified === true && typeof email === "string" && allowlist.has(email.trim().toLowerCase());
}

function denied(): Error {
  return new APIError("FORBIDDEN", { message: "This account is not permitted to use this service." });
}

type HookContext = {
  context?: {
    internalAdapter?: {
      findUserById?: (id: string) => Promise<{ email?: string; emailVerified?: boolean } | null>;
    };
  };
} | null | undefined;

/** Better Auth hooks that refuse new accounts and new sessions for anyone off the list. */
export function ownerAllowlistHooks(allowlist: ReadonlySet<string>) {
  return {
    user: {
      create: {
        // Better Auth awaits this hook; a rejected promise aborts the user creation.
        before: (user: { email?: string; emailVerified?: boolean }): Promise<boolean> =>
          isOwnerAllowed(allowlist, user.email, user.emailVerified)
            ? Promise.resolve(true)
            : Promise.reject(denied())
      }
    },
    session: {
      create: {
        before: async (session: { userId?: string }, ctx?: HookContext) => {
          const find = ctx?.context?.internalAdapter?.findUserById;
          const user = session.userId && find ? await find(session.userId) : null;
          if (!user || !isOwnerAllowed(allowlist, user.email, user.emailVerified)) throw denied();
          return true;
        }
      }
    }
  };
}
