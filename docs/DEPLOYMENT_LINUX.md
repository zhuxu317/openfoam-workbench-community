# Local web setup and optional Linux tools

For a first visit, use the [one-command web installation](../README.md#installation)
or [try a channel without installing dependencies](../TUTORIAL.md).
The following instructions cover manual setup and optional tools.
If you have already run the quickstart, skip installation and use the existing
configuration. Start the app again with `python3 scripts/quickstart.py`.

The optional browser IDE is documented in [Code Workspace](engineering/CODE_SERVER_WORKSPACE.md).
It is not required for the base Workbench or CFD toolchain.

Start with a trusted, single-user Linux account. This is a development deployment,
not a hardened public service. No installer runs a solver or downloads Cases.
Run commands from the repository root unless stated otherwise.

Geometry Studio uses a separate, explicitly configured `build123d_python` role in
machine schema2. The qualified worker is Python3.12/build123d0.13.0; install
`tools/requirements-geometry-studio.txt` in its own environment. YACV and Konva are
bundled; no FreeCAD or OpenSCAD runtime is required for new authoring. Optional
3MF/VTK/VTU import availability is reported from the actual worker dependencies.

The optional one-region external-fluid geometry mesh adapter is qualified for
stock OpenCFD2306. Set `PREPFOAM_GEOMETRY_MESH_BASHRC=/path/to/stock2306/etc/bashrc`
in the backend launch environment (or a user-service `Environment=` override).
Keep existing solver-profile roots unchanged. The adapter probes the real version,
previews isolated native inputs, bounds the trial and publishes only full checkMesh
success. Reading a Case does not run it. Boundary fields and solver compatibility
remain separate. See [acceptance flows](engineering/GEOMETRY_0114_ACCEPTANCE.md).

Prefer an assisted setup? Give your local Codex the
[deployment task](CODEX_DEPLOYMENT_PROMPT.md); it follows this same install contract.

## 1. Web-only installation

Prerequisites: Git, Python 3.11 or 3.12 with venv/pip, and Node >=22/npm for frontend
builds (Vue I18n 11 requires it). The standalone Codex plugin client still requires
Node >=20. This integration was tested with Node 24.22.0; CI pins Node 22.
Use your distribution or environment manager to provision them; do not replace
system Python. A micromamba Python 3.11 environment is an alternative to venv.

```bash
git clone https://github.com/zhuxu317/openfoam-workbench-community.git
cd openfoam-workbench-community
python3.11 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python scripts/workbench.py init --backend-python "$PWD/.venv/bin/python"
.venv/bin/python scripts/workbench.py doctor --probe
```

For a shared list of Workbench shortcuts, set `VITE_WORKBENCH_CONNECTIONS`
during the frontend build to a JSON array of `name`, `scope` and `url`
objects. Use browser origins with scope `local`, `lan` or `public`.
These addresses are visible in the frontend bundle. Keep credentials in the
deployment's authentication layer.

Repository access may require your own GitHub credentials. Check that the chosen
revision includes `scripts/workbench.py`; unpublished changes are not cloned.
`init` writes only `.workbench-machine.json` and refuses to overwrite it.
It discovers OpenSCAD/Codex on PATH when available, not other users' installations.
Review the generated file. Set unavailable optional tools to JSON `null`.

Machine configuration schema 2 reads schema 1 without assuming a CAD interpreter.
Only an explicit configuration update rewrites the existing file. To enable
Studio on a compatible Python 3.12 host, create a dedicated environment and install
`tools/requirements-geometry-studio.txt`, then configure its absolute Python path.
The backend, CAD and legacy visualization environments remain separate.
`doctor --probe` reports `geometry_studio_dependencies` independently of the web
and OpenFOAM dependencies. Direct launch can set `PREPFOAM_BUILD123D_PYTHON`;
an absent role is reported unavailable, with no fallback to an old user's venv.

In separate terminals:

```bash
.venv/bin/python scripts/workbench.py run backend
.venv/bin/python scripts/workbench.py run frontend
```

Open <http://127.0.0.1:5173>. Check `curl -f http://127.0.0.1:8000/health`.
On a remote machine forward both ports from your laptop:

```bash
ssh -L 5173:127.0.0.1:5173 -L 8000:127.0.0.1:8000 USER@SERVER
```

For a single-user server with systemd user services, review generated units first,
then install without replacing existing units:

```bash
.venv/bin/python scripts/install_workbench_user_service.py
.venv/bin/python scripts/install_workbench_user_service.py --install
systemctl --user daemon-reload
systemctl --user enable --now openfoam-workbench-api.service openfoam-workbench-web.service
systemctl --user status openfoam-workbench-api.service openfoam-workbench-web.service
```

The API and built web preview bind only `127.0.0.1`; the web service proxies
`/api` to the local backend. The units run under the installing user and leave
already submitted compute jobs alone. To start the user services at system boot
even before login, a server administrator must enable lingering for that user:
`sudo loginctl enable-linger USERNAME`. Without lingering, they start at login.
The installer never runs `systemctl`, enables lingering, overwrites a unit, or
replaces an existing process. Changing ports requires reviewing the units and
the laptop connection target together. This remains a trusted single-user
localhost deployment, not a public Internet service.

Use an independent tmux session if desired. Do not kill another user's server
to free a port. The frontend proxy expects backend port 8000; changing the backend
port also requires reviewing the Vite proxy. The backend launcher does not enable
autoreload. Stop/restart only the development process you own when necessary.
Do not expose raw Vite/FastAPI ports to the Internet.

On a laptop, install the Codex plugin and enter an existing SSH Host alias. The
plugin keeps a loopback-only gateway on one saved local port; its browser URL
survives SSH reconnection and Codex restarts. Confirm the one-time device code
in Workbench Connections. No Cloudflare account, public Web port, or per-Case
connection file is needed. See [stable connection](engineering/CODEX_STABLE_CONNECTION.md)
for recovery, credential migration, limitations and Mac acceptance steps.

## 2. Geometry and visualization

Keep heavy dependencies separate from the backend:

```bash
python3.11 -m venv .venv-viz
.venv-viz/bin/python -m pip install -r tools/requirements-viz.txt
```

Set `tools.viz_python` in `.workbench-machine.json` to that interpreter's absolute
path. Install OpenSCAD separately and set `tools.openscad` to its executable or
a trusted wrapper. Some headless systems need Xvfb; AppImages may require FUSE
or extraction. Gmsh/VTK may require system OpenGL/GLU and rendering libraries.
An import probe failure should be resolved in this environment, not by installing
Gmsh into the backend. PDF reference features additionally need Poppler command-line
tools; video workflows may need FFmpeg. These are not installed by pip or init.

Optional `freecad_cmd` points to a working headless FreeCADCmd runtime/wrapper,
including its own libraries. The existing experimental integration was exercised
with FreeCAD 1.1.3; a filename check is not kernel compatibility validation.
No FreeCAD GUI is launched by this setup tool.

`paraview` and `blender` record optional external executable locations only.
Browser Three.js/VTK.js previews do not need either desktop application. Native
Blender project import is not implemented; export supported interchange geometry
such as STL. Do not infer new CAD editing capabilities from these configuration keys.

## 3. OpenFOAM profiles

Configure trusted installations, not arbitrary version substitutions:

| JSON tool key | Expected layout | Boundary |
| --- | --- | --- |
| `openfoam_root` | `OpenFOAM-v2206/etc/bashrc`, `tutorials/` | Stock v2206 compatibility and existing general meshing/tutorial paths |
| `fm_firefoam_root` | `FM-FireFOAM/OpenFOAM-v2306/etc/bashrc`, `FireFOAM-v2306/build/bin/fireFoam`, `FireFOAM-v2306/build/lib`, `runs/` | Historical FM input inspection only |

Choose a supported stock OpenCFD installation in Project Environment for native work.
The optional stock probe in `doctor` checks v2206. Other releases and mesh adapters
have separate runtime checks. FM execution is retired. Preserve historical inputs
and review their migration separately. Install the chosen distribution according to its own
documentation and verify its shell environment separately. Tool paths must use
ASCII without spaces or shell metacharacters because inherited shell adapters
still impose that restriction. Prefer a repository path with the same restriction.

For a new configuration you can supply paths explicitly (replace all placeholders):

```bash
.venv/bin/python scripts/workbench.py init \
  --backend-python "$PWD/.venv/bin/python" \
  --viz-python "$PWD/.venv-viz/bin/python" \
  --openfoam-root /opt/OpenFOAM/OpenFOAM-v2206 \
  --openscad /usr/bin/openscad \
  --paraview /opt/paraview/bin/paraview \
  --blender /opt/blender/blender
```

If init was already run, edit the JSON instead; it intentionally has no overwrite
flag. Omit unavailable tools. Paths are local configuration, never shared source
defaults. **Launch through `workbench.py run`**: it exports the configuration to
the application and subprocesses. Direct uvicorn does not read this JSON and
retains historical environment-variable/default behavior.

`doctor` checks presence without executing tools. `doctor --probe` imports modules,
checks Node/npm and sources configured **trusted** OpenFOAM bashrc files to check
version and command discovery. It does not run meshers, solvers, GUI applications,
or authentication commands. Dependency readiness is not geometry/CFD validation.
Set tool paths explicitly for standalone scripts.

## 4. AI and secrets

Follow [Codex onboarding](CODEX_ONBOARDING.md) for local CLI authentication.
The external chat integration requires Codex. The web app runs without it. Do not blindly copy path placeholders or share another account's
credentials. The launcher never edits `.env`, installs Codex or changes Codex
permissions. Deterministic Check Case works without a model; web AI explanations
require an authenticated Codex installation.

## 5. Acceptance and known blockers

1. Record OS, commit, Python/Node versions and `doctor --probe` output.
2. Check the local URL and the empty Project. Explore the sample channel.
   A new installation includes starter templates and no personal saved Cases.
3. Configure geometry tools; import your own small CAD or generate a simple
   OpenSCAD shape. Verify preview before attempting meshing.
4. With the proper solver installation, explicitly generate a small test mesh,
   inspect ordinary and strict checkMesh results separately. Do not start CFD
   as part of installation acceptance.
5. Run frontend checks and isolated setup tests:

```bash
npm --prefix frontend run test:unit
npm --prefix frontend run typecheck
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_workbench_setup -v
```

For full backend tests use [the separate test environment](engineering/TEST_ENVIRONMENT.md).
Run the portable gates on a clean installation. Use the
[verification guide](engineering/PREVIEW_VERIFICATION.md) for the running services.
External data, a connected plugin and native CFD runs have separate requirements.
Read the [distribution notes](../THIRD_PARTY_NOTICES.md) before sharing an archive.
