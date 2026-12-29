from build123d import *
blank = Box(params["length"], params["width"], params["thickness"])
rounded = fillet(blank.edges().filter_by(Axis.Z), radius=params["corner_radius"])
hole = Cylinder(params["hole_radius"], params["thickness"] + 2)
result = {"bracket": rounded - hole}
