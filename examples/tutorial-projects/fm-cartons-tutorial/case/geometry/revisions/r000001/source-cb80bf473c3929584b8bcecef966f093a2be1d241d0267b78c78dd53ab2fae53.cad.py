from build123d import *
carton = 42 * 0.0254
result = {
    "carton_lower_left": Pos(-24 * 0.0254, 0, 27 * 0.0254) * Box(carton, carton, carton),
    "carton_lower_right": Pos(24 * 0.0254, 0, 27 * 0.0254) * Box(carton, carton, carton),
    "carton_upper_left": Pos(-24 * 0.0254, 0, 87 * 0.0254) * Box(carton, carton, carton),
    "carton_upper_right": Pos(24 * 0.0254, 0, 87 * 0.0254) * Box(carton, carton, carton)
}
