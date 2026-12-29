from build123d import *
result = {"room_floor": Pos(6, 4, -0.05) * Box(12, 8, 0.1)}
for column in range(3):
    for row in range(2):
        result[f"rack_{row}_{column}"] = Pos(3 + column * 2, 2.5 + row * 3, params["rack_height"] / 2) * Box(0.6, 1.2, params["rack_height"])
result["cooling_unit"] = Pos(0.8, 4, 1) * Box(1, 2, 2)
