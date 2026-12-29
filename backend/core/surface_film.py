"""Pure surface-film rendering and log helpers."""
from __future__ import annotations

import re


def film_field(
    name: str,
    field_class: str,
    dimensions: str,
    internal: str,
    patches: dict[str, str],
) -> str:
    entries = []
    for patch, patch_type in patches.items():
        if patch_type == "nonuniformTransformCyclic":
            body = "type            nonuniformTransformCyclic;"
        elif name == "Uf":
            condition = "slip" if patch.endswith("_top") else "noSlip"
            body = f"type            {condition};"
        else:
            body = "type            zeroGradient;"
        entries.append(f"    {patch}\n    {{\n        {body}\n    }}")
    return f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       {field_class};
    object      {name};
}}

dimensions      {dimensions};
internalField   uniform {internal};

boundaryField
{{
{chr(10).join(entries)}
}}

// ************************************************************************* //
"""


def normalise_film_boundary_coupling(text: str, primary_patches: set[str]) -> str:
    pattern = re.compile(
        r"(?m)^(\s{4})([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{(.*?)^\s{4}\}",
        re.DOTALL,
    )

    def replace(match: re.Match) -> str:
        indent, name, body = match.group(1), match.group(2), match.group(3)
        if name in primary_patches or not re.search(
            r"(?m)^\s*type\s+mappedWall\s*;", body
        ):
            return match.group(0)
        body = re.sub(
            r"(?m)^(\s*)type\s+mappedWall\s*;",
            r"\1type            wall;",
            body,
            count=1,
        )
        body = re.sub(
            r"(?m)^[ \t]*(?:sampleMode|sampleRegion|samplePatch|offsetMode|offset)"
            r"[ \t]+[^;\n]+;[ \t]*\n?",
            "",
            body,
        )
        body = re.sub(
            r"(?m)^(\s*)inGroups\s+[^;]+;",
            r"\1inGroups        1(wall);",
            body,
            count=1,
        )
        return f"{indent}{name}\n{indent}{{{body}{indent}}}"

    return pattern.sub(replace, text)


def surface_orientation_from_patch(name: str) -> str | None:
    matches = re.findall(r"(Xp|Xm|Yp|Ym|Zp|Zm)(?=_|Region|Zone|$)", name)
    return matches[-1] if matches else None



SURFACE_FILM_AXIS_GROUPS = (
    ("top", (0.0, 0.0, -1.0)),
    ("xp", (-1.0, 0.0, 0.0)),
    ("xm", (1.0, 0.0, 0.0)),
    ("yp", (0.0, -1.0, 0.0)),
    ("ym", (0.0, 1.0, 0.0)),
)


def surface_film_orientation_groups(
    selected: tuple[str, ...] | None,
) -> tuple[tuple[str, tuple[float, float, float]], ...]:
    if not selected:
        return SURFACE_FILM_AXIS_GROUPS
    requested = set(selected)
    groups = tuple(group for group in SURFACE_FILM_AXIS_GROUPS if group[0] in requested)
    if len(groups) != len(requested):
        unknown = sorted(requested - {group[0] for group in SURFACE_FILM_AXIS_GROUPS})
        raise ValueError(f"Unknown surface-film orientation group(s): {', '.join(unknown)}")
    return groups


def surface_film_zone_sources(
    patches: list[str],
    *,
    meshing_strategy: str,
    orientation_groups: tuple[str, ...] | None,
) -> list[str]:
    if meshing_strategy == "single_zone":
        return list(patches)
    if meshing_strategy == "connected_carrier_zones":
        return []
    groups = surface_film_orientation_groups(orientation_groups)
    return [patch for patch in patches for _group in groups]



def mapping_quality_from_log(text: str) -> dict:
    pattern = (
        r"AMI: Patch (?:source|target) sum\(weights\) "
        r"min:([0-9.eE+-]+) max:([0-9.eE+-]+) average:([0-9.eE+-]+)"
    )
    rows = [[float(value) for value in match] for match in re.findall(pattern, text)]
    return {
        "available": bool(rows),
        "weight_summaries": rows,
        "unit_coverage": bool(rows) and all(
            abs(value - 1.0) <= 1.0e-6 for row in rows for value in row
        ),
        "normal_search_warnings": text.count("Invalid normal for source face"),
    }


def mesh_quality_from_log(text: str) -> dict:
    wrong_oriented = last_int(text, r"(\d+) faces are incorrectly oriented")
    low_quality_tets = last_int(
        text,
        r"(\d+) faces with low quality or negative volume decomposition tets",
    )
    low_determinant = last_int(
        text,
        r"Cells with small determinant \([^)]*\) found, number of cells:\s*(\d+)",
    )
    negative_volume = bool(re.search(r"Min volume\s*=\s*-", text))
    fatal_blocks = re.findall(
        r"FOAM FATAL ERROR:.*?(?=FOAM FATAL ERROR:|\Z)", text, re.DOTALL
    )
    registry_only_fatal = film_checkmesh_registry_only_failure(text)
    fatal = any(
        not (registry_only_fatal and "failed lookup of" in block)
        for block in fatal_blocks
    )
    critical = {
        "wrong_oriented_faces": wrong_oriented,
        "low_quality_or_negative_tet_faces": low_quality_tets,
        "negative_volume": negative_volume,
        "unexpected_fatal": fatal,
    }
    cells = last_int(text, r"^\s*cells:\s+(\d+)\s*$")
    hexahedra = last_int(text, r"^\s*hexahedra:\s+(\d+)\s*$")
    return {
        **critical,
        "cells": cells,
        "hexahedra": hexahedra,
        "single_layer_all_hexahedra": bool(cells and hexahedra == cells),
        "mesh_regions": last_int(text, r"Number of regions:\s*(\d+)"),
        "low_determinant_cells": low_determinant,
        "low_determinant_is_advisory": True,
        "max_non_orthogonality": last_float(text, r"Mesh non-orthogonality Max:\s*([0-9.eE+-]+)"),
        "max_skewness": last_float(text, r"Max skewness\s*=\s*([0-9.eE+-]+)"),
        "min_interpolation_weight": last_float(
            text, r"Face interpolation weight\s*:\s*minimum:\s*([0-9.eE+-]+)"
        ),
        "min_volume_ratio": last_float(
            text, r"Face volume ratio\s*:\s*minimum:\s*([0-9.eE+-]+)"
        ),
        "acceptable": not any(critical.values()),
    }


def surface_film_topology_from_log(
    text: str,
    intersection_points: list[list[float]] | None = None,
    *,
    log_path: str | None = None,
) -> dict:
    """Project surface-film topology checks from a completed preflight log."""
    non_manifold = last_int(text, r"connected to >2 faces\s*:\s*(\d+)")
    illegal = not bool(re.search(r"Surface has no illegal triangles", text))
    self_intersecting = bool(re.search(r"Surface is self-intersecting(?:\.|\s|$)", text))
    edge_match = re.search(
        r"Edges:.*?max\s+([0-9.eE+-]+)\s+for edge",
        text,
        re.DOTALL,
    )
    max_edge_length = float(edge_match.group(1)) if edge_match else None
    payload = {
        "triangles": last_int(text, r"Triangles\s*:\s*(\d+)"),
        "open_edges": last_int(text, r"connected to one face\s*:\s*(\d+)"),
        "non_manifold_edges": non_manifold,
        "connected_parts": last_int(text, r"Number of unconnected parts\s*:\s*(\d+)"),
        "illegal_triangles": illegal,
        "self_intersecting": self_intersecting,
        "self_intersection_points": intersection_points or [],
        "max_edge_length": max_edge_length,
    }
    if log_path is not None:
        payload["log_path"] = log_path
    payload["acceptable"] = not (non_manifold or illegal or self_intersecting)
    return payload



def surface_film_readiness_projection(
    *,
    solver_profile: str,
    default_solver_profile: str,
    setup_profile: object,
    tutorial_reference: object,
    missing: list[str],
    recorded_fingerprints: dict,
    current_fingerprints: dict,
    active: bool,
    atomic_audit: dict | None,
) -> dict:
    """Project surface-film setup evidence into the public readiness payload."""
    stale_regions = [
        label
        for label in ("carrier", "film")
        if not recorded_fingerprints.get(label)
        or not current_fingerprints.get(label)
        or recorded_fingerprints[label].get("value")
        != current_fingerprints[label].get("value")
    ]
    solver_qualified = bool(atomic_audit and atomic_audit["passed"])
    ready = not missing and not stale_regions and active
    return {
        "ready": ready,
        "active": active,
        "region": "filmRegion",
        "solver_profile": solver_profile,
        "setup_profile": setup_profile,
        "tutorial_reference": tutorial_reference,
        "solver_qualified": solver_qualified,
        "atomic_audit": atomic_audit,
        "mesh_fingerprint_valid": not stale_regions,
        "stale_mesh_regions": stale_regions,
        "mesh_fingerprints": current_fingerprints,
        "qualification_reason": (
            ""
            if solver_qualified or solver_profile != default_solver_profile
            else "The full fm-charring-rack atomic audit is required before a v2306 solve"
        ),
        "missing": missing,
        "reason": (
            ""
            if ready
            else "missing film-region setup" if missing
            else "surface-film metadata is stale for the current polyMesh"
            if stale_regions
            else "surfaceFilmProperties is not active"
        ),
    }


def film_checkmesh_registry_only_failure(text: str) -> bool:
    """Recognize a mapped-patch registry lookup after film geometry checks."""
    if "failed lookup of region0" in text:
        return True
    return bool(
        re.search(r"failed lookup of [A-Za-z_][A-Za-z0-9_]*", text)
        and "available objects of type polyMesh" in text
        and "filmRegion" in text
        and "Mesh stats filmRegion" in text
        and "Checking geometry" in text
    )


def last_int(text: str, pattern: str) -> int:
    values = re.findall(pattern, text, re.MULTILINE)
    return int(values[-1]) if values else 0


def last_float(text: str, pattern: str) -> float | None:
    values = re.findall(pattern, text, re.MULTILINE)
    return float(values[-1]) if values else None
