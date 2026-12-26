# Portable, Doppler-first Cloud deployment

Short path: [QUICKSTART.md](QUICKSTART.md) prepares Doppler and the Cloudflare Tunnel with
dry-run-first helpers. This runbook remains the full contract.

**Scope:** one owner-controlled Linux device or VPS and one configured HTTPS
hostname; existing production remains intact. A green test/CI run means this
installer is source-validated, **not** that an arbitrary new VPS, provider
registration or DNS cutover has been independently accepted.

## Contract and secrets boundary

- Doppler is the canonical source of **static** runtime settings and secrets.
  No `.env`, extra GitHub Actions secrets, GitHub Variables or secret-containing
  OCI build arguments are needed. User sessions, OAuth grants and dynamic
  signing keys/metadata still live in encrypted/controlled PostgreSQL state.
- GitHub deployment eligibility uses CI metadata only. No Cloud runtime token is required by the hosted preflight. Existing unrelated CI secret consumers are not changed.
- Every VPS requires its **own** read-only Doppler service token as a bootstrap
  credential, registered via the official CLI at the deployment worktree's
  filesystem scope. The VPS cannot obtain a token merely because GitHub has
  one; GitHub Actions has no VPS admin/SSH access. A scoped token is itself a
  bootstrap credential stored by the Doppler CLI, not inside the app's Doppler
  secrets or in Git. Use a separate, independently revocable token for each deployment host. In directory-scoped mode, an inherited
  `DOPPLER_TOKEN`, `DOPPLER_PROJECT` or `DOPPLER_CONFIG` could override the
  directory selection: the wrapper explicitly refuses these combinations. See official Doppler
  service-token docs.
- Domain, OAuth issuer/JWKS/audience, PostgreSQL password, GitHub/Google OAuth
  client credentials, Better Auth root secret, management identity, allowed
  origins and dedicated Docker ingress network name are set in Doppler.
- The **source GitHub repository and deploy eligibility logic** remain fixed by
  design: deployments from other repos or untested pull requests are rejected.

### Required Doppler keys (new VPS, GitHub-only login)

| Name | Meaning |
| --- | --- |
| `PUBLIC_ORIGIN` | Exact HTTPS origin, no trailing slash or path |
| `OAUTH_ISSUER` | `PUBLIC_ORIGIN` + `/api/auth` |
| `OAUTH_JWKS_URL` | `PUBLIC_ORIGIN` + `/api/auth/jwks` |
| `OAUTH_AUDIENCE` | `PUBLIC_ORIGIN` + `/mcp` |
| `KICAD_DB_PASSWORD` | Fresh production PostgreSQL password |
| `AUTH_MODE` | Exactly `builtin` for new VPS first launch (not `external`) |
| `BETTER_AUTH_SECRET` | Independent cryptographically random auth root secret, at least 32 characters |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | New domain's GitHub OAuth app credentials |
| `OWNER_ALLOWED_EMAILS` | Optional. Comma-separated exact e-mail addresses; these verified accounts are the service owners and, unless `OPEN_SIGN_UP` is `true`, the only ones that can create an account or sign in. A malformed value stops startup. |
| `OPEN_SIGN_UP` | Optional, `true` or `false` (default). `true` lets everyone sign in while the owner pages stay with `OWNER_ALLOWED_EMAILS`, which must then be set. |
| `OPENAI_APPS_CHALLENGE` | Optional. The public token that OpenAI shows for domain verification, served as plain text at `/.well-known/openai-apps-challenge`. Without it that address returns 404. |
| `REVIEW_SIGN_IN_PASSWORD_HASH` / `REVIEW_SIGN_IN_UNTIL` | Optional, only together. Opens a password sign-in for one demo account until the end of the given UTC day, at most 90 days ahead. Create the hash with `node scripts/new-review-password.mjs`; never store the password itself. Leave both unset outside a store review. |
| `BILLING_SERVICE_URL` / `BILLING_SERVICE_TOKEN` | Optional, only together. Connects a hosted installation to a billing service, which then decides the plan of each account. Plans limit the tool calls of a calendar month, so `USAGE_TELEMETRY_ENABLED` must not be `false`. Self-hosted installations leave both empty: no plans, no limits and no billing pages. The privacy policy and the terms name the payment provider; change both before using another one. |
| `KICAD_TUNNEL_SUBNET` | Unused private IPv4 /29 for dedicated ingress |
| `KICAD_TUNNEL_APP_IP` | Fixed usable app IPv4 in that subnet (not gateway or peer) |
| `TRUSTED_CLOUDFLARED_PEERS` | Exact Cloudflare container IPv4 in that subnet |
| `KICAD_DEPLOY_TARGET_HOST` | Exact Linux hostname of the selected device |
| `KICAD_DEPLOY_TARGET_ID` | SHA-256 of trimmed `/etc/machine-id` on the selected device |
| `KICAD_TUNNEL_NETWORK` | Dedicated Docker bridge name for this VPS, e.g. `kicad_private_ingress` |
| `KICAD_CLOUDFLARE_TUNNEL_TOKEN` | Token for a **dedicated, remotely managed** Cloudflare Tunnel |

Optional when explicitly configured: `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, `MANAGEMENT_CLIENT_ID`, `ALLOWED_ORIGINS`
(comma-separated exact HTTPS origins; invalid entries fail preflight) and backup
age keys. When both Google credentials are present, production smoke checks
that the Google login option is displayed; no credential value is logged. Provider pairs must be complete; OAuth providers need their own
registered callback URLs for the **new** domain. `PAIRING_DEVICE_API_ENABLED`, `CONNECTOR_WS_ENABLED`,
`CONNECTOR_OPERATOR_ONESHOT_ENABLED` and `CONNECTOR_OPERATOR_NATIVE_DRC_ENABLED` must stay **false** until separate device-ingress
security acceptance. The portability bootstrap rejects them if enabled.

`DATABASE_URL` is intentionally composed inside Compose from the dedicated
container's fixed service hostname and database name, using the Doppler-provided
`KICAD_DB_PASSWORD` through `PGPASSWORD`; this avoids duplicating a credential
in a connection URL. Static internal Docker service names need not match your
public hostname.

## Select the deployment device in Doppler

Use the dedicated Cloud runtime config (`kicad-mcp-pro/prd_cloud`) for the
production host, or a separately scoped config for an independent installation.
On the new device obtain its nonsecret selectors:

```bash
hostname
printf '%s' "$(cat /etc/machine-id)" | sha256sum
```

Set the first value as `KICAD_DEPLOY_TARGET_HOST`, the digest as
`KICAD_DEPLOY_TARGET_ID`, and an unused dedicated bridge name as
`KICAD_TUNNEL_NETWORK`. Do not put an SSH private key or server password in
GitHub Actions. Run the deployment command on the selected device (directly
or through an already authorized device manager). IP changes do not require
DNS changes when using the same dedicated Tunnel. A mismatched device or
shared ingress is rejected before Docker mutation. Never reuse the old
host's bootstrap token; provision a separately revocable read-only token.

## Device ingress is a separate acceptance gate

The disabled-device baseline deliberately supports account sign-in without
opening the signed device API. The offline Worker candidate and edge
inventory checker cover all five device POST paths (challenge, status,
redeem, project and inventory) and the exact Connector WebSocket GET path.
Both per-source and per-location aggregate budgets are required by the
Worker; missing or failing bindings deny forwarding. This is not an
approved deployment configuration.

Cloudflare's [Rate Limiting binding documentation](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)
describes approximate limits per location, not a global hard quota.
Keep the existing application quotas and signed-device checks.
[Cloudflare HTTP header documentation](https://developers.cloudflare.com/fundamentals/reference/http-headers/)
also describes same-zone Worker subrequest source attribution; local tests
cannot prove that a forwarded client address survives the real edge.
Require live provenance and route-normalization tests, a passing private
ingress topology check, separate accepted edge protection, and actual
owner-authorized enrollment before enabling any device pilot. Do not
replace a shared zone's existing security rule, attach a Worker route,
or change the topology merely because an offline candidate passes.

### Isolated application egress design (not yet a production profile)

The existing review-only Compose overlay shares an outbound bridge between
the app and cloudflared. That does **not** satisfy the current topology
checker, which requires every application network to be internal.
Do not change the checker to accept that shared outbound bridge.

A separate egress gateway is a candidate that retains the stricter boundary:

- A fixed-address internal ingress bridge contains only the app and the
  dedicated Tunnel connector. Bind the app listener to its ingress address,
  not every interface. Adapt readiness probes to that exact address.
- The app's database network and its separate egress-client network are both
  internal. The egress gateway alone joins the latter and a dedicated
  outbound bridge; the Tunnel has its own separate outbound bridge.
- Node 24 and 26 support
  [environment-configured HTTP(S) proxies](https://nodejs.org/api/http.html#built-in-proxy-support).
  Use verified TLS end to end; do not intercept TLS, trust arbitrary
  destinations or permit access to private addresses. Audit dynamic OAuth
  client metadata, DNS rebinding, redirects, timeouts and resource limits
  before selecting a maintained gateway implementation.
- The topology checker must still pass. Separately verify membership of
  every internal bridge, no direct app egress, denial from the egress side
  to the app listener, no published ports and real OAuth round trips.
  The gateway is a distinct trust boundary; Docker admin access remains
  outside the container isolation guarantee.

An MSI disposable network experiment confirmed the current topology checker
passes with internal app networks, fixed ingress peers and separate
outbound networks. The app could reach public Google OIDC discovery over
a restricted CONNECT fixture while direct Internet access, an unapproved
destination and access to the listener from the app egress interface were
denied. The fixture was removed. This is a feasibility observation, not a
test of a production gateway, actual OAuth callback, or live Cloudflare
source-header provenance. The current production profile stays unchanged.

### CIMD compatibility and direct-egress review alternative

Do not assume the restricted CONNECT experiment supports the full OAuth
client registration flow. The currently pinned Better Auth CIMD Node
transport resolves DNS itself, validates all addresses, and uses a
one-use HTTPS agent with the validated address pinned. Node's
environment proxy support applies to the global agent, not automatically
to this custom transport. On MSI the actual installed CIMD transport
failed DNS resolution (EAI_AGAIN) inside the proxy-only network, whereas
ordinary fetch through that same fixture passed. No CONNECT request was
observed for the CIMD fetch. Replacing the pinned lookup with unrestricted
proxy resolution would undermine its SSRF protection.

A second disposable Docker experiment used an isolated private ingress
bridge, a fixed ingress-only app listener, and one separate outbound
bridge per app and Tunnel peer. The real installed CIMD HTTPS transport
successfully retrieved Google OIDC discovery with certificate validation;
a private destination was rejected by the transport. Requests to both
app addresses from an unrelated bridge and to the outbound listener
from within the app were denied. Each outbound bridge had exactly one
member; the ingress bridge had exactly two. No host ports or production
credentials were used. The strict existing topology checker correctly
returned APP_HAS_NONPRIVATE_NETWORK. That verdict is not overridden.

The offline `compose.direct-egress.review.yml` overlay models this
alternative, applied after the base and existing isolated candidate
only for synthetic Compose configuration inspection. It has a distinct
project/volume/network namespace and review-only service profiles,
explicitly disabled device flags and a private-address readiness probe.
The normal deployment selector does not select it. It is **not** a
production deployment option. Docker's documented
[bridge isolation](https://docs.docker.com/engine/network/drivers/bridge/)
and [isolated gateway mode](https://docs.docker.com/engine/network/port-publishing/)
are necessary but not sufficient for acceptance. Require a reviewed
security contract for direct application egress, including host firewall
and bridge membership changes, full OAuth/CIMD client registration and
actual edge provenance. The alternative does not enforce a destination
allowlist at the network layer. Do not weaken the strict existing gate
or enable pilots based on the feasibility experiment.

The separate read-only direct-egress reviewer is available from the Cloud
workspace after installing development dependencies:

```sh
node --import tsx src/direct-egress-review-cli.ts \
  --app APP --proxy PROXY --db DB --network PRIVATE_NETWORK \
  --database-network DATABASE_NETWORK --app-egress APP_EGRESS \
  --proxy-egress PROXY_EGRESS --expected-app APP_IP --expected-peer PEER_IP
```

Supply exact container/network names and pinned IPv4 addresses. The
reviewer reads a restricted Docker inspection projection and observes
the app port's actual IPv4/IPv6 TCP listening sockets; it does not read
container environment values. It checks the isolated ingress gateway,
separate singleton egress bridges, DB network membership, listener
binding and container hardening. A verdict of
`REVIEW_PREREQUISITES_MET` is structural evidence only. The original
strict ingress preflight must still refuse the direct-egress model.
An MSI disposable fixture verified the review verdict, rejection when
an extra container joined the app outbound bridge, and recovery after
the fixture member was removed. Neither this observation nor the review
command verifies host firewall/destination restrictions, real Cloudflare
header provenance, deployment drift after inspection, or a complete
owner-authorized OAuth/Connector journey.

### Scoped application egress firewall policy

Docker's [iptables backend](https://docs.docker.com/engine/network/firewall-iptables/)
processes `DOCKER-USER` before Docker's forwarding rules and after DNAT.
Host-bound traffic requires separate INPUT filtering. A disposable MSI
experiment verified an actual routed synthetic private endpoint was
reachable before the fixture rule, inaccessible after it, and that the
specific private-destination DROP counter increased. The installed CIMD
transport still reached public Google OIDC discovery over verified HTTPS.
All fixture firewall hooks, networks, container, and target namespace
were removed; no production rules were changed.

The pure `src/app-egress-policy.ts` builder supplies review-only rule
groups for an explicitly selected ingress, database, and app outbound
bridge, a distinct approved IPv4 uplink, and canonical on-link IPv4
ranges. It rejects incomplete or unsafe selectors. Destination denials
include private, shared, link-local and other special-use ranges (see the
[IANA registry](https://www.iana.org/assignments/iana-ipv4-special-registry/))
and the supplied locally routed ranges, before permitting TCP/443 to
the approved uplink with RETURN to Docker policy. It never grants a
global ACCEPT. It also models host INPUT denials, cross-bridge forwarding
denials for the app's internal bridges, and IPv6 denials for app bridges.
The Tunnel outbound bridge is deliberately outside these app rules.

A subsequent full-plan MSI fixture generated these rule groups from
the compiled builder under the unprivileged developer account. The
privileged fixture applied only hooks for uniquely named disposable
bridges and an exclusively owned chain. All groups were installed.
The fixed ingress peer and internal database TCP fixture remained
reachable, actual CIMD HTTPS discovery passed, a previously reachable
routed private test endpoint was denied (7 packets on its DROP rule),
and host gateway access was denied (10 packets on its INPUT DROP rule).
IPv6 was disabled on all fixture bridges and IPv6 deny hooks were
installed; active IPv6 forwarding was not exercised. The database was
a synthetic TCP service, not a real PostgreSQL or production session.
Exact temporary hooks, chain, containers, bridges and target network
namespace were removed. This proves the combined policy in the
observed fixture, not durable enforcement or production acceptance.

The companion `src/app-egress-firewall-review.ts` reviewer compares
sanitized ordered filter rule tokens against the generated policy.
It requires unconditional DOCKER-USER dispatch at the start of each
FORWARD chain, exact owned-chain contents, and the expected IPv4/IPv6
hooks ahead of other rules. Recompute the policy from independently
verified current selectors rather than trusting an old plan. The
builder explicitly includes the TCP match emitted by iptables -S.
In a disposable MSI network namespace the compiled reviewer accepted
actual kernel rule inventory, rejected loss of terminal DROP, an early
RETURN, a changed local prefix, and loss of all fixture hooks. It
accepted the reinstalled fixture policy and the namespace was removed.
This simulates policy loss and reinstallation, not a Docker daemon or
host restart, or actual application startup gating. The reviewer is
not yet wired to production deployment and cannot establish firewall
backend completeness, route or DNS integrity, or absence of bypasses
outside the supplied filter inventory.

The read-only `src/app-egress-firewall-inventory.ts` adapter obtains
the reported Docker firewall driver from the local Unix socket and
bounded IPv4/IPv6 filter listings with fixed `iptables -t filter -S`
and `ip6tables -t filter -S` commands. It preserves rule order, parses
quoted comments without shell evaluation, distinguishes an empty owned
chain from an absent one, and rejects incomplete or conflicting
listings. It does not request elevated privileges or apply changes.
The two listings are not one atomic snapshot; this adapter does not
prove effective backend parity, policy routing, NAT/raw tables or
exclusive workload state. A separate trusted executor must establish
those constraints and repeat the review before starting the app.
The disposable direct-egress Compose overlay explicitly disables
automatic restart for every review service; this does not change
production restart settings or prove daemon/host restart acceptance.

The review-only `src/app-egress-firewall-transaction.ts` planner
renders initial installation and exact removal transactions for
`iptables-restore --noflush` and `ip6tables-restore --noflush`
([restore documentation](https://manpages.debian.org/trixie/iptables/iptables-restore.8.en.html)).
Both families must be tested before either is committed. Each family
has its own commit boundary, so there is no cross-family atomicity.
The planner accepts an already exact policy without another install,
refuses partial policies or explicit conflicting hooks in the supplied
inventory, and produces removal only when the caller establishes that
the workload is stopped. It never requests a whole-table flush or
changes built-in chain policies.

An isolated MSI namespace test exercised both real restore tools with
the compiled planner: dry-run, per-family installation, repeated
review, partial policy refusal, exact removal and a conflicting hook.
The original unrelated rules were unchanged after removal. The
namespace was deleted. The stopped-workload input was simulated; the
planner does not establish process state or execute privileged
commands. The snapshot covers only the named filter chains, not every
possible rule or concurrent administrator mutation. A production
executor must independently establish exclusive ownership, fresh
inventory, stopped workload, and verified post-commit rules in both
families before starting the app. If a family commit fails, keep the
workload stopped and reconcile the partial state; do not blindly
remove protection or overwrite unrelated rules.

This is a rule plan, not an installer or a complete egress guarantee.

The `src/app-egress-startup.ts` sequencing contract now exercises that
plan through a trusted host port. Both family transactions are tested
before either commit. It re-observes the stopped workload, disabled
automatic restart, selectors and ordered firewall inventory immediately
before committing and after each family. It refuses unexpected state
changes and never removes partial protection automatically. An exact
already-installed policy requires no writes. `POLICY_VERIFIED` describes
the observed policy at that point only; it is not permission to start the
app, proof of a deployment lease, or durable runtime enforcement.
The production host adapter and startup integration remain separate
acceptance work. Synthetic port tests do not execute privileged commands.

The read-only `src/app-egress-workload-state.ts` adapter observes exactly
three independently selected immutable Docker container IDs over the
local daemon socket. It requires every workload to be created or exited,
with no running, paused, restarting or dead state and no remaining PID.
Every restart policy must explicitly be disabled. It never reads the
container environment, starts a container or changes its restart policy.
A disposable no-network fixture on Docker 29.1.3 verified the actual
created, running, exited and restart-enabled states; all fixture
containers were removed. Sequential observations do not establish an
exclusive lease, network topology, or permission to start the workload.

Docker 29.1.3 reports empty network membership for created containers even
when they are configured to join the bridge. The read-only
`src/app-egress-startup-membership.ts` check compares four exact network
identities and the configured attachments of all local containers,
including stopped ones. It refuses a foreign attachment, unexpected live
endpoint, missing workload or identity drift, and bounds the inventory
to 256 containers. A disposable four-bridge fixture verified expected
stopped attachments, refusal of an extra stopped container invisible
to network inspect, recovery after removal, and refusal of a live
endpoint. All fixture resources were removed. This checks planned
membership only, not bridge driver, route policy, fixed runtime addresses,
or listener state. Sequential inventory remains subject to the trusted
exclusive deployment lease; the strict running topology review is unchanged.

The read-only `src/app-egress-bridge-state.ts` adapter checks the four
independently selected immutable Docker network identities against local
Linux bridge interfaces. It requires IPv4-only, local, non-attachable
bridge networks, isolated ingress, internal database and NAT egress;
unexpected options, live endpoints, shared bridge names, non-bridge
interfaces or existing bridge ports are rejected. The Docker bridge name
option and default name are checked against kernel link inventory, not
accepted as caller-provided firewall selectors. An actual Docker 29.1.3
four-network fixture verified both explicit and default names, rejected
wrong identity and swapped roles, and was removed afterward.
This is a bounded pre-start observation only. Route and uplink review,
the exclusive lease and real startup enforcement remain necessary.
See https://docs.docker.com/engine/network/drivers/bridge/ and
https://docs.docker.com/engine/network/port-publishing/ for driver modes.

The read-only `src/app-egress-route-state.ts` review accepts the ordinary
Linux IPv4 policy, or the exact peer-only Tailscale Linux policy observed
on the candidate host (rules 5210/5230/5250/5270 and table 52).
The overlay table may contain only individual CGNAT peer destinations
through an independently observed, active `tailscale0` tun interface.
Exit nodes, advertised subnet routes, unknown rules/tables, multipath,
unsupported uplinks and policy drift still block. One ordinary Ethernet
uplink and one gateway default route are required. Every explicit IPv4
destination, including inactive link routes, remains in the deny
inventory. Bridge garbage-collection countdowns alone are excluded
from repeat comparisons; route/rule and other link changes still block.
See https://man7.org/linux/man-pages/man8/ip-rule.8.html and
https://tailscale.com/docs/reference/troubleshooting/network-configuration/tailscale-ip-routes.
An actual stopped three-container/four-bridge fixture passed the combined
read-only preflight with the host's peer-only routing unchanged.
Generated firewall policy retained CGNAT denial, the ordinary uplink,
and terminal DROP. No firewall was applied and no fixture started.
All fixture resources were removed.

The host-local read-only `observeStartupPreflight` composition in
`src/app-egress-preflight.ts` binds three immutable workload IDs to the
four network roles, then observes stopped state, configured membership,
bridge identities and route inventory, with a minimum container hardening
check before network review. It derives the app policy
selectors only from observed values; two successful observations must
agree on those selectors and the proxy bridge name. It returns a
bounded blocker stage instead of command diagnostics. The earlier real fixture
blocked at routes/POLICY_ROUTING before the exact peer-only policy
was supported. The subsequent fixture passed all read-only stages;
no fixture container started and all seven resources were removed. This result
does not establish exclusive ownership, hardening, immutable runtime
state, firewall enforcement or permission to start. The controller
must still provide an exclusive lease and real startup enforcement.






The operator must independently verify actual bridge identity, routing
(including policy routes and all reachable local prefixes), Docker DNS
forwarding behavior, IPv6 state and effective rule order. Production
requires atomic installation and rollback, enforcement before app start,
revalidation on host/Docker restart and network or route drift, and
negative probes for every boundary. Do not install a plan from unverified
selectors, persist experimental rules, or enable the device pilot on
the strength of these tests.

## One-time external preparation (not automatic account mutations)

1. Control the target VPS (Linux/systemd, Docker Engine + Compose, Git, Node 24,
   Doppler CLI and outbound HTTPS). Install and harden them using trusted official
   distribution instructions. The installer does not run unattended sudo,
   cloud provisioning, package-manager bootstrap or provider API writes.
2. Select a dedicated Cloud runtime config and fill the keys above. Keep the runtime token on the selected host only; the GitHub preflight checks reviewed source without production secrets.
3. Create a dedicated Cloudflare Tunnel and set its public hostname to the new
   domain, pointing to `http://kicad-cloud-app-1:8787` on the dedicated Docker
   ingress network. Configure the hostname's DNS mapping in Cloudflare and
   verify HTTPS/Host and OAuth redirect endpoints. No Worker or additional WAF rule
   is required for the **disabled-device** baseline. A managed tunnel token
   grants control of that tunnel; keep it private in Doppler.
4. Register an OAuth application at GitHub with the correct callback URL:
   `https://YOUR_DOMAIN/api/auth/callback/github`. Update/rotate the provider
   credential pairs in Doppler; changing `PUBLIC_ORIGIN` alone **does not**
   update the external provider registration or the DNS/Tunnel route.
5. Clone `oaslananka/kicad-mcp-pro` from reviewed `main` into a fresh
   **dedicated, clean deployment worktree** (not a shared active development
   checkout). From that directory, run
   `bash scripts/setup-vps-doppler.sh YOUR_DOPPLER_PROJECT YOUR_DOPPLER_CONFIG`.
   It securely prompts for a read-only, config-scoped VPS service token on a
   TTY, uses `doppler setup --no-interactive --scope` for this exact directory,
   and checks configuration without printing values. Do not include the token
   in command arguments, shell history or plaintext files. Set the **nonsecret
   bootstrap selector** `KICAD_DOPPLER_SCOPED=true` in the installer shell.

## Independent, unmerged PR acceptance (before any production release)

**The acceptance order matters:** merging this PR into `main` before the
independent VPS trial could trigger a release watcher if one is installed. To test
the PR code *before merging*, the installer has two explicit,
non-production-watcher modes: `preflight-pr` and `install-pr`. They require
an **exact full commit SHA** and a real, same-repository GitHub PR number, and
fail closed unless the checked-out SHA equals the advertised GitHub PR ref,
the PR still targets the current `main`, the real PR GitHub Actions CI run
has succeeded for that SHA, and the current CodeQL, Semgrep, SonarCloud,
Codacy, GitGuardian and other expected check runs have all completed
successfully. Pending/neutral/failing/missing gates, forks, stale checkouts,
closed PRs or changed `main` abort before secret access and Docker changes.

On a **separate, owner-authorized, empty VPS** with independently registered
HTTPS hostname, dedicated Tunnel and Doppler config, clone from the canonical
repository and explicitly check out the reviewed PR SHA:

```bash
git clone https://github.com/oaslananka/kicad-mcp-pro.git kicad-cloud-acceptance
cd kicad-cloud-acceptance/apps/cloud
git fetch origin refs/pull/63/head
reviewed_sha=$(git rev-parse FETCH_HEAD)
git show --no-patch --format='%H %s' "$reviewed_sha"
# Review this exact commit and its successful PR checks before continuing.
git checkout --detach "$reviewed_sha"

# On this fresh VPS only, register this host's own read-only Doppler token.
bash scripts/setup-vps-doppler.sh YOUR_DOPPLER_PROJECT YOUR_DOPPLER_CONFIG
export KICAD_DOPPLER_SCOPED=true
bash scripts/bootstrap-production-vps.sh preflight-pr 63 "$reviewed_sha"
# Explicit first-install acceptance; requires live DNS/Tunnel/OAuth configuration:
KICAD_CLOUD_EMPTY_DB_CONFIRMED=empty-database-authorized \
  bash scripts/bootstrap-production-vps.sh install-pr 63 "$reviewed_sha"
```

The `reviewed_sha` variable is captured **once**, printed for independent
operator review and checked against GitHub's advertised PR ref and exact-head
CI/security gates on every bootstrap invocation. Never treat it as a moving
branch alias or reuse a SHA after a later PR update. Do not run these commands on the
already deployed production VPS. No `main` merge, production GitHub
secret modification, live release timer installation, provider account
write or additional-resource provisioning is part of this PR acceptance mode.
The PR trial must use a **separate HTTPS hostname** and its own Doppler
config and OAuth provider registration. During installation, the verified PR head, PR open state, unchanged main and
clean local worktree are checked again before creating resources and after the
OCI image build; if anything changes mid-build, it aborts before allocating
the ingress network or touching the database. A candidate image may remain
after this refusal; review it rather than blindly retrying. The installer
also pins a secret-safe, keyed fingerprint of the Doppler configuration
during preflight and verifies it again after the image build before allocating
the network or database. A credential, hostname, OAuth or network change
during that build stops the initial installation without printing the changed
value. Do not rotate the Doppler config while an installation is in progress;
this extra check is not a substitute for controlled secret rotation once
a persistent database is running.
The installation only verifies that
the login form and OAuth discovery are available; the operator must also
complete a real, owner-controlled OAuth round trip and check the approved
callback URL separately before final acceptance. Accept actual backup,
next-release and rollback behavior separately; do not confuse CI and a
successful first install with these post-install recovery guarantees.

## New-server execution (explicit, safe by default)

**After review and authorized merging**, the normal `main`-only installer
continues to demand a clean checkout of the exact current remote `main` and
a successful push CI run on that commit. It intentionally rejects PR
checkouts regardless of their passing scans. From the clean deployment
worktree with the scoped Doppler credential:

```bash
export KICAD_DOPPLER_SCOPED=true
bash scripts/bootstrap-production-vps.sh preflight
# Only after the owner has prepared DNS, provider callback and a fresh VPS:
KICAD_CLOUD_EMPTY_DB_CONFIRMED=empty-database-authorized \
  bash scripts/deploy-host.sh install
```

From the repository root, `pnpm deploy:check` runs a local preflight and
`pnpm deploy` performs a reviewed application-only update. First installation
is a separate explicit action; never set the empty-database acknowledgement
for a relocation with unrecovered user data. Restore and verify the old
archive before enabling the public route, or obtain the owner's explicit
new-database decision. No installer silently replaces an existing volume.

Both `preflight` and `preflight-pr` make no deployment/network/database changes. It validates the
source identity, clean checked-out `origin/main`, Docker/Compose access,
Doppler values without printing secrets, disabled connector flags, and both
Compose files. It rejects a shared `ops_internal` ingress, existing KiCad app,
database or edge tunnel containers, existing database volumes, a name-colliding
ingress network and a missing Cloudflare token. This is intentionally **not** a migration or upgrade
command for an already deployed VPS.

`install` explicitly creates only the named dedicated Docker ingress bridge,
builds the reviewed source, starts a *fresh* PostgreSQL database, runs the
checksummed schema migration in that fresh DB, starts the app and isolated
`cloudflared` container, waits a bounded time for the expected public HTTPS
revision, then validates OAuth/MCP read-only routes. It deliberately **does not**
enable the CI-gated user timer: two VPS watchers polling one `main` branch
could otherwise deploy in parallel without an approved cutover. On a failed first installation,
stop and inspect the partial resources; do not blindly rerun against the
existing database or purge shared Docker resources. Offsite backup scheduling,
first live OAuth owner approval, authorized release-watcher cutover, domain transfer, physical KiCad device pairing
and any provider configuration change remain **separate acceptance tasks**.

### Release-watcher cutover (separate operator action)

After an independent installation acceptance and an **authorized main
merge/release decision**, first disable the prior VPS's
`kicad-cloud-production.timer` under its owning `systemd --user` instance
and verify that it stopped (an owner action performed **on the old VPS**).
Verify the new destination is the one configured by both the GitHub and VPS
production Doppler tokens; the old production timer must no longer deploy
that same `main` stream. On the **new VPS**, ensure the checked-out commit
matches the exact *current remote main*, not the unmerged PR acceptance SHA,
and that the per-user systemd manager survives logout/reboot:
`loginctl show-user "$(id -un)" -p Linger --value` should report `yes`.
If it reports `no`, the authorized VPS administrator must separately enable
user lingering (e.g. `sudo loginctl enable-linger "$(id -un)"`) before cutover.

Only **after** the old watcher is demonstrably disabled, the intended target
is checked, and lingering is enabled, explicitly acknowledge the handover:

```bash
export KICAD_DOPPLER_SCOPED=true
export KICAD_WATCHER_CUTOVER_CONFIRMED=old-watcher-disabled-and-destination-verified
bash scripts/install-production-deploy-timer.sh
```

For a new scoped-Doppler VPS the installer rejects absent acknowledgement,
disabled user lingering or an unavailable user manager **before touching
systemd unit files**. For every VPS it also rejects unmerged PR checkouts,
dirty Git worktrees and any checkout behind current remote `main`. These
checks cannot remotely prove that the old VPS is stopped: the confirmation
must reflect an actual operator-verified cutover, not a guess. The existing
production timer is not modified by this PR. Do not run old and new watchers
concurrently; there is one `main` release stream and one production
GitHub `DOPPLER_TOKEN` destination. The cutover is **never** a side effect
of first installation or PR acceptance.

On an **existing** production VPS, keep its existing shared Tunnel and Compose
network (`ops_internal` legacy default), release timer and Doppler selection.
Do **not** run the first-install workflow or create a second `cloudflared`
instance. For normal application releases, `main` CI gates the outbound-only
VPS deployment timer and GitHub independently checks the exact production
revision at the `PUBLIC_ORIGIN` it reads from the same Doppler config.

## Backups and configuration changes (operator-controlled)

For manual encrypted offsite backup/restore on a configured deployment,
provide `OFFSITE_REMOTE_SSH` and `OFFSITE_REMOTE_DIR` in the **source VPS's
Doppler config**, not in a new `.env` file, and execute
`bash scripts/doppler-runtime.sh bash scripts/offsite-backup-push.sh` from the
reviewed deployment worktree. The independent restore machine must already
have its own authorized age decryption identity from Doppler, plus reviewed
SSH access; optional `OFFSITE_RESTORE_DOPPLER_PROJECT` and
`OFFSITE_RESTORE_DOPPLER_CONFIG` select that independent machine's Doppler
configuration. Existing backups remain encrypted end to end and are never
implicitly copied during application installation. The separately installed
daily user-level timer uses the **same Doppler configuration** via
`scripts/doppler-runtime.sh`; it does not create or consume a second endpoint
configuration file. Only after an approved destination is provisioned, the
independent restore machine is accepted, and the source environment passes
the fail-closed preflight, run `bash scripts/install-offsite-backup-timer.sh`
on the intended source VPS. Application installation and deployment never
install or enable this timer implicitly.

Doppler is a *configuration source*, not a magic live reconfiguration engine:
existing PostgreSQL passwords are not rotated merely by changing
`KICAD_DB_PASSWORD` (Postgres bootstrap initialization reads it only for a
fresh volume); `BETTER_AUTH_SECRET` must not be casually replaced because
existing encrypted signing/provider data may become unreadable. OAuth client
secret rotation requires updating the provider, and public domain changes
require DNS, Tunnel and registered callback URL changes. Recreate only the
appropriate service after reviewing config/secret rotation and recovery;
never invoke the fresh-VPS installer against existing production data.

## Acceptance before saying portable deployment is done

- Run offline fixture checks and CI; no real Doppler data appears in logs.
- Prove one **independently provisioned disposable VPS** end to end: scoped
  Doppler token, fresh schema, dedicated ingress, live OAuth callback, public
  smoke, no public app/DB ports, CI-gated next commit and app rollback.
- Restore an encrypted database snapshot into a second clean host and confirm
  the data/recovery policy for the chosen deployment. A fresh installation
  does not imply automated offsite backup scheduling.
- Confirm that changing only Doppler + external DNS/OAuth provider settings
  suffices for **another** VPS/domain without editing source code. Record
  recovery/rollback evidence before claiming deployment portability accepted.

Official documentation: https://docs.doppler.com/docs/service-tokens ;
https://developers.cloudflare.com/tunnel/get-started/ ;
https://docs.docker.com/reference/compose-file/networks/ .

For a host move, preserve the accepted private /29 subnet and app/Cloudflare peer addresses if unused on the destination; the remotely managed Tunnel origin may then remain unchanged. Verify the host routes and Docker networks before allocation. The gateway and duplicate app/peer addresses are rejected. Never attach unrelated containers to this network.


The pre-start hardening reader checks immutable IDs and projected host
configuration only. No privileged containers, published ports, host/shared
namespaces, additional devices or added capabilities are accepted. App
and connector additionally require read-only rootfs and dropped ALL
capabilities. All three require no-new-privileges (bare or explicit true
Docker representation). Database image defaults for rootfs and capabilities
remain allowed. This is minimum host isolation, not complete image,
mount, or secret-source attestation. An actual four-created-container,
four-bridge fixture verified the integrated positive preflight and
rejected an unsafe workload at the hardening stage. All eight resources
were removed; no fixture started.


The host-only `prepareHostStartupFirewall` adapter in
`src/app-egress-host-startup.ts` connects the existing read-only preflight
and firewall inventory to the dual-family transaction sequencer. It uses
fixed restore executables, a five-second xtables wait, bounded input and
process execution, and noflush; both families are dry-run before either
commit. The trusted deployment controller must already hold an exclusive
lease across all relevant lifecycle and firewall writers. The adapter
checks that lease before and after every observation and restore, but
does not acquire it, authorize a startup, or release it. No application
endpoint or deployment script invokes the adapter. A lost lease or
partial restore blocks without automatic removal. Tests exercise command
arguments, blocked preconditions, drift, lost lease and idempotence using
a simulated writer. Actual isolated kernel execution remains required
before deployment: the unprivileged user/network namespace probe was
denied on the test host. Do not substitute production firewall changes
for the isolated acceptance test.

The review controller can use `prepareCoordinatedHostFirewall` with
explicit inventory I/O from an independently trusted private Linux runtime
working directory. No lock pathname can be supplied to the controller. It holds a real cooperative flock on a retained descriptor
throughout the synchronous preparation. The lock uses the existing
watcher's filename, requires a private directory (0700), an owned
regular single-link file (0600), and checks inode identity throughout.
It rejects contention, unsafe paths and stale leases. The lock is
released by closing the descriptor even on error; the file is not
unlinked. Separate-process contention tests run on Linux with a
disposable directory. The existing production watcher is unchanged;
its directory, ownership and permissions must be reconciled before
any shared-lock integration. This does not exclude non-cooperating
Docker or firewall writers and is not permission to start workloads.
The integrated test uses a real kernel lock but simulated firewall
writes. No live deployment lock or firewall was modified.

The Cloud CI hosted Ubuntu VM now requests a fresh network namespace for
a bounded dual-family transaction fixture. The test refuses the runner's
main network namespace and requires only the loopback device before
writing synthetic filter rules. It runs the same fixed restore executor,
real cooperative lock, exact inventory parser and idempotence checks,
using synthetic preflight inputs and no Docker socket or production
credentials. This checks the kernel transaction, not a real workload
or full deployment. No local host privilege or network policy change
is required; the hosted result must be verified before claiming success.

The hosted kernel transaction passed on the preceding reviewed revision.
Its next acceptance fixture creates only veth pairs and two child network
namespaces inside the fresh test namespace. Synthetic listeners (including
a locally terminated public-range address) prove a real TCP/443 allow
path; reserved IPv4, other port, local host input and IPv6 are rejected
with corresponding kernel counters. No physical interface or Internet
connection exists in the fixture. It is not proof of Docker topology or
application lifecycle. The hosted runner's previously observed Docker API
1.48 is older than the actual deployment inventory contract; do not relax
that contract to accept a synthetic lifecycle as production proof.


The hosted packet fixture passed on revision 32545d6, including every
positive/negative rule counter. A separate disposable hosted Docker
lifecycle job uses the pinned stable Docker 29.10.1 package from Docker's
signed Ubuntu repository (verified key fingerprint), rather than changing
the older engine under the existing PostgreSQL CI service. It requires
an empty daemon, creates only three synthetic pinned-image workloads
and four review bridges, uses the actual preflight and host firewall
executor under one cooperative lease, starts database/peer before app,
checks policy and runtime topology, and stops/repeats with identical IDs.
It tests private app and database connections and removes its resources.
It has no production credentials and never runs on the production host.
The fixture leaves scoped filter protection in place until the disposable
VM is discarded. Its result must be verified; it does not qualify
production image mounts, restart after host reboot, cloud edge trust or
real owner enrollment.

The first hosted Docker lifecycle attempt installed the pinned engine,
passed the actual initial protected start/private connectivity and stopped
all three workloads with the policy intact. The second preflight returned
routes/DRIFT and prevented restart. The fixture now allows at most four
fresh read-only observations, only for that specific post-stop drift,
under the same lease; all other failures remain terminal. The original
selectors must match and the normal firewall preparation still runs
before a restart. Changed inventory property paths are logged to diagnose
persistent drift without discarding new configuration differences. This
does not change the production route reader or retry firewall writes.


The hosted Docker lifecycle run on e0ce246 passed both cycles and removed
all seven resources. A post-stop route flag transition was observed once;
a fresh observation matched the initial selectors. The reusable
host-only `startReviewedWorkloads` controller now owns the ordered
database/peer/app start, requires exact workload attestation and policy
before and after start, and verifies runtime before returning. On a
failed or ambiguous start it stops only attempted IDs in reverse order
under the same lease, verifies stopped state, and never removes firewall
protection. A lost lease or failed stop reports recovery required. The
hosted fixture now invokes this controller and adds an intentional
runtime rejection with actual stop/recovery and a subsequent restart.
The controller has explicit trusted I/O; no production entrypoint or
automatic restart authorization is added. Hosted recovery acceptance
must pass before further integration.


The reviewed lifecycle controller passed the intentional runtime rejection
on 4bb5b3a: all attempted workloads stopped, filter rules remained and
the second start passed. The hosted fixture now builds the actual Cloud
Dockerfile at its checked-out revision and uses PostgreSQL 17 with a new
dedicated local fixture volume. It checks exact container image/user/mount
identity, starts PostgreSQL before the private Cloud listener, applies
the actual migration manifest over the private database connection,
checks private health and protected-resource discovery with the expected
Host and exact image revision, and verifies the existing migration
history read-only after restart. The synthetic peer remains distinct
from a real Cloudflare Tunnel; AUTH_MODE is external and enrollment,
WSS and native write stay off. The eight owned resources are cleaned up.
This is a hosted application-image acceptance fixture, not a production
Compose cutover, real OAuth approval, enrollment or reboot proof.

The actual Cloud/PostgreSQL image lifecycle passed on bd42284 (Cloud CI
47966825899, lifecycle job 147142634773), including both protected starts,
migration history after restart, private health/discovery, intentional
runtime rejection and cleanup of all eight resources. This does not
authorize production Compose or real owner enrollment.

The offline edge candidate rejects mapped unspecified IPv4 addresses
and never follows or returns upstream redirects. The default Worker
entrypoint uses manual redirect handling; unexpected 3xx responses fail
closed. Tests exercise the real forwarding entrypoint, including signed
body and header preservation. The Cloudflare documentation distinguishes
same-zone Worker source attribution from direct edge requests; live
provenance acceptance is still required. The current Free zone's existing
credential-leak protection must remain intact. No route or plan change
is required for these offline checks.


The Docker image and production Compose now share the same image-local
healthcheck. The review-only overlay retains its separate explicit probe. The legacy wildcard listener
uses loopback; a pinned IPv4 listener is probed only if its exact address
belongs to a local interface. DNS names and nonlocal addresses fail
closed. The configured public Host is preserved without traversing
Cloudflare. The actual Cloud/PostgreSQL lifecycle fixture uses the image
healthcheck without a fixture-specific override and executes it after
each successful application start. This removes a readiness mismatch
without selecting the direct-egress review profile in production.


The fa9f63a hosted image readiness/lifecycle test passed. The same
disposable fixture now tests the actual built-in identity and device
pairing HTTP endpoints with random fixture-only credentials and an
ephemeral Ed25519 key. Only the synthetic isolated TCP peer is trusted.
It requires the genuine verification URL and signed-out sign-in page,
signed pending status both before and after restart, and rejects an
invalid signature, anonymous browser approval, pre-approval redemption,
missing source header and forged source from the application itself.
Untrusted WebSocket upgrades must be rejected, and the fixture database
must contain zero enrolled credentials. Device API and WSS are enabled
only in this disposable CI fixture; no real provider login, session
fabrication, owner approval, successful enrollment, Cloudflare
provenance or Online acceptance is implied. Production flags remain OFF.


The legacy production image watcher now checks the complete existing app
network membership and exact restart policy before building and again
before tagging or recreating the app. Existing-host preflight uses the
same check and selected Compose files. Only the legacy shared/isolated
topologies are accepted by this path; extra or missing attachments,
disabled/changed restart policy, and failed inventory reads stop the
legacy update. This prevents accidentally replacing a reviewed separate
egress topology through the older Compose lifecycle. It is not a
production direct-egress controller or approval to cut over.

The legacy watcher also binds local application health to the exact candidate
image ID, not just the health label or a mutable image tag. A failed health
inspection, unexpected image, unhealthy timeout, failed Compose recreation or
failed public smoke enters the existing image rollback path under the same
lease. Rollback checks the old image ID and local health; if it cannot verify
either, it reports operator review required and retains the recovery images.
A verified local rollback is not proof of restored public traffic. Neither
path changes the accepted ingress profile or enables direct-egress production.

The hosted lifecycle review now uses one independently selected network
membership contract before and after startup. Stopped containers can have
empty endpoint NetworkID fields; running containers must report the exact
selected immutable network IDs. The running review checks both container
attachments (including unrelated stopped containers) and the exact live
members of all four networks, repeating network and container inventory
checks to reject observed drift. The real image fixture applies this
check before and after its private application requests. A matching
network name alone is insufficient. This is a bounded observation under
the cooperative lease, not continuous monitoring or production permission.


The d45b211/8c94687 hosted runs passed the first running membership,
private health/migrations and structural filter checks but the latter
identified HTTP 500 at the signed-out pairing page. The earlier fixture
started Better Auth before applying its fresh schema, unlike the
production bootstrap. The disposable app command now checks the actual
migration manifest, applies it only for an empty fixture database,
verifies complete history, then imports the actual application entrypoint.
Subsequent starts use read-only migration checks; the hosted fixture
requires exactly one initial application of the schema. This is a
fixture-only startup correction, not production automatic migration or
proof that the browser failure is resolved before the hosted run passes.

The 9e1ba90 hosted fixture passed both actual start cycles with the
schema prepared before identity initialization, including signed pending
pairing, sign-in page, immutable network membership and recovery. The
host lifecycle port now owns the fixed local Docker start/stop commands,
scoped firewall preparation, exact policy verification and running
membership checks around the application acceptance callback. It binds
the independently reviewed policy selectors before any firewall writes
and rejects unselected workload IDs or a lost cooperative lease.
The disposable fixture exercises this same port. Workload image/mount
attestation and real application readiness remain trusted caller
responsibilities; production entrypoint, shared lock migration, reboot
and actual edge/owner acceptance are still required.

The dfbf365 host lifecycle port passed the actual disposable Docker
acceptance. Workload attestation is now mandatory inside that port:
independently supplied image IDs, user, exact persistent mount
source/destination/access, local volume driver, tmpfs settings, state
and disabled restart policy are checked before and after starts. A
paused, restarting or dead container is not a running acceptance.
The fixture derives its database mountpoint from the newly created
local volume and checks its driver, scope and options separately.
The bind-mount metadata check permits only the exact reviewed
read-only private bind. It does not verify the source file contents,
host inode, image signatures or full command/environment provenance.
Those remain separate production prerequisites. No live activation.

The legacy watcher and bootstrap now enter through a fixed Linux
Python lease launcher, retaining the same kernel lock filename as the
TypeScript reviewed host lifecycle. For one deployment user, use the
same private mode-0700 runtime directory (XDG_RUNTIME_DIR, or
/run/user/<uid>), mode-0600 regular single-link lock, and no /tmp
fallback. The launcher passes the held descriptor to the selected
shell entrypoint; mutation boundaries recheck its identity and lock.
A busy watcher skips; a busy bootstrap refuses. A missing/unsafe
runtime or replaced lock fails closed, without automatic repair.
Preflight may create only the private coordination lock.

This is a same-user cooperative contract, not cross-UID/root or
host-wide exclusion. Existing legacy watcher cutover must be deliberate:
stop the old timer and verify the running service has exited before
switching to the new launcher. Check the old lock inode/ownership/mode;
an insecure legacy file must be reviewed and corrected by the operator,
not deleted/recreated while another process could hold it. A reviewed
host process must use the same UID/runtime directory and independently
established privileges; separate root and user locks do not coordinate.
The direct-egress production entrypoint and boot/restart guard remain
unimplemented. No live timer, lock or container changes are part of
these offline tests.


The disposable hosted lifecycle acceptance now also restarts the actual
Docker service between its two stopped-workload cycles. The dedicated
runner must contain only the three owned containers and the four reviewed
networks plus Docker defaults. It checks the old/new daemon PID, exact
container IDs and image/mount/state attestation, and unchanged StartedAt
and FinishedAt values before/after the daemon restart. The second
startup still requires fresh exact preflight and reviewed firewall
preparation, followed by deliberate runtime-rejection recovery and the
signed pending device journey. The hosted-only wrapper passes the checked
runner markers into its sanitized root environment. This tests daemon
restart, not a full machine reboot, live production entrypoint, external
OAuth or real Cloudflare acceptance. No production Docker service restart.


The host port additionally requires an independently selected execution
contract: image entrypoint, ordered command arguments and working directory.
The disposable fixture derives defaults from the selected immutable image
and applies its explicit create-time command overrides, not observed
container defaults. Missing execution metadata or a changed command
blocks attestation. The bounded inspect projection compares the exact independently reviewed
environment in memory, with no environment values or command arguments in
results or logs. Duplicate, missing, extra or changed environment entries
block attestation. Read-only file bind mounts additionally require the
reviewed host file metadata and, while running, matching metadata through
the container's procfs root. Unavailable metadata, symlinked source paths,
replacement files or mismatched inode/metadata block attestation. This is
metadata observation within the cooperative lease, not a file-content
signature, a barrier against hostile concurrent host writers or an actual
production controller integration. The disposable fixture uses a synthetic
file, not a provider credential.

The minimum host isolation review also rejects device-cgroup rules, shared
cgroup namespaces and explicit user-namespace overrides (including host
user namespaces). Missing observations fail closed. The reviewed lifecycle
rechecks this existing isolation contract before and after each start and
at final policy verification under the same cooperative lease. This is
bounded metadata review, not production boot authorization or full
container-runtime attestation.
