# ADR 0002: Bound FreeCAD parameter editing to Workbench primitives

- Status: Accepted
- Date: 2026-09-03

## Context

FreeCAD can expose document objects, properties, expressions, Sketcher
constraints and feature trees. Those interfaces are not a stable or safe
AI-facing contract. Imported STEP, IGES and BREP files generally contain B-rep
solids without the original design history. FCStd files may contain history,
but object names such as `Pad003` and indices such as `Constraint17` are
authoring accidents and may change after recompute or external edits.

OpenFOAM Workbench already creates box, cylinder, sphere, cone, pipe and
enclosure objects from a versioned declarative model spec. These objects have
stable semantic entity IDs and explicit metre-unit parameters independent of
FreeCAD's internal object tree.

## Decision

Allow parameter editing only for Workbench-created primitive records. Expose a
closed set of semantic scalar length names:

- box: `size_x_m`, `size_y_m`, `size_z_m`;
- cylinder: `radius_m`, `height_m`;
- sphere: `radius_m`;
- cone: `radius1_m`, `radius2_m`, `height_m`;
- pipe: `inner_radius_m`, `outer_radius_m`, `length_m`;
- enclosure: `inner_x_m`, `inner_y_m`, `inner_z_m`, `wall_thickness_m`.

The API validates entity ID, parameter enum, finite metre value and the
primitive's physical constraints. It updates the declarative model spec, runs
the isolated FreeCAD worker for a real preview, validates the output and patch
rematching, and applies only the exact current-revision preview. Apply creates
an immutable revision; Undo restores the prior model spec and artifacts.

Imported solids and boolean results are displayed as `imported_dumb_solid` or
`derived_boolean`, not editable parametric models. Position and orientation use
Transform3D rather than writable origin or axis properties.

## Deferred

- arbitrary FreeCAD object-property writes;
- arbitrary expressions or Python;
- generic Sketcher constraint creation or rewriting;
- references to transient `ConstraintN`, `PadNNN` or `FaceN` identifiers;
- claims that a history-free STEP solid has editable original CAD parameters;
- mutation of externally authored feature trees without a future versioned
  adapter and stable aliases.

Future adapters may allow an explicitly registered FCStd parameter alias, but
must define its schema, units, object identity, recompute behavior and topology
impact. It must use the same preview, revision, validation and rematching gates.

## Consequences

The initial feature is intentionally narrow but deterministic and testable.
AI actions cannot escape into FreeCAD's property graph. Imported CAD remains
editable through the explicit external working-copy workflow, while native
Workbench primitives support bounded AI-native iteration.
