"""Read an observed fluid-to-solid transfer bound to a saved project edge."""
import hashlib
from math import hypot
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, model_validator

from core.case_access import revision
from core.case_documents import document_path, read_bytes
from core.case_paths import validate_case_path
from core.custom_systems import REV, Strict

DOCUMENT = ".prepfoam/surface-loads.json"
Vector = tuple[float, float, float]


class NativeResult(Strict):
    path: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_./+-]+$")
    sha256: str = Field(pattern=REV)


class Interface(Strict):
    port: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}:[A-Za-z][A-Za-z0-9_.-]{0,79}$")
    case: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
    solver: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
    patch: str = Field(min_length=1, max_length=120)
    input_revision: str = Field(pattern=REV)
    native_results: list[NativeResult] = Field(min_length=1, max_length=6)


class ForceSample(Strict):
    time: float = Field(ge=0)
    fluid_force: Vector
    solid_force: Vector


class FaceSample(Strict):
    fluid_face: int = Field(ge=0)
    solid_face: int = Field(ge=0)
    center: Vector
    area: float = Field(gt=0)
    gauge_pressure: float
    fluid_traction: Vector
    solid_traction: Vector


class FaceDistribution(Strict):
    time: float = Field(ge=0)
    tolerance: float = Field(gt=0)
    source_count: int = Field(gt=0, le=10000)
    target_count: int = Field(gt=0, le=10000)
    faces: list[FaceSample] = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def check_face_pairs(self):
        for key, size in (("fluid_face", self.source_count), ("solid_face", self.target_count)):
            indices = {getattr(face, key) for face in self.faces}
            if len(indices) != len(self.faces) or max(indices) >= size:
                raise ValueError("Face samples must identify unique faces on each side")
        return self


class CavityOperatingPoint(Strict):
    lid_speed: float = Field(gt=0)
    final_solid_force: Vector
    final_max_displacement: float = Field(ge=0)
    final_max_von_mises: float = Field(ge=0)


class CavityComparison(CavityOperatingPoint):
    samples: list[ForceSample] = Field(min_length=1, max_length=4000)
    distribution: FaceDistribution


class CavityRun(Strict):
    time_step: float = Field(gt=0)
    fluid_cells: int = Field(gt=0)
    solid_cells: int = Field(gt=0)
    kinematic_viscosity: float = Field(gt=0)
    solid_density: float = Field(gt=0)
    youngs_modulus: float = Field(gt=0)
    poisson_ratio: float = Field(gt=-1, lt=0.5)
    original: CavityOperatingPoint
    comparison: CavityComparison | None = None


class Transfer(Strict):
    schema_version: Literal[1]
    source: Interface
    target: Interface
    runtime: str = Field(min_length=1, max_length=100)
    engine: str = Field(min_length=1, max_length=100)
    mapping: str = Field(min_length=1, max_length=100)
    density: float = Field(gt=0)
    quantities: Literal["pressure_and_shear", "pressure"]
    force_unit: Literal["N"]
    normal_convention: Literal["opposite_interface_normals"]
    relative_tolerance: float = Field(gt=0, le=0.01)
    absolute_tolerance: float = Field(gt=0)
    pressure_reference_cell: int = Field(ge=0)
    pressure_reference_kinematic: float
    distribution: FaceDistribution
    samples: list[ForceSample] = Field(min_length=1, max_length=4000)
    cavity: CavityRun | None = None

    @model_validator(mode="after")
    def check_times(self):
        if any(a.time >= b.time for a, b in zip(self.samples, self.samples[1:])):
            raise ValueError("Load samples must have unique, increasing times")
        if self.distribution.time not in {row.time for row in self.samples}:
            raise ValueError("Face data must correspond to a recorded load time")
        if self.cavity and self.cavity.original.final_solid_force != self.samples[-1].solid_force:
            raise ValueError("The baseline force must match the final native load sample")
        comparison = self.cavity and self.cavity.comparison
        if comparison is not None and (
            [row.time for row in comparison.samples] != [row.time for row in self.samples]
            or comparison.final_solid_force != comparison.samples[-1].solid_force
            or comparison.distribution.time != self.distribution.time
            or comparison.lid_speed == self.cavity.original.lid_speed
        ):
            raise ValueError("Comparison forces and face data must match the recorded times and operating point")
        return self


def receipt(case: Path, document: dict):
    raw = read_bytes(case, DOCUMENT)
    if not raw:
        return None
    try:
        report = Transfer.model_validate_json(raw)
    except ValueError as exc:
        raise HTTPException(409, "Saved surface-load evidence is invalid.") from exc
    edge = {"source": report.source.port, "target": report.target.port}
    if edge not in document["links"] or report.source.case != case.name:
        return None
    types = {p["manifest"]["id"]: p["manifest"]["ports"] for p in document["plugins"]}
    ports = {f"{node['id']}:{port['id']}": port["data_type"]
             for node in document["instances"] if not node["archived"] for port in types[node["type_id"]]}
    if any(ports.get(interface.port) != "surface_loads" for interface in (report.source, report.target)):
        return None
    return report


def case_for(case: Path, participant: Interface) -> Path:
    target = case.parent / participant.case
    resolved = validate_case_path(str(target))
    if resolved != target:
        raise HTTPException(409, "The transfer Case no longer resolves to its recorded directory.")
    return resolved


def observed_input_revision(case: Path, participant: Interface) -> str | None:
    try:
        return revision(case_for(case, participant))
    except (HTTPException, OSError):
        return None


def summary(case: Path, report: Transfer) -> dict:
    def entry(interface):
        observed = observed_input_revision(case, interface)
        return {"port": interface.port, "case_path": str(case.parent / interface.case),
                "solver": interface.solver, "patch": interface.patch,
                "input_revision": interface.input_revision, "observed_revision": observed,
                "input_current": observed == interface.input_revision}

    return {"source": entry(report.source), "target": entry(report.target)}


def _force_samples(report: Transfer, samples: list[ForceSample]) -> list[dict]:
    rows = []
    for row in samples:
        mismatch = _balance(row.fluid_force, row.solid_force)
        scale = max(hypot(*row.fluid_force), hypot(*row.solid_force))
        tolerance = max(report.absolute_tolerance, report.relative_tolerance * scale)
        rows.append({**row.model_dump(mode="json"), "mismatch": mismatch,
                     "tolerance": tolerance, "within_tolerance": mismatch <= tolerance})
    return rows


def _balance(first, second):
    return hypot(*(a + b for a, b in zip(first, second)))


def _face_distribution(sample: FaceDistribution) -> dict:
    distribution = sample.model_dump(mode="json")
    for face in distribution["faces"]:
        face["mismatch"] = _balance(face["fluid_traction"], face["solid_traction"])
    maximum = max(face["mismatch"] for face in distribution["faces"])
    distribution.update(max_mismatch=maximum, within_tolerance=maximum <= distribution["tolerance"])
    return distribution


def details(case: Path, report: Transfer) -> dict:
    def current(participant, entry):
        if not entry["input_current"]:
            return False
        try:
            root = case_for(case, participant)
            for result in participant.native_results:
                path = document_path(root, result.path)
                if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
                    return False
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != result.sha256:
                        return False
            return True
        except (HTTPException, OSError):
            return False

    participants = summary(case, report)
    for key, participant in (("source", report.source), ("target", report.target)):
        participants[key].update(result_paths=[result.path for result in participant.native_results],
                                 input_revision=participant.input_revision)
    payload = report.model_dump(mode="json", exclude={"samples", "distribution"})
    if report.cavity and report.cavity.comparison:
        comparison = report.cavity.comparison
        payload["cavity"]["comparison"].update(samples=_force_samples(report, comparison.samples),
                                               distribution=_face_distribution(comparison.distribution))
    return {**payload, **participants, "current": current(report.source, participants["source"]) and current(report.target, participants["target"]),
            "samples": _force_samples(report, report.samples), "distribution": _face_distribution(report.distribution)}
