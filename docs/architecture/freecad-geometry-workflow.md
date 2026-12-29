# AI-native FreeCAD Geometry Workflow

## Product boundary

OpenFOAM Workbench prepares geometry for CFD. FreeCAD performs bounded CAD
operations in an isolated command-line worker. The Co-Pilot translates user
intent into catalogued, schema-validated operations; it never controls the
FreeCAD GUI, executes arbitrary Python, or writes directly to a Case.

The original CAD upload is immutable. Derived models, previews, patch metadata,
and mesh inputs are reproducible artifacts with explicit units and provenance.

## Stage 0 baseline

The implemented import path is:

```text
FCStd / STEP / IGES / BREP upload
  -> backend/api/freecad.py request validation
  -> scripts/freecad_worker.py through FreeCADCmd 1.1.3
  -> .prepfoam/freecad/model.FCStd + manifest.json + transforms.json
  -> .prepfoam/geometry/<body>.stl in OpenFOAM metres
  -> .viscfd_metadata.json workflow.geometry
  -> StlPreviewCanvas.vue
  -> existing snappyHexMesh preparation
```

The immutable upload is stored below `.prepfoam/freecad/source/`. Every accepted
import, Transform3D, patch edit, primitive creation or boolean apply is stored
as an immutable revision. The active
manifest, model and STL paths are compatibility views materialized from the
current revision. A transform always rebuilds from the source file.

Bodies and B-rep faces have content-derived semantic IDs. The worker exports a
pickable STL for every face and exact B-rep measurements; temporary FreeCAD
`FaceN` indices are never persisted as business identity.

## Compatibility contract

- Keep `POST /api/freecad/import`, `POST /api/freecad/transform`, and
  `GET /api/freecad/status` available.
- Continue accepting the legacy body-keyed `translation_m` transform payload.
- Keep existing imported cases loadable while manifests evolve through explicit
  schema readers and migrations.
- Preserve source CAD bytes and all existing OpenSCAD, Room Capture,
  blockMesh, and snappyHexMesh paths.
- Keep public CAD actions version-neutral. CAD backend capabilities are not
  inferred from an OpenFOAM or FireFOAM solver profile.
- Keep JavaScript execution handlers explicit. Generated Action Catalog JSON is
  metadata and cannot name arbitrary executable code.

## Implemented phase status

- **Phase 1 — Transform3D:** implemented. Legacy translation requests,
  axis-angle input, quaternion normalization, relative composition, Three.js
  draft preview, real FreeCAD apply, capability-gated `cad.translate` and
  `cad.rotate`, and worker timeout classification are covered by tests.
- **Phase 2 — faces and CFD patches:** implemented. FreeCAD emits
  content-derived entity/face IDs, individual pick surfaces, B-rep measurements
  and adjacency. Geometry Tree presents Source -> Body -> lazily expanded Face,
  with synchronized selection and viewport-only three-state visibility.
  Stable identity, source label, revisioned display name and CFD role remain
  separate. Face rows use compact surface labels such as `bottom plane`; body
  identity and coordinates remain inspectable metadata. Hidden faces and faces
  beneath hidden parents are excluded from picking. Geometry and boundary setup
  share one Simulation Tree section: Face context menus and Properties use the
  same revisioned patch-group API, and existing multi-Face groups remain group
  scoped. The Patches browser summarizes groups and readiness before exposing
  member faces, while the viewport context menu provides bounded hide, isolate,
  assignment, rename and inspection commands. The Catalog exposes inspect,
  measure, select and assign operations. Patch groups are not yet compiled into
  merged snappy surfaces.
- **Phase 3 — revisions:** implemented as an internal safety and API contract.
  Validated snapshots retain model,
  body/face STL, transforms, patches, operation actor, hashes and provenance.
  Optimistic revision checks reject stale mutation, failed workers cannot
  advance the pointer, and the API supports switch, Undo/Redo and diff. The
  ordinary Geometry Properties panel keeps only source re-import and a
  parent-revision diff entry instead of presenting revision management.
- **Phase 4 — patch rematching:** implemented. Rigid edits retain source-derived
  IDs. Topology edits use a conservative score over entity lineage/label,
  surface type, area, centroid, extents, normal/axis/radius and adjacency.
  Only a unique score of at least 0.82 with a 0.08 candidate gap is inherited;
  ambiguous and unresolved assignments stay visible until explicit user
  confirmation. Optional selectors describe geometric intent without `FaceN`.
- **Phase 5 — parameterized primitives:** implemented as a bounded API and
  Co-Pilot capability. Box, cylinder, sphere,
  cone, pipe and sealed enclosure use discriminated metre-unit schemas and a
  worker-validated `model-spec.json`. They receive stable entity IDs, revisions
  and B-rep measurements, participate in Transform3D/patch selection, and export
  FCStd, STEP, BREP and STL artifacts. The ordinary Properties panel does not
  expose a primitive builder; `cad.create_primitive` retains the bounded API.
- **Phase 6 — booleans and fluid domain:** implemented. `cut`, `fuse`, `common`
  and `extract_fluid_domain` are typed model-spec operations executed by the
  isolated worker. A preview runs the real operation without advancing the
  revision, reports solid/volume/face deltas, shape validity, sliver risk and
  patch rematching, and produces inspectable STL artifacts. Apply requires the
  exact current-revision preview hash and rejects stale, changed, invalid,
  ambiguous or unresolved output before creating a revision.
- **Phase 7 — external FreeCAD:** implemented. Any immutable revision can be
  exported as an independent FCStd, STEP or BREP working copy. GUI launch is a
  separately configured local-desktop option and is disabled by default;
  remote deployments offer download instead. Explicit re-import stores new CAD
  bytes under a content hash, creates an `external_freecad` revision, validates
  and rematches patches, and returns a diff. Source references are revisioned,
  so Undo restores both geometry and source lineage without overwriting the
  original upload.
- **Phase 8 — named parameters:** implemented at the bounded scope accepted by
  ADR 0002. Only Workbench-created primitive dimensions have stable semantic
  parameter names. A real worker preview, patch rematching and exact apply token
  precede a revision. Imported dumb solids and derived boolean results are
  explicitly non-parametric. Arbitrary properties, Sketcher constraints,
  expressions and feature-tree mutation remain deferred.

## Target components

| Boundary | Responsibility | Primary files |
|---|---|---|
| CAD schemas | Units, Transform3D, selections, operations, structured errors | `backend/core/freecad_geometry.py` |
| FreeCAD API adapter | Case validation, staging, revision coordination, HTTP errors | `backend/api/freecad.py` |
| Isolated worker | Whitelisted CAD operations and artifact production | `scripts/freecad_worker.py` |
| Semantic actions | Validated, capability-gated Co-Pilot vocabulary | `backend/core/actions.py`, `backend/api/chat.py` |
| Explicit dispatcher | Calls bounded HTTP adapters and updates UI state | `frontend/src/lib/agent_dispatcher.js` |
| Three.js interaction | Preview, entity/face selection, measurement and diff | `frontend/src/components/StlPreviewCanvas.vue`, `frontend/src/components/Viewport.vue` |
| Geometry controls | Transform, source re-import/diff, bounded topology, parameter and export controls | `frontend/src/components/Properties.vue` |
| Geometry browser | Source/body/face hierarchy, inferred names and local visibility | `frontend/src/components/TreeNav.vue`, `frontend/src/utils/geometryBrowser.js` |
| Persistence | Immutable source, revisions, semantic entity names, manifests, validation and provenance | `.prepfoam/freecad/` inside each Case |

## Canonical units and transforms

API geometry lengths are named with an `_m` suffix and are finite metres.
FreeCAD receives millimetres only inside the worker adapter. Angles accepted at
the API boundary are explicit degrees or radians and normalize to a unit
quaternion. The canonical point transform is:

```text
p_out = R(quaternion_xyzw) * (p_source - center_m) + center_m + translation_m
```

Composition order is explicit and transforms are stored as absolute transforms
from the immutable source, not as an implicit Euler sequence.

## Revision persistence model

Immutable revision directories live below
`.prepfoam/freecad/revisions/<revision_id>/` and a small current-state pointer.
Each revision owns its model, preview geometry, entity manifest, patch manifest,
operation, actor, validation, and input/output hashes. The existing manifest,
model, face and transform paths remain a materialized compatibility
representation. Existing pre-revision Cases gain a `baseline_import` revision
on their first edit; old transform payloads remain valid. Undo/Redo move the
pointer and never delete history.

## Face identity and rematching

Imported rigid geometry uses content-derived entity and source-face IDs. Patch
groups may additionally retain selectors over entity, surface type, area,
radius, axis and centroid bounds with explicit tolerances. A topology operation
compares B-rep metadata rather than FreeCAD face order. Exact stable IDs win;
otherwise only one sufficiently separated high-confidence candidate is applied.
Multiple source claims for one target are downgraded to ambiguous. Candidate
scores and reasons are persisted in `patches.json`; the Geometry UI presents
them for confirmation. Unresolved patch metadata keeps geometry inspectable but
sets patch readiness false and must not enter a patch-dependent mesh workflow.

## Declarative model spec

`.prepfoam/freecad/model-spec.json` is the rebuildable, schema-validated record
for Workbench-created geometry. Imported bodies still come only from the
immutable upload; the spec adds named primitives and ordered bounded topology
operations. Primitive definitions use explicit metre fields and a
fixed kind discriminator. The isolated worker independently rejects unknown
keys, unsupported kinds, invalid axes and nonphysical dimensions. No Python,
module import, property path or FreeCAD expression appears in the spec.

## Boolean preview and apply

`POST /api/freecad/booleans/preview` and
`POST /api/freecad/fluid-domain/preview` execute against an explicit base
revision and store disposable preview artifacts below
`.prepfoam/freecad/previews/`. They do not change the active revision. The
specialized fluid-domain operation takes an enclosure first and subtracts one
or more obstacle solids from its inner volume. Apply accepts only a preview ID,
the same base revision and explicit rematch confirmations. It verifies the
artifact hash again before creating an immutable revision. Preview failure,
stale input, invalid or open output, sliver faces, patch conflicts and unresolved
rematches cannot reach the active geometry.

## External FreeCAD workflow

`POST /api/freecad/export` copies a chosen revision artifact to an independent
working-copy directory. The matching download endpoint exposes only that
allowlisted artifact. `Open in FreeCAD` never embeds or controls the GUI: it is
available only when `PREPFOAM_ALLOW_LOCAL_FREECAD_GUI=true`, an allowlisted
executable exists and the backend has a local display. The process receives an
argument vector rather than a shell command. On remote or headless servers the
UI explains why it is unavailable and retains download.

Externally saved FCStd/STEP/IGES/BREP files return through
`POST /api/freecad/reimport`. The request is size-, extension-, Case- and
revision-validated, then processed by the same isolated worker. Successful
files are retained below `.prepfoam/freecad/sources/<sha256>/`; each revision
owns `source-ref.json`. Re-import never modifies `.prepfoam/freecad/source/`,
does not attempt live synchronization, and returns validation, patch rematching
and revision diff information.

## Named parameter editing

ADR 0002 defines the supported parameter boundary. Primitive dimensions are
looked up by stable entity ID and a closed semantic parameter enum; values are
finite metres and are revalidated through the primitive schema. Preview runs
the complete model, including downstream boolean operations, without mutating
the active revision. Apply repeats revision, artifact, shape, sliver and patch
gates before persisting `edit_parameter`. Imported or externally authored
feature histories are not traversed or modified.

## AI action boundary

The Action Catalog exposes semantic CAD operations rather than FreeCAD object
methods. `cad.rename` revisions a display-name sidecar while preserving source
labels and stable identity. `cad.set_visibility` is a frontend-only Three.js
operation and never mutates a Case. `cad.validate` is read-only and reports
shape validity separately from patch readiness. Together with inspect,
measurement, selection, Transform3D, patch, revision, primitive, boolean,
fluid-domain, export and named-parameter actions, these cover the bounded AI
workflow without exposing Python, object properties or GUI automation.

## Phase implementation map

| Phase | Main implementation | Main risk |
|---|---|---|
| 1 Transform3D | FreeCAD schema/API/worker, Properties, STL preview, actions | FreeCAD and Three.js rotation convention mismatch |
| 2 Picking and patches | face-aware artifacts, viewer selection, patch API/manifest | STL triangles do not preserve CAD topology by themselves |
| 3 Revisions | revision store, conflict checks, undo/diff UI/actions | partial artifact installation and stale clients |
| 4 Rematching | geometric fingerprints, matching service and review UI | symmetric faces and topology naming instability |
| 5 Primitives | whitelisted worker constructors and creation controls/actions | unit ambiguity and invalid dimensions |
| 6 Booleans | preview tokens, validity gates, apply and fluid extraction | degeneracy and patch invalidation |
| 7 External FreeCAD | working-copy export and explicit re-import | silent overwrite or deployment without local GUI |
| 8 Parameters | ADR and named-property whitelist | imported dumb solids have no editable feature history |

## Test matrix

| Layer | Offline tests | Installed-runtime tests |
|---|---|---|
| Schema/API | Pydantic validation, legacy payloads, path safety, stale revision errors | FreeCAD endpoint against temporary source |
| Worker | operation envelope and structured failures with mocked subprocess | import, transform, faces, primitives, booleans, export/re-import |
| Persistence | deterministic manifests, hashes, failed-write isolation, revision diff | artifact reload from actual FCStd |
| Viewer | JavaScript geometry/identity utilities and source-level UI contracts | browser smoke for selection, preview and revision controls |
| Actions | Pydantic union, Catalog export, capability rejection and dispatcher registry | endpoint action execution where applicable |
| Mesh | no-LLM source routing and generated snappy dictionaries | bounded demo mesh plus ordinary and strict `checkMesh` reports |

Installed FreeCAD tests are explicitly enabled with
`PREPFOAM_RUN_FREECAD_INTEGRATION=1`. Installed OpenFOAM checks remain separate
and must not run a long solver.

## Security invariants

- Worker operations are an enum with typed JSON payloads.
- Inputs are restricted to the current Case and staged output directory.
- No Python snippets, module names, shell fragments, or arbitrary object
  property paths are accepted from API or AI actions.
- Every subprocess has a timeout and bounded diagnostic output.
- Topology-changing operations require a preview tied to an input revision.
- Failed validation never advances the active geometry state.

## Baseline verification

The installed FreeCAD suite now covers import, Transform3D, topology rematching,
all six primitives, all three boolean kinds and fluid-domain extraction. The
real boolean endpoint test also proves preview isolation, artifact-tamper
rejection, stale-apply rejection and Undo. A real external exchange test proves
export, edited-file replacement, validation, diff, source-lineage restoration
and Undo. Installed tests remain opt-in. The
existing demo truthfully remains an
experimental snappy mesh with strict geometry warnings, including concave
cells; this workflow must not relabel that result as strict Mesh OK.
