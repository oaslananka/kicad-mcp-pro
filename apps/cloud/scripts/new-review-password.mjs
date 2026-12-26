// Creates a password for the temporary store-review sign-in and its hash.
// Run it on your own computer. The password is shown once and stored nowhere.
import {randomBytes} from "node:crypto";
import {hashPassword} from "better-auth/crypto";

const password=randomBytes(18).toString("base64url");
process.stdout.write([
  "Password (only for the secure review form): "+password,
  "REVIEW_SIGN_IN_PASSWORD_HASH="+await hashPassword(password),
  ""
].join("\n"));
