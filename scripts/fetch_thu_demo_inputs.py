#!/usr/bin/env python3
"""Acquire a bounded, explicitly sourced campus reference pack into a new folder."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET


SOURCES = {
    "campus.osm": "https://api.openstreetmap.org/api/0.6/map?bbox=116.312,39.998,116.322,40.005",
    "auditorium-project.html": "https://www.thad.com.cn/front/page/roll_info?id=160578",
    "campus-map.html": "https://www.tsinghua.edu.cn/zjqh/xyfg/xydt.htm",
    "second-gate.html": "https://xsg.tsinghua.edu.cn/info/1003/3153.htm",
    "campus-scenery.html": "https://www.tsinghua.edu.cn/zjqh/xyfg.htm",
}
MEDIA = {
    "science-official.png": "https://www.tsinghua.edu.cn/__local/C/0B/77/28AE6C8C1B44A60206B4268D9C5_F6A46B23_A372E.png",
    "campus-road-official.jpg": "https://www.tsinghua.edu.cn/__local/2/DC/AB/B0A328F355318842DDFF1EA0D7A_44E848C8_246175.jpg",
    "old-school-official.jpg": "https://www.tsinghua.edu.cn/__local/3/D6/43/55D1EDFDEEAC5CC4720BCF830F2_6E1BFFB2_C4429.jpg",
    "auditorium-official.jpg": "https://www.tsinghua.edu.cn/__local/E/C5/CB/171B5114C0D43E853B94AA5CE46_0BACEE5A_191A51.jpg",
    "second-gate-official.png": "https://www.tsinghua.edu.cn/__local/8/D3/34/464269BEDDBDCE7FE229998697D_A96F2368_BF34C.png",
    "auditorium-01.jpg": "https://www.thad.com.cn/Public/uploads/images/1582886817904838upfile1.jpg",
    "auditorium-02.jpg": "https://www.thad.com.cn/Public/uploads/images/1582886836580043upfile1.JPG",
    "auditorium-03.jpg": "https://www.thad.com.cn/Public/uploads/images/1582886848235668upfile1.jpg",
    "campus-map.jpg": "https://www.tsinghua.edu.cn/__local/0/27/49/68F0AD650CD5D47156F6DA814E3_3C0DCEE3_2C3695.jpg",
}
USER_AGENT = "OpenFOAMWorkbench-THU-Demo/1.0 (https://github.com/zhuxu317/openfoam-workbench-community; educational geometry research)"


def summarize_osm(data: bytes) -> dict:
    root = ET.fromstring(data)
    nodes = {node.attrib["id"]: [float(node.attrib["lon"]), float(node.attrib["lat"])]
             for node in root.findall("node")}
    buildings, landmarks, incomplete = [], [], []
    for element in root:
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in element.findall("tag")}
        record = {"id": f"{element.tag}/{element.get('id')}", "tags": tags}
        if any(name in tags.get("name", "") for name in ("大礼堂", "二校门", "清华学堂")):
            landmarks.append(record)
        if element.tag != "way" or "building" not in tags:
            continue
        refs = [item.attrib["ref"] for item in element.findall("nd")]
        missing = [ref for ref in refs if ref not in nodes]
        if missing or not refs or refs[0] != refs[-1]:
            incomplete.append({**record, "missing_nodes": missing, "closed": bool(refs and refs[0] == refs[-1])})
            continue
        buildings.append({**record, "coordinates_wgs84": [nodes[ref] for ref in refs]})
    return {"schema_version": 1, "bounds_wgs84": [116.312, 39.998, 116.322, 40.005],
            "source_sha256": hashlib.sha256(data).hexdigest(),
            "buildings": sorted(buildings, key=lambda item: item["id"]),
            "landmark_matches": landmarks, "incomplete_building_ways": incomplete,
            "relation_count": len(root.findall("relation")),
            "note": "Way inventory only; building multipolygons require separate relation assembly before modelling."}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--media", action="store_true", help="Download explicit university reference images, not the OSM/text pack")
    parser.add_argument("--only", action="append", choices=sorted(MEDIA), help="Select explicit media names; requires --media")
    args = parser.parse_args()
    if args.only and not args.media:
        parser.error("--only requires --media")
    args.output.mkdir(parents=True, exist_ok=False)
    records = []
    for name, url in (MEDIA if args.media else SOURCES).items():
        if args.only and name not in args.only:
            continue
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read(16 * 1024 * 1024 + 1)
                if len(payload) > 16 * 1024 * 1024:
                    raise ValueError("reference exceeds 16 MiB limit")
                content_type = response.headers.get("Content-Type", "")
            if name.endswith(".osm"):
                inventory = summarize_osm(payload)
                (args.output / "building-inventory.json").write_text(
                    json.dumps(inventory, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            (args.output / name).write_bytes(payload)
            records.append({"file": name, "url": url, "status": "downloaded",
                            "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                            "content_type": content_type,
                            "license": "ODbL-1.0" if name.endswith(".osm") else "Not verified for redistribution",
                            "role": "georeferenced vector source" if name.endswith(".osm") else "qualitative/identity reference; retain externally owned copyright"})
        except (OSError, ValueError, ET.ParseError) as exc:
            records.append({"file": name, "url": url, "status": "failed", "error": str(exc)})
        print(json.dumps(records[-1], ensure_ascii=False), flush=True)
    (args.output / "sources.json").write_text(json.dumps({"schema_version": 1, "sources": records}, indent=2, sort_keys=True) + "\n")
    return 0 if records[0]["status"] == "downloaded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
