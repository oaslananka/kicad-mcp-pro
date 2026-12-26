# ChatGPT directory listing for the hosted Cloud connector

**Status: prepared, not submitted.** The package is
`integrations/cloud-directory-plugin`. It holds the listing texts, the sign-in
addresses, one skill and the review test cases. The older
[Apps sample](chatgpt-apps.md) is a separate, local demo.

Rules read on 2026-12-26:
[package format](https://developers.openai.com/plugins/build/plugins) and
[submission](https://developers.openai.com/plugins/deploy/submission). Read them
again on the day of submission.

## What the package says

| Field | Value |
| --- | --- |
| Name | Design Tools for KiCad |
| Subtitle | Check and edit KiCad designs |
| Server | `https://kicad-mcp-pro.oaslananka.dev/mcp` |
| Sign-in | OAuth with a client metadata document (CIMD) |
| Scopes | `projects:read`, `projects:write`, `offline_access` |
| Test cases | 5 positive, 3 negative, in `plugin.json` |
| Commerce | None. The plugin sells nothing and links to no paid plan. |

The write scope only lets the user choose **Edit**. Every project stays Off
until the user picks Off, Read or Edit for ChatGPT.

## Steps

1. Build the archives in an empty folder:

    ```bash
    python scripts/build_cloud_plugin_archives.py --out <empty folder>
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

## Before submitting

- [ ] `CLOUD_MCP_DIRECT_TOOL_PILOT=true` and `OPEN_SIGN_UP=true` in production.
- [ ] ChatGPT lists the named tools, and each one was called once.
- [ ] The review account works from a computer that never signed in before.
- [ ] A project set to **Read** refuses an edit, and a project set to **Off** is
      not listed.
- [ ] **Pause** and **Disconnect** stop access at once.
- [ ] The privacy, terms and support pages open without signing in.
