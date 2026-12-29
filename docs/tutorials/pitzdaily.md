# pitzDaily dictionary-first Tutorial

This first-stage Tutorial integration targets the official OpenFOAM v2206
`incompressible/simpleFoam/pitzDaily` case. PrepFOAM copies the source inputs;
it never edits the installation under `$WM_PROJECT_DIR`.

## User workflow

1. Choose **Templates → simpleFoam → pitzDaily** and provide a new case name.
2. PrepFOAM copies only `0/`, `constant/`, and `system/`, records source hashes
   in `.prepfoam/tutorial-source.json`, and loads the copy.
3. PrepFOAM recognizes the Case as confidently 2D. If the copy has no formal
   mesh, entering its initial Geometry workflow immediately stages `blockMesh`
   and `checkMesh`, atomically installs the validated `constant/polyMesh`, and
   opens the real Mesh view. There is no intermediate no-mesh choice screen.
   The redundant Geometry tab is disabled; the authoritative source remains
   `system/blockMeshDict`, never OpenSCAD.
4. Under **Geometry › Parameters**, edit inlet height, backward-step depth,
   inlet extension, contraction start, overall length, outlet height or 2D thickness. Hovering
   a row highlights the matching dimension in Mesh. **Apply dimensions &
   preview mesh** validates a temporary copy, atomically updates only numeric
   vertex tokens, and rebuilds a temporary Mesh Preview without replacing the
   formal `constant/polyMesh`.
5. Use **Open blockMeshDict** for advanced edits. Saving
   marks the Geometry Preview and any existing mesh stale; it does not run
   `blockMesh` or overwrite `constant/polyMesh`.
6. **Validate / Preview changes** runs `blockMesh -write-vtk` in an isolated
   worker copy. The last valid preview remains available if validation fails.
7. **Preview Mesh** stages `blockMesh` + `checkMesh` and renders the temporary
   mesh without changing the case.
8. After later dictionary edits, **Generate Mesh in Case** remains available
   for intentional regeneration and asks before replacing an existing mesh.
   Only a staged Mesh OK is atomically installed; the old mesh is backed up.
9. Mesh boundary surfaces are always shown. Mesh Display can additionally
   toggle boundary-face edges, Patch names and dimension annotations.
   Right-click a Patch edge/name to jump to its related parameter or existing
   Boundary Condition editor.
10. Boundary Conditions show mesh patch type separately from each field's
   `boundaryField` type. Click a `0/<field>` row to edit it. The
   `frontAndBack` field entry is required to remain `empty`.

## pitzDaily facts used as acceptance criteria

| Item | Expected |
|---|---:|
| Source vertices | 22 |
| Hex blocks | 5 |
| Coarse boundary faces | 20 |
| Patches | 5 |
| Scale | 0.001 |
| Active plane | XY |
| Empty/extrusion axis | Z |
| Extrusion cell count | 1 |
| Original mesh cells | 12,225 |

The patches are `inlet:patch`, `outlet:patch`, `upperWall:wall`,
`lowerWall:wall`, and `frontAndBack:empty`. `frontAndBack` remains in the patch
catalog but is hidden by default in the face-on Mesh view.
The default Mesh camera is a true orthographic +Z view of the XY plane;
the shared orientation controls can still rotate into the thin 3D extrusion.

In VS Code Remote, reload the window after installing a rebuilt VSIX. Tutorial
creation is enabled only in a trusted workspace; **Open blockMeshDict** uses
the native remote text editor, and saving the file notifies the Workbench that
its derived preview and any older mesh may be stale. If an official pitzDaily
copy is moved to a different trusted workspace path, the first confirmed
preview/generation request validates its source provenance and topology, then
registers that new path persistently. In an untrusted workspace, use
**Workspace: Manage Workspace Trust** first.

In browser mode, create the copy through **Initialize from Tutorial** so it
retains the source path and full input fingerprint. Backend startup registers
configured, version-matched Tutorial installation roots. This also lets older
PrepFOAM Tutorial copies be adopted when their recorded fingerprint still
matches the live source; a normal Case merely placed under `data/cases` does
not gain trust. Changing a dimension after adoption does not invalidate trust.

## Delivered verification cases

- `data/cases/pitzdaily_prepfoam_pristine`: copied input only; no polyMesh.
- `data/cases/pitzdaily_prepfoam_mvp`: the first block's in-plane cell count
  was changed from 18 to 20, producing 12,285 cells. Its inlet velocity in
  `0/U` was changed from 10 to 11 m/s to verify atomic field editing.

Both are user case copies. The official source SHA-256 remained
`6f1a530f010a4a97cd9feab14a37cf1579bfbfa44d223c6c5e47e79854a6a5f5`.

## Security boundary

Automatic execution is limited to verified copies from registered Tutorial
installations and explicitly trusted VS Code workspaces. The adapter rejects `#codeStream`,
`#calc`, includes, dynamic libraries/function blocks, and shell tokens. It
does not execute `Allrun`, `simpleFoam`, or any CFD solver. Arbitrary public
uploads remain unsupported until a stronger OS/container sandbox exists.

## Current scope

This MVP is dictionary-first and single-region. It does not rename patches,
convert blockMesh to OpenSCAD, provide draggable block vertices, import
snappyHexMesh, or run simpleFoam.
