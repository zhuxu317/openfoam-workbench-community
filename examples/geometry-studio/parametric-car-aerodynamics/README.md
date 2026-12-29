# Parametric car aerodynamics

This Geometry Studio example is a deliberately small external-flow design-study seed. It uses a rounded three-part car body inside a rectangular wind tunnel so the model can be rebuilt quickly while the UI is exercised.

The generated fluid body is `fluid_domain`; the modeling operations retain the following design variables in Workbench:

- `chassis.size_x` — body length
- `chassis.size_y` — body width
- `chassis.size_z` — chassis height
- `cabin.size_z` — cabin height
- `nose.size_x` — front-end length
- `nose.size_z` — hood height

Use the Geometry node to inspect these values and open the body in Geometry Studio. A later design study can sweep the values and compare pressure drop or force reports after the mesh is regenerated. The current case is a UI and workflow fixture; it does not claim a validated drag coefficient.
