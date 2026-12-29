# Guide a sampling location in Codex

## Choose a point or section

The user may add coordinates, a marked screenshot, or a model feature to
the Workbench annotation before sending in the current chat. Use that input
first. With a bare request, ask a selectable question in Codex or use
`workbench_sampling_questions` before reading
the reference. The tool returns a placement choice and optional position text.
For a screenshot choice, ask for the attachment only if it is missing. Keep
the selected method and ask only for missing engineering details.

Resolve the exact Workbench reference and follow the user's requested action.
Use the reference's Case and input revision. Read the current Case and its
available actions. Use `workbench_execute` with `preview: true` and
`action: {kind: "post_processing", command: {mode: "catalog"}}` to obtain the
saved definitions and sources. Resolve any changed Case, input revision, source
or region with the user before preparing coordinates.

Offer these choices in the user's language when placement is still open.
For a clear coordinate request, proceed with the supplied information.

1. **Coordinates**. Ask for `(x, y, z)` in metres. For a section also ask for the
   plane normal or an axis, such as an XY section at `z = 0.02 m`.
2. **Screenshot**. Ask the user to attach or annotate a view. Read the saved
   geometry or mesh reference and turn indicated features into candidate
   coordinates. Ask for depth, orientation, scale or a known feature wherever
   the view is ambiguous. Keep estimated coordinates explicit.
3. **Other**. Accept a named patch, a model feature, or a relative placement such
   as midspan. Use matching geometry evidence to resolve it in Case coordinates.
4. **Skip**. Close the request without staging or saving anything.

Check the intended source and region in the current catalog. Record that
source's `mesh_bases[region]` exactly, using the empty string if a mesh basis is
unavailable. OpenFOAM's default region is represented by `""`; a named region
must use its literal native name. When available, use verified spatial evidence
to check units, bounds, and physical meaning. Distinguish a bounding-box check
from a check that the point lies in a fluid cell.

## Review the exact placement

Present the location's name, coordinates, source and region and, for a section,
its normal. Establish enough details with the user to prepare a proposal. For
normal interactive work, use the task-scoped bound Case described in the main
skill. If the connected action catalog advertises `stage-location-review`, use
the existing `post_processing` action with these command fields.

| Field | Value |
| --- | --- |
| `mode` | `stage-location-review` |
| `document_revision` | The returned `plan.revision`. |
| `review_revision` | The returned `location_review.revision`, or `""` if there is no record. Confirm intent before replacing a different unresolved proposal. |
| `location` | A unique `id`, `name`, `kind` (`point` or `plane`), `source_id`, `region`, metric `origin`, and exact `mesh_basis`. A plane requires `normal`. |

Use `preview: true` to validate without staging, then a new request ID with
`preview: false` to publish the pending reference. This stages one pending
reference per Case. Ask the user to open **Sampling Locations → Preview Codex draft** and
locate it on the available geometry or mesh. A point marker or reference plane
shows placement. An exact containment check or extracted result requires separate
evidence. If the connected server does not advertise staging, present the proposal
in chat and use only the review capabilities it actually offers.

## Save after confirmation

After the user explicitly approves the exact coordinates and section normal in
chat, re-read the catalog. The Case input revision, saved plan revision and
pending review revision must still match. Retain the entire saved plan and
append the exact approved `location_review.location` to its `locations` list.
Use `post_processing` with `mode: "save"`, that `document`, both
`document_revision` and `review_revision`, and a fresh request ID. Preview the
same document first. Save using `preview: false` and `confirm: true`. If a
revision changed, re-establish the proposal and ask for confirmation again.

Verify the saved definition by reading the catalog once more. Workbench refreshes
clean views and keeps conflicting local drafts available for review. Saved
definitions record sampling intent. Native sampling preparation, execution, and
measured outputs are separate operations.
