# What works in the 0.12.8 developer preview

Start with the [first tutorial](../TUTORIAL.md). Each row has a different
verification boundary. A button in the UI does not establish that a particular
runtime or engineering result is valid.

| Workflow | Evidence | Scope |
| --- | --- | --- |
| Seven offline demos | Chromium interaction tests in English and Chinese | Local illustrations, unit conversions and recorded data. No native jobs. |
| Project and templates | The web app can open the starter catalog, create an independent channel case and reload it. | No login to Codex or installed OpenFOAM needed for this exercise. |
| Settings, boundaries and mesh | Verified region-aware selection on imported Ventola air and aluminium surfaces. Compact layouts keep settings mounted. | A planned surface or stale mesh needs review. Assignment to a display group does not merge native patches. |
| Project first | Examples, draft review, confirmed versions, import into an independent copy for Channel, Ventola and four-blade rotor. | Explicit adoption. Model, scope and unit checks can block a transfer. Existing drafts take precedence. |
| Channel flow | Three separately confirmed 576-cell teaching runs on v2306, 8 steps each. | Separate from the managed v2206 profile and the older 6,144-cell offline study. |
| NACA 0012 and Rotor 37 | Section and design-variable previews, manual changes and undo. | Planning only. The public rotor is an approximate reconstruction. No CFD coefficients or validated optimizations. |
| Ventola | Both region meshes passed checkMesh, with 1,440,814 cells. A 70 W startup reached 10 iterations in a reviewed v2306 guest. | [Trial limits](PROJECT_FIRST.md) apply. No thermal qualification. Native generation on a new host requires separate verification. |
| Physics, sampling and convergence | Presets, point and section preview, named quantities and window tests have automated checks. | Saved definitions and visible previews do not establish field availability, numerical convergence or physical accuracy. |
| Codex, VS Code, CAD and remote compute | Optional workflows with separate [connection](CODEX_ONBOARDING.md) and [tool](engineering/EXTERNAL_CAD_HOSTS.md) setup. | Test pairing, user approval, local applications, paths and runtime access on the selected host. A reachable page does not grant solver control. |
| Specialist examples | Francis-99 needs its own source case. FM and Rotor 37 have separate provenance and setup. | Inspect the [demo notes](showcase/README.md). No blanket support for custom solvers, automatic Fluent launch or general two-way FSI. |

For reproducible reports include the platform, OpenFOAM distribution and
version, case source, supported operation and exact observed result. Use
a small synthetic case when sharing a reproducer.
