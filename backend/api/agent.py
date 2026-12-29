from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.agent_registry import get_agent_registry
from core.case_context import get_case_context_service
from core.case_paths import current_workspace_trusted, validate_case_path
from core.config import PROJECT_ROOT
from core.codex_bridge import (
    CodexBridgeError,
    CodexThreadBusy,
    get_codex_bridge,
)


router = APIRouter(prefix="/agent", tags=["agent"])


class AgentCaseRequest(BaseModel):
    case_path: str
    origin: str = Field("workbench", pattern=r"^[a-z0-9_.-]{1,40}$")


class AgentFileEventRequest(AgentCaseRequest):
    changes: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class AgentInterruptRequest(AgentCaseRequest):
    owner: str | None = None


class AgentTakeoverRequest(AgentCaseRequest):
    confirm: bool = False


def _case(case_path: str) -> Path:
    return validate_case_path(case_path, require_openfoam_case=True)


def _require_trusted_workspace() -> None:
    if not current_workspace_trusted():
        raise HTTPException(
            403,
            "Persistent Codex sessions are available only in a trusted VS Code workspace.",
        )


def _visible_activity(events: list[dict[str, Any]], *, trusted: bool) -> list[dict[str, Any]]:
    if trusted:
        return events
    return [
        {
            key: value
            for key, value in event.items()
            if key in {"type", "origin", "role", "content", "timestamp"}
        }
        for event in events
        if event.get("type") == "chat.message"
    ]


def _session_view(session: Any) -> dict[str, Any] | None:
    if session is None:
        return None
    value = session.__dict__ if hasattr(session, "__dict__") else session
    if not isinstance(value, dict):
        return None
    return {
        key: value.get(key)
        for key in (
            "status",
            "cli_version",
            "created_at",
            "last_used_at",
            "recovery_note",
        )
    } | {"has_thread": bool(value.get("thread_id"))}


def _turn_view(turn: Any) -> dict[str, Any] | None:
    if turn is None:
        return None
    value = turn.__dict__ if hasattr(turn, "__dict__") else turn
    if not isinstance(value, dict):
        return None
    return {
        key: value.get(key)
        for key in ("client", "status", "heartbeat_at", "expires_at")
    }


@router.post("/ensure")
def ensure_agent_context(req: AgentCaseRequest) -> dict:
    case = _case(req.case_path)
    try:
        result = get_case_context_service().ensure(case, origin=req.origin)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return result.model_dump(mode="json")


@router.get("/context")
def read_agent_context(case_path: str, refresh: bool = False) -> dict:
    case = _case(case_path)
    path = case / ".prepfoam/agent/context.json"
    if refresh or not path.is_file():
        return get_case_context_service().ensure(case, origin="api").context.model_dump(
            mode="json"
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"invalid Case context: {path}") from exc
    return payload


@router.get("/status")
def read_agent_status(case_path: str) -> dict:
    case = _case(case_path)
    result = get_case_context_service().ensure(case, origin="status")
    if not current_workspace_trusted():
        return {
            "case_id": result.manifest.case_id,
            "case_path": str(case),
            "context_revision": result.context.context_revision,
            "mode": "ephemeral",
            "shared_session": False,
            "workspace_trusted": False,
            "session": None,
            "turn": None,
        }
    identity = result.context.identity
    local = get_agent_registry().describe(
        result.manifest.case_id, identity["path_fingerprint"]
    )
    session = local.get("session")
    mode = "persistent" if session and session.get("thread_id") else "not-initialized"
    return {
        "case_id": result.manifest.case_id,
        "case_path": str(case),
        "context_revision": result.context.context_revision,
        "mode": mode,
        "shared_session": mode == "persistent",
        "workspace_trusted": current_workspace_trusted(),
        "session": _session_view(session),
        "turn": _turn_view(local.get("turn")),
    }


@router.post("/session")
def ensure_codex_session(req: AgentCaseRequest) -> dict:
    _require_trusted_workspace()
    case = _case(req.case_path)
    try:
        session, recovered = get_codex_bridge().ensure_session(case)
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {
        "case_path": str(case),
        "mode": "persistent",
        "shared_session": True,
        "recovered": recovered,
        "session": _session_view(session),
    }


@router.post("/terminal-launch")
def codex_terminal_launch(req: AgentCaseRequest) -> dict:
    _require_trusted_workspace()
    case = _case(req.case_path)
    try:
        session, recovered = get_codex_bridge().ensure_session(case)
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {
        "case_path": str(case),
        "recovered": recovered,
        "argv": [
            sys.executable,
            str(PROJECT_ROOT / "backend/prepfoam_cli.py"),
            "agent",
            "open",
            "--case",
            str(case),
        ],
    }


@router.post("/session/reset")
def reset_codex_session(req: AgentCaseRequest) -> dict:
    _require_trusted_workspace()
    case = _case(req.case_path)
    try:
        session, _ = get_codex_bridge().reset_session(case)
    except CodexThreadBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"case_path": str(case), "session": _session_view(session)}


@router.post("/session/fork")
def fork_codex_session(req: AgentCaseRequest) -> dict:
    _require_trusted_workspace()
    case = _case(req.case_path)
    try:
        session = get_codex_bridge().fork_session(case)
    except CodexThreadBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"case_path": str(case), "session": _session_view(session)}


@router.post("/turn/interrupt")
def interrupt_codex_turn(req: AgentInterruptRequest) -> dict:
    _require_trusted_workspace()
    case = _case(req.case_path)
    try:
        result = get_codex_bridge().interrupt(case, owner=req.owner)
    except CodexThreadBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"case_path": str(case), "result": result}


@router.post("/turn/takeover")
def take_over_codex_turn(req: AgentTakeoverRequest) -> dict:
    _require_trusted_workspace()
    if not req.confirm:
        raise HTTPException(422, "force takeover requires explicit confirmation")
    case = _case(req.case_path)
    try:
        result = get_codex_bridge().take_over(case)
    except CodexThreadBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except CodexBridgeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"case_path": str(case), "result": result}


@router.get("/activity")
def read_agent_activity(case_path: str, limit: int = 100) -> dict:
    case = _case(case_path)
    limit = max(1, min(limit, 500))
    path = case / ".prepfoam/agent/activity.jsonl"
    if not path.is_file():
        return {"case_path": str(case), "events": []}
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    events = _visible_activity(events, trusted=current_workspace_trusted())
    return {"case_path": str(case), "events": events}


@router.post("/file-events")
def record_file_events(req: AgentFileEventRequest) -> dict:
    case = _case(req.case_path)
    service = get_case_context_service()
    for raw in req.changes:
        relative = str(raw.get("path") or "").replace("\\", "/").lstrip("/")
        if (
            not relative
            or ".." in Path(relative).parts
            or not (
                relative == ".viscfd_metadata.json"
                or relative.startswith(("0/", "0.orig/", "constant/", "system/", ".prepfoam/"))
                or relative == "freeform.scad"
            )
        ):
            continue
        kind = str(raw.get("kind") or "changed")
        service.record_provenance(case, {
            "type": f"file.{kind}",
            "origin": req.origin,
            "path": relative,
        })
        service.record_activity(case, {
            "type": "file.change",
            "origin": req.origin,
            "path": relative,
            "kind": kind,
        })
    result = service.ensure(case, origin=req.origin)
    return {
        "case_path": str(case),
        "context_revision": result.context.context_revision,
        "changed": result.changed,
    }
