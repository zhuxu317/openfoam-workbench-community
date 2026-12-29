#!/usr/bin/env python3
"""Deterministic OSM-to-teaching-scene preparation; never invent survey claims."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET


def tags(element):
    return {item.attrib["k"]: item.attrib["v"] for item in element.findall("tag")}


def local_xy(point, origin):
    return [round(math.radians(point[0] - origin[0]) * 6371000 * math.cos(math.radians(origin[1])), 5),
            round(math.radians(point[1] - origin[1]) * 6371000, 5)]


def osm_polygons(data):
    root = ET.fromstring(data)
    nodes = {item.attrib["id"]: [float(item.attrib["lon"]), float(item.attrib["lat"])] for item in root.findall("node")}
    ways = {item.attrib["id"]: item for item in root.findall("way")}
    polygons, excluded, consumed = [], [], set()

    def ring(way):
        refs = [item.attrib["ref"] for item in way.findall("nd")]
        if len(refs) < 4 or refs[0] != refs[-1] or any(ref not in nodes for ref in refs):
            raise ValueError("requires a complete closed ring")
        return [nodes[ref] for ref in refs[:-1]]

    for relation in root.findall("relation"):
        attributes = tags(relation)
        if attributes.get("type") != "multipolygon":
            continue
        if not any(key in attributes for key in ("building", "natural", "landuse", "leisure")):
            continue
        members = [item for item in relation.findall("member") if item.get("type") == "way"]
        identity = "relation/" + relation.attrib["id"]
        try:
            outer = [ring(ways[item.attrib["ref"]]) for item in members if item.get("role") == "outer"]
            inner = [ring(ways[item.attrib["ref"]]) for item in members if item.get("role") == "inner"]
            if len(outer) != 1:
                raise ValueError("multiple or split outer rings need explicit assembly")
            polygons.append({"id": identity, "tags": attributes, "rings_wgs84": [outer[0], *inner]})
            consumed.update(item.attrib["ref"] for item in members)
        except (KeyError, ValueError) as exc:
            excluded.append({"id": identity, "tags": attributes, "reason": str(exc)})
            consumed.update(item.attrib["ref"] for item in members)
    for identity, way in ways.items():
        if identity in consumed:
            continue
        attributes = tags(way)
        if not any(key in attributes for key in ("building", "natural", "landuse", "leisure")) and attributes.get("man_made") != "ceremonial_gate":
            continue
        try:
            polygons.append({"id": "way/" + identity, "tags": attributes, "rings_wgs84": [ring(way)]})
        except ValueError as exc:
            excluded.append({"id": "way/" + identity, "tags": attributes, "reason": str(exc)})
    return sorted(polygons, key=lambda value: value["id"]), excluded


def prepare(data, parameters):
    digest = hashlib.sha256(data).hexdigest()
    if digest != parameters["source_osm_sha256"]:
        raise ValueError("OSM source hash changed; review and explicitly approve a new parameter pack")
    polygons, exclusions = osm_polygons(data)
    bounds = parameters["context_bounds_wgs84"]
    scene, context = [], []
    policy = parameters["height_policy"]
    for item in polygons:
        outer = item["rings_wgs84"][0]
        center = [sum(point[axis] for point in outer) / len(outer) for axis in (0, 1)]
        if not (bounds[0] <= center[0] <= bounds[2] and bounds[1] <= center[1] <= bounds[3]):
            continue
        item = {**item, "rings_m": [[local_xy(point, parameters["origin_wgs84"]) for point in ring] for ring in item["rings_wgs84"]]}
        landmark = parameters["landmarks"].get(item["id"])
        attributes = item["tags"]
        if "building" not in attributes and not landmark:
            context.append(item)
            continue
        selected = parameters.get("building_source_ids")
        if selected is not None and item["id"] not in selected and not landmark:
            exclusions.append({"id": item["id"], "reason": "outside explicit teaching building selection"})
            continue
        if attributes.get("building") in ("roof", "ruins", "no") or attributes.get("location") == "underground":
            exclusions.append({"id": item["id"], "reason": "not a closed above-ground building"})
            continue
        name = landmark["name"] if landmark else "Building_" + item["id"].replace("/", "_")
        if landmark:
            height, status, source = landmark["height_m"], landmark["height_status"], landmark["height_source"]
        elif attributes.get("height"):
            height = float(attributes["height"].removesuffix(" m"))
            status, source = "osm_reported_not_survey_verified", "https://www.openstreetmap.org/" + item["id"]
        elif attributes.get("building:levels"):
            height = float(attributes["building:levels"]) * policy["storey_height_m"]
            status, source = "osm_levels_derived", f"OSM {item['id']}; levels multiplied by illustrative {policy['storey_height_m']} m/storey"
        else:
            height = policy["default_height_by_building_type_m"].get(attributes["building"], 6.0)
            status, source = "illustrative_estimate", "Explicit teaching-scene height policy, not measured"
        if not math.isfinite(height) or height <= 0:
            raise ValueError(f"invalid height for {item['id']}")
        scene.append({**item, "name": name, "label": landmark["label"] if landmark else attributes.get("name:en", attributes.get("name", name)),
                      "height_m": height, "height_status": status, "height_source": source,
                      "details": landmark or {}, "footprint_status": "osm_reported_not_survey_verified"})
    missing = set(parameters["landmarks"]) - {item["id"] for item in scene}
    if missing:
        raise ValueError(f"required landmark missing: {sorted(missing)}")
    missing_selected = set(parameters.get("building_source_ids", [])) - {item["id"] for item in scene}
    if missing_selected:
        raise ValueError(f"selected building missing: {sorted(missing_selected)}")
    return {"schema_version": 1, "source_sha256": digest, "parameters": parameters,
            "buildings": scene, "landcover": context, "excluded": exclusions,
            "dimension_evidence": [{"id": item["id"] + ":height", "entity_name": item["name"], "parameter": "height",
                                    "value": item["height_m"], "unit": "m", "status": item["height_status"],
                                    "source": item["height_source"], "details": item["details"]} for item in scene]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--osm", type=Path, required=True)
    parser.add_argument("--parameters", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-image", type=Path)
    args = parser.parse_args()
    if args.review_image and args.review_image.exists():
        raise FileExistsError(args.review_image)
    scene = prepare(args.osm.read_bytes(), json.loads(args.parameters.read_text()))
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(scene, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    if args.review_image:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon
        fig, ax = plt.subplots(figsize=(12, 10), dpi=160)
        for item in scene["buildings"]:
            landmark = bool(item["details"])
            for index, ring in enumerate(item["rings_m"]):
                ax.add_patch(Polygon(ring, facecolor=("white" if index else "#d45055" if landmark else "#8aa7b8"), edgecolor="#25343c", linewidth=0.5))
            if landmark:
                ring = item["rings_m"][0]
                x = sum(point[0] for point in ring) / len(ring)
                y = sum(point[1] for point in ring) / len(ring)
                ax.annotate(item["label"], (x, y), xytext=(12, 16), textcoords="offset points", fontsize=9, arrowprops={"arrowstyle": "-"})
        ax.autoscale_view()
        ax.set_aspect("equal")
        ax.set_xlabel("East [m] relative to Second Gate vicinity")
        ax.set_ylabel("North [m]")
        ax.set_title("THU historic campus: OSM footprints, not a survey\nRed: three teaching landmarks; surrounding buildings retained")
        ax.grid(alpha=0.2)
        fig.text(0.5, 0.015, "Contains OpenStreetMap data (ODbL); building heights are separate evidence/assumptions.", ha="center", fontsize=8)
        fig.savefig(args.review_image, bbox_inches="tight")
        plt.close(fig)
    print(json.dumps({"buildings": len(scene["buildings"]), "landcover": len(scene["landcover"]), "excluded": len(scene["excluded"])}))


if __name__ == "__main__":
    main()
