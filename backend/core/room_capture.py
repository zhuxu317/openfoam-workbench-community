from __future__ import annotations

import hashlib
import io
import json
import math
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


ROOM_SCHEMA = "prepfoam.room-capture/1.0"
BUNDLE_SCHEMA = "prepfoam.room-capture-bundle/1.0"
SOURCE = "apple-roomplan"
ENTITY_GROUPS = ("walls", "floors", "ceilings", "doors", "windows", "openings", "objects")
CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2, "unknown": -1}
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
MAX_MEMBER_BYTES = 128 * 1024 * 1024
EXPECTED_MEMBERS = {
    "manifest.json",
    "captured-room.json",
    "captured-room.usdz",
    "usdz-metadata.json",
    "normalized-room.json",
    "preview.jpg",
}
PRIVATE_MANIFEST_KEYS = {
    "gps", "latitude", "longitude", "account", "account_id", "device_serial",
    "serial_number", "apple_id", "location",
}


def _private_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower()
            if normalized in PRIVATE_MANIFEST_KEYS:
                found.add(normalized)
            found.update(_private_keys(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_private_keys(child))
    return found


class RoomCaptureError(ValueError):
    def __init__(self, code: str, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class CoordinateConvention(BaseModel):
    handedness: Literal["right"] = "right"
    up_axis: Literal["Z"] = "Z"
    forward_axis: Literal["-Y"] = "-Y"
    source_up_axis: str = "Y"
    source_to_prepfoam: list[float]


class NormalizedSection(BaseModel):
    model_config = ConfigDict(extra="allow")
    identifier: str
    label: str = "unknown"
    center: list[float] = Field(default_factory=list)
    story: int | None = None


class NormalizedEntity(BaseModel):
    model_config = ConfigDict(extra="allow")
    identifier: str
    category: str = "unknown"
    confidence: Literal["low", "medium", "high", "unknown"] = "unknown"
    transform: list[float]
    source_transform: list[float] = Field(default_factory=list)
    dimensions: list[float]
    parent_identifier: str | None = None
    story: int | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    polygons: list[list[list[float]]] = Field(default_factory=list)
    curve: Any = None
    world_bounds: list[list[float]]

    @model_validator(mode="after")
    def validate_shape(self):
        if len(self.transform) != 16:
            raise ValueError("transform must have 16 row-major values")
        if len(self.dimensions) != 3 or any(value < 0 for value in self.dimensions):
            raise ValueError("dimensions must contain three nonnegative metre values")
        if len(self.world_bounds) != 2 or any(len(row) != 3 for row in self.world_bounds):
            raise ValueError("world_bounds must contain min and max XYZ vectors")
        return self


class NormalizedRoom(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    schema_version: Literal[ROOM_SCHEMA] = Field(default=ROOM_SCHEMA, alias="schema")
    source: dict[str, Any]
    capture_kind: Literal["single-room", "captured-structure-room"] = "single-room"
    structure_identifier: str | None = None
    units: Literal["m"] = "m"
    coordinate_convention: CoordinateConvention
    reference_origin_transform: list[float]
    sections: list[NormalizedSection] = Field(default_factory=list)
    walls: list[NormalizedEntity] = Field(default_factory=list)
    floors: list[NormalizedEntity] = Field(default_factory=list)
    ceilings: list[NormalizedEntity] = Field(default_factory=list)
    doors: list[NormalizedEntity] = Field(default_factory=list)
    windows: list[NormalizedEntity] = Field(default_factory=list)
    openings: list[NormalizedEntity] = Field(default_factory=list)
    objects: list[NormalizedEntity] = Field(default_factory=list)
    world_bounds: list[list[float]]
    warnings: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_identifiers(self):
        identifiers = [
            entity.identifier
            for group in ENTITY_GROUPS
            for entity in getattr(self, group)
        ]
        duplicate = sorted(key for key, count in Counter(identifiers).items() if count > 1)
        if duplicate:
            raise ValueError(f"duplicate entity identifiers: {duplicate}")
        return self


class RoomBundleManifest(BaseModel):
    model_config = ConfigDict(extra="allow")
    schema_version: Literal[BUNDLE_SCHEMA]
    source: Literal[SOURCE]
    captured_room_version: str | int
    os_version: str
    units: Literal["m"]
    source_up_axis: str
    capture_timestamp: str
    files: dict[str, str]
    contains: dict[str, bool]

    @model_validator(mode="before")
    @classmethod
    def reject_private_fields(cls, value):
        if isinstance(value, dict):
            offending = sorted(_private_keys(value))
            if offending:
                raise ValueError(f"manifest contains forbidden privacy fields: {offending}")
        return value

    @model_validator(mode="after")
    def validate_hashes(self):
        for name, digest in self.files.items():
            if name not in EXPECTED_MEMBERS - {"manifest.json"}:
                raise ValueError(f"manifest declares unsupported file: {name}")
            if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise ValueError(f"manifest SHA-256 for {name} is invalid")
        return self


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _identity() -> list[list[float]]:
    return [[1.0 if row == column else 0.0 for column in range(4)] for row in range(4)]


def _column_major_matrix(values: Any, label: str) -> list[list[float]]:
    if values is None:
        return _identity()
    if not isinstance(values, list) or len(values) != 16:
        raise RoomCaptureError("invalid_transform", f"{label} must contain 16 values")
    try:
        numeric = [float(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise RoomCaptureError("invalid_transform", f"{label} contains non-numeric values") from exc
    if not all(math.isfinite(value) for value in numeric):
        raise RoomCaptureError("invalid_transform", f"{label} contains non-finite values")
    return [[numeric[column * 4 + row] for column in range(4)] for row in range(4)]


def _row_major(values: list[list[float]]) -> list[float]:
    return [value for row in values for value in row]


def _multiply(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    return [[
        sum(left[row][index] * right[index][column] for index in range(4))
        for column in range(4)
    ] for row in range(4)]


def _transform(matrix: list[list[float]], point: list[float]) -> list[float]:
    vector = [*point, 1.0]
    result = [sum(matrix[row][column] * vector[column] for column in range(4)) for row in range(4)]
    if abs(result[3]) < 1e-12:
        raise RoomCaptureError("invalid_transform", "homogeneous transform produced w=0")
    return [result[index] / result[3] for index in range(3)]


APPLE_TO_PREP = [
    [1.0, 0.0, 0.0, 0.0],
    [0.0, 0.0, -1.0, 0.0],
    [0.0, 1.0, 0.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
]


def _category(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and raw:
        return str(sorted(raw, key=str)[0]).strip() or "unknown"
    return "unknown"


def _confidence(raw: Any) -> str:
    candidate = _category(raw).lower()
    return candidate if candidate in CONFIDENCE_ORDER else "unknown"


def _bounds(matrix: list[list[float]], dimensions: list[float], minimum_thickness: float = 0.0) -> list[list[float]]:
    sizes = [max(float(value), minimum_thickness if index == 2 else 0.0) for index, value in enumerate(dimensions)]
    points = [
        _transform(matrix, [sx * sizes[0] / 2, sy * sizes[1] / 2, sz * sizes[2] / 2])
        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
    ]
    return [
        [min(point[axis] for point in points) for axis in range(3)],
        [max(point[axis] for point in points) for axis in range(3)],
    ]


def _entity(raw: Any, group: str, index: int, reference: list[list[float]]) -> NormalizedEntity:
    if not isinstance(raw, dict):
        raise RoomCaptureError("invalid_entity", f"{group}[{index}] must be an object")
    identifier = str(raw.get("identifier") or f"{group}-{index + 1}")
    source_matrix = _column_major_matrix(raw.get("transform"), f"{group}[{index}].transform")
    world_matrix = _multiply(APPLE_TO_PREP, _multiply(reference, source_matrix))
    raw_dimensions = raw.get("dimensions")
    if not isinstance(raw_dimensions, list) or len(raw_dimensions) < 2:
        raise RoomCaptureError(
            "missing_dimensions", f"{group}[{index}] lacks usable dimensions",
            details={"identifier": identifier},
        )
    dimensions = [float(value) for value in [*raw_dimensions[:3], 0.0, 0.0][:3]]
    if not all(math.isfinite(value) and value >= 0 for value in dimensions):
        raise RoomCaptureError("invalid_dimensions", f"{group}[{index}] has invalid dimensions")
    polygons: list[list[list[float]]] = []
    corners = raw.get("polygonCorners")
    if isinstance(corners, list) and corners:
        polygon = []
        for corner_index, corner in enumerate(corners):
            if not isinstance(corner, list) or len(corner) != 3:
                raise RoomCaptureError(
                    "invalid_polygon", f"{group}[{index}].polygonCorners[{corner_index}] is invalid"
                )
            polygon.append(_transform(world_matrix, [float(value) for value in corner]))
        polygons.append(polygon)
    attributes = raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {}
    return NormalizedEntity(
        identifier=identifier,
        category=_category(raw.get("category")),
        confidence=_confidence(raw.get("confidence")),
        transform=_row_major(world_matrix),
        source_transform=[float(value) for value in raw.get("transform") or _row_major(_identity())],
        dimensions=dimensions,
        parent_identifier=(str(raw["parentIdentifier"]) if raw.get("parentIdentifier") else None),
        story=int(raw["story"]) if raw.get("story") is not None else None,
        attributes=attributes,
        polygons=polygons,
        curve=raw.get("curve"),
        world_bounds=_bounds(world_matrix, dimensions, 0.05 if group in {"walls", "floors"} else 0.0),
    )


def normalize_captured_room(payload: dict[str, Any]) -> NormalizedRoom:
    if not isinstance(payload, dict):
        raise RoomCaptureError("invalid_json", "CapturedRoom JSON root must be an object")
    raw_version = payload.get("version", "unknown")
    warnings: list[dict[str, Any]] = []
    try:
        version_number = int(raw_version)
    except (TypeError, ValueError):
        version_number = None
    if version_number not in {1, 2}:
        warnings.append({
            "code": "unverified_captured_room_version",
            "message": f"CapturedRoom version {raw_version!r} is parsed conservatively; unknown fields are preserved by the raw evidence.",
        })
    reference_source = payload.get("referenceOriginTransform")
    reference = _column_major_matrix(reference_source, "referenceOriginTransform")
    groups: dict[str, list[NormalizedEntity]] = {}
    for group in ENTITY_GROUPS:
        rows = payload.get(group, [])
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            raise RoomCaptureError("invalid_collection", f"{group} must be an array")
        groups[group] = [_entity(raw, group, index, reference) for index, raw in enumerate(rows)]
    if not groups["walls"]:
        warnings.append({"code": "missing_walls", "message": "No walls were captured."})
    if not groups["floors"]:
        warnings.append({"code": "missing_floor", "message": "No floor was captured; floor-contact checks are unavailable."})
    identifiers = {entity.identifier for group in groups.values() for entity in group}
    for group in ("doors", "windows", "openings"):
        for entity in groups[group]:
            if not entity.parent_identifier:
                warnings.append({
                    "code": "opening_without_parent",
                    "entity": entity.identifier,
                    "message": f"{group[:-1]} has no parent wall and will remain a non-solid semantic opening.",
                })
            elif entity.parent_identifier not in identifiers:
                warnings.append({
                    "code": "unknown_parent",
                    "entity": entity.identifier,
                    "message": f"Parent {entity.parent_identifier} is absent from the capture.",
                })
    all_entities = [entity for group in groups.values() for entity in group]
    if all_entities:
        world_bounds = [
            [min(entity.world_bounds[0][axis] for entity in all_entities) for axis in range(3)],
            [max(entity.world_bounds[1][axis] for entity in all_entities) for axis in range(3)],
        ]
    else:
        world_bounds = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    sections = []
    for index, raw in enumerate(payload.get("sections") or []):
        if not isinstance(raw, dict):
            warnings.append({"code": "invalid_section", "index": index})
            continue
        center = raw.get("center") or []
        converted_center = _transform(
            _multiply(APPLE_TO_PREP, reference), [float(value) for value in center]
        ) if isinstance(center, list) and len(center) == 3 else []
        sections.append(NormalizedSection(
            identifier=str(raw.get("identifier") or f"section-{index + 1}"),
            label=str(raw.get("label") or "unknown"),
            center=converted_center,
            story=int(raw["story"]) if raw.get("story") is not None else None,
        ))
    return NormalizedRoom(
        source={
            "type": SOURCE,
            "captured_room_version": str(raw_version),
            "adapter": ROOM_SCHEMA,
        },
        coordinate_convention=CoordinateConvention(
            source_to_prepfoam=_row_major(APPLE_TO_PREP),
        ),
        reference_origin_transform=_row_major(
            _multiply(APPLE_TO_PREP, reference)
        ),
        sections=sections,
        world_bounds=world_bounds,
        warnings=warnings,
        **groups,
    )


def _matrix_rows(values: list[float]) -> list[list[float]]:
    return [values[index:index + 4] for index in range(0, 16, 4)]


def _scad_matrix(values: list[float]) -> str:
    rows = _matrix_rows(values)
    return "[" + ",".join("[" + ",".join(f"{value:.9g}" for value in row) + "]" for row in rows) + "]"


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value)
    return cleaned.strip("_") or "Unknown"


def _entity_cube(entity: NormalizedEntity, thickness: float) -> str:
    dimensions = [*entity.dimensions]
    if dimensions[2] < 1e-6:
        dimensions[2] = thickness
    size = ",".join(f"{value:.9g}" for value in dimensions)
    return f"multmatrix({_scad_matrix(entity.transform)}) cube([{size}], center=true);"


def _entity_surface(entity: NormalizedEntity, thickness: float) -> str:
    if not entity.polygons or len(entity.polygons[0]) < 3:
        return _entity_cube(entity, thickness)
    polygon = entity.polygons[0]
    matrix = _matrix_rows(entity.transform)
    normal = [matrix[axis][2] for axis in range(3)]
    magnitude = math.sqrt(sum(value * value for value in normal))
    if magnitude < 1e-9:
        return _entity_cube(entity, thickness)
    offset = [value * thickness / (2 * magnitude) for value in normal]
    front = [[point[axis] + offset[axis] for axis in range(3)] for point in polygon]
    back = [[point[axis] - offset[axis] for axis in range(3)] for point in polygon]
    points = front + back
    count = len(polygon)
    faces = [list(reversed(range(count))), list(range(count, 2 * count))]
    faces.extend([
        [index, (index + 1) % count, (index + 1) % count + count, index + count]
        for index in range(count)
    ])
    encoded_points = json.dumps(points, separators=(",", ":"))
    encoded_faces = json.dumps(faces, separators=(",", ":"))
    return f"polyhedron(points={encoded_points}, faces={encoded_faces}, convexity=10);"


def _floor_footprint(entity: NormalizedEntity) -> list[list[float]]:
    if entity.polygons and len(entity.polygons[0]) >= 3:
        points = [[float(point[0]), float(point[1])] for point in entity.polygons[0]]
    else:
        matrix = _matrix_rows(entity.transform)
        half_x = entity.dimensions[0] / 2
        half_y = entity.dimensions[1] / 2
        points = [
            _transform(matrix, [x, y, 0.0])[:2]
            for x, y in ((-half_x, -half_y), (half_x, -half_y), (half_x, half_y), (-half_x, half_y))
        ]
    if len(points) > 3 and all(abs(points[0][axis] - points[-1][axis]) < 1e-9 for axis in range(2)):
        points.pop()
    return points


def _polygon_area(points: list[list[float]]) -> float:
    return abs(sum(
        points[index][0] * points[(index + 1) % len(points)][1]
        - points[(index + 1) % len(points)][0] * points[index][1]
        for index in range(len(points))
    )) / 2


def _polygon_centroid(points: list[list[float]]) -> list[float]:
    cross = [
        points[index][0] * points[(index + 1) % len(points)][1]
        - points[(index + 1) % len(points)][0] * points[index][1]
        for index in range(len(points))
    ]
    signed_area = sum(cross) / 2
    if abs(signed_area) < 1e-12:
        return [sum(point[axis] for point in points) / len(points) for axis in range(2)]
    return [
        sum(
            (points[index][axis] + points[(index + 1) % len(points)][axis]) * cross[index]
            for index in range(len(points))
        ) / (6 * signed_area)
        for axis in range(2)
    ]


def _point_in_polygon(point: list[float], polygon: list[list[float]]) -> bool:
    inside = False
    previous = polygon[-1]
    for current in polygon:
        if (current[1] > point[1]) != (previous[1] > point[1]):
            crossing_x = (
                (previous[0] - current[0]) * (point[1] - current[1])
                / (previous[1] - current[1]) + current[0]
            )
            if point[0] < crossing_x:
                inside = not inside
        previous = current
    return inside


def _segment_distance(point: list[float], start: list[float], end: list[float]) -> float:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared < 1e-18:
        return math.dist(point, start)
    fraction = max(0.0, min(1.0, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length_squared))
    closest = [start[0] + fraction * dx, start[1] + fraction * dy]
    return math.dist(point, closest)


def room_interior_mesh_seed(
    room: NormalizedRoom,
    *,
    minimum_confidence: Literal["low", "medium", "high"] = "low",
) -> list[float] | None:
    """Choose a deterministic fluid seed inside the captured room, not furniture."""
    threshold = CONFIDENCE_ORDER[minimum_confidence]
    floors = [
        floor for floor in room.floors
        if floor.confidence == "unknown" or CONFIDENCE_ORDER[floor.confidence] >= threshold
    ]
    footprints = [(_floor_footprint(floor), floor) for floor in floors]
    footprints = [(polygon, floor) for polygon, floor in footprints if len(polygon) >= 3]
    if not footprints:
        return None
    footprint, floor = max(footprints, key=lambda item: _polygon_area(item[0]))
    if _polygon_area(footprint) < 0.04:
        return None

    floor_z = floor.world_bounds[1][2]
    explicit_ceiling = [
        ceiling.world_bounds[0][2] for ceiling in room.ceilings
        if ceiling.confidence == "unknown" or CONFIDENCE_ORDER[ceiling.confidence] >= threshold
    ]
    ceiling_z = min(explicit_ceiling) if explicit_ceiling else max(
        (wall.world_bounds[1][2] for wall in room.walls),
        default=room.world_bounds[1][2],
    )
    height = ceiling_z - floor_z
    if height < 0.40:
        return None

    x_min = min(point[0] for point in footprint)
    x_max = max(point[0] for point in footprint)
    y_min = min(point[1] for point in footprint)
    y_max = max(point[1] for point in footprint)
    center = _polygon_centroid(footprint)
    mean = [sum(point[axis] for point in footprint) / len(footprint) for axis in range(2)]
    candidates = [center, mean, [(x_min + x_max) / 2, (y_min + y_max) / 2]]
    fractions = (0.15, 0.325, 0.5, 0.675, 0.85)
    candidates.extend([
        [x_min + (x_max - x_min) * fx, y_min + (y_max - y_min) * fy]
        for fx in fractions for fy in fractions
    ])
    unique_candidates: list[list[float]] = []
    for candidate in candidates:
        if not any(math.dist(candidate, existing) < 1e-8 for existing in unique_candidates):
            unique_candidates.append(candidate)
    unique_candidates.sort(key=lambda point: math.dist(point, center))

    span = min(x_max - x_min, y_max - y_min)
    boundary_clearance = min(0.12, max(0.03, span * 0.04))
    enabled_objects = [
        entity for entity in room.objects
        if entity.confidence == "unknown" or CONFIDENCE_ORDER[entity.confidence] >= threshold
    ]
    object_clearance = min(0.08, max(0.02, span * 0.02))
    z_candidates = [floor_z + height * fraction for fraction in (0.72, 0.50, 0.30)]
    for z in z_candidates:
        if z <= floor_z + 0.15 or z >= ceiling_z - 0.15:
            continue
        for xy in unique_candidates:
            if not _point_in_polygon(xy, footprint):
                continue
            if min(
                _segment_distance(xy, footprint[index], footprint[(index + 1) % len(footprint)])
                for index in range(len(footprint))
            ) < boundary_clearance:
                continue
            blocked = any(
                bounds[0][0] - object_clearance <= xy[0] <= bounds[1][0] + object_clearance
                and bounds[0][1] - object_clearance <= xy[1] <= bounds[1][1] + object_clearance
                and bounds[0][2] - object_clearance <= z <= bounds[1][2] + object_clearance
                for bounds in (entity.world_bounds for entity in enabled_objects)
            )
            if not blocked:
                return [round(xy[0], 6), round(xy[1], 6), round(z, 6)]
    return None


def _local_box(center: list[float], size: list[float]) -> str:
    position = ",".join(f"{value:.9g}" for value in center)
    dimensions = ",".join(f"{max(value, 0.001):.9g}" for value in size)
    return f"translate([{position}]) cube([{dimensions}], center=true);"


def _semantic_object(entity: NormalizedEntity) -> tuple[str, str]:
    width, height, depth = entity.dimensions
    category = entity.category.lower().replace("_", " ").replace("-", " ")
    if min(width, height, depth) < 0.05:
        return _entity_cube(entity, 0.01), "bounding-box"

    parts: list[str] = []
    proxy = "bounding-box"
    if "chair" in category:
        proxy = "chair"
        seat_t = max(0.04, min(0.10, 0.10 * height))
        seat_y = -0.12 * height
        leg_h = seat_y + height / 2
        leg_w = max(0.025, min(0.07, 0.10 * min(width, depth)))
        inset_x = max(0.0, width / 2 - 1.6 * leg_w)
        inset_z = max(0.0, depth / 2 - 1.6 * leg_w)
        parts.append(_local_box([0, seat_y, 0], [0.92 * width, seat_t, 0.92 * depth]))
        back_h = height / 2 - seat_y + seat_t / 2
        parts.append(_local_box(
            [0, height / 2 - back_h / 2, depth / 2 - 0.06 * depth],
            [0.92 * width, back_h, max(0.04, 0.12 * depth)],
        ))
        leg_box_h = leg_h + seat_t / 2
        for x in (-inset_x, inset_x):
            for z in (-inset_z, inset_z):
                parts.append(_local_box(
                    [x, -height / 2 + leg_box_h / 2, z],
                    [leg_w, leg_box_h, leg_w],
                ))
    elif "table" in category:
        proxy = "table"
        top_t = max(0.04, min(0.12, 0.12 * height))
        leg_h = height - top_t
        leg_w = max(0.03, min(0.10, 0.08 * min(width, depth)))
        inset_x = max(0.0, width / 2 - 1.6 * leg_w)
        inset_z = max(0.0, depth / 2 - 1.6 * leg_w)
        parts.append(_local_box([0, height / 2 - top_t / 2, 0], [width, top_t, depth]))
        leg_box_h = leg_h + top_t / 2
        for x in (-inset_x, inset_x):
            for z in (-inset_z, inset_z):
                parts.append(_local_box(
                    [x, -height / 2 + leg_box_h / 2, z],
                    [leg_w, leg_box_h, leg_w],
                ))
    elif "sofa" in category:
        proxy = "sofa"
        base_h = 0.42 * height
        back_t = max(0.08, 0.16 * depth)
        arm_w = max(0.06, 0.10 * width)
        parts.extend([
            _local_box([0, -height / 2 + base_h / 2, 0], [width, base_h, 0.88 * depth]),
            _local_box(
                [0, 0.10 * height, depth / 2 - back_t / 2],
                [width, 0.80 * height, back_t],
            ),
            _local_box(
                [-width / 2 + arm_w / 2, -0.12 * height, 0],
                [arm_w, 0.58 * height, depth],
            ),
            _local_box(
                [width / 2 - arm_w / 2, -0.12 * height, 0],
                [arm_w, 0.58 * height, depth],
            ),
        ])
    elif "bed" in category:
        proxy = "bed"
        mattress_h = 0.42 * height
        frame_h = 0.24 * height
        head_t = max(0.05, 0.08 * depth)
        parts.extend([
            _local_box([0, -height / 2 + frame_h / 2, 0], [width, frame_h, depth]),
            _local_box(
                [0, -height / 2 + frame_h + mattress_h / 2, -0.02 * depth],
                [0.96 * width, mattress_h, 0.92 * depth],
            ),
            _local_box(
                [0, 0, depth / 2 - head_t / 2],
                [width, height, head_t],
            ),
        ])
    elif "stair" in category or "step" in category:
        proxy = "steps"
        count = 5
        for index in range(count):
            step_height = height * (index + 1) / count
            step_depth = depth / count
            parts.append(_local_box(
                [0, -height / 2 + step_height / 2, -depth / 2 + step_depth * (index + 0.5)],
                [width, step_height, step_depth * 1.02],
            ))
    else:
        return _entity_cube(entity, 0.01), proxy

    body = "\n    ".join(parts)
    return f"multmatrix({_scad_matrix(entity.transform)}) union() {{\n    {body}\n  }}", proxy


def compile_room_to_scad(
    room: NormalizedRoom,
    *,
    minimum_confidence: Literal["low", "medium", "high"] = "low",
) -> tuple[str, list[dict[str, Any]]]:
    threshold = CONFIDENCE_ORDER[minimum_confidence]
    warnings: list[dict[str, Any]] = []
    accepted = lambda entity: (
        entity.confidence == "unknown" or CONFIDENCE_ORDER[entity.confidence] >= threshold
    )
    enabled_walls = [wall for wall in room.walls if accepted(wall)]
    enabled_floors = [floor for floor in room.floors if accepted(floor)]
    enabled_ceilings = [ceiling for ceiling in room.ceilings if accepted(ceiling)]
    enabled_openings = [
        entity
        for group in (room.doors, room.windows, room.openings)
        for entity in group
        if accepted(entity)
    ]
    wall_tops = [wall.world_bounds[1][2] for wall in enabled_walls]
    ceiling_underside = max(wall_tops, default=room.world_bounds[1][2])
    closure_footprints = [
        (_floor_footprint(floor), floor.world_bounds[1][2])
        for floor in enabled_floors
    ]
    footprint_source = "floor"
    if not closure_footprints and enabled_walls:
        x_min = min(wall.world_bounds[0][0] for wall in enabled_walls)
        x_max = max(wall.world_bounds[1][0] for wall in enabled_walls)
        y_min = min(wall.world_bounds[0][1] for wall in enabled_walls)
        y_max = max(wall.world_bounds[1][1] for wall in enabled_walls)
        floor_z = min(wall.world_bounds[0][2] for wall in enabled_walls)
        closure_footprints = [
            ([[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]], floor_z)
        ]
        footprint_source = "wall_bounds"
    lines = [
        "$fn=32;",
        "WALL_THICKNESS = 0.12;",
        "FLOOR_THICKNESS = 0.05;",
        "OPENING_CLEARANCE = 0.02;",
        "",
    ]
    for wall in room.walls:
        if not accepted(wall):
            warnings.append({"code": "low_confidence_disabled", "entity": wall.identifier})
    if enabled_walls:
        lines.extend([
            "module Solid_Wall_RoomShell() {",
            "  difference() {" if enabled_openings else "  union() {",
            "    union() {",
        ])
    for wall in enabled_walls:
        if wall.curve is not None and not wall.polygons:
            warnings.append({
                "code": "curved_surface_bounds_fallback",
                "entity": wall.identifier,
                "message": "Curved wall metadata is preserved, but this compiler uses its oriented bounds.",
            })
        if len(wall.polygons) > 1:
            warnings.append({
                "code": "multiple_polygons_first_used",
                "entity": wall.identifier,
                "message": "Only the first wall polygon is compiled; all polygons remain in normalized evidence.",
            })
        lines.append(f"      {_entity_surface(wall, 0.12)}")
    if enabled_walls and not enabled_ceilings:
        for footprint, floor_z in closure_footprints:
            height = ceiling_underside - floor_z
            if height <= 1e-6:
                continue
            points = json.dumps(footprint, separators=(",", ":"))
            lines.extend([
                f"      translate([0,0,{floor_z:.9g}])",
                f"        linear_extrude(height={height:.9g})",
                "          difference() {",
                f"            offset(delta=WALL_THICKNESS/2) polygon(points={points});",
                f"            offset(delta=-WALL_THICKNESS/2) polygon(points={points});",
                "          }",
            ])
        if closure_footprints:
            warnings.append({
                "code": "inferred_perimeter_closure",
                "message": "The captured wall solids were unioned with a full-height perimeter ring so the inferred ceiling does not leave exterior gaps.",
                "ceiling_underside_z": ceiling_underside,
                "footprint_source": footprint_source,
            })
    if enabled_walls:
        lines.append("    }")
        if enabled_openings:
            for opening in enabled_openings:
                enlarged = opening.model_copy(deep=True)
                enlarged.dimensions = [
                    opening.dimensions[0] + 2 * 0.02,
                    opening.dimensions[1] + 2 * 0.02,
                    max(opening.dimensions[2], 0.12) + 4 * 0.02,
                ]
                lines.append(f"    {_entity_cube(enlarged, 0.20)}")
                if not opening.parent_identifier:
                    warnings.append({
                        "code": "opening_without_parent_spatial_subtraction",
                        "entity": opening.identifier,
                        "message": "The opening has no parent wall and was subtracted from the unified wall shell by spatial intersection.",
                    })
            lines.append("  }")
        lines.extend(["}", ""])
    for index, floor in enumerate(room.floors, 1):
        if accepted(floor):
            if floor.curve is not None and not floor.polygons:
                warnings.append({
                    "code": "curved_surface_bounds_fallback",
                    "entity": floor.identifier,
                    "message": "Curved floor metadata is preserved, but this compiler uses its oriented bounds.",
                })
            if len(floor.polygons) > 1:
                warnings.append({
                    "code": "multiple_polygons_first_used",
                    "entity": floor.identifier,
                    "message": "Only the first floor polygon is compiled; all polygons remain in normalized evidence.",
                })
            lines.extend([
                f"module Solid_Floor_{index:03d}() {{",
                f"  {_entity_surface(floor, 0.05)}",
                "}", "",
            ])
    for index, ceiling in enumerate(enabled_ceilings, 1):
        lines.extend([
            f"module Solid_Ceiling_{index:03d}() {{",
            f"  {_entity_surface(ceiling, 0.12)}",
            "}", "",
        ])
    if not enabled_ceilings:
        for index, (footprint, _floor_z) in enumerate(closure_footprints, 1):
            points = json.dumps(footprint, separators=(",", ":"))
            lines.extend([
                f"module Solid_Ceiling_Inferred_{index:03d}() {{",
                f"  translate([0,0,{ceiling_underside:.9g}])",
                "    linear_extrude(height=WALL_THICKNESS)",
                f"      polygon(points={points});",
                "}", "",
            ])
        if closure_footprints:
            warnings.append({
                "code": "inferred_ceiling",
                "message": "No ceiling was captured; a horizontal ceiling was added at the highest wall top using WALL_THICKNESS.",
                "underside_z": ceiling_underside,
                "thickness": 0.12,
                "footprint_source": footprint_source,
            })
    category_counts: Counter[str] = Counter()
    semantic_proxy_counts: Counter[str] = Counter()
    for object_index, entity in enumerate(room.objects, 1):
        if not accepted(entity):
            warnings.append({"code": "low_confidence_disabled", "entity": entity.identifier})
            continue
        category = _safe_name(entity.category.title())
        category_counts[category] += 1
        object_scad, proxy = _semantic_object(entity)
        semantic_proxy_counts[proxy] += 1
        lines.extend([
            f"module Solid_Furniture_{category}_{category_counts[category]:03d}() {{",
            f"  {object_scad}",
            "}", "",
        ])
    detailed = {name: count for name, count in semantic_proxy_counts.items() if name != "bounding-box"}
    if detailed:
        warnings.append({
            "code": "semantic_cfd_proxies",
            "message": "Selected furniture categories use coarse CFD proxy shapes constrained by their captured oriented bounds; these are semantic approximations, not scanned detail.",
            "proxy_counts": detailed,
            "bounding_box_count": semantic_proxy_counts.get("bounding-box", 0),
        })
    modules = re.findall(r"^module\s+([A-Za-z_][A-Za-z0-9_]*)", "\n".join(lines), re.MULTILINE)
    if not modules:
        raise RoomCaptureError("empty_geometry", "No enabled wall, floor, or object can be compiled")
    lines.extend([f"{module}();" for module in modules])
    return "\n".join(lines) + "\n", warnings


def legal_regions(room: NormalizedRoom) -> dict[str, Any]:
    lower, upper = room.world_bounds
    floor_z = min((floor.world_bounds[1][2] for floor in room.floors), default=lower[2])
    ceiling_z = min(
        (ceiling.world_bounds[0][2] for ceiling in room.ceilings),
        default=max((wall.world_bounds[1][2] for wall in room.walls), default=upper[2]),
    )
    return {
        "sprinkler": {
            "xy_bounds": [[lower[0], lower[1]], [upper[0], upper[1]]],
            "z": round(ceiling_z - 0.05, 9),
        },
        "ignition": {
            "bounds": [[lower[0], lower[1], floor_z], [upper[0], upper[1], ceiling_z]],
            "geometry": False,
        },
    }


def _json_member(files: dict[str, bytes], name: str) -> dict[str, Any] | None:
    payload = files.get(name)
    if payload is None:
        return None
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RoomCaptureError("invalid_json", f"{name} is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise RoomCaptureError("invalid_json", f"{name} root must be an object")
    return value


def _read_bundle(payload: bytes) -> dict[str, bytes]:
    if len(payload) > MAX_BUNDLE_BYTES:
        raise RoomCaptureError("bundle_too_large", "Room Capture Bundle exceeds 256 MB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise RoomCaptureError("invalid_bundle", "upload is not a valid ZIP bundle") from exc
    entries = [info for info in archive.infolist() if not info.is_dir()]
    for info in entries:
        path = Path(info.filename)
        if path.is_absolute() or ".." in path.parts:
            raise RoomCaptureError("unexpected_bundle_member", f"unsupported bundle member: {info.filename}")
    roots = {Path(info.filename).parts[0] for info in entries if len(Path(info.filename).parts) > 1}
    wrapped = bool(entries) and len(roots) == 1 and all(
        len(Path(info.filename).parts) > 1 for info in entries
    )
    wrapper = next(iter(roots)) if wrapped else None
    files: dict[str, bytes] = {}
    total_size = 0
    for info in entries:
        path = Path(info.filename)
        name = "/".join(path.parts[1:]) if wrapper else info.filename
        if name not in EXPECTED_MEMBERS:
            raise RoomCaptureError("unexpected_bundle_member", f"unsupported bundle member: {name}")
        if info.file_size > MAX_MEMBER_BYTES:
            raise RoomCaptureError("bundle_member_too_large", f"{name} exceeds 128 MB")
        if name in files:
            raise RoomCaptureError("duplicate_bundle_member", f"duplicate bundle member: {name}")
        total_size += info.file_size
        if total_size > MAX_BUNDLE_BYTES:
            raise RoomCaptureError("bundle_too_large", "uncompressed Room Capture Bundle exceeds 256 MB")
        files[name] = archive.read(info)
    return files


def import_room_capture(payload: bytes, filename: str) -> tuple[NormalizedRoom, dict[str, bytes], dict[str, Any]]:
    suffix = filename.lower()
    if suffix.endswith(".zip"):
        files = _read_bundle(payload)
        manifest_payload = _json_member(files, "manifest.json")
        if manifest_payload is None:
            raise RoomCaptureError("missing_manifest", "manifest.json is required in a Room Capture Bundle")
        try:
            manifest = RoomBundleManifest.model_validate(manifest_payload)
        except ValueError as exc:
            raise RoomCaptureError("invalid_manifest", str(exc)) from exc
        for name, expected in manifest.files.items():
            if name not in files:
                raise RoomCaptureError("missing_bundle_member", f"manifest declares missing file {name}")
            actual = sha256_bytes(files[name])
            if actual.lower() != str(expected).lower():
                raise RoomCaptureError(
                    "hash_mismatch", f"SHA-256 mismatch for {name}",
                    details={"expected": expected, "actual": actual},
                )
        expected_presence = {
            "json": "captured-room.json" in files,
            "usdz": "captured-room.usdz" in files,
            "metadata": "usdz-metadata.json" in files,
            "normalized": "normalized-room.json" in files,
        }
        mismatches = [
            key for key, present in expected_presence.items()
            if bool(manifest.contains.get(key, False)) != present
        ]
        if mismatches:
            raise RoomCaptureError(
                "manifest_presence_mismatch",
                f"manifest contains flags disagree with bundle members: {', '.join(mismatches)}",
            )
        normalized_payload = _json_member(files, "normalized-room.json")
        if normalized_payload is not None:
            try:
                room = NormalizedRoom.model_validate(normalized_payload)
            except ValueError as exc:
                raise RoomCaptureError("invalid_normalized_room", str(exc)) from exc
            input_mode = "normalized-room"
        else:
            captured = _json_member(files, "captured-room.json")
            if captured is None:
                raise RoomCaptureError(
                    "missing_room_data", "bundle needs normalized-room.json or captured-room.json"
                )
            room = normalize_captured_room(captured)
            input_mode = "captured-room-fallback"
        evidence = {"manifest": manifest.model_dump(), "input_mode": input_mode}
        return room, files, evidence
    try:
        captured = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RoomCaptureError("invalid_json", "JSON-only upload is invalid") from exc
    if isinstance(captured, dict) and captured.get("schema") == ROOM_SCHEMA:
        try:
            room = NormalizedRoom.model_validate(captured)
        except ValueError as exc:
            raise RoomCaptureError("invalid_normalized_room", str(exc)) from exc
        return room, {"normalized-room.json": payload}, {
            "manifest": None,
            "input_mode": "normalized-json",
        }
    return normalize_captured_room(captured), {"captured-room.json": payload}, {
        "manifest": None,
        "input_mode": "json-only-fallback",
    }


def consistency_report(
    room: NormalizedRoom,
    files: dict[str, bytes],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    warnings: list[dict[str, Any]] = []
    checks = []
    manifest = evidence.get("manifest") or {}
    normalized_ids = {
        entity.identifier for group in ENTITY_GROUPS for entity in getattr(room, group)
    }
    floor_tilts = []
    for floor in room.floors:
        matrix = _matrix_rows(floor.transform)
        normal = [matrix[axis][2] for axis in range(3)]
        magnitude = math.sqrt(sum(value * value for value in normal)) or 1.0
        floor_tilts.append(abs(normal[2]) / magnitude)
    if floor_tilts:
        checks.append({
            "name": "floor_horizontal",
            "passed": min(floor_tilts) >= math.cos(math.radians(10)),
            "minimum_abs_normal_z": min(floor_tilts),
        })
    wall_verticality = []
    for wall in room.walls:
        matrix = _matrix_rows(wall.transform)
        normal = [matrix[axis][2] for axis in range(3)]
        magnitude = math.sqrt(sum(value * value for value in normal)) or 1.0
        wall_verticality.append(abs(normal[2]) / magnitude)
    if wall_verticality:
        checks.append({
            "name": "walls_vertical",
            "passed": max(wall_verticality) <= math.sin(math.radians(10)),
            "maximum_abs_normal_z": max(wall_verticality),
        })
    mirrored = []
    for group in ENTITY_GROUPS:
        for entity in getattr(room, group):
            matrix = _matrix_rows(entity.transform)
            rotation = [row[:3] for row in matrix[:3]]
            determinant = (
                rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
                - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
                + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
            )
            if determinant <= 0:
                mirrored.append(entity.identifier)
    checks.append({
        "name": "right_handed_transforms",
        "passed": not mirrored,
        "mirrored_entities": mirrored,
    })
    if manifest:
        checks.append({"name": "units", "passed": manifest.get("units") == room.units})
        checks.append({
            "name": "up_axis",
            "passed": manifest.get("source_up_axis") == room.coordinate_convention.source_up_axis,
        })
        summary = manifest.get("geometry_summary")
        if isinstance(summary, dict):
            summary_counts = summary.get("entity_counts")
            if isinstance(summary_counts, dict):
                checks.append({
                    "name": "manifest_entity_counts",
                    "passed": all(
                        int(summary_counts.get(group, 0 if group == "ceilings" else -1)) == len(getattr(room, group))
                        for group in ENTITY_GROUPS
                    ),
                })
            summary_bounds = summary.get("world_bounds")
            if (
                isinstance(summary_bounds, list) and len(summary_bounds) == 2
                and all(isinstance(row, list) and len(row) == 3 for row in summary_bounds)
            ):
                try:
                    difference = max(
                        abs(float(summary_bounds[side][axis]) - room.world_bounds[side][axis])
                        for side in range(2) for axis in range(3)
                    )
                    checks.append({
                        "name": "manifest_world_bounds",
                        "passed": difference <= 0.05,
                        "max_difference_m": difference,
                        "tolerance_m": 0.05,
                    })
                except (TypeError, ValueError):
                    checks.append({"name": "manifest_world_bounds", "passed": False})
    captured = _json_member(files, "captured-room.json")
    if captured is not None:
        try:
            adapted = normalize_captured_room(captured)
            source_ids = {
                entity.identifier for group in ENTITY_GROUPS for entity in getattr(adapted, group)
            }
            checks.append({
                "name": "captured_room_identifiers",
                "passed": source_ids == normalized_ids,
                "captured_count": len(source_ids),
                "normalized_count": len(normalized_ids),
            })
            count_match = all(
                len(getattr(adapted, group)) == len(getattr(room, group)) for group in ENTITY_GROUPS
            )
            checks.append({"name": "captured_room_entity_counts", "passed": count_match})
            bounds_error = max(
                abs(adapted.world_bounds[side][axis] - room.world_bounds[side][axis])
                for side in range(2) for axis in range(3)
            )
            checks.append({
                "name": "captured_room_world_bounds",
                "passed": bounds_error <= 0.05,
                "max_difference_m": bounds_error,
                "tolerance_m": 0.05,
            })
        except RoomCaptureError as error:
            warnings.append({
                "code": "captured_room_consistency_unavailable",
                "message": str(error),
            })
    metadata = _json_member(files, "usdz-metadata.json")
    if metadata is not None:
        metadata_text = json.dumps(metadata)
        metadata_ids = set(re.findall(
            r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}",
            metadata_text,
        ))
        overlap = {value.upper() for value in metadata_ids}.intersection(
            value.upper() for value in normalized_ids
        )
        passed = not metadata_ids or bool(overlap)
        checks.append({
            "name": "metadata_identifier_mapping",
            "passed": passed,
            "metadata_identifier_count": len(metadata_ids),
            "matched_identifier_count": len(overlap),
        })
        if not passed:
            warnings.append({
                "code": "metadata_identifier_mismatch",
                "message": "USDZ metadata UUIDs do not directly match normalized entities; no source was silently preferred.",
            })
    if "captured-room.usdz" in files:
        try:
            archive = zipfile.ZipFile(io.BytesIO(files["captured-room.usdz"]))
            usda = "\n".join(
                archive.read(name).decode(errors="replace")
                for name in archive.namelist() if name.lower().endswith(".usda")
            )
            units = re.search(r"metersPerUnit\s*=\s*([0-9.eE+-]+)", usda)
            up_axis = re.search(r'upAxis\s*=\s*"([A-Za-z])"', usda)
            checks.extend([
                {"name": "usdz_units", "passed": not units or math.isclose(float(units.group(1)), 1.0), "value": units.group(1) if units else None},
                {"name": "usdz_up_axis", "passed": not up_axis or up_axis.group(1).upper() == room.coordinate_convention.source_up_axis, "value": up_axis.group(1) if up_axis else None},
            ])
            mesh_points: list[list[float]] = []
            for name in archive.namelist():
                if not name.lower().endswith(".usda"):
                    continue
                source = archive.read(name).decode(errors="replace")
                for point_match in re.finditer(
                    r"point3f\[\]\s+points\s*=\s*\[(.*?)\]", source, re.DOTALL
                ):
                    points = [
                        [float(value) for value in row.split(",")]
                        for row in re.findall(r"\(([^()]*)\)", point_match.group(1))
                    ]
                    transform_line = next((
                        line for line in source[point_match.end():].splitlines()
                        if "matrix4d xformOp:transform" in line
                    ), None)
                    matrices = [
                        [float(value) for value in row.split(",")]
                        for row in re.findall(r"\(([^()]*)\)", transform_line or "")
                    ]
                    if len(matrices) != 4 or any(len(row) != 4 for row in matrices):
                        continue
                    for point in points:
                        if len(point) != 3:
                            continue
                        vector = [*point, 1.0]
                        apple = [
                            sum(vector[index] * matrices[index][axis] for index in range(4))
                            for axis in range(4)
                        ]
                        if abs(apple[3]) < 1e-12:
                            continue
                        converted = [apple[0] / apple[3], -apple[2] / apple[3], apple[1] / apple[3]]
                        mesh_points.append(converted)
            if mesh_points:
                mesh_bounds = [
                    [min(point[axis] for point in mesh_points) for axis in range(3)],
                    [max(point[axis] for point in mesh_points) for axis in range(3)],
                ]
                mesh_extents = sorted(
                    mesh_bounds[1][axis] - mesh_bounds[0][axis] for axis in range(3)
                )
                room_extents = sorted(
                    room.world_bounds[1][axis] - room.world_bounds[0][axis] for axis in range(3)
                )
                extent_difference = max(
                    abs(mesh_extents[axis] - room_extents[axis]) for axis in range(3)
                )
                tolerance = max(0.10, max(room_extents) * 0.05)
                checks.append({
                    "name": "usdz_world_extent",
                    "passed": extent_difference <= tolerance,
                    "mesh_bounds_z_up_m": mesh_bounds,
                    "max_extent_difference_m": extent_difference,
                    "tolerance_m": tolerance,
                    "point_count": len(mesh_points),
                })
            elif usda:
                warnings.append({
                    "code": "usdz_bounds_unavailable",
                    "message": "USDZ contains USDA but no directly inspectable mesh points; bounds were not silently inferred.",
                })
            else:
                warnings.append({
                    "code": "usdz_bounds_unavailable",
                    "message": "Binary USDZ bounds require an external USD library; units and up-axis checks still apply.",
                })
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            warnings.append({"code": "invalid_usdz", "message": str(exc)})
    failed = [check for check in checks if not check["passed"]]
    return {
        "status": "warning" if failed or warnings else "consistent",
        "checks": checks,
        "warnings": warnings,
        "entity_counts": {group: len(getattr(room, group)) for group in ENTITY_GROUPS},
        "world_bounds": room.world_bounds,
    }
