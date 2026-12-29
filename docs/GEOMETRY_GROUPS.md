# Geometry Groups

## Product Boundary

Workbench uses typed named selections, not CAD assemblies or solver regions.
Body groups contain existing body IDs; Face groups contain existing native face
IDs. Groups cannot mix entity levels. Creating a Body group does not fuse its
members, make a cellZone, assign a material or change meshing participation.
Creating a Face group does not split a surface, create an OpenFOAM patch, or
assign a boundary condition. Imported surface splitting remains external CAD work.

This follows the distinction between named geometric selections and the physics
subsequently scoped to them. References consulted for this implementation:

- [ANSYS Named Selections](https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/wb_sim/ds_Named_Selections.html): named groupings of similar entities.
- [ANSYS Hide versus Suppress](https://ansyshelp.ansys.com/public/Views/Secured/corp/v251/en/wb_sim/ds_NS_using.html): hiding affects display; suppression affects solution participation.
- [COMSOL Explicit Selections](https://doc.comsol.com/6.4/doc/com.comsol.help.comsol/comsol_ref_visualizationselection.22.22.html): selections have a specified geometric entity level.

These references inform the Workbench design; they do not imply file-format
compatibility or implementation of those products' full selection systems.

## Interaction

- Right-click a Body or native Face in the Simulation Tree or Viewport and use
  Create Body Group / Create Face Group. Viewport face multiselection is retained.
- Name the group, search the member list and check the desired members. Creation
  defaults to the clicked/selected entities. Body/Face membership stays homogeneous.
- The Geometry groups panel contains one Face groups list, with an optional Body
  groups tab. Equivalent pre-existing display/CFD groups share one row rather than
  appearing in two lists. The original underlying records are not merged or deleted.
- Click a row name to select/highlight its members; the eye and isolate controls
  are viewport masks only. Expand a row to see members and user-group edit/delete
  controls. Renaming preserves group ID. Deleting a user group does not delete CAD.
- Existing CFD roles and suggested/stale/conflicting status come from the existing
  patch records. A new Face selection has no group-level BC assignment and is
  labeled Unassigned. Existing editable CFD patch controls remain separate in the
  expanded row or face context menu. Suggested inspection roles are not Mesh OK.
- Zero unassigned/conflict counts are hidden. Visibility/body/review filters live
  under the filter icon. Open enclosure and Show All remain available.

STL-only bodies without native faces can form Body groups; this does not fabricate
individual CAD faces from triangles. Existing geometry/mesh inspection remains
available for such bodies.

## Persistence and Identity

User groups are stored under the workflow's `geometryGroups` field, separate
from `geometry.params.cad_patch_manifest` and imported inspection records:

```json
{
  "geometryGroups": [
    {
      "group_id": "selection:<random-128-bit-id>",
      "name": "Equipment",
      "entity_kind": "body",
      "member_ids": ["existing-stable-body-id"]
    }
  ]
}
```

The existing workflow update/undo/checkpoint/export/load routes carry the field.
Case resets initialize an empty collection, preventing groups from leaking into
the next case. No new CAD worker, backend mutation endpoint, solver dictionary
writer or AI Action is introduced. Current Co-Pilot Actions are unchanged; do not
claim an automatic named-group authoring Action exists.

On topology changes, missing face IDs remain in the selection and are shown as
missing members. There is no name-based rematch or silent removal. Saving an
edited group requires explicitly removing/replacing invalid members. Body groups
resolve their existing body IDs to the body's current render surfaces, which is
different from a Face group's explicit, fixed membership.

## Appearance

Group colors are view metadata derived from stable group IDs. User Face selections
take precedence over imported display groups, then CFD-only groups. Body selections
provide fallback color where no face-level group applies. Equal-priority overlaps
use stable group-ID order. Named selections may overlap without constituting a CFD
assignment conflict; all relevant group choices remain available in the context menu.
One face can display only one base color; selection highlight temporarily overrides
it. The eight-color palette can repeat beyond eight groups, and changing the group
set can change collision-resolved palette allocation.

Group visibility masks do not overwrite individual face masks. Restoring a group
preserves previously hidden faces; Show All explicitly clears the masks. Visibility
does not enter the persisted physical workflow or affect export/solver inputs.

## Implementation and Checks

### Mesh Inspection

Geometry and Mesh background context menus offer Pointer, Body and Surface.
These are per-view inspection modes (Geometry starts in Pointer, Mesh in Surface).
Pointer leaves ordinary clicks to navigation; right-click still opens a context
menu. Surface keeps face-level selection. Body resolves ownership from the hit
visible surface; it does not raycast a hidden whole-body/block shell. The legacy
ThreeViewport block overlay remains illustrative, not a picking proxy. Hidden
ancestors, hidden faces and clipped STL faces are excluded from geometry picking.

Mesh Body selection uses explicit module/face membership and visible cell indices,
including a body represented by several boundary patches. If ownership cannot be
resolved, the menu explicitly offers the physical boundary Patch rather than
inventing a CAD body. A single imported FluidDomain stays one Body even when its
interior includes rack wall surfaces. Hiding those surfaces remains Surface mode.

Mesh mode reuses the same group identities and colors for boundary preview cells.
The display layer matches actual mesh polygons to unique axis-aligned rectangular
CAD planes (all polygon vertices within 0.01 mm of the plane and within its bounds;
CAD area must agree with the rectangle area). Curved, holed/trimmed, displaced,
ambiguous or unsupported surfaces remain unmatched. This is conservative geometric
association, not verified mesher lineage or proof of geometry/mesh equivalence.

The list supports highlight, hide, isolate and restore. Matched-face counts mean
faces with at least one matched preview cell, not percentage area coverage. With
the existing Data Center mesh, rack surfaces have matches on 40/40 faces; room
envelope 4/6, supply duct walls 13/16, supply inlets 2/4, return duct walls 16/16
and return outlets 4/4. Partial matches are explicit; remaining cells are retained
in the original Patch unless a group is explicitly isolated.

Click a boundary surface to select and color only its mesh cells, not its entire
physical Patch. Right-click selects the same surface and offers Hide Face, Hide
group, Hide boundary Patch and Show All. Hide Face uses a unique geometric match.
Without one, Hide surface selects the connected coplanar mesh cells around the
hit: shared full edges, consistently oriented normals within one degree, and all
vertices within 0.01 mm of the seed plane. This includes a connected ceiling with
duct openings, without filling holes or crossing perpendicular walls, hidden
cells, disconnected sheets or non-manifold junctions. Curved/nonplanar regions
can remain a single polygon; this is not a CAD rematch or a new physical group.
Group counts and the limits of geometric association above remain unchanged.
All overlapping matched groups are offered, not a guessed single owner. Background
right-click offers Show All. Escape, outside pointer-down, camera changes and
commands dismiss the menu. Camera dragging does not select a surface. Filtering
preserves a visible-to-source cell map and rebuilds vtkCellPicker's cell-offset
table; subsequent picks reach newly exposed surfaces rather than hidden geometry.
Mesh-cell masks are discarded when mesh data is rebuilt; no visibility is exported.

Original Patch actor identity and picking/Annotation names are preserved. Filtering
polygons and colors occurs only in an in-memory display copy. Internal slices,
full-cell edges and surface film are independent layers, not filtered volume zones.
Body groups currently resolve through their available native-face memberships;
STL-only bodies without a face mapping remain Unmapped. Geometry and Mesh share
memberships, not their transient visibility masks. New groups do not trigger mesh
regeneration, physical boundary edits or an AI call. Automatic AI-semantic group
suggestions are not implemented by this mesh-inspection change.

Future work: explicit mesher provenance and bounded CAD-tessellation matching for
curves/trimmed faces, with coverage/error audits and scalable worker execution.
Do not weaken the planar matching tolerance to claim full coverage.

- `frontend/src/utils/geometryBrowser.js`: typed membership validation, stable IDs,
  unified display projection, stale members and existing visibility masks.
- `frontend/src/components/GeometryGroupPanel.vue`: unified lazy-expanded lists.
- `frontend/src/components/Viewport.vue`: context menu, editor and view commands.
- `frontend/src/components/TreeNav.vue`: typed right-click entry points.
- `frontend/src/App.vue`: case defaults and snapshot/export persistence.

Unit tests cover type separation, duplicates, rename identity, stale IDs, colors,
body-to-render masks and independence from BC records. Browser tests exercise
the actual Data Center rendering and UI, replaying checkpoint responses rather
than writing to the user Case. A backend HTTP test runs checkpoint/load in a
temporary case and verifies original geometry/mesh inputs remain unchanged.
