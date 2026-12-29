from __future__ import annotations

import json
import hashlib
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


FREECAD_RELATIVE = Path(".prepfoam") / "freecad"
FREECAD_MANIFEST = FREECAD_RELATIVE / "manifest.json"
FREECAD_PATCH_MANIFEST = FREECAD_RELATIVE / "patches.json"
FREECAD_MODEL_SPEC = FREECAD_RELATIVE / "model-spec.json"
FREECAD_SOURCE_REF = FREECAD_RELATIVE / "source-ref.json"
FREECAD_ENTITY_NAMES = FREECAD_RELATIVE / "entity-names.json"
FREECAD_CAPABILITY_PROFILE = "freecad-1.1-experimental"
FREECAD_CAPABILITIES = frozenset({
    "cad.geometry", "cad.transform3d", "cad.face_rematching", "cad.primitives",
    "cad.booleans", "cad.fluid_domain", "cad.external_exchange", "cad.parameters",
    "cad.metadata",
})

Vector3 = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]


class CadSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    relative_path: str
    sha256: str = Field(..., pattern=r"^[a-f0-9]{64}$")
    original_name: str = Field(..., min_length=1, max_length=255)
    origin: Literal["initial_import", "external_freecad"]

    @model_validator(mode="after")
    def safe_relative_path(self):
        path = Path(self.relative_path)
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in {
            ".fcstd", ".step", ".stp", ".iges", ".igs", ".brep", ".brp",
        }:
            raise ValueError("source reference must be a supported Case-relative CAD path")
        if path.parts[:2] != (".prepfoam", "freecad"):
            raise ValueError("source reference must stay below .prepfoam/freecad")
        return self


class CadEntityNames(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    names: dict[str, str] = Field(default_factory=dict)
    face_names: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_names(self):
        normalized: dict[str, str] = {}
        normalized_faces: dict[str, str] = {}

        def normalize(mapping: dict[str, str], pattern: str, error: str) -> dict[str, str]:
            values = {}
            for stable_id, name in mapping.items():
                if not re.fullmatch(pattern, stable_id):
                    raise ValueError(error)
                value = name.strip()
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9 _.-]{0,79}", value):
                    raise ValueError("CAD display names must be bounded engineering identifiers")
                values[stable_id] = value
            return values

        normalized = normalize(
            self.names, r"cad_entity_[a-f0-9]{16}",
            "entity display names require stable CAD entity IDs",
        )
        if len(set(normalized.values())) != len(normalized):
            raise ValueError("entity display names must be unique")
        normalized_faces = normalize(
            self.face_names, r"cad_entity_[a-f0-9]{16}_face_[a-f0-9]{16}",
            "face display names require stable CAD face IDs",
        )
        for name in (*normalized.values(), *normalized_faces.values()):
            value = name.strip()
            if not value:
                raise ValueError("CAD display names must not be empty")
        object.__setattr__(self, "names", normalized)
        object.__setattr__(self, "face_names", normalized_faces)
        return self


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_ref_for_path(case_dir: Path, source: Path, origin: Literal["initial_import", "external_freecad"]) -> CadSourceRef:
    resolved_case = case_dir.resolve()
    resolved_source = source.resolve()
    if not resolved_source.is_file() or not resolved_source.is_relative_to(resolved_case):
        raise ValueError("FreeCAD source must be a file inside the Case")
    return CadSourceRef(
        relative_path=resolved_source.relative_to(resolved_case).as_posix(),
        sha256=_file_sha256(resolved_source),
        original_name=source.name,
        origin=origin,
    )


def load_source_ref(case_dir: Path) -> CadSourceRef:
    path = case_dir / FREECAD_SOURCE_REF
    if path.is_file():
        try:
            reference = CadSourceRef.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"invalid FreeCAD source reference: {path}") from exc
    else:
        source_dir = case_dir / FREECAD_RELATIVE / "source"
        sources = [item for item in source_dir.iterdir() if item.is_file()] if source_dir.is_dir() else []
        if len(sources) != 1:
            raise ValueError("FreeCAD case must retain exactly one legacy immutable source file")
        reference = source_ref_for_path(case_dir, sources[0], "initial_import")
    source = (case_dir / reference.relative_path).resolve()
    if not source.is_relative_to(case_dir.resolve()) or not source.is_file():
        raise ValueError("active FreeCAD source does not exist inside the Case")
    if _file_sha256(source) != reference.sha256:
        raise ValueError("active FreeCAD source hash does not match its immutable reference")
    return reference


def active_source_path(case_dir: Path) -> Path:
    return case_dir / load_source_ref(case_dir).relative_path


def _finite_vector(values: tuple[float, ...], size: int, field: str) -> tuple[float, ...]:
    if len(values) != size or not all(math.isfinite(value) for value in values):
        raise ValueError(f"{field} must contain {size} finite numbers")
    return tuple(float(value) for value in values)


def normalize_quaternion(values: Quaternion) -> Quaternion:
    x, y, z, w = _finite_vector(values, 4, "quaternion_xyzw")
    magnitude = math.sqrt(x * x + y * y + z * z + w * w)
    if magnitude <= 1.0e-12:
        raise ValueError("quaternion_xyzw must not be zero")
    normalized = (x / magnitude, y / magnitude, z / magnitude, w / magnitude)
    if normalized[3] < 0:
        normalized = tuple(-value for value in normalized)
    return normalized  # type: ignore[return-value]


def quaternion_from_axis_angle(axis: Vector3, angle_rad: float) -> Quaternion:
    x, y, z = _finite_vector(axis, 3, "rotation axis")
    if not math.isfinite(angle_rad):
        raise ValueError("rotation angle must be finite")
    magnitude = math.sqrt(x * x + y * y + z * z)
    if magnitude <= 1.0e-12:
        if abs(angle_rad) <= 1.0e-12:
            return (0.0, 0.0, 0.0, 1.0)
        raise ValueError("rotation axis must not be zero")
    half = angle_rad * 0.5
    scale = math.sin(half) / magnitude
    return normalize_quaternion((x * scale, y * scale, z * scale, math.cos(half)))


class AxisAngleRotation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    axis: Vector3
    center_m: Vector3 = (0.0, 0.0, 0.0)
    angle_deg: float | None = None
    angle_rad: float | None = None

    @model_validator(mode="after")
    def validate_angle(self):
        if (self.angle_deg is None) == (self.angle_rad is None):
            raise ValueError("provide exactly one of angle_deg or angle_rad")
        angle = math.radians(self.angle_deg) if self.angle_deg is not None else self.angle_rad
        quaternion_from_axis_angle(self.axis, float(angle))
        _finite_vector(self.center_m, 3, "center_m")
        return self

    def quaternion(self) -> Quaternion:
        angle = math.radians(self.angle_deg) if self.angle_deg is not None else self.angle_rad
        return quaternion_from_axis_angle(self.axis, float(angle))


class CanonicalTransform3D(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    schema_version: Literal[1] = 1
    translation_m: Vector3 = (0.0, 0.0, 0.0)
    quaternion_xyzw: Quaternion = (0.0, 0.0, 0.0, 1.0)
    center_m: Vector3 = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def normalize_values(self):
        object.__setattr__(self, "translation_m", _finite_vector(self.translation_m, 3, "translation_m"))
        object.__setattr__(self, "center_m", _finite_vector(self.center_m, 3, "center_m"))
        object.__setattr__(self, "quaternion_xyzw", normalize_quaternion(self.quaternion_xyzw))
        return self


class Transform3DInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    translation_m: Vector3 = (0.0, 0.0, 0.0)
    rotation: AxisAngleRotation | None = None
    quaternion_xyzw: Quaternion | None = None
    center_m: Vector3 = (0.0, 0.0, 0.0)
    mode: Literal["absolute", "relative"] = "absolute"
    enabled: bool | None = None

    @model_validator(mode="after")
    def validate_rotation_input(self):
        if self.rotation is not None and self.quaternion_xyzw is not None:
            raise ValueError("use axis-angle rotation or quaternion_xyzw, not both")
        _finite_vector(self.translation_m, 3, "translation_m")
        _finite_vector(self.center_m, 3, "center_m")
        if self.quaternion_xyzw is not None:
            normalize_quaternion(self.quaternion_xyzw)
        return self

    def canonical(self) -> CanonicalTransform3D:
        if self.rotation is not None:
            quaternion = self.rotation.quaternion()
            center = self.rotation.center_m
        else:
            quaternion = self.quaternion_xyzw or (0.0, 0.0, 0.0, 1.0)
            center = self.center_m
        return CanonicalTransform3D(
            translation_m=self.translation_m,
            quaternion_xyzw=quaternion,
            center_m=center,
        )


class _PrimitiveBase(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")


class BoxPrimitive(_PrimitiveBase):
    kind: Literal["box"] = "box"
    size_m: Vector3
    origin_m: Vector3 = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def positive_size(self):
        if any(value <= 0 for value in _finite_vector(self.size_m, 3, "size_m")):
            raise ValueError("box size_m values must be positive")
        _finite_vector(self.origin_m, 3, "origin_m")
        return self


class CylinderPrimitive(_PrimitiveBase):
    kind: Literal["cylinder"] = "cylinder"
    radius_m: float = Field(..., gt=0)
    height_m: float = Field(..., gt=0)
    origin_m: Vector3 = (0.0, 0.0, 0.0)
    axis: Vector3 = (0.0, 0.0, 1.0)

    @model_validator(mode="after")
    def valid_axis(self):
        _finite_vector(self.origin_m, 3, "origin_m")
        if math.sqrt(sum(value * value for value in _finite_vector(self.axis, 3, "axis"))) <= 1.0e-12:
            raise ValueError("primitive axis must not be zero")
        return self


class SpherePrimitive(_PrimitiveBase):
    kind: Literal["sphere"] = "sphere"
    radius_m: float = Field(..., gt=0)
    center_m: Vector3 = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def finite_center(self):
        _finite_vector(self.center_m, 3, "center_m")
        return self


class ConePrimitive(_PrimitiveBase):
    kind: Literal["cone"] = "cone"
    radius1_m: float = Field(..., gt=0)
    radius2_m: float = Field(..., ge=0)
    height_m: float = Field(..., gt=0)
    origin_m: Vector3 = (0.0, 0.0, 0.0)
    axis: Vector3 = (0.0, 0.0, 1.0)

    @model_validator(mode="after")
    def valid_axis(self):
        _finite_vector(self.origin_m, 3, "origin_m")
        if math.sqrt(sum(value * value for value in _finite_vector(self.axis, 3, "axis"))) <= 1.0e-12:
            raise ValueError("primitive axis must not be zero")
        return self


class PipePrimitive(_PrimitiveBase):
    kind: Literal["pipe"] = "pipe"
    inner_radius_m: float = Field(..., gt=0)
    outer_radius_m: float = Field(..., gt=0)
    length_m: float = Field(..., gt=0)
    origin_m: Vector3 = (0.0, 0.0, 0.0)
    axis: Vector3 = (0.0, 0.0, 1.0)

    @model_validator(mode="after")
    def valid_pipe(self):
        if self.inner_radius_m >= self.outer_radius_m:
            raise ValueError("pipe inner_radius_m must be less than outer_radius_m")
        CylinderPrimitive(
            name=self.name, radius_m=self.outer_radius_m, height_m=self.length_m,
            origin_m=self.origin_m, axis=self.axis,
        )
        return self


class EnclosurePrimitive(_PrimitiveBase):
    kind: Literal["enclosure"] = "enclosure"
    inner_size_m: Vector3
    wall_thickness_m: float = Field(..., gt=0)
    origin_m: Vector3 = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def positive_inner_size(self):
        if any(value <= 0 for value in _finite_vector(self.inner_size_m, 3, "inner_size_m")):
            raise ValueError("enclosure inner_size_m values must be positive")
        _finite_vector(self.origin_m, 3, "origin_m")
        return self


CadPrimitive = Annotated[
    Union[BoxPrimitive, CylinderPrimitive, SpherePrimitive, ConePrimitive, PipePrimitive, EnclosurePrimitive],
    Field(discriminator="kind"),
]


class CadPrimitiveRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    definition: CadPrimitive


class CadBooleanOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    operation_id: str = Field(..., pattern=r"^cad_op_[a-f0-9]{16}$")
    kind: Literal["cut", "fuse", "common", "extract_fluid_domain"]
    operand_entity_ids: tuple[str, ...] = Field(..., min_length=2, max_length=100)
    result_entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    result_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")

    @model_validator(mode="after")
    def unique_operands(self):
        if len(set(self.operand_entity_ids)) != len(self.operand_entity_ids):
            raise ValueError("boolean operands must be unique")
        if self.result_entity_id in self.operand_entity_ids:
            raise ValueError("boolean result must have a new entity ID")
        return self


class CadModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    primitives: tuple[CadPrimitiveRecord, ...] = ()
    operations: tuple[CadBooleanOperation, ...] = ()


EditablePrimitiveParameter = Literal[
    "size_x_m", "size_y_m", "size_z_m", "radius_m", "height_m",
    "radius1_m", "radius2_m", "inner_radius_m", "outer_radius_m", "length_m",
    "inner_x_m", "inner_y_m", "inner_z_m", "wall_thickness_m",
]

PRIMITIVE_PARAMETER_MAP = {
    "box": {"size_x_m": ("size_m", 0), "size_y_m": ("size_m", 1), "size_z_m": ("size_m", 2)},
    "cylinder": {"radius_m": ("radius_m", None), "height_m": ("height_m", None)},
    "sphere": {"radius_m": ("radius_m", None)},
    "cone": {
        "radius1_m": ("radius1_m", None), "radius2_m": ("radius2_m", None),
        "height_m": ("height_m", None),
    },
    "pipe": {
        "inner_radius_m": ("inner_radius_m", None), "outer_radius_m": ("outer_radius_m", None),
        "length_m": ("length_m", None),
    },
    "enclosure": {
        "inner_x_m": ("inner_size_m", 0), "inner_y_m": ("inner_size_m", 1),
        "inner_z_m": ("inner_size_m", 2), "wall_thickness_m": ("wall_thickness_m", None),
    },
}


class CadParameterEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    parameter_name: EditablePrimitiveParameter
    value_m: float = Field(..., ge=0, le=1.0e6)


def editable_primitive_parameters(record: CadPrimitiveRecord) -> dict[str, float]:
    definition = record.definition
    payload = definition.model_dump(mode="json")
    result = {}
    for name, (field, index) in PRIMITIVE_PARAMETER_MAP[definition.kind].items():
        value = payload[field] if index is None else payload[field][index]
        result[name] = float(value)
    return result


def edit_primitive_parameter(spec: CadModelSpec, edit: CadParameterEdit) -> tuple[CadModelSpec, float, float]:
    matches = [record for record in spec.primitives if record.entity_id == edit.entity_id]
    if len(matches) != 1:
        raise ValueError("named parameter editing is limited to one Workbench-created primitive")
    record = matches[0]
    mapping = PRIMITIVE_PARAMETER_MAP[record.definition.kind]
    if edit.parameter_name not in mapping:
        raise ValueError(f"{edit.parameter_name} is not editable for {record.definition.kind}")
    if edit.value_m <= 0 and not (
        record.definition.kind == "cone" and edit.parameter_name == "radius2_m"
    ):
        raise ValueError(f"{edit.parameter_name} must be greater than zero")
    field, index = mapping[edit.parameter_name]
    payload = record.definition.model_dump(mode="json")
    old_value = float(payload[field] if index is None else payload[field][index])
    if index is None:
        payload[field] = edit.value_m
    else:
        vector = list(payload[field])
        vector[index] = edit.value_m
        payload[field] = vector
    definition = type(record.definition).model_validate(payload)
    updated_record = record.model_copy(update={"definition": definition})
    records = tuple(updated_record if item.entity_id == edit.entity_id else item for item in spec.primitives)
    return spec.model_copy(update={"primitives": records}), old_value, float(edit.value_m)


def load_model_spec(case_dir: Path) -> CadModelSpec:
    path = case_dir / FREECAD_MODEL_SPEC
    if not path.is_file():
        return CadModelSpec()
    try:
        return CadModelSpec.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid FreeCAD model spec: {path}") from exc


def canonical_transform(value: object) -> CanonicalTransform3D:
    if isinstance(value, CanonicalTransform3D):
        return value
    if not isinstance(value, dict):
        return CanonicalTransform3D()
    if "rotation" in value or "mode" in value:
        return Transform3DInput.model_validate(value).canonical()
    return CanonicalTransform3D.model_validate({
        "schema_version": value.get("schema_version", 1),
        "translation_m": value.get("translation_m", (0.0, 0.0, 0.0)),
        "quaternion_xyzw": value.get("quaternion_xyzw", (0.0, 0.0, 0.0, 1.0)),
        "center_m": value.get("center_m", (0.0, 0.0, 0.0)),
    })


def _rotation_matrix(quaternion: Quaternion) -> tuple[tuple[float, float, float], ...]:
    x, y, z, w = normalize_quaternion(quaternion)
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def _matrix_vector(matrix: tuple[tuple[float, float, float], ...], vector: Vector3) -> Vector3:
    return tuple(sum(matrix[row][column] * vector[column] for column in range(3)) for row in range(3))  # type: ignore[return-value]


def _matrix_multiply(
    left: tuple[tuple[float, float, float], ...],
    right: tuple[tuple[float, float, float], ...],
) -> tuple[tuple[float, float, float], ...]:
    return tuple(
        tuple(sum(left[row][index] * right[index][column] for index in range(3)) for column in range(3))
        for row in range(3)
    )


def _quaternion_multiply(left: Quaternion, right: Quaternion) -> Quaternion:
    lx, ly, lz, lw = left
    rx, ry, rz, rw = right
    return normalize_quaternion((
        lw * rx + lx * rw + ly * rz - lz * ry,
        lw * ry - lx * rz + ly * rw + lz * rx,
        lw * rz + lx * ry - ly * rx + lz * rw,
        lw * rw - lx * rx - ly * ry - lz * rz,
    ))


def rigid_components(transform: CanonicalTransform3D) -> tuple[tuple[tuple[float, float, float], ...], Vector3]:
    rotation = _rotation_matrix(transform.quaternion_xyzw)
    rotated_center = _matrix_vector(rotation, transform.center_m)
    offset = tuple(
        transform.center_m[index] - rotated_center[index] + transform.translation_m[index]
        for index in range(3)
    )
    return rotation, offset  # type: ignore[return-value]


def transform_point(transform: CanonicalTransform3D, point: Vector3) -> Vector3:
    rotation, offset = rigid_components(transform)
    rotated = _matrix_vector(rotation, point)
    return tuple(rotated[index] + offset[index] for index in range(3))  # type: ignore[return-value]


def compose_transforms(current: CanonicalTransform3D, delta: CanonicalTransform3D) -> CanonicalTransform3D:
    current_rotation, current_offset = rigid_components(current)
    delta_rotation, delta_offset = rigid_components(delta)
    rotation = _matrix_multiply(delta_rotation, current_rotation)
    offset_rotated = _matrix_vector(delta_rotation, current_offset)
    offset = tuple(offset_rotated[index] + delta_offset[index] for index in range(3))
    quaternion = _quaternion_multiply(delta.quaternion_xyzw, current.quaternion_xyzw)
    return CanonicalTransform3D(
        translation_m=offset,
        quaternion_xyzw=quaternion,
        center_m=(0.0, 0.0, 0.0),
    )


def resolve_transform_input(value: Transform3DInput, current: object = None) -> CanonicalTransform3D:
    requested = value.canonical()
    if value.mode == "relative":
        return compose_transforms(canonical_transform(current), requested)
    return requested


class CadPatchGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    patch_id: str = Field(..., pattern=r"^cad_patch_[a-z0-9_]{1,64}$")
    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
    semantic: Literal["inlet", "outlet", "wall", "symmetry", "movingWall"]
    face_ids: tuple[str, ...] = Field(..., min_length=1)
    selectors: tuple["CadFaceSelector", ...] = ()

    @model_validator(mode="after")
    def unique_faces(self):
        if len(set(self.face_ids)) != len(self.face_ids):
            raise ValueError("face_ids must be unique within a patch group")
        return self


class CadFaceSelector(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    entity_id: str | None = None
    surface_type: str | None = None
    area_m2: float | None = Field(None, gt=0)
    area_relative_tolerance: float = Field(0.05, ge=0, le=1)
    radius_m: float | None = Field(None, gt=0)
    radius_relative_tolerance: float = Field(0.05, ge=0, le=1)
    axis: Vector3 | None = None
    axis_angle_tolerance_deg: float = Field(5.0, ge=0, le=90)
    centroid_min_m: Vector3 | None = None
    centroid_max_m: Vector3 | None = None

    @model_validator(mode="after")
    def validate_rule(self):
        if not any((
            self.entity_id, self.surface_type, self.area_m2 is not None,
            self.radius_m is not None, self.axis is not None,
            self.centroid_min_m is not None, self.centroid_max_m is not None,
        )):
            raise ValueError("a CAD face selector must constrain at least one property")
        if (self.centroid_min_m is None) != (self.centroid_max_m is None):
            raise ValueError("centroid_min_m and centroid_max_m must be provided together")
        if self.centroid_min_m is not None:
            lower = _finite_vector(self.centroid_min_m, 3, "centroid_min_m")
            upper = _finite_vector(self.centroid_max_m, 3, "centroid_max_m")
            if any(lower[index] > upper[index] for index in range(3)):
                raise ValueError("centroid bounds must be ordered")
        if self.axis is not None and math.sqrt(sum(value * value for value in self.axis)) <= 1.0e-12:
            raise ValueError("selector axis must not be zero")
        return self


class CadRematchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    face_id: str
    confidence: float = Field(..., ge=0, le=1)
    reasons: tuple[str, ...] = ()


class CadFaceRematch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    patch_id: str
    source_face_id: str
    status: Literal["matched", "ambiguous", "unresolved", "confirmed"]
    target_face_id: str | None = None
    confidence: float = Field(..., ge=0, le=1)
    reason: str
    candidates: tuple[CadRematchCandidate, ...] = ()


CadPatchGroup.model_rebuild()


class CadPatchManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    groups: tuple[CadPatchGroup, ...] = ()
    rematches: tuple[CadFaceRematch, ...] = ()


def manifest_face_ids(manifest: dict) -> set[str]:
    return {
        str(face.get("face_id"))
        for body in manifest.get("bodies", []) if isinstance(body, dict)
        for face in body.get("faces", []) if isinstance(face, dict) and face.get("face_id")
    }


def _manifest_faces(manifest: dict) -> tuple[dict[str, dict], dict[str, dict]]:
    bodies = {
        str(body.get("entity_id") or body.get("name")): body
        for body in manifest.get("bodies", []) if isinstance(body, dict)
    }
    faces = {
        str(face["face_id"]): face | {
            "entity_id": str(face.get("entity_id") or entity_id),
            "entity_label": body.get("label"),
            "source_entity_ids": body.get("source_entity_ids", []),
        }
        for entity_id, body in bodies.items()
        for face in body.get("faces", []) if isinstance(face, dict) and face.get("face_id")
    }
    return bodies, faces


def _vector_distance(left: object, right: object) -> float | None:
    if not isinstance(left, (list, tuple)) or not isinstance(right, (list, tuple)) or len(left) != 3 or len(right) != 3:
        return None
    return math.sqrt(sum((float(left[index]) - float(right[index])) ** 2 for index in range(3)))


def _relative_similarity(left: object, right: object) -> float | None:
    if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return None
    scale = max(abs(float(left)), abs(float(right)), 1.0e-12)
    return max(0.0, 1.0 - abs(float(left) - float(right)) / scale)


def _direction_similarity(left: object, right: object, *, oriented: bool) -> float | None:
    if not isinstance(left, (list, tuple)) or not isinstance(right, (list, tuple)) or len(left) != 3 or len(right) != 3:
        return None
    left_length = math.sqrt(sum(float(value) ** 2 for value in left))
    right_length = math.sqrt(sum(float(value) ** 2 for value in right))
    if left_length <= 1.0e-12 or right_length <= 1.0e-12:
        return None
    dot = sum(float(left[index]) * float(right[index]) for index in range(3)) / (left_length * right_length)
    dot = max(-1.0, min(1.0, dot))
    return (dot + 1.0) * 0.5 if oriented else abs(dot)


def face_matches_selector(face: dict, selector: CadFaceSelector) -> bool:
    if selector.entity_id is not None and face.get("entity_id") != selector.entity_id:
        return False
    if selector.surface_type is not None and str(face.get("surface_type", "")).lower() != selector.surface_type.lower():
        return False
    if selector.area_m2 is not None:
        similarity = _relative_similarity(face.get("area_m2"), selector.area_m2)
        if similarity is None or 1.0 - similarity > selector.area_relative_tolerance:
            return False
    if selector.radius_m is not None:
        similarity = _relative_similarity(face.get("radius_m"), selector.radius_m)
        if similarity is None or 1.0 - similarity > selector.radius_relative_tolerance:
            return False
    if selector.axis is not None:
        similarity = _direction_similarity(face.get("axis"), selector.axis, oriented=False)
        minimum = math.cos(math.radians(selector.axis_angle_tolerance_deg))
        if similarity is None or similarity < minimum:
            return False
    if selector.centroid_min_m is not None:
        centroid = face.get("centroid_m")
        if not isinstance(centroid, (list, tuple)) or len(centroid) != 3:
            return False
        if any(not selector.centroid_min_m[index] <= float(centroid[index]) <= selector.centroid_max_m[index] for index in range(3)):
            return False
    return True


def selector_face_ids(manifest: dict, selector: CadFaceSelector) -> tuple[str, ...]:
    _, faces = _manifest_faces(manifest)
    return tuple(sorted(face_id for face_id, face in faces.items() if face_matches_selector(face, selector)))


def _face_match_score(source: dict, candidate: dict) -> CadRematchCandidate | None:
    if source.get("surface_type") != candidate.get("surface_type"):
        return None
    weighted: list[tuple[float, float, str]] = [(1.0, 0.20, "surface type")]
    area = _relative_similarity(source.get("area_m2"), candidate.get("area_m2"))
    if area is not None:
        weighted.append((area, 0.20, "area"))
    source_extent = [
        float(source.get("bbox_max", [0, 0, 0])[index]) - float(source.get("bbox_min", [0, 0, 0])[index])
        for index in range(3)
    ]
    candidate_extent = [
        float(candidate.get("bbox_max", [0, 0, 0])[index]) - float(candidate.get("bbox_min", [0, 0, 0])[index])
        for index in range(3)
    ]
    extent_scores = [_relative_similarity(left, right) or 0.0 for left, right in zip(source_extent, candidate_extent)]
    weighted.append((sum(extent_scores) / 3.0, 0.15, "bounding-box extents"))
    scale = max(math.sqrt(sum(value * value for value in source_extent)), 1.0e-9)
    distance = _vector_distance(source.get("centroid_m"), candidate.get("centroid_m"))
    if distance is not None:
        weighted.append((max(0.0, 1.0 - distance / scale), 0.10, "centroid"))
    normal = _direction_similarity(source.get("normal"), candidate.get("normal"), oriented=True)
    if normal is not None:
        weighted.append((normal, 0.15, "normal"))
    radius = _relative_similarity(source.get("radius_m"), candidate.get("radius_m"))
    if radius is not None:
        weighted.append((radius, 0.05, "radius"))
    axis = _direction_similarity(source.get("axis"), candidate.get("axis"), oriented=False)
    if axis is not None:
        weighted.append((axis, 0.05, "axis"))
    adjacency = _relative_similarity(len(source.get("adjacent_face_ids", [])), len(candidate.get("adjacent_face_ids", [])))
    if adjacency is not None:
        weighted.append((adjacency, 0.05, "adjacency"))
    source_entity = source.get("entity_id")
    affinity = source_entity == candidate.get("entity_id") or source_entity in candidate.get("source_entity_ids", [])
    if affinity:
        weighted.append((1.0, 0.10, "entity lineage"))
    elif source.get("entity_label") and source.get("entity_label") == candidate.get("entity_label"):
        weighted.append((0.7, 0.10, "entity label"))
    confidence = sum(value * weight for value, weight, _ in weighted) / sum(weight for _, weight, _ in weighted)
    reasons = tuple(reason for value, _, reason in weighted if value >= 0.90)
    return CadRematchCandidate(face_id=str(candidate["face_id"]), confidence=round(confidence, 6), reasons=reasons)


def rematch_patch_manifest(
    source_manifest: dict,
    target_manifest: dict,
    patch_manifest: CadPatchManifest,
    *,
    automatic_threshold: float = 0.82,
    ambiguity_gap: float = 0.08,
) -> CadPatchManifest:
    _, source_faces = _manifest_faces(source_manifest)
    _, target_faces = _manifest_faces(target_manifest)
    target_ids = set(target_faces)
    decisions: list[CadFaceRematch] = []
    proposed: dict[tuple[str, str], str] = {}
    for group in patch_manifest.groups:
        for source_id in group.face_ids:
            if source_id in target_ids:
                decisions.append(CadFaceRematch(
                    patch_id=group.patch_id, source_face_id=source_id, status="matched",
                    target_face_id=source_id, confidence=1.0, reason="stable face identity",
                ))
                proposed[(group.patch_id, source_id)] = source_id
                continue
            source = source_faces.get(source_id)
            candidates = tuple(sorted(
                (score for face in target_faces.values() if source and (score := _face_match_score(source, face)) is not None),
                key=lambda item: (-item.confidence, item.face_id),
            )[:5])
            if not candidates or candidates[0].confidence < automatic_threshold:
                status = "ambiguous" if candidates and candidates[0].confidence >= 0.60 else "unresolved"
                decisions.append(CadFaceRematch(
                    patch_id=group.patch_id, source_face_id=source_id, status=status,
                    confidence=candidates[0].confidence if candidates else 0.0,
                    reason="no unique high-confidence geometric match", candidates=candidates,
                ))
                continue
            second = candidates[1].confidence if len(candidates) > 1 else 0.0
            if candidates[0].confidence - second < ambiguity_gap:
                decisions.append(CadFaceRematch(
                    patch_id=group.patch_id, source_face_id=source_id, status="ambiguous",
                    confidence=candidates[0].confidence, reason="multiple similar candidates", candidates=candidates,
                ))
                continue
            proposed[(group.patch_id, source_id)] = candidates[0].face_id
            decisions.append(CadFaceRematch(
                patch_id=group.patch_id, source_face_id=source_id, status="matched",
                target_face_id=candidates[0].face_id, confidence=candidates[0].confidence,
                reason="unique geometric fingerprint match", candidates=candidates,
            ))
    claims: dict[str, list[tuple[str, str]]] = {}
    for key, target_id in proposed.items():
        claims.setdefault(target_id, []).append(key)
    collisions = {target_id for target_id, keys in claims.items() if len(keys) > 1}
    if collisions:
        proposed = {key: target for key, target in proposed.items() if target not in collisions}
        decisions = [
            decision.model_copy(update={
                "status": "ambiguous", "target_face_id": None,
                "reason": "multiple source faces claimed the same target face",
            }) if decision.target_face_id in collisions else decision
            for decision in decisions
        ]
    groups = tuple(group.model_copy(update={
        "face_ids": tuple(proposed.get((group.patch_id, face_id), face_id) for face_id in group.face_ids),
    }) for group in patch_manifest.groups)
    return CadPatchManifest(groups=groups, rematches=tuple(decisions))


def load_patch_manifest(case_dir: Path) -> CadPatchManifest:
    path = case_dir / FREECAD_PATCH_MANIFEST
    if not path.is_file():
        return CadPatchManifest()
    try:
        return CadPatchManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid FreeCAD patch manifest: {path}") from exc


def patch_diagnostics(cad_manifest: dict, patch_manifest: CadPatchManifest) -> dict:
    known = manifest_face_ids(cad_manifest)
    assignments: dict[str, list[str]] = {}
    unresolved = []
    for group in patch_manifest.groups:
        for face_id in group.face_ids:
            if face_id not in known:
                unresolved.append({"patch_id": group.patch_id, "face_id": face_id})
            assignments.setdefault(face_id, []).append(group.patch_id)
    conflicts = [
        {"face_id": face_id, "patch_ids": patch_ids}
        for face_id, patch_ids in sorted(assignments.items()) if len(patch_ids) > 1
    ]
    ambiguous = [item.model_dump(mode="json") for item in patch_manifest.rematches if item.status == "ambiguous"]
    unmatched = [item.model_dump(mode="json") for item in patch_manifest.rematches if item.status == "unresolved"]
    return {
        "unassigned_face_ids": sorted(known - set(assignments)),
        "unresolved_assignments": unresolved,
        "conflicts": conflicts,
        "ambiguous_rematches": ambiguous,
        "unresolved_rematches": unmatched,
        "ready": not unresolved and not conflicts and not ambiguous and not unmatched and bool(known) and known <= set(assignments),
    }


def confirm_patch_rematch(
    cad_manifest: dict,
    patch_manifest: CadPatchManifest,
    *,
    source_face_id: str,
    target_face_id: str,
) -> CadPatchManifest:
    if target_face_id not in manifest_face_ids(cad_manifest):
        raise ValueError("rematch target is not a current CAD face")
    record = next((
        item for item in patch_manifest.rematches
        if item.source_face_id == source_face_id and item.status in {"ambiguous", "unresolved"}
    ), None)
    if record is None:
        raise ValueError("no unresolved rematch exists for the source face")
    assigned_elsewhere = {
        face_id
        for group in patch_manifest.groups if group.patch_id != record.patch_id
        for face_id in group.face_ids
    }
    if target_face_id in assigned_elsewhere:
        raise ValueError("rematch target already belongs to another patch group")
    groups = tuple(group.model_copy(update={
        "face_ids": tuple(target_face_id if face_id == source_face_id else face_id for face_id in group.face_ids),
    }) if group.patch_id == record.patch_id else group for group in patch_manifest.groups)
    rematches = tuple(item.model_copy(update={
        "status": "confirmed", "target_face_id": target_face_id,
        "confidence": next((candidate.confidence for candidate in item.candidates if candidate.face_id == target_face_id), 1.0),
        "reason": "user-confirmed geometric match",
    }) if item is record else item for item in patch_manifest.rematches)
    return CadPatchManifest(groups=groups, rematches=rematches)


def validate_patch_manifest(cad_manifest: dict, patch_manifest: CadPatchManifest) -> dict:
    group_ids = [group.patch_id for group in patch_manifest.groups]
    names = [group.name for group in patch_manifest.groups]
    if len(set(group_ids)) != len(group_ids):
        raise ValueError("patch_id values must be unique")
    if len(set(names)) != len(names):
        raise ValueError("patch names must be unique")
    diagnostics = patch_diagnostics(cad_manifest, patch_manifest)
    if diagnostics["unresolved_assignments"]:
        raise ValueError("patch manifest refers to unknown CAD faces")
    if diagnostics["conflicts"]:
        raise ValueError("a CAD face cannot belong to multiple patch groups")
    return diagnostics


def save_patch_manifest(case_dir: Path, cad_manifest: dict, patch_manifest: CadPatchManifest) -> dict:
    diagnostics = validate_patch_manifest(cad_manifest, patch_manifest)
    path = case_dir / FREECAD_PATCH_MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = patch_manifest.model_dump_json(indent=2) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix="patches-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary).replace(path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise
    return diagnostics


def load_freecad_manifest(case_dir: Path) -> dict:
    path = case_dir / FREECAD_MANIFEST
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid FreeCAD manifest: {path}") from exc
    if payload.get("schema_version") != 1 or not isinstance(payload.get("bodies"), list):
        raise ValueError(f"unsupported FreeCAD manifest: {path}")
    face_ids = set()
    for body in payload["bodies"]:
        if not isinstance(body, dict) or not body.get("name"):
            raise ValueError(f"invalid FreeCAD body record: {path}")
        for artifact in [body.get("stl_path"), *[
            face.get("stl_path")
            for face in body.get("faces", []) if isinstance(face, dict)
        ]]:
            relative = Path(str(artifact or ""))
            if not artifact or relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"unsafe FreeCAD artifact path: {path}")
        for face in body.get("faces", []):
            face_id = str(face.get("face_id") or "") if isinstance(face, dict) else ""
            if not re.fullmatch(r"cad_entity_[a-f0-9]{16}_face_[a-f0-9]{16}", face_id):
                raise ValueError(f"invalid FreeCAD face identity: {path}")
            if face_id in face_ids:
                raise ValueError(f"duplicate FreeCAD face identity: {path}")
            face_ids.add(face_id)
    return payload


def load_entity_names(case_dir: Path) -> CadEntityNames:
    path = case_dir / FREECAD_ENTITY_NAMES
    if not path.is_file():
        return CadEntityNames()
    try:
        return CadEntityNames.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"invalid FreeCAD entity display names: {path}") from exc


def validate_entity_names(manifest: dict, entity_names: CadEntityNames) -> None:
    known = {str(body.get("entity_id") or "") for body in manifest.get("bodies", [])}
    unknown = sorted(set(entity_names.names) - known)
    if unknown:
        raise ValueError(f"entity display names refer to unknown CAD entities: {unknown}")
    known_faces = manifest_face_ids(manifest)
    unknown_faces = sorted(set(entity_names.face_names) - known_faces)
    if unknown_faces:
        raise ValueError(f"face display names refer to unknown CAD faces: {unknown_faces}")


_GENERIC_CAD_LABEL = re.compile(r"^(?:body|part|box|face|solid|object|shape|feature)[ _.-]*\d*$", re.I)


def _meaningful_cad_label(value: object) -> bool:
    label = str(value or "").strip()
    return bool(label) and not _GENERIC_CAD_LABEL.fullmatch(label)


def _short_number(value: object) -> str:
    number = float(value)
    return f"{number:.4g}"


def _body_display_metadata(body: dict, index: int, explicit: str | None) -> dict:
    if explicit:
        return {"display_name": explicit, "name_origin": "user", "name_confidence": 1.0}
    source_label = str(body.get("label") or body.get("name") or "").strip()
    if _meaningful_cad_label(source_label):
        return {"display_name": source_label, "name_origin": "source", "name_confidence": 1.0}
    faces = body.get("faces", [])
    size = [float(body["bbox_max"][axis]) - float(body["bbox_min"][axis]) for axis in range(3)]
    if len(faces) == 6 and all(str(face.get("surface_type", "")).lower() == "plane" for face in faces):
        name = f"Rectangular body {index + 1:02d} · {' × '.join(_short_number(value) for value in size)} m"
    else:
        surfaces = sorted({str(face.get("surface_type") or "") for face in faces} - {""})
        shape = surfaces[0] if len(surfaces) == 1 else "CAD"
        name = f"{shape} body {index + 1:02d}"
    return {"display_name": name, "name_origin": "inferred", "name_confidence": 0.82}


def _face_display_metadata(face: dict, index: int, explicit: str | None) -> dict:
    if explicit:
        return {"display_name": explicit, "name_origin": "user", "name_confidence": 1.0}
    surface = str(face.get("surface_type") or "surface").removeprefix("Geom").lower()
    normal = face.get("normal")
    if isinstance(normal, list) and len(normal) == 3:
        values = [float(value) for value in normal]
        axis = max(range(3), key=lambda item: abs(values[item]))
        if abs(values[axis]) >= 0.9:
            labels = (("west", "east"), ("south", "north"), ("bottom", "top"))
            negative, positive = labels[axis]
            side = negative if values[axis] < 0 else positive
            return {
                "display_name": f"{side} {surface}",
                "name_origin": "inferred",
                "name_confidence": 0.9,
            }
    return {
        "display_name": f"{surface} {index + 1:02d}",
        "name_origin": "inferred",
        "name_confidence": 0.72,
    }


def manifest_body_descriptors(case_dir: Path, manifest: dict) -> list[dict]:
    display_names = load_entity_names(case_dir)
    primitive_records = {record.entity_id: record for record in load_model_spec(case_dir).primitives}
    descriptors = []
    for index, body in enumerate(manifest.get("bodies", [])):
        if body.get("enabled") is False:
            continue
        entity_id = body.get("entity_id", body["name"])
        primitive_record = primitive_records.get(entity_id)
        body_name = _body_display_metadata(body, index, display_names.names.get(entity_id))
        faces = []
        for face_index, face in enumerate(body.get("faces", [])):
            face_id = str(face.get("face_id") or "")
            faces.append({
                **face,
                **_face_display_metadata(
                    face, face_index, display_names.face_names.get(face_id),
                ),
            })
        descriptors.append({
            **body,
            **body_name,
            "entity_id": entity_id,
            "body_id": entity_id,
            "source_label": body.get("label", body["name"]),
            "faces": faces,
            "role": body.get("role", "Solid"),
            "material": body.get("material", "Imported"),
            "source_kind": body.get("source_kind", "imported"),
            "cad_model_type": "editable_primitive" if primitive_record else (
                "derived_boolean" if body.get("source_kind") == "boolean" else "imported_dumb_solid"
            ),
            "editable_parameters": editable_primitive_parameters(primitive_record) if primitive_record else {},
        })
    return descriptors


def freecad_source_summary(
    case_dir: Path,
    manifest: dict,
    *,
    bodies: list[dict] | None = None,
    patches: CadPatchManifest | None = None,
) -> dict:
    descriptors = bodies if bodies is not None else manifest_body_descriptors(case_dir, manifest)
    patch_manifest = patches if patches is not None else load_patch_manifest(case_dir)
    source_ref = load_source_ref(case_dir)
    diagnostics = patch_diagnostics(manifest, patch_manifest)
    return {
        "file": source_ref.original_name,
        "sha256": source_ref.sha256,
        "cad_unit": manifest.get("freecad_internal_unit", "mm"),
        "workbench_unit": manifest.get("openfoam_coordinate_unit", "m"),
        "version": manifest.get("freecad_version", ""),
        "body_count": len(descriptors),
        "face_count": sum(len(body.get("faces", [])) for body in descriptors),
        "validation": {
            "shape_valid": all(body.get("valid") is not False for body in descriptors),
            "closed": all(body.get("closed") is not False for body in descriptors),
            "patch_ready": diagnostics["ready"],
        },
    }


def freecad_surface_files(case_dir: Path) -> list[tuple[str, Path]]:
    manifest = load_freecad_manifest(case_dir)
    surfaces: list[tuple[str, Path]] = []
    for body in manifest["bodies"]:
        if not isinstance(body, dict) or body.get("enabled") is False:
            continue
        name = str(body.get("name") or "")
        relative = Path(str(body.get("stl_path") or ""))
        if not name or relative.is_absolute() or ".." in relative.parts:
            raise ValueError("FreeCAD manifest contains an unsafe body artifact")
        path = (case_dir / relative).resolve()
        if not path.is_relative_to(case_dir.resolve()) or not path.is_file():
            raise ValueError(f"FreeCAD body STL is missing: {name}")
        surfaces.append((name, path))
    if not surfaces:
        raise ValueError("FreeCAD manifest contains no enabled solid bodies")
    return surfaces
