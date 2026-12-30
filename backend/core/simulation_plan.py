"""Case-owned study narrative, independently versioned from scientific inputs."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.case_access import case_lock
from core.case_documents import read_bytes, write_bytes
from core.plan_design import Design

PLAN_FILE = '.prepfoam/simulation-plan.json'
MAX_BYTES = 256_000


class PlanReference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=200)
    kind: Literal['case', 'tutorial', 'paper', 'other'] = 'case'
    url: str = Field('', max_length=2000)
    case_id: str = Field('', max_length=36)
    version: str = Field('', max_length=300)
    relevance: str = Field('', max_length=3000)
    differences: str = Field('', max_length=3000)

    @field_validator('url')
    @classmethod
    def safe_url(cls, value):
        if value:
            parsed = urlsplit(value)
            if parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.username or parsed.password:
                raise ValueError('Reference links must be HTTP(S) URLs without credentials')
        return value

    @field_validator('case_id')
    @classmethod
    def case_identity(cls, value):
        from uuid import UUID
        if value and str(UUID(value)) != value.lower():
            raise ValueError('Use the referenced Case UUID, not a server path')
        return value


class PlanMarker(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    label: str = Field(min_length=1, max_length=160)
    role: Literal['inlet', 'outlet', 'wall', 'symmetry', 'interface', 'heat_source', 'other'] = 'other'
    target_body: str = Field('', max_length=160)
    region: str = Field('', max_length=80, pattern=r'^[A-Za-z0-9_-]*$')
    patch: str = Field('', max_length=160, pattern=r'^[A-Za-z0-9_.:-]*$')
    position_m: tuple[float, float, float] | None = None
    direction: tuple[float, float, float] | None = None
    condition: str = Field('', max_length=1000)
    note: str = Field('', max_length=2000)

    @field_validator('position_m', 'direction')
    @classmethod
    def bounded_coordinates(cls, value):
        if value and any(abs(number) > 1e8 for number in value):
            raise ValueError('Diagram coordinates and direction must be bounded')
        return value


class PlanSchematic(BaseModel):
    model_config = ConfigDict(extra='forbid')
    caption: str = Field('', max_length=1200)
    markers: list[PlanMarker] = Field(default_factory=list, max_length=40)

    @field_validator('markers')
    @classmethod
    def distinct_markers(cls, markers):
        if len({marker.id for marker in markers}) != len(markers):
            raise ValueError('Schematic marker IDs must be distinct')
        return markers


class ExternalFlowPlan(BaseModel):
    """Design intent in SI units. Never writes native dictionaries."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    revision: str = Field(pattern=r'^r[0-9]{6}$')
    geometry_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    body_id: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
    direction: tuple[float, float, float]
    speed: float = Field(gt=0, le=1e6)
    upstream: float = Field(gt=0, le=10000)
    downstream: float = Field(gt=0, le=10000)
    clearance: float = Field(gt=0, le=10000)
    inlet_face: Literal['-X', '+X', '-Y', '+Y', '-Z', '+Z']

    @field_validator('direction')
    @classmethod
    def unit_direction(cls, value):
        if abs(sum(x*x for x in value) - 1) > 1e-8:
            raise ValueError('Specify a unit flow direction')
        return value

    @field_validator('inlet_face')
    @classmethod
    def inward(cls, value, info):
        direction = info.data.get('direction')
        if direction and direction['XYZ'.index(value[1])] * (1 if value[0] == '-' else -1) <= 1e-9:
            raise ValueError('Flow must enter the selected inlet face')
        return value


class PlanDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field('', max_length=160)
    summary: str = Field('', max_length=1200)
    background: str = Field('', max_length=16000)
    objectives: str = Field('', max_length=16000)
    modeling_plan: str = Field('', max_length=16000)
    validation_plan: str = Field('', max_length=16000)
    geometry_scope: str = Field('', max_length=16000)
    external_geometry: str = Field('', max_length=16000)
    references: list[PlanReference] = Field(default_factory=list, max_length=30)
    schematic: PlanSchematic | None = None
    external_flow: ExternalFlowPlan | None = None
    design: Design | None = None


class PlanRecord(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    updated_at: str = ''
    document: PlanDocument
    applied_change_ids: list[str] = Field(default_factory=list)


class SavePlanRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    document: PlanDocument
    case_revision: str | None = Field(None, pattern=r'^[a-f0-9]{64}$')
    shared_revision: str | None = Field(None, pattern=r'^[a-f0-9]{64}$')


def read_plan_record(case: Path) -> tuple[str, PlanRecord | None]:
    data = read_bytes(case, PLAN_FILE)
    if len(data) > MAX_BYTES:
        raise HTTPException(400, 'Simulation Plan exceeds the document size limit')
    revision = hashlib.sha256(data).hexdigest()
    try:
        return revision, PlanRecord.model_validate_json(data) if data else PlanRecord(document=PlanDocument())
    except ValueError:
        return revision, None


def read_plan(case: Path) -> dict:
    revision, record = read_plan_record(case)
    result = {'revision': revision, 'status': 'empty',
              'updated_at': '', 'document': PlanDocument().model_dump()}
    if record is None:
        return {**result, 'status': 'invalid', 'detail': 'Saved Simulation Plan is invalid; its original file is retained.'}
    result.update(updated_at=record.updated_at, document=record.document.model_dump())
    schematic = result['document'].get('schematic') or {}
    if any(value for key, value in result['document'].items() if key != 'schematic') or schematic.get('caption') or schematic.get('markers'):
        result['status'] = 'authored'
    return result


def encode_plan(record: PlanRecord) -> bytes:
    data = (record.model_dump_json(indent=2) + '\n').encode()
    if len(data) > MAX_BYTES:
        raise HTTPException(400, 'Simulation Plan exceeds the document size limit')
    return data


def save_plan(case: Path, document: PlanDocument, expected_revision: str, *, case_revision=None, shared_revision=None) -> dict:
    with case_lock(case):
        revision, previous = read_plan_record(case)
        if revision != expected_revision:
            raise HTTPException(409, 'Simulation Plan changed elsewhere. Keep this draft and review the saved version.')
        if not previous:
            raise HTTPException(409, 'Repair the invalid saved Plan before replacing it.')
        if 'design' not in document.model_fields_set:
            document = document.model_copy(update={'design': previous.document.design})
        if case_revision or document.design != previous.document.design:
            from core import case_access
            from core.interactive_plan import shared
            case_access.check_revision(case, case_revision)
            if shared_revision != shared(case, revision, case_revision)['revision']:
                raise HTTPException(409, 'Shared draft changed. Review it before saving.')
            from core.geometry_annotations import check_plan_sketch
            check_plan_sketch(case, document.design)
        if document.external_flow and (not previous or previous.document.external_flow != document.external_flow):
            validate_flow_target(case, document.external_flow)
        record = PlanRecord(document=document, updated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                            applied_change_ids=previous.applied_change_ids if previous else [])
        write_bytes(case, PLAN_FILE, encode_plan(record), expected_revision)
        return read_plan(case)


def validate_flow_target(case: Path, flow: ExternalFlowPlan):
    from core.geometry_studio import active, revision_dir, read_json
    meta = active(case)
    if (flow.revision, flow.geometry_hash) != (meta.get('revision'), meta.get('geometry_hash')):
        raise HTTPException(409, 'CAD changed. Review the current body before saving the plan.')
    entities = read_json(revision_dir(case, flow.revision) / 'entity-map.json')
    if not any(row['id'] == flow.body_id and row.get('source_kind') == 'cad' for row in entities['bodies']):
        raise HTTPException(409, 'Review the CAD body selection.')
