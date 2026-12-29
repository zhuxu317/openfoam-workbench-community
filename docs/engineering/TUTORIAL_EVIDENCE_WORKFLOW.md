# Tutorial Evidence Configuration Workflow

## Goal and Boundary

Active development goal, started 2026-09-22 in `feat/codex-daily-workflow`.
The worktree contains inherited changes, including the geometry rendering repair;
HEAD alone does not identify the implementation. No commit, publication,
production deployment or full FM calculation is authorized by this goal.

Intent -> compatible solver/profile -> tutorial evidence -> applicable Harness
rules -> explicit parameters -> deterministic native preview -> revision-checked
apply -> persisted readback and validation. Saving a draft, generating native
files, passing static checks and passing runtime validation are separate states.

Preserve the existing Ren2017 Cases and their unresolved parameters. All mutation
and integration demonstrations use independent test Cases. Do not infer constant
density from low speed, or high-speed compressible flow from combustion alone.

## Existing Ownership

| Concern | Existing implementation to reuse |
| --- | --- |
| Solver profiles and machine paths | `backend/core/solvers.py`, `core/config.py` |
| Editable Harness schema, selection and pinning | `core/harness_schema.py`, `core/harness_context.py`, `harness/` |
| Tutorial import and authorization | `backend/api/case.py`, `core/blockmesh_import.py` |
| Provenance-bearing engineering draft | `core/case_configuration.py` |
| Revision, mutation lock, operation journal | `core/case_access.py`, `core/plugin_workspace.py` |
| Action definitions and capability metadata | `core/actions.py` |
| Deterministic inspection | `core/case_check.py`, `core/case_inspection.py` |
| Shared UI/MCP transport and display acknowledgements | `api/codex_bridge.py`, `core/interaction_sessions.py` |
| Native dictionary writers | `api/solver.py`, existing bounded setup scripts |

The existing dictionary formatter and Properties extractors are not general
OpenFOAM parsers. New static evidence extraction must expose unresolved includes,
macros and dynamic code; it must never execute function entries to inspect a file.
No second Action Catalog, arbitrary worker loading or new authorization system.

## Implementation Checkpoints

1. [x] Inspect current schema, Harness, profiles and installed representative
   tutorials. Baseline: 47 targeted backend tests pass; dev8017/5177 healthy.
2. [x] Index all tutorials under configured installation/tutorial roots. Record
   bounded source evidence, content hashes, dependencies, unresolved syntax and
   separate runtime evidence. Incremental refresh and review invalidation.
3. [x] Add the data-only composition foundation for base/physics/version/scenario
   rules, explicit conditions, provenance, evidence status and conflict reporting.
   Per-adapter physical constraints and Case-local selection persistence remain
   part of checkpoints 4-6, not complete at this foundation checkpoint.
4. [ ] Clarify missing intent and match actual installed/implemented profiles;
   retrieve compatible reference snippets without importing example defaults.
5. [ ] Implement minimal native plans/adapters for incompressible, buoyant heat,
   and FM fuel-inlet/spray configuration, reusing existing business writers.
6. [ ] Shared preview/apply/readback integration through UI/MCP, with revision,
   request-id and stale-evidence guarantees. Unsupported mixtures remain drafts.
7. [ ] Independent real-Case and browser/MCP acceptance; document support matrix
   and read-only Ren2017 migration preview. No production deployment.

Actual installed candidates: stock v2206 `pimpleFoam` and
`buoyantPimpleFoam` (including `hotRoom`); FM v2306 `fireFoam` and
`burningBoxesSuppression`/`gasBurner`. Executable presence is not a successful
runtime test. Final adapter scope follows inspected native dictionaries and
tests, not the availability of a similarly named tutorial.

## Acceptance Ledger

| Requirement | Evidence to add |
| --- | --- |
| No tutorial values become defaults | Source-value vs required-input tests |
| Reject incompatible releases/model mixtures | Rule and endpoint tests |
| Keep critical unknowns unresolved | Missing-input tests and draft UI |
| Supported generation without similar tutorial | From-scratch integration Case |
| Unsupported generation stays unsupported | Availability and no-write tests |
| Renaming/count/position changes are data | Generalized second Case |
| Physical inlet/injection, not obstacle icons | Native dictionary and geometry assertions |
| No duplicates on retry | Revision/request-id and readback tests |
| UI and MCP share validation/execution | Endpoint and browser/MCP evidence |
| Changed inputs invalidate preparation | Fingerprint and lifecycle tests |
| Independent geometry/physics generalization | New-case runtime/static evidence |

## Current Validation

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_harness_versions tests.test_harness_generalization \
  tests.test_case_configuration tests.test_action_contract -v
```

2026-09-22: 47 passed. Existing Starlette/httpx deprecation warning only.
No new workflow endpoint or native-generation capability is claimed at this
checkpoint. Installed tutorial scripts were inspected as text, never executed.

## Foundation Checkpoint: 2026-09-22

Implemented `core/tutorial_evidence.py`, the bounded lexer in
`backend/openfoam_dict.py`, `scripts/index_tutorial_evidence.py`, typed
configuration rules in the existing Harness schema/context and fourteen initial
rules in `harness/common/configuration_rules.json`. The formatter and old Harness
entry points retain their behavior. The new dictionary observer is explicitly
not a complete AST, include evaluator, native validator or execution engine.

Three actual configured installation roots were indexed:

| Distribution / release | Tutorial or script-workflow entries | Literal application found |
| --- | ---: | ---: |
| OpenFOAM.com v2206 | 519 | 451 |
| OpenFOAM.com v2306 | 536 | 466 |
| FM FireFOAM v2306 | 6 | 6 |

There are 1,061 entries, including script-only collections; this is not a claim
of 1,061 runnable Cases. Stock release identity comes from each installation's
`META-INFO/api-info`. The configured FM installation's README identifies its
OpenFOAM-v2306 dependency. Stock v2306 and FM v2306 stay distinct. All scripts
remain unexecuted, all runtime verification remains `not_run`.

Machine-local index: `data/exports/tutorial-evidence-20260922/index.json`, roughly
133 MiB of formatted JSON across all inventories, hashes and literal observations.
It is gitignored, never sent wholesale to an agent and must not enter a plugin
package. Query helpers return bounded snippets, not the complete index. The first
unchanged refresh reused 821 entries and conservatively reparsed 240 with
incomplete fingerprint scope; no changed or removed sources were found.

Real evidence examples:

- FM `burningBoxesSuppression/constant/coneInjectionDict`, line 4: `SOI 30.000` is
  an observed tutorial value. The shared droplets rule asks for activation mode
  and supplies no start-time default. The containing suppression cloud includes
  this fragment; that include is not expanded by the static observer.
- v2206 `incompressible/pimpleFoam/laminar/cylinder2D/constant/transportProperties`,
  line 19: `nu 1.558e-5` is example data. The rule requires an explicit viscosity
  with `m2/s`, without supplying that number.
- v2206 `heatTransfer/buoyantPimpleFoam/hotRoom/0.orig/T`, line 19: the temperature
  initialization is source evidence, not a universal ambient-temperature default.

At that foundation checkpoint no native adapter or preparation endpoint had
been enabled. The subsequent checkpoint below adds the first one; no new plugin
release has been published. FM pyrolysis/film constraints describe the intended route,
not completed region generators. Scenario quantities remain in Case data or the
existing explicitly selected scenario pack; there is no global rack geometry,
ignitor count, sprinkler count, HRR, activation time or mesh default in the new
rules. The original Ren2017 draft was not modified.

Validation logs are in `/tmp/ofw-tutorial-evidence-FBQ1oH`. Initial foundation
regression: 77 targeted tests passed. A full default backend run passed 710 tests
(634 passed, 76 opt-in skips), followed by 31 current rule/index tests including
the subsequently added bounded matching and source-binding tests. Final full
discovery: 712 total, 636 passed, 76 opt-in skips, zero failures/errors (55.703s).
Harness and
Action Catalog checks and `git diff --check` passed. No native solver, installed
tutorial script, browser test or production service restart was performed.

## Native Preparation Checkpoint - 2026-09-22

Implemented in development source, not deployed to8017 or production:

- Configuration v1 adds optional `intent` and `boundaries`, preserving existing
  drafts. Both use the existing Parameter record (value/unit/status/source/page).
- `harness/common/preparation_profiles.json` owns editable clarification questions
  and profile applicability. `harness_schema.py` validates it. Matching observes
  configured release metadata, the registered solver binary and required libraries;
  file presence explicitly leaves loadability/runtime unverified.
- `core/case_preparation.py` owns assessment and the implemented version adapter.
  Other profile declarations do not load code or become executable implicitly.
- `GET /codex-bridge/cases/{case_id}/preparation` reads the saved revision under
  the existing authorization/Case lock and rejects an input race. No model, mesh,
  solver or tutorial script runs during assessment.
- `prepare_case` uses the existing `POST /execute` transaction. Preview runs
  native dictionary syntax checks on compiler-owned temporary files only, with
  function entries disabled and a60s total/30s per-file bound. Apply requires the
  same Case/revision/preview and an unchanged generated-file digest. Existing
  files not owned by the previous preparation are protected from overwrite.
- `.prepfoam/preparation.json` pins configuration, generator, rule/profile hashes
  and generated input hashes. Input/rule/compiler changes make it stale. It is
  part of Case revision and read-only inspection snapshots. Runtime remains
  `not_run`; no synthetic run qualification or validation receipt is created.
- The existing Engineering draft panel provides assessment, native diff and
  apply. Dirty JSON/incoming revision blocks preparation. An older backend without
  preparation metadata does not expose unavailable buttons.
- MCP tools `workbench_assess_preparation` and `workbench_prepare_case` invoke the
  same service; no nested Codex. The source build has28 tools, not the published
  0.5.3 package's26. Release numbering/packaging happens at the later delivery step.

### Incremental Support Matrix

| Profile | Native adapter status | Current boundary |
| --- | --- | --- |
| stock v2206 pimpleFoam | Implemented, native startup verified | Constant-density Newtonian laminar rectangular domain, six explicit faces; optional paired empty Z faces |
| stock v2206 buoyantPimpleFoam | Implemented, native startup verified | Laminar perfect-gas rectangular domain, constant Cp/transport, explicit thermal boundaries and gravity; no radiation or solid conduction |
| FM v2306 fireFoam | Matching declaration only | `generator_not_implemented`; no gas/solid/film or spray claim |
| Other release/model combinations | Not supported by this preparation path | Structured profile/model/generator gaps, no unrelated template fallback |

For the pimple adapter, explicitly provide intent (requested quantities, fluid,
transient mode, constant density, physics flags), domain bounds, and parameters:
`kinematic_viscosity` (m2/s), `initial_velocity` (m/s), `initial_pressure` (m2/s2),
`turbulence_model=laminar`, `mesh_cells` (unit1, three positive integers, product
<=200000), `end_time`, `delta_t`, `write_interval` (s). Boundaries use arbitrary
stable names and target xmin/xmax/ymin/ymax/zmin/zmax. Role is inlet/outlet/wall/
symmetry/empty; inlet needs velocity and outlet needs kinematic pressure. At least
one outlet supplies a pressure reference. No density, viscosity or temperature
is borrowed from tutorials. Current adapter rejects nonvisual obstacles and
unimplemented material/device/monitor components instead of silently omitting them.

Generator-owned numerical policy is Euler time stepping, upwind U advection,
linear/corrected spatial operators, GAMG pressure and smoothSolver velocity with
explicit tolerances in the generated diff. These are versioned implementation
choices for this initial laminar adapter, not universal physical defaults or
an accuracy certificate. A changed geometry/viscosity/boundary name needs no code
change. One Action applies one file plan with the existing compensating rollback;
there is no crash-atomic filesystem guarantee.

### Actual Verification

Default backend discovery:731 total,653 passed,78 explicit integration skips,
zero failures/errors. Frontend165 unit tests and typecheck pass; plugin19 tests
and5 browser component tests pass. Full log is
`/tmp/ofw-preparation-regression-9lwPH2/discovery.log` (72.140s).
Native installed tests pass: all8 dictionaries accepted by foamDictionary;
two fresh Cases have160/336 cells, strict checkMesh passes, zero nonorthogonality,
concave-cell check OK, skewness8.88e-15/4.00e-14, and pimpleFoam reaches0.002s in
two steps. The second Case changes domain position/size, viscosity, resolution
and boundary names. This is startup/generalization evidence, not physics validation.
Logs and generated inputs: `/tmp/pimple-native-ucru9eqy`.

Real built MCP/local Linux backend/browser component acceptance created only an
isolated temporary Case, previewed/applied native files, retried the same request,
read actual persistence, checked it and reloaded the browser panel. Case ID
06ee7412-0fe1-4474-b27e-0beed47f63fd; operationf48c6f9f-b718-468b-871c-c54431d056dd;
saved/readback revisionedbe2686769f126f60a7e65091883fad34d8e4d44e1db60d4cf920e24a9b68df.
Evidence `/tmp/ofw-preparation-live-COFJvn`: verification JSON and desktop/820px
screenshots. The isolated service and private client authorization were cleaned
up; Case storage was temporary. This is NOT Mac/full-app 3D display acceptance.
No existing service was restarted. Published plugin/server versions are unchanged.

The first native-parser attempt timed out because sourced OpenFOAM bashrc inherited
the wrapper's positional arguments and parsed them as setup overrides. Supplying
an explicit empty argument fixed this; real parser tests then passed. A static
inspection test also caught that the preparation receipt was absent from its
snapshot allowlist; it now participates in the bounded snapshot and hash checks.

Reproduce without touching a user Case:

```sh
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest tests.test_case_preparation -v
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_RUN_OPENFOAM_INTEGRATION=1 micromamba run -n visioncfd python -m unittest tests.test_case_preparation.NativeParserIntegrationTests -v
# Build the local plugin first with npm run build in its directory.
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/test_plugin_acceptance.py --preparation
```

## Reference Cache and Buoyant Checkpoint (iter391)

The HTTP assessment now consumes a maintainer-published, bounded reference cache.
It never scans the whole installation in a request. Publish from configured roots:

```sh
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/index_tutorial_evidence.py \
  --output data/exports/tutorial-evidence/index.json \
  --publish-dir data/exports/tutorial-evidence/references
# Set this for the intended backend environment, not in a Case or plugin:
PREPFOAM_TUTORIAL_EVIDENCE_DIR=/absolute/path/to/tutorial-evidence/references
```

The setting defaults to empty (`not_indexed`). An absent reference does not
disable an implemented from-scratch adapter. No user's `.env` was edited.
Publication writes content-addressed records before atomically replacing the
compact catalog; older records remain for readers. The actual 1,061-entry refresh
reused821/reparsed240 entries, with zero source changes/removals. Its catalog is
about1MiB, versus the full133MiB index. Neither belongs in the plugin package.

Queries require exact distribution/release/application, rank declared model and
boundary selectors, and return at most two candidates with bounded snippets.
For selected sources, input file sets and content/include hashes are rechecked
under currently configured roots. Links, missing roots, changed inputs, incomplete
fingerprints and read limits produce explicit review states. This is candidate
retrieval, not a proof of combined-model compatibility. Static parsing never
executes scripts, includes, function entries, a solver or another model.

Preparation receipts retain all reference candidates for review, but pin only
sources actually observed current. Freshness is not runtime validation or a
license to borrow example values. A changed pinned source stales preparation;
changes after preview reject apply before Case writes. Incomplete candidates stay
visible without falsely invalidating independently generated native files. The
Engineering draft panel separates source review from runtime evidence.

`buoyant-perfect-gas-box-v1` generates13 native files without copying a tutorial.
It requires the shared explicit mesh/time/intent/domain/six-boundary inputs plus:

| Parameter | Unit / contract |
| --- | --- |
| initial_velocity | m/s, vector |
| initial_pressure | Pa, positive absolute pressure (not pimple kinematic pressure) |
| initial_temperature | K, positive |
| gravity / reference_height | m/s2 nonzero vector / m |
| molecular_weight / specific_heat_cp | kg/kmol / J/(kg K), positive Cv required |
| formation_enthalpy | J/kg, zero remains a valid explicit value |
| dynamic_viscosity / prandtl_number | Pa s / 1, positive |
| thermodynamic_model | perfect_gas_constant_cp |
| turbulence_model / radiation_model | laminar / none |
| reference_cell / reference_pressure | 1 / Pa, required for a closed domain |

Walls explicitly select adiabatic or fixed_temperature (with K). Inlets require
velocity and temperature; outlets require static pressure and backflow temperature.
Native pressure uses p/prghPressure/fixedFluxPressure with explicit g/hRef;
temperature uses fixedValue, zeroGradient or inletOutlet as appropriate. These
are gas-boundary conditions, not a solid conduction model. Nonvisual obstacles,
materials, devices and monitors remain unsupported rather than silently omitted.
Versioned numerical policy uses Euler, upwind U/h, corrected spatial operators,
PCG pressure and PBiCGStab U/h. It is an initial adapter policy, not an accuracy claim.

Real installed validation:3 tests passed in38.891s. Two independent pimple Cases
and two buoyant Cases passed strict checkMesh and two solver steps to0.002s.
Buoyant cases have160/360 cells, one closed and one open/translated with changed
dimensions, temperature, Cp and patch names. Their internal temperature changes
were checked, not merely a fixed boundary value. Evidence:
`/tmp/buoyant-native-811tgtqw`, `/tmp/pimple-native-vpt4gpl8`.
These are bounded startup tests, not converged physical validation; no FM run.

Real local MCP/backend/browser acceptance is reproducible with:

```sh
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_TUTORIAL_EVIDENCE_DIR=/path/to/published/references \
  micromamba run -n visioncfd python scripts/test_plugin_acceptance.py --preparation --buoyant
```

It uses a temporary authorized workspace and built plugin, creates/saves/previews/
applies/reads/checks one Case, retries the request idempotently, and compares the
reloaded production configuration component's JSON. It does not mesh or solve.
It is Linux component-level browser evidence, not Mac/full-application acceptance.
No new plugin release or existing backend deployment occurred. Normal tests isolate
the cache; real installation tests remain opt-in. Current results are recorded in
JOURNAL iter391 and the handoff.

## Internal Optimization (iter392)

Native adapter availability, input validation and file generation now use one
immutable, explicit Python binding table. There is no dynamic import, executable
Harness extension or runtime plugin loader. Unknown adapter IDs stay unavailable;
there is no catch-all branch routing a future adapter to the buoyant generator.
Physical constants, boundary rules, output files and HTTP/MCP contracts are unchanged.

A single pinned-reference review shares a request-local catalog snapshot and
configured-root observation. With two references, catalog/root reads drop from
two to one; each selected source is still checked. There is deliberately no
cross-request TTL or mtime-only cache of successful validation. Regression tests
change bytes while retaining file size and mtime and still detect stale evidence.
Empty reference sets do not access the cache. Each later review reloads the index
and current root configuration, preserving revocation and source-change checks.

Before/after SHA-256 of sorted generated-file JSON was identical for all three
representative configurations:

| Configuration | SHA-256 |
| --- | --- |
| pimple | `9b9f923a58b81d358726ad0d351f6147f00112458730d5511b36936a4d7f724d` |
| buoyant closed | `013c61bd2bb944ddf691c5a6f22f07258fd2e387cf015d71d94f930e968e6fbd` |
| buoyant open | `d33d70af92d0cc2bfad090b118736795e034477bf588655cb74c46f7dbdbcda8` |

These are observations of the current test inputs, not immutable physical defaults.
The existing generator-source fingerprint remains conservative: an old preparation
receipt can become stale after a code update even if generated bytes are unchanged.
Re-preview/review is required; this optimization does not rewrite user receipts.
No frontend polling interval, display protocol or production service was changed.
Broader polling optimization needs measured load evidence and is deferred.

## Next Checkpoint

Add the FM fuel/spray adapter with real source and model checks, including correct
cloud naming and RTI-vs-scheduled activation. Existing native-Case execution guards
remain deliberate: generated/syntax-passed is not an enabled compute executor.
Complete active rule-to-source binding, the broader intent UI and read-only
Ren2017 migration preview. The reference cache alone does not finish those tasks.

The current `_bootstrap_case` path must be inspected
carefully so a non-fire adapter cannot inherit a fire tutorial as a fallback.
Use explicit physical parameters and boundary bindings. Keep the original user
draft's unknown inputs and conflicting carton-size sources unchanged.
