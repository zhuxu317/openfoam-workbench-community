# Harness generalization

## Baseline and scope

Work started on 2026-09-15 in `feat/geometry-inspection-layer`, HEAD `6a1e1c1`,
with the existing uncommitted geometry/demo changes preserved. The separate
`feat/deployment-hardening` worktree is not merged or modified. This is a working
tree checkpoint, not a clean release or commit. Initial patch/status and selected
source hashes are retained locally in `/tmp/ofw-generalization-baseline-IDh9Ce`.
No credentials, Case inputs/results or binary reference data were copied.

Baseline: 53 targeted backend tests and 118 frontend unit tests passed. No CFD,
installed-tutorial audit or production service restart is part of this work.

## Implementation order

1. [x] Record the working-tree boundary and baseline tests.
2. [x] Validate Harness discovery, pin Case selections, expose loading diagnostics.
3. [x] Scope engineering guidance and move UI device presets into reviewed data.
4. [x] Share presence-based input resolution/provenance for generated and annotated
   devices without erasing intentional entry defaults; do not replace all Scene models.
5. [x] Extract bounded shared services and exercise rack/data-center/urban contracts.

The implementation retains a modular monolith. Documents do not grant execution
permissions, add arbitrary functions or relax safety checks. Version adapters,
units, geometry validation, process ownership and quality gates remain code.

## Delivery boundary

- `core/harness_schema.py` defines the structural data boundary;
  `core/harness_context.py` discovers, validates and pins definitions, compiles
  stages and applies bounded, data-defined refinement recipes.
- `api/openscad.py`, `api/chat.py`, `api/vision.py` and the existing
  `core/boundary_labeling.py` use the selected Case snapshot. Public generation
  prompts no longer require room-scale extents, arbitrary universal micro-gaps,
  rack flue dimensions or wall thicknesses. OpenSCAD sandbox and module identity
  constraints remain in application code.
- `core/device_presets.py` loads the three existing array presets from
  `harness/common/sprinkler_presets.json`. `Properties.vue` loads that endpoint
  and uses `utils/sprinklerPresets.js`; it no longer encodes paper-specific
  conditional values. The new presets preserve numbers but are truthfully
  illustrative because the full configurations lack independently verified
  source support. Existing saved devices are not rewritten.
- `core/scene_parameters.py` shares presence-based precedence and field-origin
  accounting between generated sprinkler/ignitor and annotation sprinkler
  paths. It deliberately retains entry-specific defaults and validation.
- `harness/README.md` documents contributions, pin/upgrade behavior, scope,
  tests and the separation of data from execution permissions.

New files: the three core modules above, `harness/README.md`, common preset
JSON, data-center and urban workflow JSON, `scripts/check_harnesses.py`, this
report, `frontend/src/utils/sprinklerPresets.js`, two frontend tests
(`sprinkler-presets.test.js`, `harness-ui.spec.js`) and two backend tests
(`test_harness_versions.py`, `test_harness_generalization.py`). Existing files
edited additionally include rack workflow/README, product context and the
three required project records. No change in this turn to the Action Catalog,
worker permissions, solver physical writers or existing Case files.

## Validation

| Check | Result |
| --- | --- |
| Relevant baseline before edits | 53 backend / 118 frontend passed |
| Targeted backend after edits | 76 passed |
| Full backend discovery | 525 total: 450 passed, 62 skipped, 12 errors, 1 failure |
| Frontend unit | 121 passed |
| Real Properties browser tests with mocked HTTP and a test-owned Vite | 2 passed; desktop/390px screenshots inspected, no page errors |
| Vue typecheck | Passed |
| Vite build to temporary directory | Passed; existing large-chunk warning remains |
| Action Catalog `--check` | Passed; no regeneration |
| `scripts/check_harnesses.py` | Three workflow packs, three presets, no diagnostics |
| `git diff --check` | Passed |

The full-suite residuals match the preexisting reference-data problem documented
in JOURNAL iter 361: two `test_airflow` errors, seven `test_benchmark_seed_import`
errors, three `test_fds_sources` errors, plus the eight-seed inventory assertion.
The required FDS/reference/seed data under gitignored `database/` is absent.
No failure was skipped, reclassified or supplied with invented inputs here.
This working tree is not a fully green release. The deployment worktree's
different test environment/isolation changes were not copied into this branch.

Test development caught and fixed an exact floating-point assertion and a real
Vue-proxy/`structuredClone` incompatibility in the new array helper. The latter
now uses the validated JSON transport representation and has reactive-object
unit coverage plus the actual Properties browser test.

Reproduce from the repository root (use a test-owned job DB path):

```bash
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_JOB_DB=/tmp/ofw-harness-test-jobs.sqlite micromamba run -n visioncfd python -m unittest tests.test_harness_generalization tests.test_harness_versions tests.test_harness_context tests.test_scene_defaults_characterization tests.test_boundary_labeling tests.test_action_contract -v
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_RUN_OPENFOAM_INTEGRATION=0 PREPFOAM_RUN_INSTALLED_TUTORIAL_TESTS=0 PREPFOAM_RUN_FREECAD_INTEGRATION=0 PREPFOAM_JOB_DB=/tmp/ofw-harness-test-jobs.sqlite micromamba run -n visioncfd python -m unittest discover -s tests -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/check_harnesses.py
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/export_action_catalog.py --check
git diff --check
```

From `frontend/`:

```bash
npm run test:unit
npm run typecheck
npm run build -- --outDir /tmp/ofw-harness-build
npx --no-install playwright test tests/harness-ui.spec.js --output=/tmp/ofw-harness-browser --reporter=line
```

Actual logs/builds/status snapshots are in the temporary baseline directory
listed above. Browser screenshots are in `/tmp/ofw-harness-ui-bqZXvc`. Tests
started and closed only their own local services; no existing dev server or
CFD process was restarted. No dependency installation, commit, push, environment
edit or template access was performed.

## Remaining work

This is a bounded first implementation, not completion of every architectural
recommendation from the review. In particular:

1. Generated-scene parsing still silently drops some invalid objects; current
   characterization remains unchanged. Design a diagnostic/apply contract
   before changing partial-success behavior across UI, API and Dispatcher.
2. Properties, Action models and generated Scene models still have intentional
   separate defaults. Probes and initial regions do not yet share the new
   provenance helper. Per-field origins describe precedence, not a full record
   of later normalizations. No Canonical Scene/Runtime Registry was introduced.
3. Selection hashes detect stale definitions but are not cross-process locks,
   signed policies, transactional upgrades or automatic requalification of old
   mesh/results. Review their freshness after an explicit upgrade.
4. Co-Pilot stage routing still follows the selected UI node; the large product
   context is still injected. Task-aware routing, bounded context retrieval and
   cross-case evidence promotion need separate contracts and tests.
5. Solver/mesher region adapters and the legacy `Fuel_` / `Visual_` naming
   contract remain code. No broad extraction of solver.py or Properties.vue,
   no arbitrary plugin loader and no automatic self-modifying memory system.

Next smallest steps: resolve reference-test portability from the separate
deployment branch; define explicit Scene rejection/partial-apply semantics;
then extract one meshing adapter behind existing regression tests. Domain
contributions can already use versioned JSON and the read-only validator.
