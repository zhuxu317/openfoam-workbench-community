from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from core.solid_reactions import SolidReactionNetwork


LIBRARY_PATH = Path(__file__).with_name("material_library.json")


@lru_cache(maxsize=1)
def load_material_library() -> dict:
    payload = json.loads(LIBRARY_PATH.read_text())
    materials = payload.get("materials")
    if not isinstance(materials, list):
        raise RuntimeError(f"Invalid material library: {LIBRARY_PATH}")
    ids = [str(row.get("id") or "") for row in materials]
    if any(not material_id for material_id in ids) or len(ids) != len(set(ids)):
        raise RuntimeError(f"Material ids must be non-empty and unique: {LIBRARY_PATH}")
    for material in materials:
        network = (material.get("pyrolysis") or {}).get("reaction_network")
        if network is not None:
            SolidReactionNetwork.model_validate(network)
    return payload


def material_by_id(material_id: str) -> dict:
    for material in load_material_library()["materials"]:
        if material["id"] == material_id:
            return material
    raise KeyError(material_id)


def recommend_material(target: str) -> dict | None:
    lowered = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(target or "").casefold())
    ranked = []
    for material in load_material_library()["materials"]:
        matches = [
            re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(hint).casefold())
            for hint in material.get("target_hints", [])
            if re.sub(
                r"[^a-z0-9\u4e00-\u9fff]+", " ", str(hint).casefold()
            ) in lowered
        ]
        if matches:
            ranked.append((max(map(len, matches)), material))
    return max(ranked, key=lambda item: item[0])[1] if ranked else None
