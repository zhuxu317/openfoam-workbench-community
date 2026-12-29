# Engineering Harnesses

Harnesses contain reviewable domain guidance and explicitly scoped parameters.
They do not register executable plugins, grant AI permissions or replace solver
capability checks. Adding a document never grants a new CFD model or Action.

## Contents

The separate `tutorials/pool_fire_2d.json` holds a versioned hands-on walkthrough,
illustrative roof/probe coordinates, UI targets, evidence gate keys and prompts.
It is shared by the frontend and the Case-local teaching progress checker, not
discovered as an executable workflow Harness or solver default. See
[the Pool fire lesson](../docs/tutorials/pool-fire-2d.md). Review acknowledgements
are distinct from saved artifact checks; neither grants new execution permission
or establishes engineering validation.

| Data | Purpose | Qualification |
| --- | --- | --- |
| `rack_cases/workflow_harness.json` | Rack geometry, mesh refinement, FM v2306 guidance and illustrative devices | Existing implementation and tutorial reference; arbitrary racks are not validated |
| `data_center/workflow_harness.json` | Room, rack and ventilation preparation | Advisory, no default fire solver or heat loads |
| `urban/workflow_harness.json` | Building, terrain and land-cover preparation | Advisory, no default ABL, roughness or vegetation physics |
| `common/sprinkler_presets.json` | UI array presets formerly embedded in Properties | Illustrative; legacy paper attribution remains unverified |
| `common/configuration_rules.json` | Composable base, physics and release checks for the new preparation workflow | Data-only foundation; no execution permission or runtime qualification |

## Tutorial-evidence preparation (in development)

`configuration_rules.json` uses `ConfigurationHarness` from the existing
`core/harness_schema.py`. It is deliberately separate from the legacy
`workflow_harness.json` schema: existing pinned scenario packs and their explicit
30 s sprinkler example are not rewritten. Configuration rule packs share the
same Harness directory/validator and cannot load Python or executable expressions.

Each rule declares a stable ID, base/physics/solver/scenario layer, applicability,
compatibility/conditional/advice category, severity, source and evidence status.
The executable checks currently support required inputs, equality and allowed
sets, with exact explicit units. They never convert or fill in a missing value.
Conflicting constraints/units and duplicate IDs are reported, not resolved by
pack order. Unknown applicability is not a passing check. Rule satisfaction does
not establish a valid field, mesh, native model or runtime result.

The new `scripts/index_tutorial_evidence.py` reads only configured tutorial roots
and the fixed tutorial subdirectories of configured OpenFOAM/FM installations.
It does not inherit the import picker's broader user-Case allowlist. It does not
execute Allrun, resolve function entries through OpenFOAM, or launch an AI model.
Symlink targets, outside-root includes and large/binary inputs are not silently
followed. Literal include dependency hashes can be tracked without expanding the
dictionary; unresolved macros and script-generated content remain visible.

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/index_tutorial_evidence.py --list-roots
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/index_tutorial_evidence.py --output /tmp/workbench-tutorial-index.json
```

Repeat the second command for content-based incremental refresh. The output is
a machine-local evidence cache, not portable source or a prompt attachment. All
observed numbers are tutorial examples, never configuration defaults. Native
validation and runtime verification stay `not_checked`/`not_run`; a selector in
an input dictionary is not proof that its model was enabled by the executed case.
The initial index excludes generated polyMesh and simulation output deliberately.
Its completeness applies to bounded source inputs/literal dependencies, not all
possible runtime files. External file expressions remain unevaluated.

`select_references` filters exact distribution/release/application before ranking
model and boundary overlap, returning at most five references and 24 snippets per
reference. Missing models and partial parsing remain explicit. These are
candidates requiring adapter validation, not compatibility certification. Rule
source bindings retain source hashes and real file/line locations; changed,
missing or incompletely fingerprinted evidence requires review. Nothing promotes
an observed tutorial into a tested invariant automatically.

See [the active implementation plan](../docs/engineering/TUTORIAL_EVIDENCE_WORKFLOW.md)
for the pending solver matcher, native adapters and UI/MCP preparation loop.

The historical rack scripts and KNOWLEDGE are case evidence, not automatically
executed tools. Installed tool paths belong in machine configuration / solver
profiles, not these portable workflow definitions.

## Selection and versions

The application discovers `harness/*/workflow_harness.json` in sorted order.
Each definition has a unique `harness_id`, numeric `schema_version`, semantic
`version`, stage rules and optional domain parameters. Unknown fields at the
definition/stage boundary, invalid JSON, duplicate IDs, invalid mesh recipes,
nonfinite numbers and symlinked packs are rejected. This is structural validation,
not proof of physical correctness. Existing downstream physics validators remain
authoritative for device and model values.

Select a Harness in **Mesh > Overview**. New selections store the complete
definition, its version and a canonical JSON SHA-256 in the Case's
`.prepfoam/harness-context.json` (selection schema 2). Each later stage compiles
from that snapshot, even after the installed pack changes or is removed.
Changing files in this directory does not silently upgrade existing Cases.
Use the refresh icon and confirm to adopt the installed definition. This does
not regenerate geometry, mesh, boundary conditions or results.

Old selection-schema-1 files are read without migration and shown as
**Unversioned selection**. Confirm a versioned selection before the next
Harness-assisted geometry/mesh/film or annotation operation. Existing Case files
and results are not rewritten merely by loading them. Normal device edits can
still edit their already stored parameters.

Selection replacement uses atomic file replacement; `expected_hash` rejects
stale version changes. This is not a multi-file Case transaction or an exclusive
cross-process workflow lock. The hash is a fingerprint, not an authentication
signature. Trusted developers can change a local file and recompute its hash.

Invalid installed packs appear in the selector diagnostics. Selection/detection
does not silently fall back on malformed data. Equally ranked, eligible matches
require explicit selection; an unknown ID returns `unknown_harness`. Annotation
does not accept client-supplied policy as a replacement for the Case snapshot.

## Contributing a domain

1. Copy a small advisory workflow file to a new named subdirectory. Assign a
   unique ID, version and domain-specific detection terms; avoid broad words
   which collide with unrelated cases.
2. Define only supported stages: `geometry`, `mesh`, `boundary_labeling`,
   `physics`, `acceptance`. Put required unknowns in `required_parameters`.
   These are guidance/checklist inputs, not automatically generated form fields.
3. Put assumptions under `engineering_review_defaults`, explicitly labeled as
   illustrative. Put measured or tutorial reference numbers under
   `validation_reference_only`; explain their source, applicability and limits.
4. Do not copy workstation paths, jobs, cell counts or successful-run thresholds
   into generic defaults. Omit solver/device settings when not appropriate.
5. Increment the version when changing guidance or parameters. Test both a new
   Case and an existing pinned selection. Review the JSON diff, not just tests.

`mesh.engineering_review_defaults.refinement_regions` accepts bounded recipes:
`padded_bounds` expands the union of selected module bounding boxes; `plume`
extends a centered region upwards to the requested top padding. Recipes select
explicit module prefixes, have a unique region name, and use either `target_m`
or `target_parameter` referencing a positive length in the same defaults object.
No expression evaluation, imports or shell execution is supported. Rack recipe
numbers were moved from Python unchanged; custom named refinement boxes retain
precedence. Other packs do not automatically inherit these recipes.

## Device defaults and evidence

| Entry | Missing sprinkler activation time | Meaning |
| --- | --- | --- |
| Action/canonical workflow and ordinary Properties | 0 s | Existing system/UI behavior |
| AI Freeform generated scene parser | 1 s | Existing parser-specific default |
| Screenshot without a Harness | 0 s | Existing annotation model default |
| Selected Rack Harness | 30 s | Explicit illustrative scenario value, not a system default |
| Water-mist array preset | 210 s | Legacy preset reference, not a canonical default |
| Saved Room Capture Case | No devices by default | Inspect saved sprinkler and ignition settings |

`core/scene_parameters.py` records presence-based precedence for generated
sprinkler/ignitor fields and Screenshot sprinkler profiles. Explicit zero and
null are not treated as missing; the entry's schema still validates/normalizes
values. `parameter_origins` records input/default origin, not scientific
verification or every subsequent numeric normalization. Existing `source_fields`
and `defaulted_fields` retain their meaning. This is not a replacement Canonical
Scene schema; probes/initial regions and legacy invalid-object handling remain
unchanged.

UI array data preserves the previous values and records derivations (including
the reference nine-head flow division). Creating a different number of heads
does not preserve the reference total flow. The entire preset is illustrative,
not falsely source-backed; verify nozzle data and experiment timing before use.
Each new head records the preset version and file fingerprint in provenance.

## Read-only checks

From the repository root, with declared backend test dependencies available:

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python scripts/check_harnesses.py
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest tests.test_harness_versions tests.test_harness_generalization tests.test_harness_context tests.test_scene_defaults_characterization -v
```

`check_harnesses.py` prints versions/hashes/diagnostics, exits nonzero on invalid
data and never rewrites definitions or snapshots. Tests use temporary Cases and
do not need installed tutorials, network access or CFD runs.

Failure observations should first be recorded with case/solver/mesh evidence,
scope, assumptions and counterexamples. Promote only reviewed conditional
guidance into a versioned pack. Runtime memory does not automatically edit packs,
promote a numerical trick into a universal rule, or assert experiment validation.
