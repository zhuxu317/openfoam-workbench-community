# Stable Codex connection (v0.6 source preview)

## Contract

This is a review build, not a deployed release. Server v0.6.0 (protocol 2,
`device_renewal=1`, `stable_gateway=1`) and plugin v0.6.0 must be installed
together. The existing v0.5.x server cannot satisfy the new connector.

On SSH setup the client preserves `host`, SSH config, remote backend/web ports and
one local `gateway_port` in `~/.openfoam-workbench/client.json`. A separate 0600
`gateway.json` holds the local gateway ownership secret. `credentials.json` keeps
the 0600 per-workspace grant; `device-key.json` keeps a 0600 Ed25519 private key.
The directory is 0700. None belongs in a Case, plugin cache, URL, log, chat or
Git. The client probes the saved loopback port with a challenge/HMAC before using
it. A foreign listener is an error; it never silently chooses another browser
origin. The gateway forwards Web and Codex bridge requests through its own SSH
child and reconnects with bounded backoff. It runs as a detached child of the
MCP server and survives a normal Codex restart. Explicit disconnect stops only
this connector, not Workbench or compute jobs.

The gateway binds only `127.0.0.1`. SSH retains normal host-key checking and
BatchMode, reusing the user's SSH config/key agent. On wake the original origin
remains stable; while offline an already loaded page keeps its draft in memory
and shows its existing offline status. A page explicitly refreshed while offline
shows a retry page, which cannot preserve an unsaved in-memory draft. Do not
refresh an unsaved draft during an outage. No screenshot stream is started.

## Device authorization

Pairing still requires an explicit code approval in Connections. New grants bind
an Ed25519 public key to one identity. Existing unexpired v0.5 grants are
attached once with their current refresh credential; the original credential
is not removed before successful attachment. An already expired legacy grant
requires a new code approval. Ten-minute bearer sessions remain short. A device
proves its key against a fresh, single-use server challenge to rotate its
90-day refresh grant. A failed network response can be retried with a new
challenge because the private key remains valid. Revocation blocks challenge,
session and Case access and never triggers implicit re-pairing. Copying both
credential and device-key files is not an approved migration to a second laptop;
pair the second laptop separately.

The current source uses restrictive files on macOS, Windows and Linux. OS
keychain/credential-vault storage is **not implemented or validated** in this
preview; copied user files remain a risk. macOS and Windows native client
operation, sleep/wake and device migration remain real-machine acceptance items.
Do not claim hardware-bound identity from a 0600 file.

## Server and browser

The Linux administrator installs backend requirements, builds the frontend, and
reviews/installs the two localhost-only systemd user units described in
[deployment](../DEPLOYMENT_LINUX.md). The service uses an existing Python and
Node installation; setup does not provision OpenFOAM, FreeCAD or ParaView.
The browser and MCP still use the existing authorized Case/revision/request-id
checks. Session and page IDs are routing identifiers, not credentials. After
heartbeat loss or backend restart, a former display acknowledgment is invalid:
the current page must apply and acknowledge the exact Case/revision again.
No write, mesh or solver task is replayed to repair a display.

Cloudflare/Access is not part of this path. Publishing raw Workbench API or Vite
through a public reverse proxy is unsupported. Both browser and Codex would
need separately validated authentication before a public endpoint is safe.

## Review and Mac migration

1. Review server/plugin source diff, requirements and package checksum. Deploy
   server v0.6 first to an isolated or planned service window; installing only
   the client does not update the server.
2. Keep a private backup of `~/.openfoam-workbench` on the Mac. Do not paste its
   contents into chat. Install plugin v0.6 from the reviewed Git marketplace
   commit or release ZIP; the preview marketplace name remains
   `openfoam-workbench-preview`. Start a new Codex conversation so it loads the
   new MCP build.
3. Call `workbench_status`, then `workbench_setup` with the **existing** SSH Host
   alias and remote ports. This reserves a stable local `gateway_port`; the
   former dynamic URL is intentionally retired. The server attaches an unexpired
   old grant to the device key without a new code. If the grant is expired or
   revoked, use an explicit new pairing approval.
4. Begin an interaction and open the returned loopback `browser_url`. Verify
   the explicit Case ID/revision and current page `ui_status`. Sleep/wake the
   Mac, confirm the URL is unchanged and the same page reacknowledges the Case.
   Test a dirty JSON editor during reconnect before using this in production.

The port is randomly selected **once** and then persisted per client profile;
`http://127.0.0.1:<saved gateway_port>/` is stable for that profile. Multiple
server profiles require separate client home directories/instances; this preview
does not offer an in-app profile switcher. Native macOS wake, Keychain/Vault
storage and multiple-server GUI management are not yet acceptance-tested.
