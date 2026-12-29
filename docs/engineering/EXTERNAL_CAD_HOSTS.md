# External CAD host configuration and project selection

The user requested CAD-authoring handoff to FreeCAD, NX/UG or another installed
desktop tool. Solid modelling belongs to the native CAD application. Workbench
owns neutral-file intake, visible geometry/source review, CFD boundary assignment,
mesh preparation and result provenance. A blockMesh-owned geometry instead routes
to its actual blockMeshDict, including regional/legacy paths when declared.

## Configuration authority

Use **Project environment → External tools** to find FreeCAD or Fluent on the
Workbench host or register an application on another computer. The registry is
saved under the current installation's Case root in
`.prepfoam/external-tools.json`. It stores opaque tool IDs, the software and host
labels, and an observed or declared version. The parent Case directory remains
the authority for workspace isolation. Detection looks for known executables or
the standard macOS FreeCAD bundle. It does not start the software or acquire a
vendor license. Other hosts are recorded as file exchange profiles.

Click or drag a registered tool from **External tools** into the schematic.
A FreeCAD System accepts native source records and a separate STEP export.
A Fluent Meshing System accepts a legacy ASCII `.msh` on its mesh output.
Each card references the saved tool ID and carries the supported workflow to
the Codex conversation through a Case-scoped annotation. Resolve the saved
reference first, then use the native application on its registered host.
MCP manages the Workbench profile, exact card, and returned artifacts.
Vendor operations use an available local API or an explicitly connected tool.
An installation detection is not an automation or license attestation.

## Accept a geometry or mesh

- **FreeCAD:** preserve the native project, edit a working copy, and export STEP
  with its length unit. Register the export in **Files** and open the geometry
  review. The draft can be compared before Commit and Apply. Applying a changed
  geometry revision marks an existing mesh stale and retains its files.
- **Fluent Meshing:** export legacy ASCII `.msh`, register it with the original
  length unit, and select an installed OpenCFD runtime on the Workbench host.
  Preview performs `fluentMeshToFoam` and full `checkMesh` in a temporary Case.
  The review shows named Fluent zones and resulting OpenFOAM patch types.
  **Use this mesh** confirms that exact preview and publishes the mesh in a
  Case without saved mesh or results. The receipt is saved with the mesh and
  becomes outdated if the imported native mesh changes. Boundary fields
  still require review before solving.

For Mac acceptance, FreeCAD 1.1.3 changed a flange bore from 22 mm to 30 mm
on a copy and exported valid STEP solids. Workbench staged both exports,
then accepted the 30 mm revision in a test Case and flagged its old mesh.
The Fluent import path used a 16-cell channel in the legacy ASCII format.
OpenFOAM v2606 converted and checked it with inlet, outlet and walls intact.
Windows Fluent automation and NX adapter validation are future integrations.

References: [FreeCAD features](https://www.freecad.org/features),
[OpenFOAM blockMesh](https://doc.openfoam.com/2312/tools/pre-processing/mesh/generation/blockMesh/blockmesh/).
