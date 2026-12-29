from build123d import *
base = Pos(0, 0, 0.5) * Box(params["body_length"], 1.8, 0.6)
base = fillet(base.edges().filter_by(Axis.Z), radius=0.2)
hood = Pos(-1.25, 0, 0.82) * Box(1.2, 1.65, 0.25)
cabin = Pos(0.3, 0, 0.8 + params["cabin_height"] / 2) * Box(2.1, 1.5, params["cabin_height"])
cabin = fillet(cabin.edges().filter_by(Axis.Z), radius=0.18)
result = {"car_body": base + hood + cabin}
for axle in range(2):
    for side in range(2):
        result[f"wheel_{axle}_{side}"] = Pos(-1.35 + 2.7 * axle, -0.85 + 1.7 * side, 0.32) * Cylinder(0.32, 0.22).rotate(Axis.X, 90)
