from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from core.agent_registry import AgentRegistry, get_agent_registry
from core.case_check import build_case_check
from core.case_context import CaseContextService, get_case_context_service
from core.case_paths import is_openfoam_case


def _case(raw: str) -> Path:
    case = Path(raw).expanduser().resolve()
    if not case.is_dir() or not is_openfoam_case(case):
        raise ValueError("Case must contain constant/ and system/controlDict")
    return case


def _emit(payload: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    elif isinstance(payload, dict):
        for key, value in payload.items():
            print(f"{key}: {value}")
    else:
        print(payload)


def _status(case: Path, service: CaseContextService) -> tuple[dict, int]:
    result = service.ensure(case, origin="cli")
    context = result.context
    payload = {
        "schema_version": "prepfoam.cli-status/1.0",
        "case_id": result.manifest.case_id,
        "case_path": str(case),
        "context_revision": context.context_revision,
        "solver": context.solver,
        "geometry": context.geometry,
        "mesh": context.mesh,
        "validation": context.validation,
        "jobs": context.jobs,
        "results": context.results,
    }
    return payload, 0


def _agent_status(
    case: Path, service: CaseContextService, registry: AgentRegistry
) -> tuple[dict, int]:
    result = service.ensure(case, origin="cli")
    session = registry.describe(
        result.manifest.case_id, result.context.identity["path_fingerprint"]
    )
    payload = {
        "schema_version": "prepfoam.agent-status/1.0",
        "case_id": result.manifest.case_id,
        "context_revision": result.context.context_revision,
        "mode": (
            "persistent"
            if session.get("session") and session["session"].get("thread_id")
            else "not-initialized"
        ),
        **session,
    }
    return payload, 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prepfoam")
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "context", "validate", "diff"):
        command = subcommands.add_parser(name)
        command.add_argument("--case", required=True)
        command.add_argument("--json", action="store_true")
    agent = subcommands.add_parser("agent")
    agent_commands = agent.add_subparsers(dest="agent_command", required=True)
    for name in ("status", "thread", "open"):
        command = agent_commands.add_parser(name)
        command.add_argument("--case", required=True)
        command.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        case = _case(args.case)
        service = get_case_context_service()
        registry = get_agent_registry()
        if args.command == "status":
            payload, code = _status(case, service)
        elif args.command == "context":
            payload = service.ensure(case, origin="cli").context.model_dump(mode="json")
            code = 0
        elif args.command == "validate":
            workflow = {}
            sidecar = case / ".viscfd_metadata.json"
            if sidecar.is_file():
                try:
                    workflow = json.loads(sidecar.read_text()).get("workflow") or {}
                except json.JSONDecodeError:
                    workflow = {}
            payload = build_case_check(case, workflow)
            code = 2 if payload["overall"]["errors"] else 0
        elif args.command == "diff":
            payload, code = service.diff(case), 0
        elif args.agent_command in {"status", "thread"}:
            payload, code = _agent_status(case, service, registry)
            if args.agent_command == "thread":
                payload = {
                    "schema_version": "prepfoam.agent-thread/1.0",
                    "case_id": payload["case_id"],
                    "thread": payload.get("session"),
                    "turn": payload.get("turn"),
                }
        else:
            from core.codex_bridge import open_terminal_session

            return open_terminal_session(case, as_json=args.json)
        _emit(payload, args.json)
        return code
    except Exception as exc:
        print(f"prepfoam: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
