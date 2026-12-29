from build123d import *
carton = params["carton_size"]
half_spacing = (carton + params["horizontal_gap"]) / 2
lower_center = 0.1524 + carton / 2
upper_center = lower_center + params["tier_pitch"]
result = {
    "carton_lower_left": Pos(-half_spacing, 0, lower_center) * Box(carton, carton, carton),
    "carton_lower_right": Pos(half_spacing, 0, lower_center) * Box(carton, carton, carton),
    "carton_upper_left": Pos(-half_spacing, 0, upper_center) * Box(carton, carton, carton),
    "carton_upper_right": Pos(half_spacing, 0, upper_center) * Box(carton, carton, carton)
}
