# Testing Workbench

For a new checkout, follow the [portable test setup](#critical-regression-tiers).
Use a separate Case directory for any native checks. The offline gallery,
first-visit and compiled viewer tests work without a solver or a linked account.

After the frontend build, run these from `frontend/` with Playwright Chromium installed.
Set `CHROME_PATH` only to use a different local browser.

```sh
npx playwright test tests/home-actions-ui.spec.js tests/production-mesh-reader.spec.js
npx playwright test tests/pool-fire-tutorial-ui.spec.js tests/tutorial-initialize-ui.spec.js
node tests/demo-gallery.mjs
```

## Project planning and draft transfers

After installing frontend and plugin dependencies and building the frontend,
run these from the repository root with the backend environment active.

```sh
OFW_ISOLATED_TEST=1 OFW_TEST_PYTHON=python node plugins/openfoam-workbench/tests/project-brief-live.mjs
OFW_ISOLATED_TEST=1 OFW_TEST_PYTHON=python node plugins/openfoam-workbench/tests/project-plan-live.mjs
```

Both use temporary loopback services and a disposable plugin home. The
browser annotation gesture is simulated. Each test uses a real MCP transport
with the local backend. The second test creates temporary working copies,
reviews changes, verifies a confirmed version across tabs, and checks that
a newer version prevents creation from the stale tab. Neither needs a
personal profile or an OpenFOAM host. Verify the native desktop gesture,
pairing and execution host separately. See the
[trial host guide](engineering/PROJECT_TRIAL_HOST.md) for optional runs.

## Connector and package checks

For a production workspace or viewer update, build in `frontend/` with
`npm run build`, then run
the production mesh reader test above.
This checks the built VTK XML chunk against one VTP triangle. It skips
when the build manifest is absent. Check the actual mesh and both patch
labels on the acceptance site too.


`python scripts/regression_gates.py fast` includes the version contract, plugin
archive tests, teaching channel and session tests. The core gate also opens the
offline demo gallery in a separate headless browser.

For a patch release run `python scripts/package_codex_plugin.py --bump-patch`
once, then inspect the manifest, lockfile and guide diffs. It checks the current
versions before writing. After testing, `python scripts/package_codex_plugin.py`
creates a new archive under `data/exports`. Use `--output` with a second unused
path to compare hashes. Git tracks the source paths for the server and skills.
Stage new source files before packaging and use a clean checkout for delivery.

## Offline demo gallery

With the project's frontend dependencies and Playwright Chromium installed,
run `node frontend/tests/demo-gallery.mjs` from the checkout. To verify a
portable export, run `python3 scripts/package_demos.py /tmp/wb-demos.html`
with an unused output path, then `node frontend/tests/demo-gallery.mjs /tmp/wb-demos.html`.
The check denies network access and uses a fresh browser. The separate
tutorial browser regression verifies the link from Templates. Run
`python -B scripts/rotor37/test_demo.py` without ROTOR37_RUN for the
isolated CAD stop test. The tests do not attest to a desktop session.

## OpenCFD compatibility inspection checks

Runtime solver discovery is covered by `tests.test_runtime_solver_catalog` in
the portable backend tier and `runtime-solver-palette-ui.spec.js` in the core
inventory. The latter mounts actual Project/Environment components with
synthetic HTTP fixtures; it is not native installation validation. Real
five-version metadata and saved-binding API observations are documented in
`engineering/RUNTIME_SOLVER_PALETTE_01111.md`; they run no solver or mesh utility.

Portable backend tests: tests.test_openfoam_compatibility (included in fast/backend).
They test the five supported June version labels, literal SST aliases, regional paths, read-only input
preservation, provenance, scope and runtime subprocess identities/timeouts. Mocked
runtime results do not establish installed-engine support. Core UI includes the
Project environment/package binding and regional-numerics interactions; focused Windows command:
`node node_modules/@playwright/test/cli.js test tests/project-environment-ui.spec.js tests/tree-hierarchy.spec.js`.
Set CHROME_PATH to a local browser when needed. Linux full gates and the native
fixture matrix remain integration requirements; legacy source-edit fcntl/SQLite
cleanup tests do not run portably on Windows.

Project binding backend coverage is tests.test_project_environment (included in
fast/backend). It covers native-input preservation, document/Case revisions, busy
Cases, runtime changes, RC acceptance, package requirements, FM retirement and
pinned reference integrity. The real five-runtime receipt is documented in
engineering/PROJECT_ENVIRONMENT_PACKS_20261102.md; that one-step RANS subset is
startup evidence, not qualification of every physical model or convergence.
Use a short artifact path for Linux core gates (for example an owned directory
under a writable temporary directory): the runner makes its tmp/ the browser TMPDIR,
and Chromium's native-focus process requires a Unix socket path below108 bytes.

## Critical regression tiers

Native startup portable coverage is tests.test_native_startup plus the scoped
Codex bridge test in fast. Core includes two isolated UI workflows for exact
preview/limit changes, independent task recovery/cancellation and a lost launch
response. Real native tests are opt-in, copied outside the user Case catalog;
see the runtime limits in the relevant adapter documentation.

The portable gates run without OpenFOAM, FreeCAD, GPU libraries, credentials or a running application. Use Node>=22 for frontend, Node>=20 for plugin, Python>=3.11 and a clean checkout. Frontend/plugin installs use their existing lockfiles; no dependency upgrades are required.

```sh
python -m venv /tmp/prepfoam-tests
. /tmp/prepfoam-tests/bin/activate
python -m pip install -r backend/requirements-ci.txt
npm ci --prefix frontend
npm ci --prefix plugins/openfoam-workbench
cd frontend
npx playwright install --with-deps chromium
cd ..
python scripts/regression_gates.py fast --artifacts /tmp/prepfoam-fast
python scripts/regression_gates.py core --artifacts /tmp/prepfoam-core
```

Fast runs normal frontend units, typecheck/build, explicit backend schema/selected-advice/save/native-conflict/path-safety/persistent-job fixtures, and plugin transport tests. The backend list is in scripts/regression_gates.py; use `backend` for that subset or `--list` to inspect a tier without running it. Job registry tests simulate processes with disposable shell sleepers, never mesh/solve.

Keep the gate artifact path short, for example `/tmp/ofw-core`. The runner uses
its `tmp/` child for Chromium profiles and sockets; deeply nested artifact paths
can exceed the Unix socket length limit in the independent native-focus browser.
Copy completed artifacts to the persistent evidence directory afterward.

Core uses `npm --prefix frontend run test:ui:core` and playwright.core.config.js. tests/coreCases.js is the exact test inventory: guarded Save/conflicts, Case switches/stale callbacks, edits during Save, reviewed draft recovery, saved-input Check, persisted-task reconnect and synchronous external annotations/exact retries. Native-catalog regressions use rich server Case-load observations followed by partial binding summaries; they verify exact Tree/Properties types, draft retention and invalidation across Case/revision changes. Same-Case parent evidence polls must retain the completed Check report and persisted task without reattachment; actual A→B→A transitions must reject older Check and solver responses. It also keeps prior physical inlet chart coverage. Tests start independent Vite servers with env files/proxies disabled and intercept API calls with synthetic in-memory Cases; there is no application backend or bound browser. Default Chromium comes from Playwright, with optional CHROME_PATH for a local browser installation. No server-specific browser path or Basic-auth secrets are needed. Add critical scenarios to the inventory when changing these contracts; its unit test catches missing/renamed entries.

The GitHub Actions workflow runs the same fast/core commands on Ubuntu with read-only repository permissions and uploads logs/durations/screenshots. This is the configured gate; a local pass does not claim a hosted workflow run. Artifacts, temporary files and the jobs database go to the supplied directory outside source (a new system temporary directory by default).

Core also includes four Studio scenarios: source dimensions followed by exact
body transforms/undo/redo/Apply, failed-source local recovery, stale-draft export
without overwrite, and recovery from another tab without repeated blocking.
The dedicated geometry-studio-session-ui suite has14 cases. These use synthetic
API responses; actual build123d tests and the three disposable CAD/API/UI tutorial
acceptances are separate evidence.

Environment/native integration is opt-in. The existing `npm --prefix frontend run test:ui` measurement entry is preserved and also named `test:ui:measurement`; it requires an explicitly started disposable environment and its staged benchmark fixture, so it is excluded from core/CI. Existing `*-live.spec.js` and plugin `*-live.mjs` integrations require their documented Case identity/profile/runtime prerequisites. Native preparation/mesh/solver, FreeCAD, rendering and GPU suites also stay outside ordinary CI. Inspect each suite and use only disposable synthetic fixtures; never point these commands at a real user Case or the bound Workbench page. `python scripts/regression_gates.py environment` only prints guidance and launches nothing.

Phase-1 SST step coverage is `tests/test_rans_step.py` (strict geometry/model inputs, exact native fields/patches, settings-only creation, preview/apply replay, validation race/no partial writes, external edit/revision protection, literal adoption and owned obsolete fields). The portable fast backend inventory includes it. `frontend/tests/rans-step.test.js` covers canonical staging and file-pending semantics. Five actual-App SST cases in the core inventory include fresh teaching creation/load, all supported tree nodes and exact inlet/outlet, height/count/viscosity edits, saved Check action navigation and native review/reload. They also cover saved mesh retention after velocity/output Save, geometry/count invalidation, delayed same-Case readback navigation, saved-only Check/conflict/draft retention and A→B→A rejection of an obsolete native preview. Native unit/API assertions verify parsed semantics rather than compressed dictionary lines; strict boolean/fractional/finite/unit rejections preserve Case files. Existing FM, variable inlet, native conflict, annotation and persistent-task coverage stays in fast/core.

The optional phase-1 maintainer smoke uses a new disposable task fixture, explicit stock-v2206 bashrc, serial 2544-cell mesh, strict checkMesh, 50 simpleFoam iterations and a 120s/process deadline with process-group cleanup. Native syntax, mesh, startup and quantitative validation are separate claims. R1 also exercises the actual generate_blockmesh API and persistent plugin_mesh_job runner, checking all11 compiled inputs unchanged and all6 blocks/8 source patch types preserved. Its exact script, process exits, input/field hashes, field/monitor audit and logs are in the task result; no real Case is a test fixture.

R2 mesh-entrance coverage adds actual-App creation → native preparation → mesh preflight/confirmation → persistent owned job → counts, cancellation, reload without duplicate dispatch, saved velocity/output mesh retention and explicit regeneration after changed geometry/reprepare. It also exercises preparation conflict/preflight failure, unsaved draft preservation, lost response, failed job, stale A→B→A status/preview callbacks a completion revision readback retaining a newer inlet draft, uncertain cached requests, and exact configured-boundary external reference/file inspection by mouse and keyboard. The mock uses the existing execute/request/operations/jobs protocol; browser evidence is synthetic, not a native or live acceptance claim. Native generator/runner evidence can be retained only when their exact source hashes remain unchanged.

Managed SST saved-state coverage uses actual staged-file receipts in portable transaction tests: canonical publication, exact input retention, read-only Check, unproven polyMesh, recipe/mesh/receipt edits, canonical-write compensation, staging conflicts and failed native/receipt rejection. Environment acceptance must additionally create a new disposable Case through the API and actual owned runner, observe matching saved Case/configuration/loader/Check counts and eight patches, Save U/control values, Save height/counts, refuse stale preflight, reprepare and explicitly regenerate. A failed owned task must keep pending/absent evidence and preserve compiled input hashes. Last installed metadata is historical after external edits; Saved API reads and Check revalidate it without input writes; explicit Load exposes the same status. Retain solver smoke only when exact generator, native preparation and declared physics sources remain unchanged.

Owned mesh receipt coverage also uses the real persistent registry to distinguish running, successful, cancellation-requested and failed outcomes. The worker stamps its job identity into the installed receipt; a separate actual owned job proves the final saved Case/configuration/Check/Load readback. Staging-only receipt validation during publication does not grant read-side freshness before successful job completion.

Simulation Plan coverage checks independent narrative revisions/atomic saves,
HTML escaping/path scope, snapshot preservation and inputs-only clone ownership.
Core retains real-App module links, local plan recovery, conflict rejection and
obsolete Case reads; document editing must not write physical inputs or dispatch
mesh/solver operations. New-template plan/layout metadata and portable packaging
are checked independently of upstream native tutorial bytes.
## Real-surface document rendering

`frontend/tests/document-figures.test.js` checks orthographic fitting and actual
triangle anchors. `tests.test_project_diagrams` covers bounded PNG assets,
projection/source conflicts, standalone SVG/draw.io and frozen image references.
The dedicated browser fixture renders both Three.js and vtk.js without changing
the original viewer state:

```
cd frontend
CHROME_PATH=/path/to/chrome npx playwright test tests/document-figures-ui.spec.js tests/tree-hierarchy.spec.js --config playwright.config.js --reporter=line
```

The test browser needs WebGL; a browser import failure or unavailable engine is not
a passed image test. Real CPU/DTC sources are additionally exercised in independent
documentation fixtures; this does not qualify mesh quality or physical results.

The reusable maintainer entry is `npm --prefix frontend run diagrams:render --
--case-path /explicit/saved/Case --api http://127.0.0.1:8017/ --output /private/evidence`.
It captures without saving by default; `--apply` uses the normal revision-checked
documentation endpoint. A JSON `--manifest` accepts explicit objects with
`case_path`, optional `source` (geometry/mesh), `plane` (xy/xz/yz), and an optional
geometry-only `clip` presentation override. Current captures and human reviews are
retained by default. The command never selects all Cases implicitly. Missing
surfaces remain waiting; it does not invoke CAD creation, blockMesh or a solver.
The shared policy and prompt are in `harness/common/project_diagrams.json`, exposed
on new/imported/existing Case Harness documentation. Test an arbitrary new Case
name against an isolated API, inspect both images in its generated HTML, and
compare native input hashes. Demo acceptance is separate from physical validation.
