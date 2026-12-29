# Optional Code Workspace (v0.8 baseline source)

Workbench and code-server read and write the same Case directory. The browser
editor opens in a separate tab. Its terminal and filesystem permissions follow
the account running code-server. On a shared Linux host, use one account per
authorized workspace.

## Same-device Workbench on macOS or Linux

For Add local, use the local editor gateway to open the Case directly from
the browser on the same computer. Reuse an installed code-server and create
a private runtime directory owned by the current user with mode 0700. Run
the gateway in the user's service manager alongside Workbench:

```sh
node scripts/workbench_local_editor.mjs 18082 \
  /path/to/private-runtime/editor.sock /path/to/code-server
```

The gateway binds to `127.0.0.1` and starts the editor on the private Unix
socket. The local browser does not need a password or an SSH connection.
The gateway accepts the loopback hostname it publishes and rejects requests
from other browser origins. Use this mode for a personal, same-device
installation. Use the authenticated service below for a remote installation.

Set `PREPFOAM_CODE_SERVER_PORT=18082` and
`PREPFOAM_CODE_SERVER_BROWSER_ORIGIN=http://127.0.0.1:18082` in the local
Workbench backend service. Verify Case files → Open in VS Code with an actual
local Case in a fresh browser session.

## Server setup

Install a reviewed, version-pinned Linux code-server release through its
[official install guide](https://coder.com/docs/code-server/install). Record
`code-server --version`; do not use an unattended `latest` upgrade. The managed
service installer reuses that executable and never downloads code at Case-open
time. With systemd user services available:

```sh
python3 scripts/workbench_code_server.py install --binary /path/to/code-server \
  --port 8680 --workspace-root /path/to/openfoam-workbench/data/cases
python3 scripts/workbench_code_server.py status
```

`install` refuses to overwrite an existing managed config. It creates a
loopback-only service and a random password in
`~/.config/openfoam-workbench/code-server.yaml` (0600). The password is not
printed or stored in the Codex plugin. The Linux user reads it locally for the
first IDE login; thereafter the browser can reuse its valid IDE session.
Set `PREPFOAM_CODE_SERVER_PORT=8680` in the **Workbench backend service** and
restart only that development service. The backend probes `/healthz` with a
one-second timeout; `service_reachable` is not proof of browser login, file
tree, terminal or WebSocket readiness. Preserve a separate production port
and do not reuse an existing code-server bound to a public interface.

For a deliberate binary upgrade, install a reviewed new release separately,
then run `upgrade --binary /path/to/new/code-server --port 8680` with the same
workspace root. `remove` stops/disables only the managed user service, retaining
Case files, IDE settings and password; it does not uninstall the binary.
`start` and `status` are independent operations. If the user manager does not
remain active after logout, the administrator may enable systemd linger for
that Linux user. No global shell profile or OpenFOAM version is changed.

## Client flow

Update both Workbench server and Codex plugin to the reviewed v0.8 source build. An existing v0.6 SSH
grant and fixed Workbench URL remain valid. For an explicit task/Case, call
`workbench_begin_interaction`, then `workbench_open_workspace` with the returned
session ID, current binding version, Case ID and a fresh command ID. The tool
returns the Workbench URL first and an optional second loopback URL for the
editor. The Codex host opens/reuses two tabs if its browser API supports that;
MCP itself cannot control Codex UI. The IDE origin is reserved once in
`~/.openfoam-workbench/client.json` and forwarded by the owned reconnecting
SSH gateway. The Workbench listener uses `127.0.0.1`; the separate IDE listener
uses `localhost` so its host-scoped login Cookie is not sent to Workbench.
Both are loopback-only. HTTP and WebSocket are proxied, while code-server's
own login remains in force. A new IDE capability
does not invalidate the existing workspace grant. A server older than v0.7
returns an unsupported editor status but Workbench still opens.

In an ordinary Workbench browser tab, Case files > Open code editor uses the
validated Case ID/path from the local server and the client gateway's editor
origin. An administrator may instead set
`PREPFOAM_CODE_SERVER_BROWSER_ORIGIN=https://ide.example.com` to an existing
authenticated HTTPS reverse proxy with WebSocket support. This is optional and
must be secured independently; it does not make the Workbench bridge safe to
publish. If neither route exists, the page reports an actionable unavailable
state; it never guesses the Mac port. The browser opens a separate named
tab per Case, so selecting another Case does not navigate an editor with
potential unsaved files. When the page is not served through the Codex gateway,
use the plugin workspace tool or an administrator-configured browser entry;
Workbench itself remains usable without code-server.

## External edits and recovery

The server's Case revision hashes input directories and OpenSCAD source. The
3-second page observer detects add, delete, atomic replacement and modification
on its next poll, including after reconnection; result time directories and
processor outputs are outside this input observer. It publishes changed file
names and marks the existing Case revision/check evidence stale. Native file
edits are **not** reverse-parsed into all graphical form fields. A draft must
be reviewed before regenerating; preview/apply uses the expected Case revision.
The versioned configuration writer rechecks each target before replacement and
preserves a later external save during rollback. OpenSCAD preview/parameter
updates and mesh submission now accept an optional expected revision; current
UI callers send it and a stale value receives 409 before those actions begin.
The mesh worker also rechecks its captured input hashes when it starts. Older
clients can still omit the revision, and solver/CAD writers retain independent
paths, so do not treat this as a universal atomic Case write boundary. Also,
code-server does not participate in the Workbench advisory lock, so a narrow
simultaneous-save race remains. Use one editor at a time for critical source
changes and inspect snapshots on `partial_failure` or `unknown` operations.
File-tree edits never imply CFD readiness or launch a solver.

## Acceptance boundary

Linux unit tests exercise Case authorization, input-change/conflict reporting,
stable dual-origin tunnel, IDE HTTP/WS auth pass-through and Unicode folder URL.
A real isolated code-server 4.23.1 browser test loaded the authenticated Case
file tree, saved `system/controlDict`, observed a changed Case revision and a
409 conflict for an older preview, and reused the existing editor tab. The
same test also confirmed the unavailable-state message without a browser IDE
origin. Mac Codex built-in browser acceptance
remains required for file tree/save, terminal, Chinese input, shortcuts,
WebSocket reconnection, sleep/wake and tab reuse. Until that is recorded, do not
label the end-to-end Mac flow validated.

See [code-server SSH/WebSocket guidance](https://coder.com/docs/code-server/guide),
[folder parameter and authentication FAQ](https://coder.com/docs/code-server/FAQ),
and [VS Code Server distinction](https://code.visualstudio.com/docs/remote/vscode-server).
