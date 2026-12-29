# Cylinder in Wind Tunnel

1. Load the example in Geometry Studio.
2. Select the cut result and assign faces to `inlet`, `outlet`, `walls`, and `cylinder`.
3. Validate, commit the geometry revision, then explicitly import it into the Workbench.
4. The import marks any existing mesh stale; continue at Mesh only after regeneration.

The first adapter exports an STL and patch-map from gmsh's tessellated BRep. It does not modify `constant/polyMesh`.
