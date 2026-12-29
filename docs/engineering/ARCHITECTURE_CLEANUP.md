## 2026-10-25: Project entry and Case creation ownership

The redesigned outer workflow now has explicit boundaries, rather than a second
application state model attached to the schematic. `workspaceNavigation.js`
selects Project/workspace/Studio; `TemplateLibrary.vue` presents the shared catalog;
`templateLibraryController.js` orchestrates read-only catalog/source inspection and
explicit imports. `caseCreation.js` owns durable creation requests for both the
Case picker and library. `CaseSession` and `caseLoader` retain authoritative Case
identity, saved evidence, hydration and generation guards. Native write/run APIs
are unchanged. See [Project workflow](../PROJECT_SCHEMATIC.md) for interaction and
acceptance details.

Removed more than 800 lines of gallery/controller/dialog code from Viewport and
the duplicated creation/recovery flow from CasePicker. Browsing Templates no
longer clears the Case. Catalog fetching is lazy; the normal Project entry does
not need the template endpoint to succeed. Hidden workspace keyboard shortcuts
are inactive while Project or Templates is in use. The Project canvas cannot
interpret Delete pressed inside a dialog as a request to delete a connection.

The current architecture is suitable for extending this single-Case workflow,
with these remaining boundaries to address in order:

1. Define a versioned backend Project document and Analysis-to-Case bindings before
   making canvas links transfer Geometry, Materials or Parameter Set data. Browser
   layout must never become simulation evidence or duplicate Case state.
2. Keep extracting cohesive rendering/editor responsibilities from Viewport and
   Properties when changing them. Their retained OpenSCAD, CAD selection, camera,
   measurement and physics controls remain large. Avoid a mechanical split that
   makes cross-Case lifecycle and asynchronous ownership harder to inspect.
3. Consolidate profile-specific import hydration behind CaseSession when adding
   another import adapter. The current archive/RoomPlan/FreeCAD import branches
   have similar orchestration, but different receipt/evidence semantics; they are
   intentionally not replaced with a generic object merge.
4. Unify legacy native-Tutorial copy endpoints under the durable creation protocol
   before automatic retries. Settings starters and registered Example Cases use
   that protocol now; legacy Tutorial creation remains explicit and is not
   automatically replayed after a transport error.
5. Introduce heavy-view code splitting only with explicit display-acknowledgement
   tests. Keeping the detail workspace mounted currently preserves editor drafts;
   unmounting it merely to reduce startup code would violate that contract.

No new router, alternate Case store, parallel backend mutation path or automatic
CFD execution was introduced. This is an uncommitted development change on main;
release/tag publication remains an explicit user action.

# Architecture cleanup: incremental delivery

## Increment 1: neutral services

## Scope and ownership

Implemented on the isolated `feat/codex-daily-workflow` worktree, based on its
existing v0.3 dirty snapshot, not just Git HEAD `6a1e1c1`. No commit, push or
production deployment. Review this increment separately from inherited changes.

| Responsibility | Owner after extraction |
|---|---|
| Dictionary request/response models, Properties parsing, source hashes | `core/solver_sources.py` |
| Installed-profile selection and validated atomic dictionary replacement | `core/solver_sources.py` |
| Cooperative Case lock, saved-input revision and busy guard | `core/case_access.py` |
| HTTP routing, existing solver bootstrap and physics pipeline | `api/solver.py` |
| Authorization, request idempotence, operation records | `core/plugin_workspace.py` and `api/codex_bridge.py` |

The plugin no longer imports solver HTTP routes. UI source writes, plugin writes,
Case checkpoints and staged blockMesh use the neutral access module. A fresh
process import test ensures these shared services do not load API routes or
plugin authorization. Existing Case/source hash algorithms and lock file names
are retained; geometry revision and mesh evidence remain distinct contracts.

This is a mechanical extraction, not a new dictionary parser, Action Catalog,
Runtime Registry, Scene model or transaction framework. HTTP endpoints, payloads,
OpenFOAM defaults, validation commands and physics checks are unchanged.
Properties can still bootstrap dictionaries; plugin control writes cannot.
Timeout errors retain their existing behavior; no new success/failure protocol.

Removed only the unreferenced `_structured_rack_surface_film` API function and
its unused builder import, plus unread `fileMenuOpen`/`saveMenuOpen` Vue state.
The reusable conformal mesh builders, current final-gas-wall film path, surface
partition compatibility, CAD history and retired-plugin 410 guards remain.

## Evidence

- Before: 68 targeted tests passed. Full default suite: 602 tests, 524 passed,
  63 skipped, 14 errors and one failure from absent reference inputs.
- After: 619 backend tests, 543 passed, 76 skipped, zero errors/failures.
- Thirteen corpus-specific tests now require explicit opt-in. Two builder tests
  use temporary synthetic templates; five new synthetic parser/importer tests
  cover offline behavior. Reference-data acceptance was not performed.
- Twelve new service tests cover identical UI/plugin writes, rejected/stale/busy
  inputs, external validator failure/timeout, candidate cleanup, 2D/stale guards,
  thread competition, reentrancy and cross-process locking.
- AST comparison with the pre-edit copy confirms the moved models/helpers are
  unchanged after symbol relocation; the HTTP write adapter now delegates.
- A supplemental default discovery with absolute repository `database/` and
  `benchmark_runs/` file access rejected also passes all 619 tests. The initial
  probe incorrectly treated directory-FD-relative temporary cleanup as repository
  access; correcting that probe required no product or test changes.
- Frontend: 133 unit tests and typecheck passed. Plugin: 15 tests passed.
- Browser: six Case readiness/connection regressions passed, including narrow
  widths, identity conflicts, stale responses and draft protection.
- Live isolated App: native file menu opens/closes at 1440px and 680px with no
  page errors or horizontal overflow. Screenshots:
  `/tmp/ofw-architecture-menu-desktop.png` and
  `/tmp/ofw-architecture-menu-narrow.png`.
- Action Catalog check and `git diff --check` passed.

Current-machine logs use the `/tmp/ofw-architecture-` prefix: `baseline-tests.log`,
`final-tests.log`, `shared.log`, `frontend.log`, `typecheck.log`, `plugin.log`
and `browser.log`. They are temporary evidence, not portable fixtures; rerun the
documented commands on another machine.
During this increment the isolated server deliberately had no configured
OpenFOAM installation, so installed Tutorial initialization/CFD was not part of
that UI acceptance. The review-environment follow-up below records later setup.

Test commands are in [TEST_ENVIRONMENT.md](TEST_ENVIRONMENT.md); targeted services:

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_solver_sources tests.test_codex_bridge tests.test_case_inspection -v
```

## Increment 2: Scene diagnostics

The second increment addresses silent validation loss before attempting canonical
defaults. `core/scene_diagnostics.py` owns the shared failure shape, not a new
Scene schema. Existing generated and annotation models still own their defaults.
`api/openscad.py` validates list/object/schema/name/provenance inputs and preserves
the entire previous scene when any object is rejected. `api/vision.py` no longer
suppresses schema exceptions; unresolved removal targets and ignitor placement
also reject, rather than producing an apparently successful empty suggestion.

### Acceptance boundary

- Text Freeform and Screenshot/AI return HTTP 422 with `detail.stage =
  scene_validation`, `status = rejected`, and `scene_rejections` containing the
  collection, optional name/index, stable error code, reason and field issues.
- Reference generation validates the prior scene before reference upload/model
  invocation. Invalid generated output terminates NDJSON with `kind = error` and
  the same `detail`, never `done`. HTTP 200 alone is not successful generation.
- Any invalid generated device rejects the whole proposed edit, not just the
  invalid collection. Valid siblings and geometry instructions are not partially
  accepted. The frontend never sends preview/compile/apply for that rejected edit.
- The common frontend `lib/sceneGeneration.js` consumes completion only after a
  valid full stream. It rejects malformed/truncated streams, terminal errors and
  old partial-success responses. Viewport, Co-Pilot, App and dispatcher format the
  same field diagnostics. The old draft/preview remains available for correction.
- Omission preserves the prior collection; explicit `[]` clears it. Null/non-list
  collections now fail instead of silently clearing or falling back. Duplicate or
  blank generated device names fail. The existing `sensors` input spelling still
  normalizes to probes, but cannot bypass provenance validation.

This is **not a transaction across the whole Case or an arbitrary Action plan**.
Reference uploads/reservations and existing Harness selection can precede model
output validation. Those are not rolled back. Subsequent STL/mesh compilation has
its own failure lifecycle, and external editors remain outside this boundary.
Typed request-body validation retains FastAPI's existing 422 response shape.

### Verification

Baseline: 58 targeted tests passed. Added 14 offline API/parser tests and nine
frontend unit tests; replaced only the three PR1 assertions deliberately recording
silent Scene loss. The default snapshots and valid-scene expectations did not
change. System/generated/Harness activation times remain distinct; existing
numeric clamps, illustrative physics placeholders and target-grounding heuristics
are not redesigned here.

The API tests use real FastAPI routing with fake model responses/process streams,
temporary Cases, and byte comparisons of saved files. They prove rejection,
prior-state retention, explicit clears, zero preservation, invalid collection
types, alias/provenance checks, initial regions, missing targets and successful
retry paths. They do not measure a real model's accuracy.

Browser acceptance mounts the actual Viewport at 1440px and 820px with synthetic
API responses: rejected generation/refinement/streaming preserve the source,
devices and preview; corrected input produces exactly one preview request.
Screenshots: `/tmp/ofw-scene-before-{1440,820}.png` and
`/tmp/ofw-scene-rejected-{1440,820}.png`. Seven existing readiness, connection and
Co-Pilot reference browser tests also pass. These are browser/code acceptance,
not independent user or production-Case acceptance.

Final suite: backend 633 tests (557 passed, 76 explicitly skipped, no errors or
failures); frontend 142 unit tests and typecheck; plugin 15 tests; browser nine
tests. Action Catalog `--check` and `git diff --check` passed. The backend was
restarted only in the owned isolated environment on :8017; UI remains on :5177.

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_scene_diagnostics tests.test_scene_defaults_characterization \
  tests.test_harness_context tests.test_harness_generalization tests.test_blockmesh_import -v
cd frontend
npm run test:unit
npm run typecheck
PREPFOAM_UI_URL=http://127.0.0.1:5177 npx playwright test \
  tests/scene-generation-ui.spec.js --output=/tmp/ofw-scene-playwright
```

Logs: `/tmp/ofw-scene-{baseline,diagnostics,targeted,discovery,frontend,typecheck,plugin,browser,browser-regression}.log`.
No real AI invocation, CFD run, production deployment, plugin packaging or commit.
Test data remain temporary; defaults/contract snapshot files are not rewritten.

## Limits and next increments

The lock remains process-wide plus cooperative per-Case file locking, using the
existing state directory derived from `PREPFOAM_PLUGIN_DB`. External editors and
some older mutation endpoints are not transactional. Do not infer global rollback
or silently change lock locations when upgrading independently running workers.

Keep the following as separately reviewed changes: canonical Scene defaults;
runtime installation/capability separation; smaller
stage-specific Harness context; responsibility-based frontend decomposition.
Harness explicit scenario values are not interchangeable with system defaults.
No user Case, OpenFOAM Templates directory or running solver was modified.

## Review environment follow-up: Tutorial and Load Case

The :5177 frontend proxies the isolated :8017 backend. Initially this service had
OpenFOAM roots explicitly set to `/unconfigured`, and its Case list held synthetic
inspection fixtures. A fixture successfully loading saved metadata does not mean
it has a viewable mesh. Neither endpoint used the original production Case root.

The ignored local `.workbench-machine.json` now configures existing backend/viz
interpreters, stock v2206/FM v2306 and CAD executables. `doctor --probe` succeeds;
ParaView and Blender remain optional/unconfigured. The owned backend uses
`scripts/workbench.py run backend --port 8017`, with `PREPFOAM_CASES_ROOT` explicitly
pointing to this worktree's `data/cases`. No system dependency installation, shared
Case symlink, production restart or change to source-discovery/trust logic.

At <http://127.0.0.1:5177>, use Tutorial options or Load Case to open
`pool_fire_roof_practice_dev`. It is a new independent copy of the installed
`combustion/fireFoam/LES/smallPoolFire2D` v2206 Tutorial. This explicit compatibility
Tutorial does not change the default FM v2306 fire profile. Its lesson is still
at the first step, ready for the user's roof/probe exercise.

The existing APIs performed explicit creation and mesh preparation in that new
Case: `/case/practice/create`, then `/blockmesh/generate` with confirmation.
The original installed Tutorial and production Cases were not modified. Mesh
recipe: blockMesh, topoSet, createPatch, checkMesh -allGeometry -allTopology.

| Evidence | Result |
|---|---|
| Mesh | 22,500 cells; 45,602 points; 90,300 faces |
| Bounds, metres | (-0.5, 0, -0.01) to (0.5, 1, 0.01) |
| Inlet | 16 faces; preserved Tutorial inlet recipe |
| Strict checkMesh | Mesh OK |
| CFD/results | Not run; no temperature samples |
| Setup/practice/import unit tests | 36 passed |
| Live browser checks | 2 passed, real API/VTK mesh; zero page errors |

Browser checks exercise Tutorial opening, nonblank screenshot/roof prompt, and
Load Case from the real server listing. They block solver/planner requests; the
Load Case test also blocks implicit mesh generation. Unrelated gallery templates
are suppressed in these tests; the first test suppresses Case listing, while the
second intentionally uses the real list. UI-only mocked lesson advancement leaves
the saved practice progress at step one. No end-to-end roof edit/solve is claimed.

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/workbench.py doctor --probe
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_workbench_setup tests.test_learning_tutorial tests.test_tutorial_initialize -v
cd frontend
PREPFOAM_UI_URL=http://127.0.0.1:5177 \
PREPFOAM_PRACTICE_CASE="$(dirname "$PWD")/data/cases/pool_fire_roof_practice_dev" \
  npx playwright test tests/pool-fire-practice-live.spec.js \
  --output=/tmp/ofw-dev-practice-browser --reporter=line
```

Local evidence: `/tmp/ofw-dev-practice-mesh.json`,
`/tmp/ofw-dev-tutorial-tests.log`, `/tmp/ofw-dev-practice-browser.log`, and
`/tmp/ofw-practice-live-1JMu0Y/{practice-mesh,practice-annotation,practice-loaded}.png`.
The mesh receipt also remains in the new Case's `.prepfoam/blockmesh/runs/`.
These are local review artifacts, not tracked fixtures. No production-code changes
were needed; the browser regression and operational documentation are updated.


## Increment 3: frontend domain request boundaries

The current engineering-baseline cleanup keeps the existing Vue state and UI
contracts while moving endpoint vocabulary and timeout policy out of the largest
component. Properties.vue remains the owner of local form state, workflow
patches and presentation; it no longer owns the request details for OpenSCAD,
FreeCAD, geometry preparation, solver/Run preparation, vision labeling,
Benchmark imports, paper validation, or suppression preparation.

| Responsibility | Owner after extraction |
|---|---|
| FreeCAD endpoint paths, upload/download and operation timeouts | frontend/src/lib/freeCadClient.js |
| OpenSCAD parameters, STL preview, mesh jobs and Harness endpoints | frontend/src/lib/openScadClient.js |
| blockMesh/tutorial/parametric geometry preparation | frontend/src/lib/geometryClient.js |
| Solver/Physics/Run lifecycle and pre-run writes | frontend/src/lib/solverClient.js, solverRunController.js |
| Vision labeling and cancellation | frontend/src/lib/visionClient.js |
| Source-backed Benchmark registry and imports | frontend/src/lib/benchmarkClient.js |
| Paper validation and specification extraction | frontend/src/lib/paperClient.js |
| Sprinkler and surface-film preparation | frontend/src/lib/suppressionClient.js |

Each client returns the existing Axios response shape and allows per-request
configuration overrides. This keeps VS Code webview transport behavior and
existing error handling unchanged while making endpoint contracts independently
testable. The new client tests assert URL construction, query merging and
long-running request timeouts. The full frontend suite remains the compatibility
gate.

The remaining direct calls in Properties.vue are Case loading and monitor
collection. Case loading is intentionally injected into caseLoader.js so the
Case transition gate remains the owner of stale-response protection. Monitor
collection still crosses the paper-validation flow and should move with a
future monitor/report client rather than being hidden in a generic HTTP helper.

## Remaining architecture risks

- Properties.vue still combines a large amount of reactive state and
  presentation with workflow patch construction. The next safe boundary is
  stage-specific state (geometry, boundary, validation, suppression), not a
  generic component store.
- App.vue still coordinates Case transitions, host messages, revision
  checkpoints, imports, and shell-level UI. The existing controllers reduce the
  risk, but revision/import APIs should eventually move to a Case client while
  preserving the Case generation gate.
- backend/api/solver.py is still a large route plus execution module. Source
  catalogs and runtime parsing already live in backend/core; run-job lifecycle,
  suppression/film preparation, and physical-model status remain separate
  extraction candidates. They should be moved one domain at a time with
  route-level contract tests, because they share filesystem locks, background
  jobs and OpenFOAM environment setup.
- The frontend build still reports the existing VTK chunk-size warning. It is a
  packaging/performance task, separate from request-boundary extraction.

## Verification for this increment

- Frontend unit suite: 341 tests passed.
- npm run typecheck: passed.
- npm run build: passed; existing VTK chunk-size warning only.
- Browser smoke check at http://127.0.0.1:5177/: v0.9.5 banner, backend alive,
  no console errors.
- Working tree: clean on feat/engineering-baseline.


## Increment 4: App shell Case boundary

The App shell now uses a dedicated Case client for checkpoint, revision history,
revision restore and local/RoomPlan imports. Existing Case generation checks,
transition tokens, multipart payloads and response handling remain in App and
caseLoader; the client only owns endpoint paths, query construction and
timeouts. FreeCAD patch upsert and local/server CAD imports now reuse the
FreeCAD client, while tutorial mesh preparation reuses geometryClient.

This leaves the App's shell responsibilities visible: Case transition ordering,
host-message coordination and UI routing stay in App; request vocabulary and
transport policy stay in domain clients. The remaining direct shell requests are
the bridge binding/source inspection and service health checks. They should be
moved only after a bridge/system client is defined, rather than mixed into the
Case client.

Verification: 342 frontend unit tests passed, typecheck passed, build passed
with the existing VTK chunk-size warning, browser smoke at
http://127.0.0.1:5177/ showed v0.9.5 and backend alive with no console errors.


## Increment 5: solver job read projections

The solver route keeps launch, validation, pause and background pipeline ownership,
but read-only job views now live in backend/core/solver_job_views.py. The module
projects registry records and case-local logs into plain dictionaries for status,
log, residual and residuals-by-case responses, including bounded tail reads. The
route still owns FastAPI response models, HTTP 404 behavior and validated Case
paths. This avoids importing API models into the core module and leaves the
write/launch pipeline unchanged.

Targeted solver regression evidence: 33 tests passed, plus backend compileall.
A full 116-file backend discovery was started but did not return after about
20 minutes and was terminated; it produced no failure report. It is therefore
not claimed as a passing gate and should be rerun separately before release.


## Increment 6: Workbench service observations

Bridge binding, service health, bridge info and monitor collection now have
explicit frontend clients. App.vue no longer embeds those endpoint paths, and
Properties.vue no longer embeds the monitor collection endpoint. Solver source
read also reuses solverClient.

The only remaining raw request in Properties.vue is Case load, which remains
inside the Case transition path and is intentionally owned by caseLoader's
injected transport. This keeps generation tokens, stale-response rejection and
warm-mesh side effects in one controller.

Verification: frontend unit suite 344 tests passed, typecheck and build passed,
and the live 0.9.5 browser showed Backend alive with no console errors.


## Increment 7: Tree Case model projections

TreeNav.vue now delegates pure Case summary rules to
frontend/src/lib/treeCaseModel.js: step/default counts, device counts,
solid-pyrolysis visibility, geometry source/group normalization, source-body
grouping and geometry summary labels. Vue still owns expansion state, selection,
menus and emits; the utility has no component lifecycle or side effects.

This is intentionally a model projection rather than a generic tree store. It
keeps Boundary/Physics/Source navigation behavior intact while making the
workflow-to-tree rules independently testable and easier to extend.

Verification: the frontend suite reached 347 passing tests, typecheck and build
passed, and the live v0.9.5 browser remained error-free.

## Increment 8: suppression RTI prediction boundary

The suppression RTI prediction endpoint now delegates its numerical integration to
backend/core/suppression_rti.py. The core function validates ordered samples,
computes the lumped-link temperature trace and returns activation metadata without
FastAPI or request-model dependencies. The route retains request translation and
maps domain validation failures to HTTP 422 responses.

This creates a small, independently testable boundary for the current RTI
prediction mode while keeping the endpoint contract stable. Surface-film
preparation and the larger suppression/run lifecycle remain in solver.py and are
still candidates for later extraction.

Verification: 25 targeted backend tests passed, backend compileall passed, and a
live POST to /solver/suppression/rti-predict returned HTTP 200 with activation
metadata after the backend restart. The frontend browser smoke check remained
v0.9.5 with no console errors.

## Increment 9: SourceEditor solver request boundary

SourceEditor.vue now depends on solverClient for boundary field discovery, source
catalog loading, source-file reads and source-file writes. The component still
owns editor state, field-tree selection, dirty/reload confirmation and sync
emits, while solverClient owns the Solver source endpoint vocabulary and the
write timeout policy.

This preserves the metadata-driven Boundary field tree and double-click source
inspection while removing another group of raw Solver URLs from a UI component.
Future source-format or transport changes can now be tested at the client edge
without mounting SourceEditor.

Verification: 348 frontend tests passed, typecheck passed, build passed with the
existing VTK chunk-size warning. The live browser remained on v0.9.5 with the
backend alive and no console errors.

## Increment 10: Properties Case and Initial request boundaries

Properties.vue no longer owns the Case reload or Initial Conditions defaults
endpoint paths. Case reloads use caseClient.load, while initial-condition
suggestions use initialClient.defaults. Properties continues to own the
Case-scoped workflow patch and cancellation/UI behavior; the small clients own
transport paths and timeout/query construction.

This removes the last direct request calls from the Properties panel. Its
remaining Axios import is only the cancellation predicate used by the existing
vision-label flow. The Initial Conditions controller is now transport-agnostic
and can be tested with a narrow client stub.

Verification: 349 frontend tests passed, typecheck passed, build passed with the
existing VTK chunk-size warning. No backend restart was required for this
frontend-only boundary change.

## Increment 11: Run pause control transformation

The `/solver/pause` route now delegates `controlDict.stopAt` replacement or
append behavior to `backend/core/solver_pause.py`. The route keeps path checks,
file persistence and response shaping; the core function owns only deterministic
text transformation and preserves later `stopAt` entries exactly as before.

This gives the Run pause control a focused unit-test boundary without changing
its `writeNow` or `nextWrite` API contract.

Verification: 28 targeted backend tests passed, backend compileall passed. The
backend will be restarted after this commit so the live import and health
identity can be checked before the browser smoke test.

## Increment 12: physical-model runtime log projection

The log parsing portion of `_physical_model_status` now lives in
`backend/core/physical_model_status.py` as `runtime_status_from_log`. It owns
only temperature, gas-mass, solid-loss, heat-release and validation projection;
Case file discovery, active/inert zone classification and warning composition
remain in the API module.

This reduces the physical-model status route's mixed I/O/parsing responsibility
while preserving its payload shape and latest-zone-window semantics.

Verification: 30 targeted backend tests passed, backend compileall passed. The
remaining physical-model status file readers and surface-film preparation are
still explicitly tracked as later extraction candidates.

## Increment 13: surface-film pure helper boundary

The surface-film path now delegates pure field rendering, mappedWall boundary
normalisation, directional patch parsing, checkMesh registry classification and
numeric log extraction to `backend/core/surface_film.py`. The API module retains
all Case file I/O, tutorial copying, mesh harness execution and readiness
composition.

This keeps surface-film preparation behavior intact while making the text and
log rules independently testable. The larger surface-film preparation workflow
remains deliberately in solver.py until its file and subprocess boundaries can
be split safely.

Verification: 34 targeted backend tests passed, backend compileall passed, and
no new worktree or branch was created.

## Increment 14: suppression rendering boundary

The sprinkler validation, direction normalisation, activation-mode resolution,
OpenFOAM vector formatting and `reactingCloud1Properties` rendering now live in
`backend/core/suppression_rendering.py`. The solver API imports these functions
as an explicit compatibility boundary; request validation and endpoint response
shaping remain in solver.py.

This separates suppression model semantics from Case I/O and Run orchestration,
while preserving RTI runtime, scheduled/live activation and surface-film output
contracts. The module accepts the validated suppression objects without importing
FastAPI request models.

Verification: 37 targeted backend tests passed and backend compileall passed.

## Increment 15: parallel restart validation boundary

The Run pipeline's parallel resume checks now use
`backend/core/solver_parallel.py`. It owns contiguous processor-index
validation and missing per-region restart-field projection; the API module
continues to discover Cases, launch reconstruction and compose HTTP/job errors.

The existing mismatch message and restart-field paths are preserved. Keeping
this logic outside the worker orchestration makes MPI resume behavior testable
without starting `mpirun` or OpenFOAM.

Verification: 39 targeted backend tests passed and backend compileall passed.

## Increment 16: surface-film orientation strategy boundary

Surface-film orientation groups and zone-source selection now live in
`backend/core/surface_film.py` alongside the existing rendering and log helpers.
The API module only consumes these rules while building the file-backed mesh
workflow.

This keeps `single_zone`, `axis_split_no_downward` and
`connected_carrier_zones` behavior explicit and independently testable,
including unknown-orientation validation.

Verification: 40 targeted backend tests passed and backend compileall passed.

## Increment 17: surface-film quality projections

AMI mapping quality and film-region checkMesh metrics now have pure log
projection functions in `backend/core/surface_film.py`. The API wrappers only
read the log file and delegate the existing payload rules, including advisory
low-determinant counts and registry-only fatal handling.

This completes the separation of the surface-film text/log policy from its
file-backed workflow orchestration for the current quality endpoints.

Verification: 41 targeted backend tests passed and backend compileall passed.

### Increment 18 — surface-film topology projection

The surface-film preflight route still owns command execution, log reading, and
topology interpretation. The core surface-film module now provides
surface_film_topology_from_log, a pure projection for triangle, edge, manifold,
self-intersection, and maximum-edge diagnostics. The API keeps file and
subprocess ownership and maps the projection into the existing success and HTTP
422 payloads. This makes topology rules testable without a case directory or
OpenFOAM binaries while preserving the current response shape.

### Increment 19 — physical-model readiness projection

The physical-model status route still owns Case file discovery and OpenFOAM
text parsing, but readiness policy and warning construction now live in the
pure physical_model_readiness projection. The API keeps the same nested
pyrolysis, conjugate_solids, and warnings payloads while the policy can be
tested without a Case directory. File snapshot parsing remains an explicit
follow-up risk.

### Increment 20 — surface-film readiness projection

The surface-film readiness endpoint still owns metadata reads, required-file
checks, mesh fingerprint calculation, and the FM qualification audit. The final
readiness payload and its missing/stale/qualification reason policy now live in
the pure surface_film_readiness_projection helper. This preserves the response
shape while leaving filesystem and subprocess ownership at the API boundary.

### Increment 21 — named frontend request boundaries

The App shell now supplies named domain clients to the Case session, navigation,
and Case loader controllers. Solver navigation/list calls use solverClient;
bridge execute/readback calls use workbenchClient; Case loading uses caseClient.
The controllers retain a small generic-api fallback for isolated embedders and
legacy tests. This removes endpoint strings from the normal App-to-controller
path while preserving the existing case-generation and save guards.

### Increment 22 — Case operations request boundaries

Case export, server archive, folder opening, and bridge editor lookup now use
caseClient and workbenchClient from the App composition layer. The operations
controller keeps a generic axios fallback for embedders, while the normal path
no longer owns those endpoint strings or timeout policies.

### Increment 23 — solver invocation policy

The background solver pipeline now delegates validation, serial, and parallel
OpenFOAM command construction to the pure solver_invocation helper in
core/solver_pipeline.py. The API still owns logging, filesystem preparation,
subprocess execution, reconstruction, and live-feedback control. Run-mode
command contracts are independently testable without starting OpenFOAM.

### Increment 24 — validation control policy

The temporary controlDict overrides used for a real one-step validation now
come from validation_control_entries in core/solver_pipeline.py. The API keeps
time selection, file backup/restore, and command execution; the exact validation
settings are independently testable and remain unchanged.

### Increment 25 — Properties geometry presentation model

Properties.vue now delegates geometry-source classification and related derived
view state to the pure geometryPresentationState utility. The component retains
reactive editing state, requests, and mutations, while OpenFOAM/CAD/OpenSCAD
source flags and imported/blockMesh projections are independently testable.

### Increment 26 — unified Run execution state

Run execution defaults and normalization now live in
utils/solverExecution.js. Workflow recovery, Properties.vue, and
RunExecutionPanel.vue consume the same normalizeRunExecution projection,
removing duplicated Local/Remote/HPC, CPU, precision, and GPU state defaults
while keeping the existing request payload and UI behavior.

### Increment 27 — TreeNav live telemetry projection

The compact Solver live chart in TreeNav.vue now consumes the pure
liveMonitorProjection model from treeCaseModel. TreeNav retains only reactive
selection, expansion, and rendering concerns; residual filtering, equation
colors, latest sample, and bounded progress are independently testable.

### Increment 28 — parallel Run stage command plans

Parallel decomposition and reconstruction command ordering now comes from pure
solver pipeline helpers. The API still owns processor discovery, resume
validation, region dictionary writes, hydrostatic-field checks, subprocess
execution, and job errors. The plan helpers make resume/region ordering
independently testable without a Case or MPI.

### Increment 29 — solver job metadata spec

Run versus prepare/validate log filenames and job kinds now come from the pure
solver_job_metadata spec. The API retains Case validation, job registration,
and worker startup while the route no longer owns duplicated lifecycle labels.

### Increment 30 - Properties presentation and managed draft seam

PropertyRow/Group/Notice/Actions provide one presentation contract without a
second Case store. ManagedBoxProperties edits the existing CaseConfiguration
draft via scoped editSetup; the canonical box serializer and existing Save/prepare
transactions remain authoritative. Mesh semantic routes are distinct. Physics
Properties consumes current server file refs, while custom/unadapted models retain
the native editor. Specialized scientific charts and advanced editors are retained.

ManagedBoundaryProperties shares the same draft for known box boundary roles,
thermal conditions and values; unsupported configurations keep the advanced/native
path. Configured boundary/model projections make an unmeshed saved Case navigable
without manufacturing file or runtime evidence. Property rows adapt to a narrow
sidebar, and source response ownership includes Case generation and exact revision.
