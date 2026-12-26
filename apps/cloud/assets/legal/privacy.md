**Effective date:** 26 December 2026
**Operator:** Osman Aslan (oaslananka)
**Contact:** [info@oaslananka.dev](mailto:info@oaslananka.dev)

This policy covers the hosted service at kicad-mcp-pro.oaslananka.dev ("Cloud") and the Connector that links your computer to it. The local server that runs only on your computer is covered by the [local privacy policy](https://oaslananka.github.io/kicad-mcp-pro/privacy/).

## In short

- Cloud passes requests from your AI application to your computer and passes the answers back.
- Design data goes through Cloud while a request is handled. Cloud does not store it.
- Cloud stores what it needs to sign you in, to know which computer and project are yours, and to show your activity.
- Cloud has no advertising, and we do not sell personal data. Our web pages use one visit counter, described under "Visit statistics".

## What we store

| Category | Data | Why |
|---|---|---|
| Account | Name, email address, whether it is verified, profile picture address, the Google or GitHub account identifier, and provider tokens (encrypted) | Sign-in |
| Sessions | Session token, IP address, browser type, times | Keep you signed in and protect the account |
| Devices and projects | Device name, device public key, project names, last-seen time, the access you chose for each project | Reach the right computer and enforce your choice |
| AI connections | Applications you authorised, their permissions, access and refresh tokens, a record of permission changes | Let the application act for you and let you revoke it |
| Activity | For each tool call: application, tool name, result status and time. No arguments and no results. Monthly totals. | Show your usage, apply the limit of your plan and investigate abuse |
| Plan, only if you buy one | Your internal account identifier, the plan, its limit and its renewal or end date. We can also see the purchase details that our payment provider shows sellers, such as name, email address, billing address, amount and date. We never receive your full card number. | Apply your plan and help with billing questions |
| Security records | Pairing and connection challenges, rate-limit counters, one-use write records, and, if you register them, passkey public keys and command-line tokens (as hashes) | Prevent replay and abuse |

Your local folder paths are not part of the project record.

## What passes through without being stored

Tool requests and results can contain schematic and board content, component lists, file names and local file paths. Cloud holds them in memory only long enough to deliver them. Your AI application receives the results and handles them under its own privacy policy.

## What stays on your computer

Your project files, the device private key (in the operating system credential store on Windows) and the backups made before each remote edit. We cannot see or delete them.

## Who else processes data

| Provider | Role |
|---|---|
| Cloudflare | Carries all traffic to Cloud and provides the visit statistics. Encryption from your side ends at Cloudflare's network, so Cloudflare can process request content. |
| Google or GitHub | Sign-in, depending on which you choose |
| Polar Software, Inc. ("Polar") | Sells paid plans, if Cloud offers them, as our reseller and merchant of record. See "If paid plans are offered". |
| A commercial virtual server provider; the provider and country can change and may be in Türkiye or elsewhere | Runs the server and database |

Your AI application (for example Claude or ChatGPT) is a service you choose and connect yourself.

## If paid plans are offered

To know which plan applies, our billing service looks up your internal account identifier in Polar's records. We do not send Polar your name, email address, project names or designs.

If you open a payment or billing page, you leave Cloud and are on Polar's website. There you enter your email address, billing details and payment details yourself. Polar and its payment processor handle them under [Polar's privacy policy](https://polar.sh/legal/privacy).

## Visit statistics

Our web pages load Cloudflare Web Analytics. It measures page views and loading speed and shows us totals by page, referring site, country, device type, browser and operating system. It does not see your designs, tool calls or account details. Cloudflare [states](https://developers.cloudflare.com/web-analytics/about/) that it does not collect or use visitors' personal data for this. A content blocker can stop it without affecting Cloud.

## Who can see your data

The operator can see your name, email address, sign-in provider, last sign-in, device names, connected applications and their permissions, and how many tool calls you made, and can block or delete an account. The operator accesses the database for operation, support and security.

## How long we keep it

- Account, devices, projects, permissions, permission history and activity: until you delete your account. Maintenance may remove older activity details earlier.
- Expired sign-in, pairing, connection and token records: until maintenance removes them or you delete your account.
- Database backups are encrypted. We keep the latest copy and may keep up to three more on a separate machine we control. Newer backups replace older ones.

## Deleting your data

Sign in and use [Delete account](/account/delete). This removes your account, sessions, tokens, devices, projects, permissions and activity. We keep one record holding only your former internal account identifier, so that tokens issued before deletion stay refused. A few technical records without your name or email address, such as one-use identifiers and rate-limit counters, may also remain. Deleted data stays in the encrypted backups until newer backups replace them. Backups on your own computer are yours to delete. If you bought a plan, Polar keeps its own purchase records after you delete your account; ask Polar about those.

## Your rights

Depending on where you live, you may ask for access to your data, a copy of it, correction or deletion, or object to processing, and you may complain to your data protection authority. Write to [info@oaslananka.dev](mailto:info@oaslananka.dev). We use your data to provide the service you asked for and to keep it secure.

## International transfers

The server runs on a rented virtual server that may be in Türkiye or another country, and we may move it. Cloudflare and Google or GitHub operate worldwide, and Polar is based in the United States. Your data can therefore be processed outside the country you live in.

## Cookies and browser storage

Only what the service needs: a sign-in session cookie, short-lived cookies that protect sign-in, consent and settings forms, and an appearance preference cookie. Two browser storage entries remember whether a menu is open and, for a few minutes, a pairing you started before signing in.

## Children

Cloud is for people aged 18 or over.

## Changes

We will update the effective date and, for material changes, show a notice in Cloud.
