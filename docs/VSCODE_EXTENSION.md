# prepFOAM VS Code Remote-SSH Extension

The extension is an additional host for prepFOAM, not a replacement for the
standalone Web application. `frontend/src` remains the single Vue 3, Three.js,
VTK.js, Properties, Co-Pilot and annotation implementation.

## Architecture

```text
local VS Code UI
  Editor Webview (compiled frontend)
    ⇅ request-ID postMessage protocol
remote VS Code Extension Host
  case discovery · file watchers · Output Channel · API allowlist
    ⇅ loopback HTTP + X-PrepFoam-Case-Root
remote FastAPI :8000
    ⇅ direct filesystem/subprocess access
workspace OpenFOAM case · OpenFOAM tools
```

Browser mode continues to call relative `/api/*` URLs through the Vite proxy.
VS Code mode is detected through `acquireVsCodeApi()` and replaces Axios plus
the one streaming fetch path with a message transport. The extension permits
only relative `/api` requests, filters forwarded headers, never sends secrets
to the Webview, and validates any supplied `case_path` against the explicitly
selected workspace case. JSON responses at or above 256 KiB are gzip-compressed
asynchronously in the Extension Host and decompressed in the Webview before
Axios resolves; this keeps large Geometry face arrays off the expanded Electron
IPC path. Small JSON and binary VTK responses retain their original transport.

The FastAPI workspace header is accepted only from a loopback client. Its
canonical target must contain `constant/` and `system/controlDict`; `0/` and
prepFOAM sidecars are optional. Existing `data/cases` routes and static URLs remain supported for
the browser application. The existing `.viscfd_metadata.json` sidecar remains
inside the case, so both hosts read the same workflow state.

## Build and install on Remote-SSH

Start the existing FastAPI backend on the remote machine. The extension does
not silently start it or any solver:

```bash
tmux attach -t visioncfd
# or, from backend/ in the visioncfd environment:
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Build and package on the remote workspace:

```bash
cd vscode-extension
npm install
npm run lint
npm test
npm run test:integration
npm run package
code --install-extension prepfoam-vscode-0.1.0.vsix --force
```

`npm run package` first runs the normal `frontend` production build, copies
`frontend/dist` into `vscode-extension/media/workbench`, compiles TypeScript,
and produces the VSIX. Reload the Remote-SSH window after installation. The
extension manifest declares `"extensionKind": ["workspace"]`, so commands,
filesystem access and backend HTTP run in the remote VS Code Server rather
than on the user's laptop.

The standalone browser and VS Code do not share a live frontend process. The
browser receives Vite updates immediately, while the extension keeps using its
embedded `media/workbench` snapshot until `build:webview`/`package` is run and
the rebuilt VSIX is installed. When a UI fix appears only in the browser,
confirm the installed VSIX was rebuilt after that frontend change.

Remote-SSH may use a non-default `VSCODE_AGENT_FOLDER`. When installation
appears successful but the old Webview remains active, inspect that variable in
the remote Extension Host process and compare the installed bundle hashes. A
non-interactive shell can target the active extension root explicitly:

```bash
code --extensions-dir "$VSCODE_AGENT_FOLDER/extensions" \
  --install-extension prepfoam-vscode-0.1.0.vsix --force
```

Reload the Remote-SSH window after replacing the installed bundle.

For an Extension Development Host, open `vscode-extension/` in VS Code, run
`npm run build:webview`, run `npm run watch`, and launch the extension with
the normal VS Code extension debugging flow. Point the development window at
a folder containing one or more OpenFOAM cases.

## Using the extension

1. Open a case folder through Remote-SSH. A case root contains `constant/`
   and `system/controlDict`; `0/` may be added later.
2. Reload the VS Code window and select the prepFOAM Activity Bar icon.
3. If several cases were found, use **Select OpenFOAM Case**. The extension
   intentionally does not guess.
4. Confirm **FastAPI · online**, then choose **Open prepFOAM Workbench**.
5. Case Status shows a read-only projection of the Workbench workflow:
   Geometry, Mesh cells, Boundary Conditions, Initial Conditions, Validation and
   Results. Selecting a status deep-links into the central Simulation Tree,
   which remains the only detailed workflow UI. Selecting **Case Files** opens
   the native Explorer and reveals the active case root, where all dictionaries,
   results and adjacent case files remain available without a duplicate Sidebar
   file list.
6. In a trusted workspace, select **Open Linked Codex · Resume AI Co-Pilot**
   directly below Case Status to resume the same
   Case-bound Codex thread used by Co-Pilot. While that terminal is open it owns
   the single-write lease; Co-Pilot can observe activity but cannot submit a
   concurrent mutating turn. See [Codex Case Bridge](CODEX_CASE_BRIDGE.md).

The central Workbench header retains the familiar **↥ load case** action in
VS Code mode. It opens VS Code's native Remote-SSH folder picker rather than
the browser server-case catalog. Select a folder containing `constant/` and
`system/controlDict`; prepFOAM either adds that explicit case root to the
current multi-root workspace or switches the workspace when the case is
outside the current roots. The same action is available as **Load Other
Case…** in the prepFOAM Sidebar and **prepFOAM: Load/Open Case Folder…** in
the Command Palette.

**← Templates** keeps the current case files unchanged, closes any in-memory
AI Freeform edit—including an active cancellable request—and returns the
central Workbench to the template gallery. The gallery is ordered as AI
Freeform, Initialize from Tutorial, then the existing visual examples.
Initialize from Tutorial opens the Remote server folder picker, requires a
trusted Workspace, copies only the selected Case's OpenFOAM input directories
into a new sibling Case, records source path/version provenance, and switches
the Remote-SSH workspace to that independent copy.

The selection is stored in workspace state, and a serialized editor Webview
is restored after Reload Window. No import, download, or duplicate case is
needed when switching between Explorer and prepFOAM.

## Case discovery and synchronization

Discovery checks only `vscode.workspace.workspaceFolders`. Each root itself is
tested for `constant/` plus `system/controlDict`; no child directory search or
`findFiles` recursion occurs. A single valid root loads automatically. Multiple
valid roots use Quick Pick, and the revalidated choice is stored only in that
VS Code workspace's `workspaceState`.

When no root is valid, the Sidebar does not fall back to a previous server or
`data/cases` case. It offers:

- **Create Case Here** — choose a minimal Blank Case or, when FastAPI is
  online, one of the existing OpenFOAM templates;
- **Open Case Folder…** — explicitly open/select a case directory;
- **Create Case in New Folder…** — create a uniquely named child case and
  switch the VS Code workspace to it.

Creation refuses to overwrite any existing `0`, `constant` or `system` entry.
After creation or explicit selection, the URI is loaded directly rather than
being found by a recursive directory scan. Browser mode retains the original
server case picker and `data/cases` behavior.

The Sidebar title and central Workbench also expose **New Case…**. It offers
AI Freeform, Initialize from Tutorial, Blank Case and the retained visual
OpenFOAM examples. The Tutorial action selects a server folder instead of
assuming the example's OpenFOAM version matches the active runtime.
With an active case, the new folder is created beside it; otherwise it is
created below the selected workspace root. A one-shot marker restores the
Workbench after `vscode.openFolder(...)`: AI Freeform opens a named geometry
draft, while Blank/template cases load directly. The Workbench's **Return to
Templates** action uses this same native flow in VS Code mode. Existing case
folders are never overwritten and remain available through **Load Other
Case…**.

The extension watches:

- `0/**`
- `constant/**`
- `system/**`
- `.viscfd_metadata.json`
- `.prepfoam_validation.json`
- `.prepfoam_materials.json`, `.prepfoam_sources.json` and other recognized
  prepFOAM workflow sidecars
- `freeform.scad` and the managed Case `AGENTS.md`

API-originated writes are tagged and coalesced so they do not cause a
Webview/file/watcher feedback loop. External editor or terminal changes notify
the Workbench and invalidate cached geometry/mesh/results. If the GUI still
has an uncheckpointed edit, prepFOAM asks before replacing it. A changed
`system/controlDict` is re-read and synchronized into Properties after a safe
refresh.

## Settings

- `prepfoam.backendUrl`: remote Extension Host view of FastAPI; defaults to
  `http://127.0.0.1:8000`.
- `prepfoam.openfoamBashrc`: optional OpenFOAM environment path made available
  to configured extension terminal commands.
- `prepfoam.backendStartCommand`: optional explicit command used only when the
  user chooses **Start Backend**. It is never executed during activation.

Backend diagnostics are written to the **prepFOAM** Output Channel. Backend
offline, invalid/multiple case, path rejection, request timeout and FastAPI
errors are surfaced through VS Code notifications and Workbench error states.

## Development checks

```bash
cd frontend && npm run build
cd ../vscode-extension
npm run lint
npm test
npm run test:integration
npm run package
```

Unit tests cover zero, single, multiple, invalid/nested workspace roots,
workspace-scoped restoration, Blank/template creation conflicts and Case
Status projection. The integration test sends the real Webview request-ID message shape through
the compiled extension proxy to the running FastAPI service. It loads a case,
serves a workspace asset, writes `system/controlDict` in a disposable case,
and verifies invalid root rejection.

## Current MVP limitations

- Visual confirmation of the Activity Bar icon, WebGL rendering, Webview
  restoration and native watcher notifications requires a real VS Code UI;
  these cannot be proven by the headless package tests.
- Terminal ownership is held for the lifetime of the interactive Codex TUI.
  Releasing ownership after each Terminal turn would require a controlled TUI
  proxy and is deferred; this conservative rule prevents concurrent writes.
- A headless extension test can validate command registration, path/argv
  safety and the backend round-trip, but the final icon/menu click still needs
  a human Reload Window pass in the attached VS Code desktop.
- Long-running meshing and solver operations continue to use the established
  FastAPI job system rather than VS Code Tasks.
- The CSP allows inline styles because existing Vue/Three/VTK views rely on
  dynamic element styles. Scripts and network access remain restricted to
  nonce-authorized packaged assets and the extension message bridge.
- Template creation copies the template's OpenFOAM setup directories into the
  chosen workspace. Large template meshes can therefore take noticeable time
  to copy; existing target setup directories are never merged or overwritten.
