# 0.12.8 Preview — Start with a simulation plan

Try **Project → Start a plan**. Adjust a channel, a heat sink or a rotating
mixer, review a version and transfer supported settings into an independent
copy. Take over a pending edit, undo it and compare designs. A new case, a
file update, a mesh and a solve each have separate controls.

- **Channel** compares three recorded v2306 startup runs at 0.015, 0.020
  and 0.025 m/s. Select any one as the starting point for a plan.
- **Ventola** separates the whole aluminium maximum from the heater patch.
  Both region meshes passed checks. The 70 W, ten-iteration example is
  startup evidence only. Convergence and design compliance remain open.
- **NACA 0012 and Rotor 37** offer interactive geometry and parameter review.
  These plans do not run an aerodynamic solver.
- **Results** can export an offline HTML report for a current supported trial.
  Trial execution requires a separately reviewed local teaching host.

Start with the [walkthrough](https://github.com/zhuxu317/openfoam-workbench-community/blob/v0.12.8-preview/docs/PROJECT_FIRST.md)
or [中文入门](https://github.com/zhuxu317/openfoam-workbench-community/blob/v0.12.8-preview/docs/START_ZH.md).
The offline demo file contains seven standalone examples. Use the preview
source archive for the full Project workflow. The Codex plugin is optional.
Keep earlier projects and host settings when trying this release.

# 0.12.7 Preview — Review settings beside the model

[Offline demos](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/Workbench-Demos-0.12.7.html) · [Source](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/openfoam-workbench-0.12.7-preview.zip) · [Optional Codex plugin](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/openfoam-workbench-plugin-0.12.7-preview.zip) · [Checksums](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/SHA256SUMS)

This preview uses original schematic covers. The gallery separates interactive
estimates and recorded examples from running a new simulation. External
software, user cases and solver binaries are separate installations.

### First visit

- Open `frontend/public/demos.html` offline or follow the [local web setup](../README.md#installation).
- Try the channel slider before creating a Case. Changing the example does not
  write inputs or run a solver. Continue with the [first tutorial](../TUTORIAL.md).
- Read the [verification scope](SUPPORT.md) and [distribution notes](../THIRD_PARTY_NOTICES.md)
  before reusing an example.

### Try the workspace

- Select a boundary in the model tree. On wide screens the settings pane
  sits between the tree and the 3D view. In a narrow window it moves below
  the tree and keeps the current selection and draft. Gray values are
  read-only. Editable fields have a white background.
- In a meshed Ventola case, select `air/walls` and `aluminium/walls`.
  They share a name but belong to different regions. Preview a selection
  group and switch between Geometry, Mesh and Boundary Conditions. Saving
  the group keeps the original patches and their conditions separate.
- Check the source of a boundary before editing it. The workspace
  distinguishes planned boundaries, native field definitions and verified
  mesh surfaces. Stale mappings need review.

### Set up and inspect a case

- Review physics presets against the selected region. Preview suggested
  settings from Codex before saving a change.
- Pick a sampling point or section and inspect its location in 3D.
  Define engineering quantities from named measurements and review
  convergence over a window of recorded samples. An empty or incomplete
  series cannot establish convergence.
- The production viewer now loads the VTK XML reader in dependency order.
  A regression test opens a VTP surface using the compiled frontend.

### Ventola verification scope

The independent OpenFOAM v2306 mesh run produced 1,440,814 cells across
air and aluminium. Both regions passed `checkMesh`. The workspace review
used imported mesh evidence for eight patches. The two walls together
contain 77,291 faces. No thermal solve was run. Generating a fresh mesh
from the UI requires a separately approved host and user confirmation.

## 0.12.6 — Connect to WSL, inspect native Cases and verify a teaching channel

### Connect and run

- On Windows, choose **WSL** and enter the installed distribution name.
  The connector checks the page, the API and the workspace behind the web
  proxy. One process relays the selected loopback ports through that
  distribution. Keep the Linux services running. Setup does not install
  OpenFOAM or arrange startup at boot.
- **Run / Execution → Confirm & run channel** is available for an unchanged
  constant-inlet teaching channel on a separately reviewed host. The
  operator must approve this Case name too. Bind stock OpenCFD v2206,
  preview and apply the generated inputs, then review the run limits.
  The sidebar and Codex both require confirmation.
- The check runs serially in a separate directory. It builds 576 cells,
  checks mesh geometry and topology, then runs eight pimpleFoam steps to
  0.04 s. The time limit is 120 s. Find successful output under **Channel
  verification** with the job ID. The original mesh stays intact. A completed
  check alone cannot establish convergence. Other inputs require separate
  support. Hosts without Landlock ABI 3 or later cannot run this check.
- The two-layer v2306 thermal example opens its own verification controls
  and reports interface temperatures by region.

### Inspect results and files

- In **Load Case**, use **… → Open read-only** on a listed native Case.
  Some older block meshes open this way automatically. Preview dictionaries
  and existing output files without expanding macros. **Copy inputs** creates
  a separate Case when the source is supported. A copy may still need editing.
- Opening Results, refreshing, switching regions and viewing saved scenes
  use existing previews. Choose **Export VTK** or **Re-export VTK** to
  convert data. A newer solver write can exist before a preview is available.
  Initial frames are marked. **Fields & Regions** groups names by region
  when needed and keeps face fields identifiable. Select a field for details.
- In **Results → Sampling Locations**, choose **Add section** or ask Codex
  to propose one. Pick the intended result source, review the plane, then
  preview and save the definitions. **Read section velocity** reports mean
  normal velocity and signed flow from the latest positive-time U on small,
  static Cartesian meshes with ASCII data and an axis-normal plane.
  The v2206 section dictionary is available for inspection.

### Work in the sidebar

- Rotate block and 3D geometry past either pole. Releasing the pointer
  stops the view. Dropping another System onto an occupied Project card
  looks for nearby free space and leaves existing cards in place.
- On supported native file controls, click or press Enter to preview.
  Double-click or press Ctrl+Enter to reuse the configured code-server tab.
  Automatic checkpoint details remain under **Case changes**.
- A sprinkler draft accepts X, Y and Z in metres. Use **Locate** for a
  saved position. Removal takes effect after draft review and save. Blank
  positions stay unlocated. These markers do not enable FireFOAM execution.
