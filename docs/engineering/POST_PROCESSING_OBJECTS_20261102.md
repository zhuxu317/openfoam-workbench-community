# Post-processing objects for external Codex collaboration

This feature groups sampling locations with their quantities under one Results
entry. The user reviews a named section or point, its position and statistical
meaning, rather than navigating separate Definitions/Data/Sources tabs. Existing
semantic routes remain usable; persisted schema and native inputs are unchanged.

The default object view shows coordinates, associated quantities and their output
status. Position editing and native references are folded. Multiple quantities
reuse one stable location ID. Unknown fields and operations remain editable and
are not converted into another model. Single-source pickers are omitted.

Selecting a location publishes a Case-scoped preview to the actual geometry and
VTK result viewers. Plane geometry is the intersection with the displayed bounds,
including thin/planar source bounds; it is a spatial reference, not an extracted
fluid sampling surface. Points retain their literal coordinates. Geometry can
highlight literal patch names after source checks; VTK plane/point references are
supported. A different Case/source/region, a changed mesh binding, invalid vectors
or unresolved patches prevents inappropriate overlays. Historical owned results
remain reviewable in their existing data tables; this feature does not add a VTK
adapter for an owned result source that the viewer cannot already display.

Object-driven Results navigation uses read-only display inventory. It never
calls automatic VTK conversion or creates sampling, mesh or solver jobs. Missing
display assets stay unavailable; the existing explicit Export workflow remains.
The source correspondence warning remains visible in English and Chinese.

Saving persists Workbench definitions only. A table's existence is labelled as
observed output requiring correspondence review, never verified sampling. A table
with an ambiguous ID across sources cannot be borrowed from another run. Native
function-object generation, native sampling execution and quantitative validation
are separate future work and are not implied by a saved section or a blue plane.

The existing exact-preview save, document/input revisions, browser recovery,
export and conflict refusal remain. Bounded five-second definition reads refresh
clean state after external Codex saves; a local draft instead causes a visible
conflict. Obsolete Case and pre-save poll responses are ignored. Scene-only
updates merge without overwriting local location/quantity edits; concurrent edits
to the same definitions retain the draft for explicit review.
