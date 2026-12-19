import { APIError } from "better-auth/api";

/** Exact, plausible mailbox. No wildcards, domains or display names. */
const EMAIL = /^[^\s@,*]+@[^\s@,*]+\.[^\s@,*]+$/;

/**
 * Parse OWNER_ALLOWED_EMAILS. Unset or blank leaves sign-in unrestricted (the
 * historical behaviour). A value that is present but malformed throws, so a typo
 * can never silently widen access.
 */
export function parseOwnerAllowlist(raw: string | undefined): ReadonlySet<string> | undefined {
  if (raw === undefined || raw.trim() === "") return undefined;
  const entries = raw.split(",").map(item => item.trim().toLowerCase());
  if (entries.some(item => !EMAIL.test(item))) {
    throw new Error("OWNER_ALLOWED_EMAILS must be a comma-separated list of exact e-mail addresses");
  }
  return new Set(entries);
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

function denied(): APIError {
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
        before: async (user: { email?: string; emailVerified?: boolean }) => {
          if (!isOwnerAllowed(allowlist, user.email, user.emailVerified)) throw denied();
          return true;
        }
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
