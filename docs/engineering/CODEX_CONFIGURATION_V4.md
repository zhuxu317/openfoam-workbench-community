# Workspace Configuration v0.4

## Boundary

The Linux backend owns saved engineering drafts. Codex and the browser's
**Engineering draft** button use the same Catalog, schema and execution service.
No browser automation or nested model is used for business operations. Computer
use remains useful for viewing/selecting/inspecting, not bypassing validation.

Implemented is distinct from authorized and ready. `/codex-bridge/catalog?case_id=...`
reports per-action availability, reasons and schemas. A workspace grant covers
only direct non-symlink Cases under that server's authorized Cases root. An
unknown profile can be recorded in a draft, but is not a supported compute profile.
The only authorized seed template currently exposed by the plugin is mesh-smoke;
other templates can first become workspace Cases through existing authorized UI
initialization, then be cloned by Case ID. No arbitrary template path is accepted.

## Contract and APIs

Configuration v1 is in `.prepfoam_configuration.json`; its Pydantic schema is
`core/case_configuration.py:Configuration`, returned by Catalog. It stores named
material, ignitor, sprinkler, film and monitor intentions. Parameter values carry
units, paper/derived/user/example/unknown status, source, page and notes. Unknown
requires null; paper/derived requires source. These validate structure/provenance,
NOT kinetics, thermodynamics or a complete version-specific physics bundle.

Current source also accepts configuration v2 with optional `geometry_groups`:
stable group IDs, display names, exact box member IDs and optional semantic
roles. v1 files round-trip unchanged; their Body groups can be inferred in the
browser from uniquely assigned, explicit material geometry targets without
rewriting the Case. v2 group membership is authoritative, including an empty
list. v2 materials may target `group:<group_id>`; missing group references are
rejected, and the browser expands exact members for display without generating
physical material regions. Neither group membership nor visual box names
creates an OpenFOAM patch.
The Geometry and BC boundary list reads an existing `polyMesh` boundary catalog
only when the mesh's principal files are present; this is not a `checkMesh`
qualification. Saved ignitors/sprinklers remain Draft and have no native inlet
or parcel source until a validated version adapter generates them.

- `POST /codex-bridge/cases`: blank, clone-inputs or legacy mesh-smoke. New preset
  requests use workspace-scoped names and request IDs, return stable Case IDs.
- `GET /cases/{id}/configuration`: actual saved JSON plus current revision. Export
  its `configuration` field and import through save_case_configuration; schema
  version and content are validated, not a descriptive attachment.
- `POST /execute`: save_case_configuration or edit_case_inputs, plus unchanged
  legacy set_controldict/generate_blockmesh operations. Existing Case writes
  require case_id, expected_revision and request_id. One operation per request.
- `GET /requests/{request_id}`: original outcome for this connection, including
  creation. Same ID and payload returns the recorded response, not a second write.
- `GET /cases/{id}/snapshots/{operation_id}`: owned before-images for reviewed
  recovery; no unauthenticated paths or automatic destructive restore.
- `GET /cases/{id}/check`: shared read-only static inspection, never a model or job.

The MCP tools expose these routes explicitly. A 0.4 plugin connected to a 0.3
server does not acquire 0.4 capabilities; inspect the server version and Catalog.
Protocol 2 pairing/refresh credentials remain compatible. Old REST creation with
no preset still means mesh-smoke; the new MCP tool defaults to blank. Old actions
retain their payloads/guards. New actions need server 0.4. No automatic migration
of existing Cases is performed.

## Geometry and State

The current deterministic compiler accepts named boxes, coordinates/dimensions
and a containing domain in metres. It emits numerical OpenSCAD and bounded
Three.js primitives. Only this generated grammar is run in a temporary directory,
with a 25-second timeout and 500-box/coordinate limits. No imports, arbitrary
Python, uploaded scripts, GUI automation, model call or AI repair is permitted.
CSG export success is NOT mesh validity or overlap certification. General
OpenSCAD can be stored/reviewed through input editing, but is not executed by
this interface. A filesystem path allowlist is not claimed to sandbox programs.

Geometry changes require preview then exact revision/payload apply with its
preview_id. Non-geometry draft previews report `unchanged_geometry` without
invoking OpenSCAD and can be saved with the same revision/request-ID guard.
The workflow
metadata is a viewer projection, not a second editable physics truth. Reload and
reconnection read the server; unsaved browser drafts block automatic replacement.
Legacy workflow checkpointing rejects managed draft edits instead of overwriting
canonical data or filling defaults. Use the Engineering draft editor for them.

All managed drafts remain **configuration saved / dictionaries stale or absent /
regions not generated / mesh stale or absent / not runnable**. Preparation and
solver/mesh launches are blocked on this path until a future explicit compiler
validates the intended physical scope. This release does not make Ren2017 a
validated or runnable model. Existing mesh/results are not deleted by saving.

## Clone and File Policy

Clone copies bounded regular input files only (up to 10 MB/2,000 candidates):
allowed dictionaries under system/constant/0, freeform.scad and versioned configuration.
It does not copy polyMesh, time results, processor directories, postProcessing,
logs, jobs, identities or trust records. Symlinks/hardlinks in selected inputs
are rejected; external references are not resolved. General CAD/STL dependencies
and legacy browser-only material/device state are not cloned by this limited
input adapter. The response identifies omitted sample files and policy. Copying
does not qualify the destination to execute or overwrite its source.

Text input edits allow freeform.scad or identifier-named dictionaries at one/two
levels under 0/system/constant; no metadata, polyMesh, absolute/traversing paths,
scripts or binaries. OpenFOAM directives, dynamic code and libraries are rejected.
An edit marks the Case as an unprepared managed draft, even if old results exist.

## Transactions and Recovery

Schema, scope, idle state, source/target revisions and preview identity are checked
before writes. Before-images and persisted operation IDs are outside the Case in
the private workspace state store. Each file uses atomic replace with fsync and
pinned no-follow directory descriptors. Cooperating readers/writers take the
same Case lock. Detected write failure attempts compensation; response is failed
only if the previous revision is restored, otherwise partial_failure.

This is NOT a crash-atomic multi-file filesystem transaction. An interrupted
started operation returns unknown and is never replayed automatically. Inspect
its before-image and actual inputs before a new reviewed recovery request.
External tools/legacy endpoints do not all honor the cooperative lock. Never
claim a universal transaction across them. No arbitrary restore/delete endpoint
is exposed. State DB and snapshot directory require normal server backup/access
controls; plugin packages contain neither.

## Reproduction

The 2026-09-20 local source check used the supplied PDF, SHA-256
`c687bb32aea3df7330496b8e1f2eba15d92e954cfa8addcf40c8f8cc2c7e055b`.
Section 2.3/Table 1 (p. 697) and Fig. 1 support the recorded observations; the
1.07/1.05 conflict and slab-pallet simplification remain explicitly unresolved.
The paper is not copied into the source tree, fixture or plugin package.

Successful actual MCP/Chromium evidence: `/tmp/ofw-config-evidence-jgLeG7`.
`report.json` SHA-256:
`281f0acde5803ba416ef9007767276e5a2ceb84f00409d13b24fb3201c779b9a`.
It records the independent draft and its unqualified static state; screenshots
cover before/geometry/editor/reopen at desktop and 860 px. Earlier large-text
Playwright fill attempts timed out; keyboard insertion succeeded. No claim is
made that the large JSON editor has production-grade bulk-edit ergonomics.

Generate the acceptance input without touching any Case:

```sh
python scripts/ren2017_configuration_example.py /tmp/ren2017-v1.json
```

On an **isolated** configured development backend/UI, build the plugin, then run:

```sh
cd plugins/openfoam-workbench
npm run build
OFW_ISOLATED_TEST=1 OFW_BACKEND_URL=http://127.0.0.1:8017 \
  OFW_UI_URL=http://127.0.0.1:5177 OFW_CONFIGURATION=/tmp/ren2017-v1.json \
  node tests/configuration-live.mjs
```

This uses a fresh MCP identity/config, browser approval, new independent Case,
real OpenSCAD preview, apply/readback, UI refresh, browser configuration edit,
close/reopen and static inspection. No mesh/solver. It preserves its new draft
Case and screenshots/report, revokes only its identity and removes its temporary
client credentials. Existing Cases are not targets. Linux validation is not Mac
or Windows device acceptance.
