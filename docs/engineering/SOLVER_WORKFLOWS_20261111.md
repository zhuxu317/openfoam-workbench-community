# Solver Systems and reviewed solver changes

The review found that a dragged solver was a file-exchange planning instance,
not a Case workflow. Solver instances now need the same Plan, Geometry, Mesh,
Setup, Solution and Results stages, with evidence owned by their bound Case.
Unconfigured instances must not inherit their parent Project's results/status.

The implementation uses an explicit, server-owned solver binding in the Project
document. Other custom Systems retain Settings/Files. A solver stage opens its
matching Case and stage; an unbound card opens setup/binding management. Existing
System IDs, graph positions and saved Case files remain recoverable.

Right-click Change solver previews an independent Case, retaining the source.
The preview freezes the saved Case and Project revisions, installed target
runtime, copy manifest and generated dictionary changes. Confirmation is explicit,
request IDs survive lost responses, and existing destinations are never replaced.
New results and run eligibility are not inherited. Independent targets cannot enter the legacy dictionary-regenerating preparation/run pipeline; supported saved-input native startup remains the execution path. Geometry/mesh are reusable
inputs with separate quality/physics review; incompatible physics remain reference
material instead of being silently reused as valid native inputs.

Literal same-version simpleFoam/pimpleFoam changes can adapt time controls and
SIMPLE/PIMPLE algorithms after pressure/dictionary checks. Cross-family, regional,
moving-mesh or unsupported structural changes produce a target setup draft and
a concrete checklist for Codex-assisted completion. Fuel, density, temperature,
species, multiphase and thermal settings are not guessed. All new target Cases
require input review before the existing solver launch paths are available.

The user explicitly selected independent Case creation and card rebinding. No
original Case is being converted during implementation or acceptance tests.

Primary references: [simpleFoam](https://doc.openfoam.com/2306/tools/processing/solvers/rtm/incompressible/simpleFoam/),
[standard solver families](https://www.openfoam.com/documentation/user-guide/a-reference/a.1-standard-solvers)
and the selected installation's solver sources/dictionaries. Capability discovery
and native execution eligibility remain distinct.

Implementation is on codex/solver-workflows-20261111. Portable backend542,
frontend units492, typecheck/build/i18n and the new isolated browser flows pass.
Real stock-v2306 discovery/migration was tested with disposable Cases and no
computation. Full Linux UI and private live adoption are separate checkpoints;
see CODEX_HANDOFF.md for the latest result. Existing v0.11.12 tag is unchanged.

Final integration:543 backend,492 frontend units, all176 Linux core UI scenarios,
typecheck/build/i18n and four private relay checks pass. Private service adoption
uses source687d563; see CODEX_HANDOFF.md for ports, source identities, Case
preservation and browser evidence. No new CFD computation was performed.
