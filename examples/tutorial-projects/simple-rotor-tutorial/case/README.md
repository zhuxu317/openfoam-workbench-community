# Four-blade rotor

A closed two-dimensional tank starts from rest. The default rotor speed is
+60 rpm about +Z. At 0.05 s the blades have turned 18°. The dynamic mesh uses
a non-conforming sliding interface at 35 mm. The inner mesh has 168 interface
faces and the outer mesh has 160. The fluid is incompressible and laminar.

## Compare opposite speeds

1. In Project, inspect the angular velocity in Simulation Plan. Keep +60 rpm
   for the baseline. Use an independent copy for −60 rpm.
2. Review the signed angular velocity in `constant/dynamicMeshDict`. The
   tutorial accepts either direction with a magnitude from 1 to 120 rpm.
3. After checking the grid, run the short startup in a working copy.
   Check AMI coverage, Courant number and continuity errors in the solver log.
4. Compare `postProcessing/velocity_samples/0/U` at the same times. Both
   points lie on +X at 30 and 42 mm from the axis. For mirrored runs, Y
   velocity should reverse and X velocity should stay similar. The two points
   lie on opposite sides of the AMI, so compare each point with itself.

For manual reproduction use a fresh copy of `0/`, `system/` and `constant/`
under OpenCFD v2306. Run `blockMesh` and `checkMesh -allTopology -allGeometry`.
Expect 6,376 cells and a successful mesh check. Then run `pimpleFoam`.
Pressure is relative kinematic pressure in m²/s². A startup is insufficient
to infer periodic convergence, mixing quality, shaft power or efficiency.

The original Workbench mesh generator is
`examples/tutorial-projects/simple-rotor-tutorial/mesh.py`.
