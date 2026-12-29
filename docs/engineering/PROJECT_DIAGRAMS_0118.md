# 0.11.8 — Project diagram deliverables

User-approved scope: engineering-plan figures for setup review, spatial-overview
figures for project explanation, durable creation tasks, plugin guidance and
Harness checks for missing or outdated drawings. Integrate the tested 0.11.7
working baseline into the next Git release, 0.11.8. Preserve scientific inputs,
Case drafts and existing releases. No native solver job is part of this task.

The figures are documentation. Generation does not imply human review or native
OpenFOAM validity. Empty Cases wait for geometry; blockMesh-only Cases may use
dictionary/mesh extents without constructing a fictitious CAD body. Unknown
boundary roles/locations and custom models remain explicit. No new AI provider,
embedded CAD editor or mandatory image-generation service is required.

The standalone batch renderer imports the application's stylesheet so its
full-height viewport has a visible layout. It waits up to90seconds for real-
surface views to become ready. `--viewer-timeout-ms` can explicitly set1000–
300000ms; it is bounded and does not authorize conversion, meshing or solving.
The renderer also prebundles the plugin-injected Node shims. Missing layout
styles and cold dependency rebundling previously left standalone captures
pending; extending the wait alone did not fix those startup conditions.

The implementation will retain editable draw.io sources and SVG previews from
the same bounded semantic data. Agents may use the official draw.io workflow for
further authoring; Workbench owns Case identity, source basis and delivery state.
Read-only observation must not create/overwrite documents. A geometry change
invalidates both views; boundary/physical intent invalidates the engineering view.
Pure narrative edits do not force a redraw.

## Delivery checklist

- [x] Durable diagram task/state and scoped generation/review API/action.
- [x] Engineering-plan and spatial-overview styles; editable draw.io source.
- [x] Creation response, Harness and nonblocking document checks.
- [x] Plan/Project UI, exact Codex reference and copy fallback.
- [x] Plugin Skill, concise repository guidance and product context.
- [x] Regression, protected deployment, browser/plugin acceptance and package.
- Git commit, v0.11.8 tag and GitHub read-back are recorded in server release-state.json after publication; cross-device instructions are included.

## Implemented contract

The independent manifest is `.prepfoam/project-diagrams/manifest.json`.
Generated immutable bundles preserve both SVGs, two-page draw.io source,
source data, hashes and semantic bases. Manifest/bundle reads are bounded,
symlinks are rejected and SVG uses a fixed element/attribute vocabulary.
Generation and review compare both current input and document revisions.
The plugin generic `project_diagrams` action has generate/review modes; creation
and `get_harness` return outstanding documentation tasks. Older generic plugin
clients work; the new package carries the updated Skill for later installations.

States: Waiting for geometry, Not generated, Review needed, Reviewed, Update
needed. Reading a legacy Case creates no manifest. Canonical new, tutorial,
mesh-smoke and archive-import paths register tasks. A renamed copied Case
cannot inherit a current review. Generating is never evidence that a human has
reviewed the document. The direct review control records the supplied reviewer's
declaration; it is not a cryptographic or native scientific certificate.

The default sketches use body envelopes, not exact CAD faces. Flow arrows need
authored directions. Unlocated boundaries stay in a labelled source list. Agent
requests use the saved exact Case/revision and are submitted by the host/human;
they do not wake idle chats. Current editability is an exported draw.io document,
not round-trip adoption of arbitrary external drawing files.

Draw.io sources follow the official [file format](https://github.com/jgraph/drawio/wiki/File-Format)
and inline stencil renderer in [Graph.js](https://github.com/jgraph/drawio/blob/dev/src/main/webapp/js/grapheditor/Graph.js).
Further authored diagrams can use the official [draw.io Codex Skill](https://github.com/jgraph/drawio-mcp/tree/main/plugins/codex/drawio/skills/drawio).
No third-party editor is bundled or required to generate the defaults.

## Verification

- Full core UI:105/105 passed, `/tmp/ofw-0118-core/core-ui.log`.
- Final fast:454 frontend units,161 backend portable tests,33 plugin tests,
  TypeScript and production build passed, `/tmp/ofw-0118-final-fast/`.
- Action contract, package completeness and Harness versions:32 passed.
  Packaging now checks all four shipped tutorials, including the CHT example.
- Final affected UI checks include Plan save/conflict/recovery/scope, Project
  layout and exact Codex references; logs `/tmp/ofw-0118-project-ui.log`.
- Protected adoption preserves original25 Cases/390 input/config/Plan/project
  hashes. New checks write only the independent QA Cases, not original examples.
- Immutable report tests retain delivered diagrams across later Plan changes.
  Source/document CAS, unknown outlet, SVG payload rejection and per-view stale
  behavior are covered. Named human review runs only in isolated test fixtures.

## Human review

1. Open a fresh updated Workbench tab at http://127.0.0.1:8771/ and load
   `qa_diagrams_cooling_0118_20261031`; keep any existing unsaved tabs.
2. Select Simulation Plan. Project diagrams lists both views and their state.
   Edit plan can save inlet/outlet markers independently of scientific inputs.
3. Use Generate in Codex to prepare/submit the exact reference, or Generate
   draft figures for deterministic saved-source views. Open the HTML at its
   Configuration schematic chapter and compare both views and boundary labels.
4. Download Editable draw.io source and either SVG. Geometry/conditions remain
   source intent; missing outlet positions and unverified patch mappings are
   visible. Review both views before recording your name under document review.
5. Change and save a marker condition on this QA Case: the engineering view
   needs updating; spatial view retains its geometric basis. Regenerate explicitly.
6. The separate `qa_diagrams_0118_20261031` has only blockMesh inputs: its figure
   shows dictionary extents, no fictional CAD body and no computed mesh/flow.

Release version:0.11.8. Final commit/tag/remote identity, API PID/build and package
checksum are operational receipts in the server state directory, not self-referential
values guessed inside this source document. The previous0.11.7 package is retained.
