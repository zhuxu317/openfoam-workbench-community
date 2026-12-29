# Mesh and Tutorial Interaction Contract

## User need

Users must distinguish nearby boundary patches while moving the camera, read
dimensions without UI panels covering them, and learn through short annotated
requests rather than copying implementation instructions. Longer chat drafts
need a multiline editor resized from its upper edge, not a corner control.
This change is scoped to those tasks, not a redesign of the CAD identity tree.

## Supported profiles

| Surface | Scope | Evidence / limitation |
| --- | --- | --- |
| Mesh labels | Existing VTK boundary previews, independent of solver version | Synthetic 2D patches and the saved pool-fire preview; no new solver support |
| Dimensions | Existing 2D blockMesh editable-dimension contract | Generic projection/spacing replaces per-parameter pixel offsets |
| Tutorial short requests | Dedicated smallPoolFire2D practice, stock OpenFOAM v2206 | Saved learning marker required; no implicit activation on another Case |
| FM FireFOAM v2306 / CAD Cases | Existing runtime/profile behavior retained | This lesson is not a new default for either; no new CAD or CFD validation claim |
| Chat composer | Existing browser Co-Pilot | Chrome pointer/keyboard/IME tests; physical trackpad and VS Code webview acceptance still pending |

## Canonical contract

`harness/tutorials/pool_fire_2d.json` owns scenario dimensions, monitor names,
the short `steps[].prompt` and task-specific `agent_instruction`. These are
explicit lesson values, not system/Solver Profile defaults. Version 2.0.0 and
existing progress remain compatible; `instruction_revision=1` records the
presentation/context split without modifying an existing Case marker.

`core/learning_tutorial.py::learning_prompt` resolves those parameters after
reading the actual `.prepfoam/learning.json`. Annotation receives inspect/roof/
probe constraints, the geometry editor receives roof/mesh constraints, and
chat receives task-qualified instructions. The workflow learning hint only
selects the planner's lookup; it cannot supply trusted instruction content.
No Action discriminator, capability, Scene default or physical dictionary is
introduced here. Explicit user changes that contradict the lesson require
clarification; the Harness must not silently substitute a different target.

The viewer retains original patch identity and uses the current visible VTK
polygons to choose a representative face-centre anchor. It does not use a
bounding-box centre inside a hole as the displayed boundary location. Anchor
positions are cached against preview identity/mtime; per-frame work projects
them into CSS pixels using framebuffer dimensions. `utils/viewportLabels.js`
places patch and dimension text in one deterministic screen-space layout,
avoiding measured panel rectangles. Names are not renamed or persisted.

## Failure behavior

- Tutorial discovery reads Case-local markers in direct children of the Cases
  root, plus valid registered workspace practices; it does not depend on gallery
  visibility. It does not traverse Templates, time directories or mesh trees.
  Invalid/unreadable markers are omitted from discovery, without rewriting them;
  explicit status requests retain their existing error behavior.
- `/case/practice` returns `suggested_case_name` based on actual occupied paths,
  including non-practice directories, files and dangling symlinks. A conflicting
  create request returns HTTP 409 with `detail.stage=practice-name-conflict`,
  `message`, `case_name` and `suggested_case_name`, before copying anything.
  The + next to Tutorial and the options menu share the editable naming dialog.
  Conflict recovery requires a second explicit submission; runtime errors are
  not interpreted as naming conflicts. Polling cannot erase a custom name/error.
- Bad/off-screen projected anchors are omitted, not clamped to a false world
  location. Selected labels have priority. Labels that cannot fit without overlap
  are omitted; all patch names remain available in the Patches list.
- This is decluttering, not a full 3D depth-occlusion algorithm. Very dense models
  may require hiding patches or reducing the visible set.
- A missing learning marker gives no lesson instructions. A malformed or
  unsupported marker returns the existing structured 409 learning-progress
  error before calling the provider; no implicit migration or Case rewrite.
- Provider failures return the existing 502 error. Geometry trust, stale source,
  payload/capability and mesh quality rejection paths remain unchanged. A short
  prompt grants no extra execution permission and does not make a failed run pass.
- Existing invalid Scene partial-application behavior is not repaired by this
  work. Existing evidence gates remain authoritative, not the AI's narration.

## Preview and recovery

The short roof request still asks the backend to prepare the existing staged
geometry edit/temporary preview. It does not start a solver. Annotation intent
remains editable and unsent until the user submits; existing Auto/Step behavior
still controls suggestion application. This work does not add a universal CAD
undo or a new confirmation transaction. Use existing Case/source backups and
review flows; do not equate editing a chat message with undoing applied geometry.

Mesh labels and visibility remain presentation only. Displaced patch names can
still be selected/right-clicked to open the existing patch menu. The composer
starts at three lines, supports Shift+Enter, scrolling and top-edge dragging;
double-click resets height. A focused separator supports arrow keys/Home/End,
and Escape cancels an active resize. Enter sends, except during IME composition.
Input height is local UI state, bounded to preserve room for conversation.

## Evidence and user validation

The 2026-09-16 practice-naming follow-up passes 28 backend learning/gallery tests,
130 frontend unit tests, typecheck and 13 isolated Tutorial browser tests. These
cover gallery removal/rename discovery, path collisions, unchanged saved progress,
custom names during polling, explicit conflict confirmation and preservation after
starting-mesh failure. Browser creation/mesh requests are mocked; backend fixtures
are temporary. The original interaction validation below remains historical.

- 129 frontend unit tests pass, including coincident labels, control avoidance,
  deterministic ordering, screen bounds and an inlet hole's representative face.
- 70 targeted backend tests: 45 pass, 25 existing OpenFOAM integration skips.
  Real HTTP endpoint tests intercept the AI and geometry executor, proving short
  annotation/planner/edit requests receive saved Harness constraints, ordinary
  Cases do not, malformed markers reject and provider failure is not success.
- Nine isolated Tutorial/Co-Pilot browser tests cover drafts, annotations,
  creation/resume, top-edge pointer/keyboard resize, multiline scroll and IME.
- Two VTK browser tests cover actual camera pan/rotation, trackpad wheel, panel
  overlap, 2x device scale, viewport resize and reactivation, plus the existing practice's VTP
  preview. Cached source hashes are unchanged; no live mutation endpoint or
  external solver is called. Screenshots go to temporary directories.
- The existing reference browser test also passes, covering image/plain-text
  paste, attachment selection and Case-switch isolation with the textarea.
  Total browser result with the cached-Case opt-in enabled: 12 passed.
- Typecheck and Catalog consistency pass. Full backend discovery and a new
  AI-to-solver lesson run were not executed; historical unrelated baseline
  failures and incomplete full lesson acceptance remain documented in JOURNAL.

The user reported usability failures in the real practice. No engineer has yet
been observed completing the entire revised roof/probe/3 s workflow. Automated
browser evidence and a real cached mesh are not substitutes for that acceptance.
Next user check: move the camera while observing base/inlet, resize the input
from above, then submit the short roof annotation and review its actual result.

## Architecture impact

UI-only layout ownership stays in VtkMeshViewer and CoPilot. Shared deterministic
label positioning is a small pure utility. The existing learning module now
supplies Harness context to vision annotation, chat planning/continuation, and
the blockMesh AI editor; it does not execute tools or mutate Cases. The Action
Catalog and dispatcher remain the execution boundary, not the Harness document.

The implemented flow and file mapping are in
[`../architecture/flows/tutorial-mesh-ux.dot`](../architecture/flows/tutorial-mesh-ux.dot)
and [`../architecture/README.md`](../architecture/README.md).

## Reproduce

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest \
  tests.test_learning_tutorial tests.test_annotation_probe_intent \
  tests.test_blockmesh_import tests.test_action_contract \
  tests.test_harness_generalization tests.test_scene_defaults_characterization -v
cd frontend
npm run test:unit
npm run typecheck
npx playwright test tests/mesh-labels.spec.js tests/pool-fire-tutorial-ui.spec.js \
  tests/copilot-references.spec.js \
  --output=/tmp/ofw-label-composer-tests --reporter=line
```

The cached-Case browser test is opt-in: set `PREPFOAM_LABEL_PREVIEW` to an
existing `postProcessing/meshPreview/<snapshot>` directory containing `boundary/`
VTPs and `internal_planar.vtp`. It reads these files directly, never calls a
cache-generation endpoint, and verifies their SHA-256 hashes after inspection.

## Documentation

This support/error matrix, the implemented flow, the user tutorial, product
context, JOURNAL, TODO and CODEX_HANDOFF accompany the changes. No model-version
or physics capability is promoted by a UI test.
