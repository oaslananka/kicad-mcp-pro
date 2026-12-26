# ChatGPT directory listing for the hosted Cloud connector

**Status: prepared, not submitted.** The package is
`integrations/cloud-directory-plugin`. It holds the listing texts, the sign-in
addresses, one skill and the review test cases. The older
[Apps sample](chatgpt-apps.md) is a separate, local demo.

Rules read on 2026-12-26:
[package format](https://developers.openai.com/plugins/build/plugins),
[submission](https://developers.openai.com/plugins/deploy/submission) and the
[plugin guidelines](https://developers.openai.com/apps-sdk/app-submission-guidelines).
Read them again on the day of submission.

## What the package says

| Field | Value |
| --- | --- |
| Name | Design Tools for KiCad |
| Subtitle | Check and edit KiCad designs |
| Server | `https://kicad-mcp-pro.oaslananka.dev/mcp` |
| Sign-in | OAuth with a client metadata document (CIMD) |
| Scopes | `projects:read`, `projects:write`, `offline_access` |
| Test cases | 5 positive, 3 negative, in `plugin.json` |
| Commerce | None. The plugin sells nothing, names no plan and links to no payment page. See [Paid plans](#paid-plans). |

The write scope only lets the user choose **Edit**. Every project stays Off
until the user picks Off, Read or Edit for ChatGPT.

## Paid plans

Cloud may offer paid plans on its own website. The plugin guidelines do not
allow a plugin to sell subscriptions, show plans, promote an upgrade or link to
a payment page, and the listing must not advertise prices. A person who already
has a plan may sign in and use what it includes. So:

- Listing texts, skills and tool answers do not mention plans, prices or
  upgrades.
- A refused request says what the limit is and what the user can do without
  buying anything.
- The rules do not say whether a free service with a paid tier on its own
  website may be listed. If plans are on sale on the day of submission, say so
  to the reviewer instead of leaving it out.

## Steps

1. Build the archives. They go to `dist/cloud-plugin`:

    ```bash
    python scripts/build_cloud_plugin_archives.py
    ```

2. In `platform.openai.com/plugins`, choose the verified developer identity and
   upload the file that ends in `-chatgpt.zip`.
3. The portal shows a domain token. Set it as `OPENAI_APPS_CHALLENGE` in the
   production settings and deploy. This address must then show only the token:
   `https://kicad-mcp-pro.oaslananka.dev/.well-known/openai-apps-challenge`
4. Connect the server in the portal with the review account.
5. Run every test case with that account, then record the walkthrough video and
   enter its address.
6. Put the sign-in details of the review account only in the secure review form.
7. Record the result in [`docs/public-listing.md`](../public-listing.md).

## Review account

The reviewer needs an account that works at once, without a second factor, an
e-mail code or a private network. It needs:

- its own paired computer that stays switched on, with KiCad 10 and the current
  app;
- one copy of the public demo project
  `tests/fixtures/benchmark_projects/pass_sensor_node`, set to **Edit**;
- no private board, and no access to the accounts or projects of other people.

After each review, put resistor R1 back to `1k`.

### Temporary review sign-in

Google and GitHub can ask for an extra code on a new computer, so a reviewer
may not get in. For the time of a review, the service can offer a password
sign-in for one demo account, `store-review@kicad-mcp-pro.oaslananka.dev`. It is
off by default, opens no other account and is never a service owner. The
account cannot be linked to a Google or GitHub account.

To open it:

1. In `apps/cloud`, run `node scripts/new-review-password.mjs` on your own
   computer. It prints a password and its hash. Keep the password for the review
   form only.
2. In the production settings, set `REVIEW_SIGN_IN_PASSWORD_HASH` to the hash and
   `REVIEW_SIGN_IN_UNTIL` to the last day, for example `2027-01-31`, at most 90
   days ahead. Then deploy as described in
   [the production guide](https://github.com/oaslananka/kicad-mcp-pro/blob/main/apps/cloud/infra/PRODUCTION-DEPLOY.md).
3. Sign in at `https://kicad-mcp-pro.oaslananka.dev/sign-in/review`, pair the demo
   computer and add the demo project.
4. Give the reviewer that address, the user name and the password in the secure
   review form.

While it is open, the normal sign-in page shows a small link for reviewers.
After the last day the service closes the sign-in within a minute and ends every
session and app connection of the demo account. The demo computer stays paired
for the next review. To close it earlier, remove both settings and deploy, or
block the account on the Admin page, which also disconnects its computer.

## Before submitting

- [ ] `CLOUD_MCP_DIRECT_TOOL_PILOT=true` and `OPEN_SIGN_UP=true` in production.
- [ ] ChatGPT lists the named tools, and each one was called once.
- [ ] The review sign-in is open past the expected end of the review, and it works
      from a computer that never signed in before.
- [ ] A project set to **Read** refuses an edit, and a project set to **Off** is
      not listed.
- [ ] **Pause** and **Disconnect** stop access at once.
- [ ] The privacy, terms and support pages open without signing in.
