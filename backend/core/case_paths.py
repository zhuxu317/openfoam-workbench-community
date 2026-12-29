from __future__ import annotations

import ipaddress
import os
import re
from contextvars import ContextVar, Token
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException

from core.config import PROJECT_ROOT


DEFAULT_CASES_ROOT = Path(
    os.environ.get("PREPFOAM_CASES_ROOT", PROJECT_ROOT / "data" / "cases")
).expanduser().resolve()
WORKSPACE_ROOT_HEADER = "X-PrepFoam-Case-Root"
WORKSPACE_TRUST_HEADER = "X-PrepFoam-Workspace-Trusted"

_request_case_root: ContextVar[Path | None] = ContextVar(
    "prepfoam_request_case_root", default=None
)
_request_workspace_trusted: ContextVar[bool] = ContextVar(
    "prepfoam_request_workspace_trusted", default=False
)

_CASE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def is_openfoam_case(path: Path) -> bool:
    return (path / "constant").is_dir() and (path / "system" / "controlDict").is_file()


def is_loopback_client(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def activate_workspace_case_root(
    raw_path: str,
    client_host: str | None,
    workspace_trusted: bool = False,
) -> tuple[Token, Token]:
    if not is_loopback_client(client_host):
        raise HTTPException(
            403,
            "workspace case roots are accepted only from a loopback extension host",
        )
    case = Path(unquote(raw_path)).expanduser().resolve()
    if not case.is_dir() or not is_openfoam_case(case):
        raise HTTPException(
            400,
            "workspace case root must contain constant/ and system/controlDict",
        )
    return (
        _request_case_root.set(case),
        _request_workspace_trusted.set(bool(workspace_trusted)),
    )


def reset_workspace_case_root(tokens: tuple[Token, Token]) -> None:
    root_token, trust_token = tokens
    _request_case_root.reset(root_token)
    _request_workspace_trusted.reset(trust_token)


def current_workspace_case_root() -> Path | None:
    return _request_case_root.get()


def current_workspace_trusted() -> bool:
    return _request_workspace_trusted.get()


def case_path_from_name(case_name: str) -> Path:
    if not _CASE_NAME_RE.fullmatch(case_name) or case_name in {".", ".."}:
        raise HTTPException(400, "case name must be a single safe directory name")
    workspace_root = current_workspace_case_root()
    if workspace_root is not None and workspace_root.name == case_name:
        return workspace_root
    return DEFAULT_CASES_ROOT / case_name


def validate_case_path(
    case_path: str | Path,
    *,
    require_openfoam_case: bool = False,
    not_found_status: int = 404,
) -> Path:
    case = Path(case_path).expanduser().resolve()
    if not case.is_dir():
        raise HTTPException(not_found_status, f"case not found: {case}")

    roots = [DEFAULT_CASES_ROOT]
    workspace_root = current_workspace_case_root()
    if workspace_root is not None:
        roots.append(workspace_root)
    if not any(case == root or case.is_relative_to(root) for root in roots):
        raise HTTPException(
            400,
            "case must be under the configured prepFoam cases root or equal the active VS Code workspace case",
        )
    if require_openfoam_case and not is_openfoam_case(case):
        raise HTTPException(400, "case must contain constant/ and system/controlDict")
    return case


def safe_case_file(case: Path, relative_path: str | Path) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute():
        raise HTTPException(400, "case file path must be relative")
    target = (case / relative).resolve()
    if target == case or not target.is_relative_to(case):
        raise HTTPException(400, "case file path escapes the active case")
    return target
