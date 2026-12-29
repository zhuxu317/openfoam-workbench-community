from __future__ import annotations


def _in_range(value: float, bounds: list[float]) -> bool:
    return float(bounds[0]) <= float(value) <= float(bounds[1])


def face_matches_selector(face: dict, selector: dict) -> bool:
    if str(face.get("surface_type", "")).lower() != str(selector.get("surface_type", "")).lower():
        return False
    area = float(selector["area_m2"])
    area_tolerance = float(selector.get("area_tolerance_m2", max(area * 1e-6, 1e-9)))
    if abs(float(face["area_m2"]) - area) > area_tolerance:
        return False
    centroid_range = selector["centroid_range_m"]
    if not all(
        _in_range(float(face["centroid_m"][axis]), [centroid_range[0][axis], centroid_range[1][axis]])
        for axis in range(3)
    ):
        return False
    expected_normal = selector.get("plane_normal")
    if expected_normal is not None:
        tolerance = float(selector.get("normal_tolerance", 1e-6))
        if any(abs(float(face["normal"][axis]) - float(expected_normal[axis])) > tolerance for axis in range(3)):
            return False
    return True


def data_center_inspection_manifest(worker_manifest: dict, project_manifest: dict) -> dict:
    faces = [
        face
        for body in worker_manifest.get("bodies", [])
        if body.get("enabled", True)
        for face in body.get("faces", [])
    ]
    matched = {}
    unresolved = []
    ambiguous = []
    for candidate in project_manifest.get("cfd_patch_candidates", []):
        candidate_faces = []
        for selector in candidate.get("selection_rule", {}).get("selectors", []):
            matches = [face["face_id"] for face in faces if face_matches_selector(face, selector)]
            if len(matches) == 1:
                candidate_faces.extend(matches)
            elif not matches:
                unresolved.append({
                    "candidate": candidate["recommended_name"],
                    "geometry_signature": selector.get("geometry_signature", ""),
                })
            else:
                ambiguous.append({
                    "candidate": candidate["recommended_name"],
                    "geometry_signature": selector.get("geometry_signature", ""),
                    "face_ids": sorted(matches),
                })
        matched[candidate["recommended_name"]] = sorted(set(candidate_faces))

    def collect(prefixes: tuple[str, ...], *, suffixes: tuple[str, ...] = ()) -> list[str]:
        return sorted({
            face_id
            for name, face_ids in matched.items()
            if name.startswith(prefixes) and (not suffixes or name.endswith(suffixes))
            for face_id in face_ids
        })

    room = collect(("Room_",))
    racks = collect(("Rack_A_", "Rack_B_"))
    supply_inlets = collect(("Supply_",), suffixes=("_Bottom_Inlet",))
    supply_walls = collect(("Supply_",), suffixes=("_Walls",))
    return_outlets = collect(("Return_",), suffixes=("_Top_Outlet",))
    return_walls = collect(("Return_",), suffixes=("_Walls",))
    display_groups = [
        ("room_envelope", "Room envelope", room, "enclosure"),
        ("rack_surfaces", "Rack surfaces", racks, "obstacle"),
        ("supply_duct_walls", "Supply duct walls", supply_walls, "duct"),
        ("supply_inlet_candidates", "Supply inlet candidates", supply_inlets, "candidate"),
        ("return_duct_walls", "Return duct walls", return_walls, "duct"),
        ("return_outlet_candidates", "Return outlet candidates", return_outlets, "candidate"),
    ]
    cfd_groups = [
        ("room_walls", "roomWalls", "wall", room),
        ("rack_walls", "rackWalls", "wall", racks),
        ("supply_duct_walls", "supplyDuctWalls", "wall", supply_walls),
        ("supply_inlets", "supplyInlets", "inlet", supply_inlets),
        ("return_duct_walls", "returnDuctWalls", "wall", return_walls),
        ("return_outlets", "returnOutlets", "outlet", return_outlets),
    ]
    all_face_ids = {face["face_id"] for face in faces}
    classified_face_ids = set(room + racks + supply_inlets + supply_walls + return_outlets + return_walls)
    open_names = ("Room_Ceiling", "Room_South_Wall", "Room_East_Wall")
    return {
        "schema_version": 1,
        "display_groups": [
            {"group_id": f"display_{key}", "name": name, "purpose": purpose, "face_ids": face_ids}
            for key, name, face_ids, purpose in display_groups if face_ids
        ],
        "cfd_patch_groups": [
            {
                "patch_id": f"inspection_{key}",
                "name": name,
                "semantic": semantic,
                "face_ids": face_ids,
                "read_only": True,
                "readiness": "suggested",
            }
            for key, name, semantic, face_ids in cfd_groups if face_ids
        ],
        "open_enclosure_face_ids": sorted({face_id for name in open_names for face_id in matched.get(name, [])}),
        "diagnostics": {
            "face_count": len(all_face_ids),
            "classified_face_count": len(classified_face_ids),
            "unclassified_face_ids": sorted(all_face_ids - classified_face_ids),
            "unresolved_selectors": unresolved,
            "ambiguous_selectors": ambiguous,
        },
    }
