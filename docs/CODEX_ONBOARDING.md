# Codex onboarding on a new account

Codex authentication and Workbench tool discovery are separate setup steps.
Do not copy another account's `.env`, Codex credentials or machine configuration.

To let an already authenticated local Codex perform installation, use the
[bounded deployment prompt](CODEX_DEPLOYMENT_PROMPT.md). Its default scope is
project-local web dependencies and verification, not CAD/CFD installation.

## Reference an engineering item in Codex

The website is usable in a browser by itself. For Codex to read and act on an
exact Workbench reference, enable the Workbench plugin in the client running
the conversation and connect it to the same workspace.

In Workbench, right-click an item such as **Mesh controls** or a boundary. Choose
**Reference in Codex**, write what you want to inspect or change, and send it in
Codex. If the browser cannot add an annotation, copy the prepared WB reference
and paste it with the request. Codex resolves it with
`workbench_read_reference` and checks the input revision before an edit.

For example, reference **Mesh controls** in the structural Case of oneWayCavity
and ask Codex to read `system/blockMeshDict` and explain the cell counts. If the
open editor has an unsaved draft, keep it and inspect the saved source first.

## Authentication

Install the CLI using the [official Codex CLI instructions](https://developers.openai.com/codex/cli/).
For an npm-managed user installation:

```bash
npm install -g @openai/codex
codex login
codex login status
```

Use your account's normal package-management policy, not sudo against system npm
by default. On a headless server, `codex login --device-auth` may be available;
it requires the account/workspace to allow device-code authentication. Otherwise
use the documented SSH browser-login forwarding method. See
[Codex authentication](https://developers.openai.com/codex/auth/).
Keep credential files private. Workbench init does not authenticate on your behalf.

## Workbench server profiles

Open **Servers** from the Project toolbar or the workspace Help menu. Save the
current address or add another server. An address opens in a separate tab, so
the current Case stays open. The saved browser list belongs to the current
browser and Workbench origin. Use **Copy configuration request for Codex** to
pass an address and network choice to the plugin without sending credentials.

In Codex, use `workbench_setup_wizard` for the first Linux server, or use
`workbench_servers` to list saved profiles. To add or switch servers, use
`workbench_manage_server` with a named profile, select it, then use the existing
`workbench_setup inspect` and `workbench_setup connect` flow. Each profile keeps
its own gateway, device key and workspace authorization on the Codex device.
An existing installation appears as the default profile. A new profile needs
one workspace approval. Archiving a profile removes it from the list and allows
it to be saved again with the same ID.

| Browser network | Address to use |
| --- | --- |
| Local | The Workbench loopback URL on the device running the browser. |
| LAN or VPN | A loopback URL forwarded by SSH on that device, or an authenticated internal HTTPS origin. |
| Internet or a different device | A stable HTTPS origin reachable from that browser. Use a named tunnel or authenticated reverse proxy with WebSocket support. |

For SSH, the host alias and service ports describe the Linux compute route.
`browser_url` and `editor_url` are separate HTTPS addresses. Changing them
only changes where the browser opens. The plugin sends workspace credentials
through its saved compute connection. Initial pairing uses the trusted local
or SSH route. An HTTPS read-only review relay may need to be paired from the
admin-facing Workbench page.

`workbench_check_server` reports the compute connection and checks the
configured HTTPS page and bridge endpoint from the Codex host. Sites that require login need verification
from the signed-in browser before their workspace can be matched. For VS Code,
confirm that the file tree opens in the browser. This verifies the editor login
and WebSocket path in addition to the Workbench HTTP route.

## Project environment in the schematic

The environment bar above Project Schematic records three locations for the
active Case. **Workbench** shows the connected host and the current browser
address, alongside the service recorded for the project. **Case files**
distinguishes the main Case directory from its results destination. **Compute** selects the Workbench
host, another direct Linux host, or a Slurm cluster. Use the OpenFOAM page for
the existing runtime binding. Existing Cases start with files and compute on the
Workbench host until a project location is saved.

The drawer saves these settings in the active Case's `.prepfoam/deployment.json`
with an independent revision. When moving data between hosts, verify the shared
path or stage the exact saved Case revision in its own scratch directory.
Record the result destination separately. Use the
server directory to open another Workbench endpoint.

For a Slurm cluster, record the site login host, partition, account, MPI task
count, time and memory, scratch directory, and OpenFOAM environment setup. Add
site instructions for modules, containers, or MPI launch conventions. On the
cluster, use the site's approved workflow to review the input revision and
submit from the login node. Record the job ID, check its queue and accounting
state, then copy back the intended logs and outputs for that input revision.
The project environment drawer stores this plan. The cluster independently
determines access and whether a job can run.

## Machine configuration

Follow [Linux deployment](DEPLOYMENT_LINUX.md), then set the `codex` executable
path and the installed CAD/CFD paths in `.workbench-machine.json`.
Use `command -v codex` to find the CLI, not a guessed installation path.

```bash
.venv/bin/python scripts/workbench.py doctor --probe
.venv/bin/python scripts/workbench.py run codex
```

The launcher starts Codex at the repository root with the same path environment
as Workbench. It does not change global Codex settings or grant arbitrary shell,
FreeCAD Python or GUI-control permissions. Launch the backend through the same
tool so Co-Pilot subprocesses inherit the configured paths. A separately started
IDE extension does not automatically inherit this launcher environment.

Suggested first prompt:

> Read AGENTS.md and docs/CODEX_ONBOARDING.md, then the current handoff. Inspect
> this machine's tool configuration and run the read-only doctor. Separate missing
> optional tools from blockers for my intended workflow. Do not reuse paths from
> historical journals, print secrets, install software, modify existing Cases,
> run CFD, stop other processes or push. Report the next smallest geometry-only
> verification step and any profile incompatibility.

Use the selected profile's version/capabilities, not the presence of a binary
alone. ParaView and Blender paths currently identify external tools; they do not
enable native Blender import or authorize new Co-Pilot actions. Re-run doctor
after changing installations. Do not commit machine-specific configuration.
