# Codex Daily Workflow - v0.3 Preview

## User Need and Scope

An engineer must be able to identify the viewed Case, the plugin's actual target,
the preparation stage and the next useful action without interpreting a solver
name as readiness. This release adds a permanent Check Case entry and short setup
choices. It does not introduce new physics, general plugin executors or automatic
repair.

## Supported Environment

| Component | Verified boundary |
| --- | --- |
| Server | Linux, Python 3.11 backend; existing runtime/visualization environment split |
| Web | Actual Chromium, full application at 1440/960/680/390 px, isolated backend |
| Plugin | Node >=20, actual Linux Codex MCP discovery and stdio/HTTP roundtrip |
| SSH/setup/jobs | Existing v0.2 Linux acceptance retained; deterministic tests continue |
| Mac/Windows client | Portable source/bundle; actual desktop/ACL/SSH acceptance still pending |
| Compute | Static check requires no installed CFD runtime. Plugin mesh executor remains bounded stock-v2206 blockMesh only |
| Fire profiles | FM v2306 remains the fire baseline; static disk inspection does not certify either fork's physical validity |
| AI | Local Codex CLI only; other provider requests rejected, no silent fallback |

The installer does not install OpenFOAM, ParaView, FreeCAD or Blender. Unknown
paths and unknown physical parameters remain unknown. Backend health, configured
tools, input readiness and runtime evidence are separate states.

## Data Ownership and Contract

- Server-owned Case identity is workspace + case_id + revision; names are display
  values. Writes retain expected_revision/request_id. A browser tab never changes
  an outstanding plugin target. Same-name Cases are distinguished by ID.
- Existing `saved_case_status`/setup guide supplies preparation stage and next
  entry. The header adds display of saved drafts, mesh synchronization and report
  freshness, not an independent percentage-based readiness model.
- Recent explicit plugin requests show target identity; an unmatched target warns
  even in the same workspace. View sessions carry Case/tab/time and expire. No
  session means View unavailable; no screenshot or selection is fabricated.
- `workbench_check_case(case_id)` and browser Check Case authorize the same
  bounded `build_case_inspection` path, reusing `build_case_check` rules. Web chat
  `/check` retains its additional Codex explanation; the deterministic panel is
  usable without it. Plugin installation does not register a native `/check`.
- Reports contain schema_version, case_id, input/evidence revisions, checked_at,
  stage, scope, findings (ID/severity/status/observed/basis/impact/action/evidence),
  boundary inventory, separate dictionary/final-mesh bounds and not_checked.
- `current` means unchanged inspected evidence, not passed. Overall results are
  blocked, needs_preparation, needs_review or static_checks_clear. None is a
  runtime certificate: qualified_to_run remains false.
- Mesh existence, saved intent and validation records are independent. A matching
  existing validation size/mtime fingerprint is labelled recorded_inputs_current;
  it covers disk OpenFOAM inputs, not CAD intent or full mesh lineage. Scene
  mismatch/pending flags cannot be overridden by that record.
- Geometry semantic role, mesh patch type and field BC entries are shown
  separately. Exact-name lookup is not proven geometric lineage. Recorded source
  fields/user/example values remain declarations, not independently verified data.

No new solver defaults or Case migration is performed. Reports/connection state
live in the existing plugin SQLite registry outside the inspected Case. Browser
drafts, camera and selection remain view-session state. The [flow diagram](../architecture/flows/codex-bridge.dot)
and its [file mapping](../architecture/README.md) identify implemented boundaries.

## Failure, Preview and Recovery

Inspection is saved-input-only, with no model, checkMesh, solver, repair or preview
generation. Merely viewing an unmeshed blockMesh Case no longer launches a mesh
job. Missing preview cache returns preview_required; explicit Validate/Preview and
Generate Mesh commands remain separate compute operations.

Unsafe symlinks/non-regular input and unauthorized workspaces are rejected. A
changed input/evidence snapshot returns 409 inspection_inputs_changed, not a mixed
version report. Malformed saved metadata returns 422; budget overruns return 413.
Bounds: 6,000 entries, 4 MB ordinary inputs, 64 MB ASCII points, 256 KB log tail,
96 MB selected inputs and 256 KB report. Oversized/binary points and macros are
not_checked/unsupported rather than guessed. Errors are structured not_checked.

Logs carry source hash, timestamp and missing/stale/unverified applicability.
"Mesh OK" text or positive boundary face count alone never qualifies a mesh.
Scene bounds and blockMeshDict bounds can disagree without proving final mesh
coordinates wrong. Empty UI arrays do not prove absent disk cloud/film physics.

Check results can open a relevant settings node or allowlisted file. These are
view actions, not Apply/Repair. A check has nothing to undo. Existing execution
preview, revision conflict handling, request replay protection and named-job
cancellation remain unchanged. Only set_controldict and bounded generate_blockmesh
are executable by this plugin; other actions remain unsupported.

## Mac First Use and Updates

### Dimension and Object References (2026-09-20)

In the isolated review UI, the header's single assistant-mode button shows the
current mode (`Co-Pilot` or `Codex`) and switches to the other one when clicked.
Codex mode
persists as a browser preference and collapses the embedded chat by default; the
right rail restores either the reference dock or Co-Pilot. Existing chat drafts
remain intact. Mode selection is not connection authorization.

- Single-click a dimension label to highlight both label and annotation in amber.
  No Case setting, camera, solver or message changes. Selecting does not rebuild
  the Three.js annotation, so it does not break the subsequent double-click.
- Double-click (or press Enter on the label) to reference in the current mode.
  Right-click chooses Reference in Co-Pilot or Reference in Codex explicitly.
- Geometry Tree body/face/patch menus, Geometry selections/measurements and Mesh
  patch/surface menus expose the same targets. IDs and selection scope are retained;
  a mesh sample point is not presented as a permanent CAD face identity.
- Co-Pilot appends context to the existing unsent draft. Codex opens a narrow dock
  with remove/copy controls and actual connection/publication state. Neither path
  executes a geometry edit or sends a chat message automatically.
- With an authorized workspace client and this tab visible, references are shared
  through the existing `workbench_get_viewport(case_id, view_id)` tool. Use both
  displayed IDs; do not choose another tab or rely only on the Case name. Without
  authorization, copy the reference text instead. No native Codex chat injection
  or new plugin executable Action is implemented.

`interactionReferences.js` owns this view-context shape: schema version, Case
path/name/known server ID, input revision, capture time, source, semantic ID, kind,
label, value, explicit unit and details. Zero is preserved; unknown stays null.
Only a same-Case binding supplies the revision. Browser drafts are labelled and
stale references are not silently re-stamped with a newer saved revision. Selected
references are tab-local, capped at 16, and cleared on Case change; the user can
remove and re-reference them. This is not a persisted Case manifest.

Reference-only publication captures no screenshot. Existing explicit live-image
sharing is independent. The server retains existing workspace authorization,
Case checks, 64 KB view metadata bound and 20-second view expiry. Clearing the
last reference with image sharing off calls owner-only `DELETE /views/{view_id}`;
switch/race guards reject stale captures. Closed/hidden browser views expire;
reconnect/revoke failures are visible, not reported as successful chat delivery.
No geometry, physics, mesh or executor permission changes are implied.

Validation uses synthetic OpenSCAD and native Three geometry, real VTK labels and
the isolated `pool_fire_roof_practice_dev`. The latter is a previously prepared
22,500-cell mesh; these tests do not regenerate it or run a solver/model. Existing
viewer cache requests are allowed only on that disposable Case or mocked. Browser
coverage includes click-highlight without send, double/right references, Escape/
outside close, Tree/mesh selection identity, draft preservation, persistent Codex
mode, 820px layout, stale async captures, unauthorized/revoked publication and
owner-only withdrawal. Mac Codex desktop/physical trackpad acceptance is pending.

```sh
# Run against the isolated development UI, not production.
cd frontend
PREPFOAM_UI_URL=http://127.0.0.1:5177 \
PREPFOAM_PRACTICE_CASE="$PWD/../data/cases/pool_fire_roof_practice_dev" \
npx playwright test tests/interaction-references-ui.spec.js \
  tests/pool-fire-practice-live.spec.js tests/codex-connection-ui.spec.js \
  tests/case-readiness-ui.spec.js tests/mesh-labels.spec.js --reporter=line
```

This increment changes the Workbench server/UI only and reuses the current MCP
viewport tool. Existing ZIPs have not been rebuilt or replaced. Review/deploy the
server/UI separately; refreshing :5177 loads these changes without a plugin
reinstall. It is not deployed to the production Workbench.

### Plugin Installation

1. Extract the v0.3 preview ZIP into a new persistent directory. Install from that
   explicit marketplace using the commands in the [plugin README](../../plugins/openfoam-workbench/README.md).
   Keep Node >=20 and existing SSH authentication available.
2. Start a new Codex conversation: "Open Workbench; guide me through setup with
   short choices. Do not run a solver." Choose remote Linux, supply an SSH alias
   and existing installation path. Unknown optional tools can be configured later.
3. The wizard uses actual MCP forms only if the client advertises support;
   otherwise it returns short numbered questions. Inspection precedes any install.
4. Open the returned tunnel URL and approve the matching code in Connections
   once. No connection JSON, per-Case sharing or manual repeating tunnel command.
5. List/select an explicit Case, then ask "Check this Case." Compare Case ID,
   revision and findings with the web Check Case panel. No model is called by the
   tool itself; current Codex explains results in the conversation language.
6. To configure optional tools later, ask to inspect Workbench config, then approve
   a revision-guarded path change. This is a typed tool, not a promised slash command.
   Configuration changes report any manual restart requirement; they do not restart
   production services or install toolchains automatically.

v0.2 client configuration outside the plugin cache and the server registry are
retained. Remove/reinstall the plugin from the new extracted marketplace; update
the server deliberately in a maintenance window. Existing installation setup is
reuse, not an in-place updater. An old server does not acquire static inspection
by updating only the client. Do not replace user Cases, `.env` or machine config.
v0.1 hourly connection files remain unused, not deleted; authorize the workspace
once. Nothing from this development task is auto-deployed or pushed.

## Evidence and Reproduction

Tests are in tests/test_case_inspection.py, test_codex_bridge.py,
test_plugin_setup_config.py, test_llm_providers.py, test_geometry_source_routing.py;
frontend/tests/case-readiness*, codex-connection-ui.spec.js, boundary-labels.test.js
and plugin tests. The synthetic rack regression reproduces scene/background
conflict, existing pending mesh, outside sprinklers, absent inlet/parent mapping,
mesher application, empty solvers and missing Harness regions without copying or
modifying the user's FM_rack_Boxes_demo.

```sh
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_geometry_source_routing tests.test_case_inspection \
  tests.test_llm_providers tests.test_plugin_setup_config \
  tests.test_codex_bridge tests.test_case_check -v
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd \
  python -m unittest discover -s tests -p 'test_*.py' -v
cd frontend
npm run test:unit
npm run typecheck
npx playwright test tests/case-readiness-ui.spec.js tests/codex-connection-ui.spec.js
cd ../plugins/openfoam-workbench
npm run build
npm test
OFW_TEST_CODEX_HOST=1 node tests/codex-host-smoke.mjs
# Only target explicitly isolated test services; this creates a test Case/grant.
OFW_ISOLATED_TEST=1 OFW_BACKEND_URL=http://127.0.0.1:8017 \
  OFW_UI_URL=http://127.0.0.1:5177 node tests/daily-workflow-live.mjs
cd ../..
python scripts/export_action_catalog.py --check
python scripts/package_codex_plugin.py
git diff --check
```

Recorded 2026-09-19: related backend 69 pass; frontend 133 pass plus typecheck;
plugin 15 pass; six real-browser component tests pass. Full backend discovery:
602 run, 524 pass, 63 skip, 14 errors, one failure. All errors/failure require
gitignored database or historical benchmark_runs inputs absent from the isolated
copy: test_airflow (2), test_fds_sources (3), test_benchmark_seed_import (7 errors,
1 failure), test_benchmark_completion_builders (2). No data was fabricated or
tests skipped to hide this. Full-suite green is not claimed.

The full-App live runner starts with a fresh plugin client directory, authorizes
through the real Connections dialog, creates/loads its own mesh-only Case, obtains
a deterministic report through MCP and sees the same report in the web panel.
It verifies file hashes/mtimes/revision unchanged by inspection and rejects any
implicit model or mesh/solver request. It checks identity, responsive controls,
sidebar restoration and draft/target boundaries. Separate component tests cover
missing Case, same-name/different-ID late responses, stale drafts, failed checks,
connections and multiple views. Backend tests include current static-clear and
blocked prepared fixtures; these are synthetic assertions, not CFD results.

Before/after screenshots, an example JSON report and test summaries accompany the
isolated delivery under data/exports/codex-daily-workflow-evidence/. They are runtime
evidence, not canonical fixtures. The v0.3 ZIP is source-built beside that directory;
old v0.1/v0.2 archives remain untouched in the original workspace.

The real Linux SSH mutation/job path was rerun with v0.3: browser approval,
endTime=3 applied and visible, detached/reconnected blockMesh, strict checkMesh
(64 cells, 125 points, 240 faces, 144 internal faces), owned cancellation and
revocation passed. No CFD solver ran. Actual Codex 0.154.0 discovers all 18 tools
in a temporary CODEX_HOME without modifying the user's installation.

## Remaining Acceptance

- No independent engineer or physical macOS/Windows client has completed v0.3
  acceptance yet. Repeat setup, check, explicit preview/apply and named-job query
  on a disposable Case, then revoke. Linux tests are not device signoff.
- Restoring external reference datasets or isolating those historical tests is a
  separate task. Do not weaken checks to claim a clean full discovery.
- Binary/large mesh bounds, full coupling validation, CAD-to-mesh lineage and
  general writable Case transactions remain outside this static inspector.
- A future real checkMesh tool must be an explicit bounded job with its own
  identity/log provenance; it must not become a hidden default-check side effect.
- Trusted local-account/SSH exposure only; this plugin is not public multi-tenant
  authentication. Do not publish private reports, interior geometry or credentials.
