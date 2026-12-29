# STL boundary regions and external CAD

## Product decision (2026-11-05)

Geometry offers **Boundary regions / 边界区域** for STL Bodies without native
CAD Faces. Select an actual flat surface or visible triangles, give the region
a meaningful name and mesh role, review the colored preview, then confirm.
Codex and the GUI use the same strict `surface_regions` Action. A generated
proposal is a draft until the engineer explicitly selects and confirms it.

External CAD remains responsible for shape changes, exact new feature edges,
surface cutting and complex topology. Workbench labels existing triangles; it
does not reconstruct CAD. The former angle/radius growth panel retired on
2026-09-05 stays removed. Its old `surface.partition_preview`,
`surface.partition_apply`, `/surface-partitions/*` and Annotation payloads
remain unsupported rather than being silently translated.

## Engineer workflow

1. Open Geometry → Boundary regions. Select the exact Body. Native Faces retain
   their existing workflow; display-only or disabled Bodies are excluded.
2. Rotate or use ±X/Y/Z to inspect the front or back. Pick a flat surface, box
   select visible triangle centroids, or add/subtract individual triangles.
   Optional coordinate limits trim a selection by centroid.
3. Name the selection, record its purpose and select wall/inlet/outlet/symmetry.
   Click a named group to inspect/isolate it; Add/Subtract edits that group.
   Rename, delete and undo are available. Unassigned triangles need a named
   remainder; overlaps, missing regions and conflicting names block preview.
4. For AI proposals, choose **Find proposals**, then explicitly open the desired
   proposal for this Case, Body and revision. Never infer topology from pixels
   or adopt a global latest proposal. The GUI displays its actual triangles.
5. Review area and actual vertex bounds. Spatial limits select **whole original
   triangles**. Requested bounds can differ from the actual area and extent;
   this release neither cuts triangles nor claims an exact rectangular zone.
6. Confirm that inlet/outlet faces bound the intended fluid domain. A solid
   vehicle face or a solid plate face alone is not a fluid opening. Unknown or
   solid intent blocks saving inlet/outlet roles.
7. Confirm and save. Cancel closes the draft without changing saved assignments.
   Reopen to read the saved labels. Previous saved labels can be restored as a
   draft and require a new preview/save. Changed source triangles require a new
   reviewed mapping; stale and legacy unmapped assignments are read-only here.
8. Regenerate the mesh separately. Read the **actual** emitted Patch names,
   types and nonzero face counts, then configure field boundary conditions on
   those names. Region role, mesh Patch type and field BC are distinct values.
   Saving labels does not write field files or certify mesh/solver readiness.

Names use the retained OpenFOAM identifier rules and are unique across all
Bodies, saved region names and reserved exporter patches. Source coordinates
are displayed as imported; verify units before interpreting area. The bounded
interactive reader currently accepts at most 100,000 finite, nondegenerate
triangles per Body, in ASCII or binary STL.

## Reviewed GUI state and selection bounds

The named remainder retains its wall/symmetry role through AI proposals, saved
reads, preview/apply, history and undo. Its role is explicitly editable.
Requests lock the full editor, including viewport gestures and mode controls.
Only an applied response with a valid revision reports a successful save.
Unknown/failed receipts retain the draft and original request ID; Check original
save queries that same idempotent operation. Read saved labels is separate and
does not replace the draft or claim success. Unknown outcomes prevent editing.

Box selection uses original-ID-preserving BVH first-hit visibility, yields to
animation frames, and supports cancellation. A5s budget aborts and discards all
partial selection results; zoom/isolate a smaller area before retrying.

## Storage and guards

- Original STL bytes are never rewritten. Preview artifacts and manifests are
  independent, UUID-scoped, source-hash-bound files under
  `.prepfoam/surface-partitions/previews/`.
- A server-side digest pins each preview's Case, Body, revision and content.
  Apply validates that pin, source hash, artifact checksum and parent revision.
- `current.json` and revision history retain the existing exporter format.
  Metadata and current assignment replacement are compensated on write failure;
  failed/unknown operations do not claim success. Retry the same request ID after
  a lost response and read its persisted status rather than creating a duplicate.
- Case locks/revision checks and the active-job guard protect writes. Applying
  marks mesh inputs stale. Existing field BC files remain unchanged.
- `backend/core/surface_partitions.py` retains saved-region export/checksum and
  nonempty Patch/type audits. Existing records are preserved. A changed source
  cannot silently fall back to an unpartitioned mesh.

## Typed contract and acceptance

Read the `surface_regions` command schema from the Action Catalog. Use exact
Case identity/revision and Body name with `mode=inspect`, then `mode=preview`
with the returned source hash. Selectors support plane, edge-connected normal
regions, spatial boxes and explicit source triangle IDs. Read bounds, areas,
remainder coverage and pending intent before `mode=apply` with the exact
`preview_id`, `preview=false`, `confirm=true` and a new request ID.

The plugin exposes `workbench_surface_regions`; installed plugin replacement
is a separate release/deployment action. The GUI API is `/surface-regions/`
with `context`, `proposals` and `command`. Both paths share the authoring core.
Images express intent; selectors and actual source triangles establish topology.

Use the [browser and backend tests](TESTING.md) for source-selection regressions. Review native mesh quality separately.
