# Custom Systems — 0.11.9

Project → Add System creates a reusable type and a separately identified instance.
Use Installed type for repeated CAD generators, solver requests or reports.
The saved Case remains the project scope; this release does not implement a
multi-Case project or execute third-party adapter code.

## User workflow

1. Open a saved Case, then Project → Add System. Create a type, import a local
   manifest, or read a public GitHub root `system.json` at a full commit SHA.
2. Choose a name, category and typed input/output. Parameters are optional. Only
   explicit numeric Design variable selections participate in the request.
3. Double-click a custom card to open its own reusable workspace tab. Settings,
   Files and Agent & Source share the existing property-row style. Save System
   persists this document without preparing native dictionaries or starting jobs.
4. Set the operating host and dimensions. Copy agent request or export exchange
   JSON. The external host/tool must actually be connected to operate software.
5. Register an export with source units. The receipt stores SHA256, size, immutable
   source bytes and the saved parameter snapshot. Parameter changes mark prior
   exports stale. Registration records provenance, not CAD or CFD validity.
6. Open geometry draft explicitly imports supported neutral geometry into Studio.
   Existing Commit/Apply adopts geometry; downstream mesh and boundary review
   remain separate. Native CAD files are retained, not parsed as neutral geometry.

Refresh loads saved Systems. Dirty drafts are retained per Case and browser tab.
Concurrent saves produce a conflict and retain the local draft for export or
explicit replacement. Delete is available on each card, in its right-click menu, or with keyboard
Delete. It saves immediately. Custom instances are archived with all settings and
export receipts; builtin cards leave the diagram through the hidden_systems list.
Undo delete and Removed systems / Restore remain available in the canvas toolbar.
Unrelated parameter drafts stay local. Removal does not delete Case files or stop
tasks. Existing documents without hidden_systems default to an empty list.

## Contract and code ownership

`backend/core/system_catalog.json` owns builtin labels, ports and group metadata;
`scripts/export_system_catalog.py` exports its frontend copy, with a drift gate.
Existing native state adapters still determine their own readiness. Custom types
do not inherit solver qualification from a declared category.

`backend/core/custom_systems.py` validates the declarative contract. A manifest
has schema/version/id/name/category/icon, file_exchange adapter, min_workbench,
typed ports, typed parameter declarations, optional native expression binding,
agent notes and license. Notes are reference content, not trusted instructions.
No commands, credentials or executable entrypoints are accepted.

The independent `.prepfoam/systems.json` document contains pinned manifests,
instances, typed connections, positions and immutable file receipts. It has its
own compare-and-swap revision and native-input revision guard. Files are stored
under `.prepfoam/system-artifacts/<instance>/<receipt>/`. Graph validation checks
directions, types, one source per input and cycles. Connections describe exchange
dependencies; they do not automatically transfer data or regenerate anything.

GUI endpoints live in `backend/api/systems.py`; the shared generic plugin action
is `custom_systems`, with catalog/save/request/record modes. Harness returns the
same document. Resolve the exact Case, then request the exact instance before
using external tools. Save/record support preview and idempotent request IDs.
An agent records only an allowed filename from that instance's Case-owned inbox;
arbitrary paths and shell commands are not accepted by this action.

Frontend controller `customSystems.js` owns recovery, CAS and async Case guards.
`CustomSystemPanel.vue` owns the three-tab editor; ProjectSchematic only hosts its
creation dialog, cards, links and layout. `CustomSystemWorkspace.vue` is a separate
lightweight workspace. The main native solver/VTK workspace is not mounted there.

## Community contributions and limits

Start with `examples/system-plugins/external-cad/system.json`. Distribute only a
manifest and documentation; pinned Git import reads a bounded JSON file without
executing repository contents. Review field semantics, units, port types, licensing
and reference notes. Attach evidence for any claimed native software capability.
Private repositories and executable adapters require a later explicit integration.

Automatic parameter sweeps, CAD feature-tree reconstruction, desktop CAD launch,
license detection and automatic graph execution are outside this release. Host
selection records where a task is intended to run; it is not a connectivity check.
Build123d remains the sole Workbench geometry-generation source. External CAD
exports enter the same Studio draft/active-revision workflow.
