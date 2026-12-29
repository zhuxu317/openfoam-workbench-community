# AGENTS.md — Working notes for OpenFOAM Workbench contributors

This file is read automatically by Codex CLI, Cursor, Aider, and other
agentic dev tools. Claude Code also reads it (in addition to `CLAUDE.md`
if present). It is the single source of truth for **how to work in
this repo**; product-facing docs live in `README.md` and `docs/`.

> If you are Claude Code or Codex CLI and you are about to touch this
> project — read this file first, then read `docs/CODEX_HANDOFF.md` and skim
> the newest 1-2 entries in `docs/JOURNAL.md`. The handoff is the current
> operational checkpoint; the append-at-top journal records historical intent
> and gotchas that are not in the code.

---

## 1 — What this project is

OpenFOAM Workbench uses a Vue 3 frontend with Three.js and VTK.js, a FastAPI
backend and optional native tools. The web workspace runs without a solver.
Use external Codex chat for advice and explicitly confirmed operations.
Built-in CoPilot and assistant modes are retired.

Product pipeline: **Geometry → Boundary Conditions → Initial Conditions
→ Solver → Monitor → Results**.

---

## 2 — Where things live

```
openfoam-workbench/
├── AGENTS.md                ← you are here
├── README.md                ← entry points and first use
├── docs/
│   ├── README.md            ← architecture summary
│   ├── JOURNAL.md           ← append-at-top log; READ TOP 1-2 ENTRIES
│   └── TODO.md              ← authoritative backlog
├── backend/                 ← FastAPI, port 8000
│   ├── main.py              ← router registration
│   ├── api/                 ← geometry|vision|initial|solver|monitor|results|chat|case|openscad
│   └── core/                ← config|llm_providers|jobs|solvers|actions|monitor_dict|templates
├── frontend/                ← Vue 3 + Vite + Tailwind, port 5173
│   └── src/components/      ← TreeNav · Viewport · SuggestionReference · VtkResultViewer · ...
├── scripts/                 ← geometry_builder | snappy_setup{,_freeform} | snappy_run |
│                              _rewrite_bcs | preview_render | extract_flame | seed_templates | ...
├── data/cases/              ← generated OpenFOAM cases (gitignored)
├── examples/                ← reproducible projects and tutorial sources
├── tools/                   ← optional tool setup and requirements
└── .env / .env.example      ← secrets (gitignored) and template
```

---

## 3 — Runtime layout

On a new machine/account, first read `docs/DEPLOYMENT_LINUX.md` and
`docs/CODEX_ONBOARDING.md`. Use the gitignored `.workbench-machine.json` and
`scripts/workbench.py doctor` / `run` for local tool paths.

Do not overwrite another installation or import its credentials.
Use `python3 scripts/quickstart.py --install` on a clean web-only checkout.
For an existing setup check the configured launch and ports before restarting.
Never reload a user's active workspace to test a source edit. Use an isolated
copy, separate loopback ports and disposable Cases for write checks.

## 4 — Python environments

Use the web environment for FastAPI and a separate visualization environment
for gmsh, pyvista and meshio. Do not install gmsh into the backend environment.
Run heavy work in a subprocess with the configured `PREPFOAM_VIZ_PYTHON`.
Geometry Studio has its own build123d environment. See `docs/DEPLOYMENT_LINUX.md`.

The supported runtime target is now stock OpenCFD v2206, v2306, v2406, v2506
and v2606. FM FireFOAM execution is retired by the user; preserve old Cases for
inspection and require independent reviewed migration, never silently relabel them.
Project environment bindings pin a Case runtime and declarative capability/reference
packages. Check the detected release label and actual host. Existing managed
adapters keep their narrower version scope. Reference knowledge grants no
execution capability. A Case binding must never change the host default.
Solver runs
source the selected profile's `etc/bashrc` first; see `backend/core/solvers.py`
and the `_run_shell` helpers in `backend/api/solver.py`. **Do not use
`bash -lc`** — a login shell
sources the user's profile which `cd`'s out of the case dir and breaks
`gmshToFoam`. Use `bash -c` with an explicit `cd '{cwd}' && ...`
prefix.

---

## 5 — Codex reasoning and deterministic inspection

For a request to demonstrate Rotor 37, read `scripts/rotor37/README.md` and
the local run entry in the handoff. Use `show.py` for replay. A visible
replay opens a fresh FreeCAD document and presents a saved pilot. For a new
calculation use a fresh directory with `pilot.py --visible` and include
`--solve` only when computation was requested. Keep existing cases, services
and the user's CAD documents independent. Report mass imbalance alongside
the pressure ratio.

Every new Workbench Case has two document deliverables: an engineering-plan
figure for setup review and a spatial-overview figure for project explanation.
Read the exact Case Harness documentation tasks after creation/opening. Generate
current SVG and editable draw.io sources through the scoped project_diagrams
action; preserve unknown boundaries and custom models. Empty Cases wait for
geometry. Record human document review only when explicitly performed; missing
or stale figures are documentation reminders, never authorization to mesh/solve.
See docs/engineering/PROJECT_DIAGRAMS_0118.md and the Workbench plugin Skill.

The common policy is harness/common/project_diagrams.json, exposed on every Case's
documentation.policy/capture_recipe. Prefer actual Geometry or an existing Mesh;
generate both views and inspect their saved HTML. Generic envelope generation is
rejected when real sources exist unless allow_envelope=true is explicitly chosen.
No source means waiting_for_surfaces, not implicit meshing or invented geometry.
The reusable frontend diagrams:render command takes explicit Case paths/manifests;
it uses the same Viewport and revision-checked documentation API as the GUI.

The main AI workflow is the external Codex chat with the Workbench plugin. Browser suggestions use a human-readable short WB token and public synchronous annotation API; the host controls submission. Exact authenticated read-only resolution uses the existing generic execute transport, including installed0.8.1, with a documented preview-only routing envelope. Large FM snapshots remain internal; compact advice is separate from canonical equality. Mesh/Solver application remains restricted to existing eligible bounded keys and exact human confirmation, fresh clean linked display and native transaction guards. No new physics application or provider credentials.

Legacy backend CodexProvider/API and typed deterministic modules remain for immutable requests and existing consumers. Do not reintroduce a mounted built-in chat/provider controller or infer capabilities from old copilot-named modules. Do not print credentials or alter .env.

The plugin `workbench_check_case` and header Check Case button use
`core/case_inspection.py`, which delegates rules to `core/case_check.py` without
another model, checkMesh, solver or Case mutation. Reports describe saved inputs,
not browser drafts; a current static report is not a certificate to run. Legacy `/check` API is separate; current UI Check is deterministic. Case/view identities must
remain explicit. Viewing an unmeshed Case must not launch blockMesh implicitly.

---

Editable steady RANS support is deliberately limited to `backward-step-teaching` / `backward_step_v1`, stock-v2206 simpleFoam kOmegaSST with six original step blocks and eight typed source patches. Use the existing canonical settings and controlled native preparation/adoption transaction; preserve the laminar box restrictions and native conflict protection. Direct k/omega and kinematic pressure units are explicit. Fixed residual/flow/downstream-probe monitors do not establish convergence or reattachment. The controlled plugin still cannot run this managed solver; a maintainer smoke needs a new disposable fixture and explicit bounds. See `docs/engineering/RANS_BACKWARD_STEP.md`. Keep task-specific repair, freeze and acceptance state in its task records; later capabilities require their own authorized scope.

For an explicitly requested parameter study/sweep/multiple-operating-point task,
including 参数学习, use the connected server's advertised parameter_study Action and
one study System rather than duplicating solver cards. Read the current Catalog
and Harness, preserve a revision-pinned baseline, and keep each design point in
its own Case. Advice-only questions do not create a module. A source implementation
does not mean the connected server exposes it. Case generation/configuration and
computation use separately advertised existing tools; planned max_parallel is not
an activated reservation. See docs/engineering/PARAMETER_STUDIES.md and the source
plugin Skill for catalog/create/grid/save/bind/read and provenance/recovery rules.

## 6 — Coding conventions

- **Prefer editing over creating.** Do not scatter new modules unless
  a clear seam is missing.
- **No comments unless the *why* is non-obvious.** Well-named
  identifiers already say what. Don't leave "TODO(claude)" /
  "removed for X" markers.
- **No backwards-compat shims.** If you rename a field or delete an
  endpoint, delete the callers too. No `_legacy_*` aliases.
- **No fabricated error handling.** Only validate at system
  boundaries (HTTP request body, subprocess stderr). Trust our own
  code.
- **Do not touch `.env`** — it's the user's; if you need a new setting,
  add it to `.env.example` with a placeholder and mention it in the
  turn's response.
- **Portable gates:** `python scripts/regression_gates.py fast` and `core`
  run the same critical checks as `.github/workflows/critical-gates.yml`.
  See `docs/TESTING.md` for clean dependencies, isolated artifacts and the
  explicit core UI inventory. Environment/native smoke tests are opt-in;
  use disposable fixtures and report what actually ran.
- **Frontend has no vue-router.** Navigation is tree-state in
  `TreeNav.vue`. Don't add a router without asking.
- **Explanations are on demand.** Use `SectionHelp` at section headings or
  `PropertyGroup` help/helpDetails. Delete redundant prose; keep units, errors,
  missing/stale evidence, unsaved/conflict state and confirmation text visible.
  Never bulk-hide PropertyNotice or change native execution guards to simplify UI.

---

## 7 — Standard workflow when picking up a task

1. Read the newest 1-2 iter entries in `docs/JOURNAL.md`.
2. Read `docs/CODEX_HANDOFF.md`, especially before resuming a long-running task.
3. Skim `docs/TODO.md` — the task may already be tracked there.
4. Check the chosen web and API ports and the workspace identity. Use the
   documented local setup for an isolated test when needed.
5. Implement.
6. Curl / click-through smoke test.
7. **Update `docs/JOURNAL.md`** — prepend a dated iter entry with
   *why*, *what*, and any bugs/fixes (follow the existing style).
8. **Update `docs/TODO.md`** — check off completed items, add new
   ones the change surfaced.
9. **Update `docs/CODEX_HANDOFF.md`** at meaningful phase boundaries so the
   current goal, running processes, validation state, blockers, and next steps
   can be recovered without chat history.
10. Only commit when the user asks. Commit messages use Conventional
   Commits (`feat(scope): …`, `fix(scope): …`, `perf(scope): …`) — see
   `git log --oneline`.

When a change alters the product workflow, supported simulation capabilities,
physical-model limitations, or the meaning of a controlled Workbench action, update
`backend/core/copilot_product_context.md` in the same turn. That file is
retained for legacy backend chat/planning consumers and holds shared
prepFoam product knowledge; `AGENTS.md` remains the coding-agent guide.

---

## 8 — Common gotchas (learned from prior sessions)

- `pyvista.start_xvfb()` was removed in 0.48 — use
  `PYVISTA_OFF_SCREEN=true` env var + `pv.OFF_SCREEN = True`.
- `gmshToFoam` needs a full case skeleton (system/, constant/, 0/)
  before it runs; if you spin up a fresh case, copy the smallPoolFire3D
  skeleton first (see `backend/api/solver.py::_bootstrap_case`).
- Vue's compiler rejects nested `<button>`; if a section header is
  clickable and has an add-child affordance inside it, make the inner
  a `<span role="button">`.
- vtk.js v36 renamed `ScalarBarActor.setLookupTable` →
  `setScalarsToColors`. Vite dev needs `node-polyfills` +
  `optimizeDeps` prebundle for vtk.js.
- Solver status reattaches through the case-keyed persistent record at
  `/solver/residuals_by_case`, including after page reconnect. Readback is
  observational and must not mark inputs dirty or launch another run;
  reject callbacks from obsolete Case generations. Running jobs use polling.
- `case/list` was O(N × mesh size) with `rglob`; use `du -sb` with a
  timeout for size.

---

## 9 — When in doubt

- **Ask the user.** Do not silently invent product decisions
  (deployment target, FireFOAM fork, GLB vs VTP). Consult `docs/TODO.md` for current open questions.
- **Do not run destructive git operations** without confirmation:
  no `git reset --hard`, no `git push --force`, no branch deletes.
- **Do not commit** unless the user asks. Especially don't commit
  `.env` or anything from `data/cases/`.
