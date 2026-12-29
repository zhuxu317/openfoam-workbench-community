from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.airflow import AirflowConfig, apply_airflow_config, extract_fds_airflow
from core.case_paths import validate_case_path


router = APIRouter(prefix="/airflow", tags=["airflow"])
CASE_METADATA = ".viscfd_metadata.json"


class AirflowApplyRequest(BaseModel):
    case_path: str
    airflow: AirflowConfig


class FDSAirflowImportRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=20_000_000)
    source_revision: str = Field("", max_length=200)


@router.post("/import-fds")
def import_fds_airflow(request: FDSAirflowImportRequest) -> dict:
    return extract_fds_airflow(
        request.content,
        source_revision=request.source_revision,
    ).model_dump(mode="json")


@router.post("/apply")
def apply_airflow(request: AirflowApplyRequest) -> dict:
    case = validate_case_path(request.case_path)
    try:
        applied = apply_airflow_config(case, request.airflow)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    _persist_workflow(case, applied)
    return {"case_path": str(case), "airflow": applied}


def _persist_workflow(case: Path, airflow: dict) -> None:
    path = case / CASE_METADATA
    try:
        metadata = json.loads(path.read_text()) if path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    metadata.setdefault("schema_version", "1")
    metadata.setdefault("case_name", case.name)
    metadata.setdefault("workflow", {})["airflow"] = airflow
    path.write_text(json.dumps(metadata, indent=2) + "\n")
