"""Build traceable urban height inputs without editing pinned GIS or Cases."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import statistics
from pathlib import Path


def positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def dimension_evidence(inventory: dict) -> list[dict]:
    return [{
        "id": f"OSM_{row['osm_id']}:height",
        "entity_name": row.get("source_label") or f"OSM {row['osm_id']}",
        "parameter": "height",
        "value": row["height_m"] if row["included"] else None,
        "unit": "m",
        "status": row["height_status"] if row["included"] else "excluded",
        "source": row["height_source"],
        "details": {"conversion": row.get("conversion_assumption"),
                    "excluded_reason": row.get("excluded_reason")},
    } for row in sorted(inventory["buildings"], key=lambda item: item["osm_id"])]


def load_height_inventory(source: Path, inventory: Path) -> dict:
    raw = source.read_bytes()
    data = json.loads(inventory.read_text())
    if data.get("schema_version") != 1 or data.get("length_unit") != "m":
        raise ValueError("Unsupported height inventory schema or units")
    if data.get("source_sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("Height inventory does not match the pinned GIS source")
    features = {str(item["properties"]["osm_id"]): item for item in json.loads(raw)["features"]}
    rows = data["buildings"]
    if len(rows) != len(features) or {row["osm_id"] for row in rows} != set(features):
        raise ValueError("Height inventory identities are incomplete or duplicated")
    for row in rows:
        if row["geometry"] != features[row["osm_id"]]["geometry"]:
            raise ValueError("Height inventory changed a source footprint")
        if row["included"] and (positive_number(row["height_m"]) is None or not row.get("height_source") or not row.get("height_status")):
            raise ValueError("Included height lacks a positive value or provenance")
    return data


def height_inventory(collection: dict, policy: dict) -> dict:
    storey = positive_number(policy.get("storey_height_m"))
    if storey is None or policy.get("missing_height_policy") not in {"unresolved", "same_type_nearest_observed_levels_median"}:
        raise ValueError("Explicit positive storey height and supported missing-height policy required")
    observations = policy.get("floor_count_observations", {})
    rows = []
    seen = set()
    for feature in sorted(collection["features"], key=lambda item: str(item["properties"]["osm_id"])):
        properties = feature["properties"]
        osm_id = str(properties["osm_id"])
        if osm_id in seen:
            raise ValueError(f"Duplicate source identity: {osm_id}")
        seen.add(osm_id)
        observation = observations.get(osm_id)
        if observation and observation.get("expected_source_name") != properties.get("name"):
            raise ValueError(f"Observation identity mismatch: {osm_id}")
        height = positive_number(properties.get("height_m"))
        levels = positive_number(properties.get("building_levels"))
        source = f"https://www.openstreetmap.org/way/{osm_id}"
        status, assumption = "unresolved", None
        if height is not None:
            status = "osm_reported_height_not_survey_verified"
        elif levels is not None:
            height, status = levels * storey, "osm_levels_derived"
            assumption = {"storey_height_m": storey, "status": policy["storey_height_status"]}
        elif observation:
            levels = positive_number(observation.get("levels"))
            if levels is None:
                raise ValueError(f"Invalid observed floor count: {osm_id}")
            height, status, source = levels * storey, "official_levels_derived", observation["source"]
            assumption = {"storey_height_m": storey, "status": policy["storey_height_status"]}
        tags = properties.get("tags") or {}
        excluded_reason = None
        if properties.get("building") in {"roof", "ruins"}:
            excluded_reason = "non_enclosed_structure_requires_separate_geometry"
        elif tags.get("man_made") == "water_tower":
            excluded_reason = "elevated_tank_and_supports_not_a_ground_extrusion"
        elif feature.get("geometry", {}).get("type") != "Polygon":
            excluded_reason = "unsupported_footprint_type"
        elif len(feature["geometry"].get("coordinates", [])) != 1:
            excluded_reason = "courtyard_requires_hole_preserving_geometry"
        rows.append({"osm_id": osm_id, "source_label": properties.get("name"),
                     "building_type": properties.get("building"), "height_m": height,
                     "levels": levels, "height_status": status, "height_source": source,
                     "conversion_assumption": assumption, "excluded_reason": excluded_reason,
                     "geometry": feature.get("geometry"),
                     "included": height is not None and excluded_reason is None})
    if set(observations) - seen:
        raise ValueError("Policy observations reference missing source buildings")
    if policy["missing_height_policy"] != "unresolved":
        if policy.get("estimated_height_status") != "illustrative_user_approved_not_measured":
            raise ValueError("Height estimation requires explicit illustrative approval status")
        neighbor_count = policy.get("neighbor_count")
        if not isinstance(neighbor_count, int) or not 1 <= neighbor_count <= 10:
            raise ValueError("Neighbor count must be between 1 and 10")
        observed = [row for row in rows if row["included"]]
        if not observed:
            raise ValueError("No observed building heights for estimation")

        def centroid(row):
            ring = row["geometry"]["coordinates"][0][:-1]
            return [sum(point[axis] for point in ring) / len(ring) for axis in (0, 1)]

        for row in rows:
            if row["height_m"] is not None or row["excluded_reason"]:
                continue
            matching = [other for other in observed if other["building_type"] == row["building_type"]]
            candidates = matching or observed
            center = centroid(row)

            def distance(other):
                point = centroid(other)
                return ((point[0] - center[0]) * math.cos(math.radians(center[1]))) ** 2 + (point[1] - center[1]) ** 2

            neighbors = sorted(candidates, key=lambda item: (distance(item), item["osm_id"]))[:neighbor_count]
            heights = [item["height_m"] for item in neighbors]
            row.update(height_m=statistics.median(heights), included=True,
                       height_status="illustrative_estimate", height_source="height-policy.json",
                       conversion_assumption={"status": policy["estimated_height_status"],
                                              "method": "same_type_nearest_median" if matching else "nearest_observed_median_fallback",
                                              "donor_osm_ids": [item["osm_id"] for item in neighbors],
                                              "donor_heights_m": heights, "donor_range_m": [min(heights), max(heights)],
                                              "confidence": "low", "range_is_not_confidence_interval": True})
    return {"schema_version": 1, "length_unit": "m", "buildings": rows,
            "height_status_counts": dict(sorted(Counter(row["height_status"] for row in rows).items())),
            "included_buildings": sum(row["included"] for row in rows),
            "source_attribution": "OpenStreetMap contributors, ODbL",
            "limitations": ["Not surveyed heights", "No elevation datum", "No CFD validation",
                            "Estimated heights are illustrative, not measurements", "Floor height is illustrative"]}


def render_review_views(inventory: dict, output: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon, Patch
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    output.mkdir(parents=True, exist_ok=False)
    colors = {"illustrative_estimate": "#c88a3e", "official_levels_derived": "#2875b8",
              "osm_levels_derived": "#469a83", "osm_reported_height_not_survey_verified": "#285346",
              "unresolved": "#b9bec4"}
    origin = (-8.658, 40.631)
    rows = []
    for row in inventory["buildings"]:
        geometry = row["geometry"]
        if geometry.get("type") != "Polygon":
            continue
        ring = geometry["coordinates"][0][:-1]
        points = [((lon - origin[0]) * 111320 * math.cos(math.radians(origin[1])),
                   (lat - origin[1]) * 111320) for lon, lat in ring]
        rows.append((row, points, colors[row["height_status"]] if row["included"] else colors["unresolved"]))
    fig, axes = plt.subplots(1, 2, figsize=(15, 7), gridspec_kw={"width_ratios": [1.5, 1]})
    for row, points, color in rows:
        axes[0].add_patch(Polygon(points, facecolor=color, edgecolor="#ffffff", linewidth=0.25))
    axes[0].autoscale_view()
    axes[0].set_aspect("equal")
    axes[0].set(xlabel="Local east [m]", ylabel="Local north [m]", title="Footprints and height evidence")
    for status, color in colors.items():
        heights = [row["height_m"] for row in inventory["buildings"] if row["included"] and row["height_status"] == status]
        if heights:
            axes[1].hist(heights, bins=[0, 3.1, 6.1, 9.1, 12.1, 15.1, 18.1], alpha=0.6, color=color, label=status.replace("_", " "))
    axes[1].set(xlabel="Model height [m]", ylabel="Building count", title="Height distribution (not measurements)")
    axes[1].legend(fontsize=8)
    count = sum(row["included"] for row in inventory["buildings"])
    estimated = sum(row["included"] and row["height_status"] == "illustrative_estimate" for row in inventory["buildings"])
    fig.suptitle(f"Aveiro campus | {count} building massing models | {estimated} explicitly estimated heights")
    fig.text(0.5, 0.015, "OpenStreetMap contributors / ODbL | Local preview projection; flat ground | Grey footprints excluded, not missing silently", ha="center", fontsize=9)
    fig.tight_layout(rect=[0, 0.04, 1, 0.95])
    fig.savefig(output / "height-evidence-plan.png", dpi=130)
    plt.close(fig)
    fig = plt.figure(figsize=(14, 8))
    ax = fig.add_subplot(111, projection="3d")
    for row, points, color in rows:
        if not row["included"]:
            continue
        height = row["height_m"]
        roof = [(x, y, height) for x, y in points]
        walls = [[(x, y, 0), (*points[(i + 1) % len(points)], 0), roof[(i + 1) % len(points)], roof[i]] for i, (x, y) in enumerate(points)]
        ax.add_collection3d(Poly3DCollection([roof, *walls], facecolors=color, edgecolors="#ffffff", linewidths=0.15))
    xs = [x for _, points, _ in rows for x, _ in points]
    ys = [y for _, points, _ in rows for _, y in points]
    ax.set(xlim=(min(xs), max(xs)), ylim=(min(ys), max(ys)), zlim=(0, 20), xlabel="East [m]", ylabel="North [m]", zlabel="Height [m]")
    ax.set_box_aspect((max(xs) - min(xs), max(ys) - min(ys), 20 * 8))
    ax.view_init(elev=30, azim=-65)
    ax.set_title("Height evidence overview | vertical scale exaggerated 8x for review, not promotional geometry")
    ax.legend(handles=[Patch(color=colors[status], label=status.replace("_", " ")) for status in colors if status != "unresolved"], fontsize=8)
    fig.text(0.5, 0.015, "OpenStreetMap contributors / ODbL | Actual Case geometry retains 1:1 scale | Brown = illustrative estimate", ha="center", fontsize=9)
    fig.savefig(output / "height-evidence-overview.png", dpi=130)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Refusing to replace an existing height inventory")
    source, policy = args.source.read_bytes(), args.policy.read_bytes()
    result = height_inventory(json.loads(source), json.loads(policy))
    result.update(source_sha256=hashlib.sha256(source).hexdigest(),
                  policy_sha256=hashlib.sha256(policy).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=True, sort_keys=True) + "\n")
    print(json.dumps({"included": result["included_buildings"], "height_status_counts": result["height_status_counts"]}))


if __name__ == "__main__":
    main()
