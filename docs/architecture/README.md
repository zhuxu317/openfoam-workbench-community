# Living Architecture

These diagrams document executable boundaries rather than product aspirations.
The DOT sources are authoritative; rendered SVG files are verification artifacts
and are not committed.

## Diagrams

| Diagram | Scope |
|---|---|
| `current-system.dot` | Implemented request, Action Catalog, dispatcher and Case-mutation boundaries |
| `target-system.dot` | Catalog-based semantic Actions plus the still-planned version-adapter boundary |
| `flows/action-execution.dot` | Detailed validation, capability, dispatch and error flow for one proposed Action |
| `flows/tutorial-mesh-ux.dot` | Implemented short Tutorial requests, saved Harness context, existing execution gates and display-only mesh labels |
| `flows/codex-bridge.dot` | Workspace authorization, owned SSH, explicit Case revisions and bounded shared operations |

## Node-to-file map

| Diagram node | Implementation |
|---|---|
| Co-Pilot UI | `frontend/src/components/CoPilot.vue` |
| Codex workspace connections / view sessions | `frontend/src/components/CodexConnection.vue`, capture in `Viewport.vue` |
| Continuous task/page binding and exact display acknowledgement | `backend/core/interaction_sessions.py`, `frontend/src/lib/workbenchInteraction.js`, `App.vue`, `StlPreviewCanvas.vue`, `ThreeViewport.vue`; see `docs/engineering/CODEX_CONTINUOUS_LINK.md` |
| Dimension/object references and unsent draft | `ReferenceLabel.vue`, `ReferenceActions.vue`, `CodexReferences.vue`, `frontend/src/utils/interactionReferences.js`; routing in `App.vue`, draft append in `CoPilot.vue` |
| Persistent grants / guarded operations | `backend/api/codex_bridge.py`, `backend/core/plugin_workspace.py` |
| Shared configuration v1 / bounded deterministic geometry / snapshots | `backend/core/case_configuration.py`, `frontend/src/components/CaseConfiguration.vue`; see `docs/engineering/CODEX_CONFIGURATION_V4.md` |
| Shared dictionary parsing and validated writes | `backend/core/solver_sources.py`; HTTP adapters in `backend/api/solver.py` |
| Cooperative Case locks, revision and busy guards | `backend/core/case_access.py` |
| Detached bounded mesh worker | `scripts/plugin_mesh_job.py`, existing blockmesh backend and jobs registry |
| Plugin setup / SSH / private credentials | `plugins/openfoam-workbench/scripts/setup-host.py`, `setup.mjs`, `connection.mjs` |
| Portable Codex plugin / MCP | `plugins/openfoam-workbench/plugin.json`, `mcp.json`, `scripts/server.mjs` |
| Plan API and action validation | `backend/api/chat.py` |
| Pydantic Action models and `ACTION_CATALOG` | `backend/core/actions.py` |
| Static solver capability profiles | `backend/core/solvers.py` |
| FreeCAD geometry capability profile | `backend/core/freecad_geometry.py` |
| FreeCAD worker and CAD patch manifest | `scripts/freecad_worker.py` and `.prepfoam/freecad/patches.json` |
| FreeCAD revision store | `backend/core/freecad_revisions.py` and `.prepfoam/freecad/revisions/` |
| FreeCAD semantic entity names | `backend/api/freecad.py` and revisioned `.prepfoam/freecad/entity-names.json` |
| FreeCAD topology previews | `backend/api/freecad.py`, `scripts/freecad_worker.py` and `.prepfoam/freecad/previews/` |
| FreeCAD external exchange | `backend/api/freecad.py`, `.prepfoam/freecad/working-copies/`, `sources/` and revision `source-ref.json` |
| FreeCAD parameter policy | `docs/adr/0002-bounded-freecad-parameter-editing.md` and `backend/core/freecad_geometry.py` |
| Generated frontend metadata | `frontend/src/generated/actionCatalog.json` |
| Explicit frontend handlers | `frontend/src/lib/agent_dispatcher.js` |
| Catalog exporter | `scripts/export_action_catalog.py` |
| FastAPI operation endpoints | `backend/api/` |
| Example Cases registry | `backend/core/example_cases.py` and `backend/api/case.py` |
| Workflow state | `frontend/src/utils/workflowState.js` and Vue component state |
| Lesson JSON / saved marker compiler | `harness/tutorials/pool_fire_2d.json`, `backend/core/learning_tutorial.py`, Case-local `.prepfoam/learning.json` |
| Annotation / blockMesh AI editor | `backend/api/vision.py`, `backend/api/blockmesh.py` |
| VTK projection / screen-space label layout | `frontend/src/components/VtkMeshViewer.vue`, `frontend/src/utils/viewportLabels.js` |
| Case files and results | OpenFOAM Case directories selected by validated backend endpoints |

`ACTION_CATALOG` is authoritative for Action identity, model reference,
execution target, description, section/node metadata, capability requirements
and handler requirements. The generated JSON contains only serializable
metadata. JavaScript execution functions remain explicit because they perform
stateful UI and HTTP operations that cannot be safely generated from metadata.

The public Action vocabulary is version-independent. The current capability
check resolves physics requirements against static solver profiles and bounded
CAD requirements against the active FreeCAD geometry profile. A version
adapter is an explicit future boundary; no general adapter is implemented or
implied by these diagrams.

The CAD vocabulary deliberately separates revisioned geometry metadata from
ephemeral presentation. `cad.rename` creates a revision, `cad.set_visibility`
changes only Three.js state, and `cad.validate` is a read-only artifact/shape/
patch audit.

## Verification

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd \
  python scripts/export_action_catalog.py --check
dot -Tsvg docs/architecture/current-system.dot -o /tmp/prepfoam-current.svg
dot -Tsvg docs/architecture/target-system.dot -o /tmp/prepfoam-target.svg
dot -Tsvg docs/architecture/flows/action-execution.dot -o /tmp/prepfoam-action.svg
dot -Tsvg docs/architecture/flows/tutorial-mesh-ux.dot -o /tmp/prepfoam-tutorial-mesh.svg
dot -Tsvg docs/architecture/flows/codex-bridge.dot -o /tmp/prepfoam-codex-bridge.svg
```

The [Tutorial interaction contract](../engineering/TUTORIAL_INTERACTION.md)
records support scope, failure/recovery behavior and actual evidence separately
from pending real-user end-to-end acceptance.

The v0.5 bridge uses a persisted, hashed workspace grant and short renewable
sessions, independent of the selected Case or optional browser view. It reuses
the existing Action Catalog, validated dictionary writer, staged blockMesh and
persistent job registry. Versioned engineering configuration and bounded input
edits supplement set_controldict and bounded generate_blockmesh; physical draft
compilation remains deferred. Explicit task/page routing is distinct from grant
identity and optional screenshot sharing. The plugin owns SSH tunnels and
private client credentials, not the browser or CFD process lifetime. UI source
writes/checkpoints and plugin operations share cooperative revision/lock guards.
This is not a transaction over every legacy endpoint or arbitrary external file
writer. Case state is server-owned; drafts/camera/selection are session-owned.
Dictionary parsing, source models, installed-profile validation and atomic
dictionary replacement now live in `core/solver_sources.py`, not an HTTP route
borrowed by the plugin. Case access guards live in `core/case_access.py`, not the
authorization repository. Solver bootstrap remains in the existing API pipeline.
The parser's existing limitations, defaults, global serialization and on-disk lock
location are deliberately unchanged. See
[first cleanup increment](../engineering/ARCHITECTURE_CLEANUP.md).
The static inspection path is separate from mutation: `api/codex_bridge.py`
authorizes Case reads, `core/case_inspection.py` snapshots bounded inputs and
delegates to `core/case_check.py`. `core/plugin_workspace.py` stores reports
outside Cases. `CaseReadiness.vue` owns presentation only; saved state and report
freshness come from the server, and `CodexConnection.vue` supplies explicit view
and recent target identities. Setup/config tools live in the plugin's
`scripts/{server,connection,setup}.mjs` and `setup-host.py`. No new physics registry
or general transaction system is implied. See the plugin README and
[daily workflow contract](../engineering/CODEX_DAILY_WORKFLOW.md) for evidence and
limits.
