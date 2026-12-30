"""Stage Codex-authored plan changes for exact human review."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core import case_access
from core.case_documents import document_path, document_revision, read_bytes, write_bytes
from core.simulation_plan import ExternalFlowPlan, validate_flow_target
from core.simulation_plan import PLAN_FILE, PlanDocument, PlanRecord, encode_plan, read_plan_record
from core.plan_design import Design
from core.interactive_plan import shared

DIRECTORY = ".prepfoam/simulation-plan-changes"
PAGE_SIZE = 20
REVISION = r"^[a-f0-9]{64}$"
CHANGE_ID = r"^[a-f0-9]{32}$"
PlanField = Literal["title", "summary", "background", "objectives", "modeling_plan",
                    "validation_plan", "geometry_scope", "external_geometry", "external_flow", "design"]
Revision = Annotated[str, Field(pattern=REVISION)]
ChangeId = Annotated[str, Field(pattern=CHANGE_ID)]
SectionText = Annotated[str, Field(max_length=16000)]
Decision = Literal["confirm", "dismiss"]


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_revision: Revision
    draft_revision: Revision | None = None
    summary: str = Field(min_length=1, max_length=500, pattern=r"\S")
    sections: dict[PlanField, SectionText] = Field(min_length=1, max_length=8)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_path: str
    change_id: ChangeId
    change_revision: Revision
    decision: Decision


class SectionDiff(BaseModel):
    before: str
    after: str


class ChangeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_id: ChangeId
    request_hash: Revision
    summary: str
    case_revision: Revision
    plan_revision: Revision
    draft_revision: Revision | None = None
    created_at: str
    changes: dict[PlanField, SectionDiff]
    reviewed_at: str = ""
    result_revision: Revision | None = None
    dismissed: bool = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path(change_id: str) -> str:
    if not re.fullmatch(CHANGE_ID, change_id):
        raise HTTPException(404, "Simulation Plan change was not found.")
    return f"{DIRECTORY}/{change_id}.json"


def _encode(record: ChangeRecord) -> bytes:
    return (record.model_dump_json(indent=2) + "\n").encode()


def _read(case: Path, change_id: str) -> tuple[str, ChangeRecord]:
    data = read_bytes(case, _path(change_id))
    if not data:
        raise HTTPException(404, "Simulation Plan change was not found.")
    try:
        record = ChangeRecord.model_validate_json(data)
        if record.change_id != change_id:
            raise ValueError("Saved change ID differs from its filename")
    except ValueError as exc:
        raise HTTPException(409, "Saved Simulation Plan change is invalid.") from exc
    return document_revision(data), record


def _view(record, revision, plan_revision, case_revision, plan, *, include_changes=False):
    committed = plan is not None and record.change_id in plan.applied_change_ids
    status = "confirmed" if committed else "dismissed" if record.dismissed else "pending"
    stale = ""
    if status == "pending":
        if plan is None or record.plan_revision != plan_revision:
            stale = "plan"
        elif record.case_revision != case_revision:
            stale = "case"
    result = {"id": record.change_id, "revision": revision, "summary": record.summary,
              "status": status, "stale": stale, "created_at": record.created_at,
              "reviewed_at": record.reviewed_at if status != "pending" else "",
              "base_revision": record.plan_revision, "result_revision": record.result_revision if committed else None}
    if 'external_flow' in record.changes:
        result['external_flow'] = True
    if 'design' in record.changes:
        result['design'] = True
        result['draft_revision'] = record.draft_revision
    if include_changes:
        result["changes"] = {field: value.model_dump() for field, value in record.changes.items()}
    return result


def _checked_plan(case: Path, expected: str) -> PlanRecord:
    revision, record = read_plan_record(case)
    if record is None or revision != expected:
        raise HTTPException(409, "Simulation Plan changed. Read the saved plan and stage a new proposal.")
    return record


def stage(case: Path, identity: str, request_id: str, case_revision: str, proposal: Proposal, *, preview=False) -> dict:
    change_id = document_revision(f"{identity}:{request_id}".encode())[:32]
    request = [case_revision, proposal.model_dump(mode="json", exclude_none=True)]
    request_hash = document_revision(json.dumps(request, sort_keys=True).encode())
    path = _path(change_id)
    with case_access.case_lock(case):
        data = read_bytes(case, path)
        if data:
            revision, previous = _read(case, change_id)
            if previous.request_hash != request_hash:
                raise HTTPException(409, "This request already staged a different Simulation Plan change.")
            plan_revision, plan = read_plan_record(case)
            return _view(previous, revision, plan_revision, case_access.revision(case), plan, include_changes=True)

        case_access.check_revision(case, case_revision)
        plan = _checked_plan(case, proposal.plan_revision)
        prior = plan.document.model_dump()
        sections = proposal.sections
        if proposal.draft_revision and 'design' not in sections:
            raise HTTPException(422, 'Only design proposals can use a shared design draft.')
        if 'design' in sections:
            current = shared(case, proposal.plan_revision, case_revision)
            if current['design'] or proposal.draft_revision:
                if current['revision'] != proposal.draft_revision or not current['design']:
                    raise HTTPException(409, 'Reopen the shared design before proposing an edit.')
            try:
                design = Design.model_validate_json(sections['design'])
            except ValidationError as exc:
                raise HTTPException(422, exc.errors()[0]['msg']) from exc
            from core.geometry_annotations import check_plan_sketch
            check_plan_sketch(case, design)
            sections = {**sections, 'design': design.model_dump_json()}
            prior['design'] = plan.document.design.model_dump_json() if plan.document.design else ''
        if 'external_flow' in sections:
            if len(sections) != 1:
                raise HTTPException(422, 'Stage external flow separately from narrative changes.')
            try:
                flow = ExternalFlowPlan.model_validate_json(sections['external_flow'])
            except ValidationError as exc:
                raise HTTPException(422, 'Review the external flow body, geometry, direction and SI values.') from exc
            validate_flow_target(case, flow)
            prior['external_flow'] = plan.document.external_flow.model_dump_json() if plan.document.external_flow else ''
            sections = {'external_flow': flow.model_dump_json()}
        try:
            if 'external_flow' not in sections:
                PlanDocument.model_validate({**prior, **sections, **({'design':design} if 'design' in sections else {})})
        except ValidationError as exc:
            raise HTTPException(422, "Review the proposed Simulation Plan section lengths.") from exc
        changes = {field: SectionDiff(before=prior[field], after=text) for field, text in sections.items()
                   if prior[field] != text}
        if not changes:
            raise HTTPException(422, "Propose at least one changed section.")
        record = ChangeRecord(change_id=change_id, request_hash=request_hash,
                              summary=proposal.summary.strip(), case_revision=case_revision,
                              plan_revision=proposal.plan_revision, draft_revision=proposal.draft_revision,
                              created_at=_now(), changes=changes)
        revision = "" if preview else write_bytes(case, path, _encode(record), document_revision(b""))
        return _view(record, revision, proposal.plan_revision, case_revision, plan, include_changes=True)


def observe(case: Path, change_id: str = "", offset: int = 0) -> dict:
    with case_access.case_lock(case):
        plan_revision, plan = read_plan_record(case)
        case_revision = case_access.revision(case)
        if change_id:
            revision, record = _read(case, change_id)
            return _view(record, revision, plan_revision, case_revision, plan, include_changes=True)

        folder = document_path(case, DIRECTORY)
        paths = sorted((path for path in folder.glob("*.json") if re.fullmatch(CHANGE_ID, path.stem)
                        and path.is_file() and not path.is_symlink()),
                       key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)
        window = paths[offset:offset + PAGE_SIZE]
        return {"changes": [_view(record, revision, plan_revision, case_revision, plan)
                            for revision, record in (_read(case, path.stem) for path in window)],
                "next_offset": offset + PAGE_SIZE if len(paths) > offset + PAGE_SIZE else None}


def decide(case: Path, review: Review) -> dict:
    with case_access.case_lock(case):
        revision, record = _read(case, review.change_id)
        plan_revision, plan = read_plan_record(case)
        case_revision = case_access.revision(case)
        current = _view(record, revision, plan_revision, case_revision, plan)
        desired = "confirmed" if review.decision == "confirm" else "dismissed"
        if current["status"] == desired:
            return current
        if current["status"] != "pending" or revision != review.change_revision:
            raise HTTPException(409, "Reload the proposal before making a decision.")

        record.reviewed_at = _now()
        if desired == "dismissed":
            record.dismissed = True
            record.result_revision = None
            revision = write_bytes(case, _path(record.change_id), _encode(record), revision)
            return _view(record, revision, plan_revision, case_revision, plan)

        case_access.check_revision(case, record.case_revision)
        plan = _checked_plan(case, record.plan_revision)
        replacements = {field: diff.after for field, diff in record.changes.items()}
        if 'design' in replacements:
            current = shared(case, plan_revision, case_revision)
            if record.draft_revision != (current['revision'] if current['design'] else None):
                raise HTTPException(409, 'The shared draft changed. Reopen the Plan before confirming.')
            replacements['design'] = Design.model_validate_json(replacements['design'])
            from core.geometry_annotations import check_plan_sketch
            check_plan_sketch(case, replacements['design'])
        if 'external_flow' in replacements:
            try:
                flow = ExternalFlowPlan.model_validate_json(replacements['external_flow'])
            except ValidationError as exc:
                raise HTTPException(409, 'Review the external flow proposal again.') from exc
            validate_flow_target(case, flow)
            replacements['external_flow'] = flow
        updated = PlanDocument.model_validate({**plan.document.model_dump(), **replacements})
        replacement = PlanRecord(document=updated, updated_at=record.reviewed_at,
                                 applied_change_ids=[*plan.applied_change_ids, record.change_id])
        data = encode_plan(replacement)
        record.result_revision = document_revision(data)
        # The Plan commit is the authoritative approval. An interrupted write
        # leaves the prepared receipt pending and can be retried after reload.
        revision = write_bytes(case, _path(record.change_id), _encode(record), revision)
        plan_revision = write_bytes(case, PLAN_FILE, data, plan_revision)
        return _view(record, revision, plan_revision, case_revision, replacement)
