from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from websockets.exceptions import ConnectionClosed, InvalidMessage
from websockets.sync.client import ClientConnection, unix_connect

from core.agent_registry import (
    AgentRegistry,
    AgentSession,
    agent_state_root,
    get_agent_registry,
    utc_now,
)
from core.case_context import CaseContextService, get_case_context_service


class CodexBridgeError(RuntimeError):
    pass


class CodexThreadBusy(CodexBridgeError):
    pass


class CodexThreadUnavailable(CodexBridgeError):
    pass


@dataclass(frozen=True)
class AppServerRuntime:
    socket_path: str
    pid: int
    cli_version: str
    app_server_version: str
    started_at: str
    recovered: bool = False


@dataclass
class BridgeTurnResult:
    thread_id: str
    turn_id: str
    answer: str
    status: str
    events: list[dict[str, Any]] = field(default_factory=list)
    recovered: bool = False


class AgentSessionBackend(Protocol):
    def ensure_session(
        self, case_path: str | Path, *, model: str | None = None
    ) -> tuple[AgentSession, bool]: ...

    def complete(
        self,
        case_path: str | Path,
        system: str,
        user_message: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
        fast_mode: bool = False,
        owner: str | None = None,
    ) -> BridgeTurnResult: ...


def _atomic_runtime(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _codex_version() -> str:
    result = subprocess.run(
        ["codex", "--version"], capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        raise CodexBridgeError(result.stderr.strip() or "codex --version failed")
    match = re.search(r"([0-9]+\.[0-9]+\.[0-9]+)", result.stdout)
    return match.group(1) if match else result.stdout.strip()


def _process_matches(pid: int, socket_path: Path) -> bool:
    try:
        command = (
            Path(f"/proc/{pid}/cmdline")
            .read_bytes()
            .replace(b"\0", b" ")
            .decode()
        )
    except OSError:
        return False
    return "codex" in command and "app-server" in command and str(socket_path) in command


def _terminal_process_matches(
    pid: int, case: Path, thread_id: str
) -> bool:
    try:
        command = (
            Path(f"/proc/{pid}/cmdline")
            .read_bytes()
            .replace(b"\0", b" ")
            .decode()
        )
    except OSError:
        return False
    return (
        "codex" in command
        and "resume" in command
        and thread_id in command
        and str(case) in command
    )


class CodexAppServerLifecycle:
    def __init__(self, root: Path | None = None):
        self.root = (root or agent_state_root() / "app-server").resolve()
        self.socket_path = self.root / "app-server.sock"
        self.runtime_path = self.root / "runtime.json"
        self.log_path = self.root / "app-server.log"
        self.lock_path = self.root / "lifecycle.lock"

    def ensure(self, timeout: float = 15.0) -> AppServerRuntime:
        self.root.mkdir(parents=True, exist_ok=True)
        self.root.chmod(0o700)
        with self.lock_path.open("a+") as lock:
            self.lock_path.chmod(0o600)
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            existing = self._runtime()
            if existing and self._healthy(existing.socket_path):
                return AppServerRuntime(**{**existing.__dict__, "recovered": True})
            self._clear_stale(existing)
            cli_version = _codex_version()
            log = self.log_path.open("ab", buffering=0)
            self.log_path.chmod(0o600)
            try:
                process = subprocess.Popen(
                    [
                        "codex",
                        "app-server",
                        "--listen",
                        f"unix://{self.socket_path}",
                    ],
                    cwd=str(self.root),
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    close_fds=True,
                )
            finally:
                log.close()
            runtime = AppServerRuntime(
                socket_path=str(self.socket_path),
                pid=process.pid,
                cli_version=cli_version,
                app_server_version=cli_version,
                started_at=utc_now(),
            )
            _atomic_runtime(self.runtime_path, runtime.__dict__)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise CodexBridgeError(
                        f"Codex App Server exited with {process.returncode}: "
                        f"{self._log_tail()}"
                    )
                if self._healthy(runtime.socket_path):
                    try:
                        self.socket_path.chmod(0o600)
                    except OSError:
                        pass
                    return runtime
                time.sleep(0.1)
            process.terminate()
            raise CodexBridgeError(
                f"Codex App Server did not become healthy within {timeout:g}s: "
                f"{self._log_tail()}"
            )

    def health(self) -> dict[str, Any]:
        runtime = self._runtime()
        return {
            "running": bool(runtime and self._healthy(runtime.socket_path)),
            "runtime": runtime.__dict__ if runtime else None,
        }

    def stop(self) -> bool:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+") as lock:
            self.lock_path.chmod(0o600)
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            runtime = self._runtime()
            if not runtime or not _process_matches(runtime.pid, self.socket_path):
                self._clear_stale(runtime)
                return False
            os.kill(runtime.pid, signal.SIGTERM)
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and Path(f"/proc/{runtime.pid}").exists():
                time.sleep(0.1)
            if Path(f"/proc/{runtime.pid}").exists():
                os.kill(runtime.pid, signal.SIGKILL)
            self._clear_stale(runtime)
            return True

    def _runtime(self) -> AppServerRuntime | None:
        try:
            payload = json.loads(self.runtime_path.read_text())
            runtime = AppServerRuntime(**payload)
        except (OSError, json.JSONDecodeError, TypeError):
            return None
        if not _process_matches(runtime.pid, Path(runtime.socket_path)):
            return None
        return runtime

    def _healthy(self, socket_path: str) -> bool:
        if not Path(socket_path).is_socket():
            return False
        try:
            response = CodexAppServerClient(socket_path).call(
                "thread/list", {}, timeout=3
            )
            return isinstance(response, dict)
        except Exception:
            return False

    def _clear_stale(self, runtime: AppServerRuntime | None) -> None:
        if runtime and _process_matches(runtime.pid, Path(runtime.socket_path)):
            try:
                os.kill(runtime.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.socket_path.unlink(missing_ok=True)
        self.runtime_path.unlink(missing_ok=True)

    def _log_tail(self) -> str:
        try:
            return self.log_path.read_text(errors="replace")[-3000:]
        except OSError:
            return "no log output"


class CodexAppServerClient:
    def __init__(self, socket_path: str | Path):
        self.socket_path = str(Path(socket_path).expanduser().resolve())
        self._request_id = 0
        self._id_lock = threading.Lock()

    def call(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float = 30
    ) -> dict[str, Any]:
        with self._connect() as connection:
            self._initialize(connection, timeout)
            return self._request(connection, method, params or {}, timeout=timeout)

    def resume_thread(self, thread_id: str, *, timeout: float = 30) -> dict[str, Any]:
        return self.call(
            "thread/resume",
            {"threadId": thread_id},
            timeout=timeout,
        )

    def turn(
        self,
        *,
        thread_id: str,
        text: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        fast_mode: bool = False,
        timeout: float = 300,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        on_turn_id: Callable[[str], None] | None = None,
    ) -> BridgeTurnResult:
        with self._connect() as connection:
            self._initialize(connection, min(timeout, 30))
            resume_notifications: list[dict[str, Any]] = []
            subscribed = True
            try:
                _, resume_notifications = self._request_with_notifications(
                    connection,
                    "thread/resume",
                    {"threadId": thread_id},
                    timeout=min(timeout, 45),
                )
            except CodexBridgeError as exc:
                if "no rollout found" not in str(exc).lower():
                    raise
                subscribed = False
            params: dict[str, Any] = {
                "threadId": thread_id,
                "input": [{"type": "text", "text": text}],
            }
            if model:
                params["model"] = model
            if reasoning_effort:
                params["effort"] = reasoning_effort
            if fast_mode:
                params["serviceTier"] = "fast"
            response, pending = self._request_with_notifications(
                connection, "turn/start", params, timeout=min(timeout, 60)
            )
            pending = resume_notifications + pending
            turn = response.get("turn") or {}
            turn_id = str(turn.get("id") or "")
            if not turn_id:
                raise CodexBridgeError("turn/start returned no turn id")
            if on_turn_id:
                on_turn_id(turn_id)
            events: list[dict[str, Any]] = []
            completed_messages: dict[str, str] = {}
            deltas: list[str] = []
            deadline = time.monotonic() + timeout
            final_status = "running"
            completed_in_pending = False
            for message in pending:
                self._consume_turn_message(
                    message, events, completed_messages, deltas, on_event
                )
                if (
                    message.get("method") == "turn/completed"
                    and (message.get("params") or {}).get("turn", {}).get("id")
                    == turn_id
                ):
                    final_status = (
                        (message.get("params") or {}).get("turn", {}).get("status")
                        or "completed"
                    )
                    completed_in_pending = True
            while not completed_in_pending and time.monotonic() < deadline:
                try:
                    raw = connection.recv(
                        timeout=max(0.1, min(5, deadline - time.monotonic()))
                    )
                except TimeoutError:
                    if not subscribed:
                        recovered_turn = self._read_turn(
                            connection, thread_id, turn_id
                        )
                        if recovered_turn:
                            final_status, recovered_messages = recovered_turn
                            completed_messages.update(recovered_messages)
                            completed_in_pending = True
                    continue
                message = json.loads(raw)
                if "id" in message and "method" in message:
                    self._deny_server_request(connection, message)
                    normalized = {
                        "type": "approval.request",
                        "method": message["method"],
                        "status": "declined-by-workbench-policy",
                    }
                    events.append(normalized)
                    if on_event:
                        on_event(normalized)
                    continue
                self._consume_turn_message(
                    message, events, completed_messages, deltas, on_event
                )
                if (
                    not subscribed
                    and message.get("method") == "thread/status/changed"
                    and ((message.get("params") or {}).get("status") or {}).get("type")
                    == "idle"
                ):
                    recovered_turn = self._read_turn(
                        connection, thread_id, turn_id
                    )
                    if recovered_turn:
                        final_status, recovered_messages = recovered_turn
                        completed_messages.update(recovered_messages)
                        completed_in_pending = True
                        break
                if (
                    message.get("method") == "turn/completed"
                    and (message.get("params") or {}).get("turn", {}).get("id")
                    == turn_id
                ):
                    final_status = (
                        (message.get("params") or {}).get("turn", {}).get("status")
                        or "completed"
                    )
                    completed_in_pending = True
                    break
            if not completed_in_pending:
                raise TimeoutError(f"Codex turn {turn_id} exceeded {timeout:g}s")
            answer = "\n".join(
                value.strip()
                for value in completed_messages.values()
                if value.strip()
            ).strip()
            if not answer:
                answer = "".join(deltas).strip()
            return BridgeTurnResult(
                thread_id=thread_id,
                turn_id=turn_id,
                answer=answer,
                status=final_status,
                events=events,
            )

    def _read_turn(
        self,
        connection: ClientConnection,
        thread_id: str,
        turn_id: str,
    ) -> tuple[str, dict[str, str]] | None:
        response = self._request(
            connection,
            "thread/read",
            {"threadId": thread_id, "includeTurns": True},
            timeout=15,
        )
        for turn in (response.get("thread") or {}).get("turns") or []:
            if turn.get("id") != turn_id or turn.get("status") == "inProgress":
                continue
            messages = {
                str(item.get("id") or index): str(item.get("text") or "")
                for index, item in enumerate(turn.get("items") or [])
                if item.get("type") == "agentMessage"
            }
            return str(turn.get("status") or "completed"), messages
        return None

    def _connect(self) -> ClientConnection:
        try:
            return unix_connect(
                self.socket_path,
                uri="ws://localhost/rpc",
                open_timeout=8,
                close_timeout=3,
                compression=None,
                user_agent_header=None,
                max_size=16 * 1024 * 1024,
                max_queue=256,
            )
        except (OSError, InvalidMessage, ConnectionClosed) as exc:
            raise CodexThreadUnavailable(
                f"cannot connect to Codex App Server at {self.socket_path}: {exc}"
            ) from exc

    def _initialize(self, connection: ClientConnection, timeout: float) -> None:
        self._request(
            connection,
            "initialize",
            {
                "clientInfo": {
                    "name": "prepfoam-case-bridge",
                    "title": "PrepFOAM Codex Case Bridge",
                    "version": "0.1.0",
                },
                "capabilities": {"experimentalApi": False},
            },
            timeout=timeout,
        )
        connection.send(json.dumps({"method": "initialized", "params": {}}))

    def _request(
        self,
        connection: ClientConnection,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float,
    ) -> dict[str, Any]:
        response, _ = self._request_with_notifications(
            connection, method, params, timeout=timeout
        )
        return response

    def _request_with_notifications(
        self,
        connection: ClientConnection,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        request_id = self._next_id()
        connection.send(json.dumps({
            "id": request_id,
            "method": method,
            "params": params,
        }))
        deadline = time.monotonic() + timeout
        pending = []
        while time.monotonic() < deadline:
            raw = connection.recv(timeout=max(0.1, deadline - time.monotonic()))
            message = json.loads(raw)
            if message.get("id") == request_id and "method" not in message:
                if "error" in message:
                    error = message["error"]
                    raise CodexBridgeError(
                        f"{method} failed: {error.get('message') or error}"
                    )
                result = message.get("result")
                return (
                    result if isinstance(result, dict) else {"value": result},
                    pending,
                )
            if "id" in message and "method" in message:
                self._deny_server_request(connection, message)
            else:
                pending.append(message)
        raise TimeoutError(f"{method} exceeded {timeout:g}s")

    def _consume_turn_message(
        self,
        message: dict[str, Any],
        events: list[dict[str, Any]],
        completed_messages: dict[str, str],
        deltas: list[str],
        on_event: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any] | None:
        method = str(message.get("method") or "")
        params = message.get("params") or {}
        normalized: dict[str, Any] | None = None
        if method == "item/agentMessage/delta":
            delta = str(params.get("delta") or "")
            if delta:
                deltas.append(delta)
                normalized = {"type": "assistant.delta", "delta": delta}
        elif method in {"item/started", "item/completed"}:
            item = params.get("item") or {}
            item_type = item.get("type")
            if item_type == "reasoning":
                return None
            if item_type == "agentMessage" and method == "item/completed":
                completed_messages[
                    str(item.get("id") or len(completed_messages))
                ] = str(item.get("text") or "")
                normalized = {
                    "type": "assistant.message",
                    "content": str(item.get("text") or ""),
                }
            elif item_type == "commandExecution":
                normalized = {
                    "type": "command",
                    "status": item.get("status")
                    or ("running" if method == "item/started" else "completed"),
                    "command": _redact_command(item.get("command")),
                    "cwd": item.get("cwd"),
                    "exit_code": item.get("exitCode"),
                }
            elif item_type == "fileChange":
                normalized = {
                    "type": "file.change",
                    "status": item.get("status")
                    or ("running" if method == "item/started" else "completed"),
                    "files": _file_change_paths(item),
                }
            elif item_type:
                normalized = {
                    "type": "tool.status",
                    "tool": item_type,
                    "status": (
                        "running" if method == "item/started" else "completed"
                    ),
                }
        elif method == "turn/started":
            normalized = {
                "type": "turn.started",
                "turn_id": (params.get("turn") or {}).get("id"),
            }
        elif method == "turn/completed":
            normalized = {
                "type": "turn.complete",
                "turn_id": (params.get("turn") or {}).get("id"),
                "status": (params.get("turn") or {}).get("status"),
            }
        elif method == "thread/status/changed":
            normalized = {
                "type": "thread.status",
                "status": params.get("status"),
            }
        if normalized:
            events.append(normalized)
            if on_event:
                on_event(normalized)
        return normalized

    @staticmethod
    def _deny_server_request(
        connection: ClientConnection, request: dict[str, Any]
    ) -> None:
        method = request.get("method")
        if method in {"applyPatchApproval", "execCommandApproval"}:
            result = {"decision": "denied"}
        elif method in {
            "item/fileChange/requestApproval",
            "item/commandExecution/requestApproval",
        }:
            result = {"decision": "decline"}
        elif method == "item/permissions/requestApproval":
            result = {"permissions": {"type": "denied"}, "scope": "turn"}
        elif method == "item/tool/requestUserInput":
            result = {"answers": {}}
        else:
            connection.send(json.dumps({
                "id": request["id"],
                "error": {
                    "code": -32601,
                    "message": "Unsupported in PrepFOAM Workbench",
                },
            }))
            return
        connection.send(json.dumps({"id": request["id"], "result": result}))

    def _next_id(self) -> int:
        with self._id_lock:
            self._request_id += 1
            return self._request_id


def _redact_command(command: Any) -> str | None:
    if command is None:
        return None
    text = (
        " ".join(str(value) for value in command)
        if isinstance(command, list)
        else str(command)
    )
    text = re.sub(
        r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY))=([^\s]+)",
        r"\1=[REDACTED]",
        text,
    )
    text = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", text)
    return text[:4000]


def _file_change_paths(item: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for change in item.get("changes") or []:
        if isinstance(change, dict) and change.get("path"):
            paths.append(str(change["path"]))
    return paths[:200]


class CodexAppServerBackend:
    def __init__(
        self,
        *,
        registry: AgentRegistry | None = None,
        context_service: CaseContextService | None = None,
        lifecycle: CodexAppServerLifecycle | None = None,
        client_factory: Callable[[str], CodexAppServerClient] = CodexAppServerClient,
    ):
        self.registry = registry or get_agent_registry()
        self.context_service = context_service or get_case_context_service()
        self.lifecycle = lifecycle or CodexAppServerLifecycle()
        self.client_factory = client_factory

    def ensure_session(
        self,
        case_path: str | Path,
        *,
        model: str | None = None,
    ) -> tuple[AgentSession, bool]:
        case = Path(case_path).expanduser().resolve()
        context_result = self.context_service.ensure(case, origin="codex-bridge")
        identity = context_result.context.identity
        runtime = self.lifecycle.ensure()
        client = self.client_factory(runtime.socket_path)
        existing = self.registry.session_for(
            context_result.manifest.case_id, identity["path_fingerprint"]
        )
        recovered = False
        if existing and existing.thread_id:
            try:
                client.call(
                    "thread/read",
                    {"threadId": existing.thread_id, "includeTurns": False},
                    timeout=15,
                )
                return self.registry.save_session(
                    case_id=context_result.manifest.case_id,
                    path_fingerprint=identity["path_fingerprint"],
                    thread_id=existing.thread_id,
                    session_id=existing.session_id,
                    endpoint=runtime.socket_path,
                    cli_version=runtime.cli_version,
                    status="ready",
                ), False
            except Exception as exc:
                recovered = True
                self.registry.mark_session(
                    context_result.manifest.case_id,
                    identity["path_fingerprint"],
                    "orphaned",
                    str(exc)[:500],
                )
        developer_instructions = (
            "You are the Codex session for a PrepFOAM-managed OpenFOAM Case. "
            "Before acting, read AGENTS.md, .prepfoam/agent/context.md, and "
            ".prepfoam/agent/policy.md, then inspect actual Case files. "
            "Do not treat chat as physical source of truth. "
            "Do not expose hidden reasoning."
        )
        params: dict[str, Any] = {
            "cwd": str(case),
            "developerInstructions": developer_instructions,
            "approvalPolicy": "never",
            "sandbox": "read-only",
            "ephemeral": False,
            "serviceName": "prepfoam",
        }
        if model:
            params["model"] = model
        response = client.call("thread/start", params, timeout=45)
        thread = response.get("thread") or {}
        thread_id = str(thread.get("id") or "")
        if not thread_id:
            raise CodexBridgeError("thread/start returned no thread id")
        session = self.registry.save_session(
            case_id=context_result.manifest.case_id,
            path_fingerprint=identity["path_fingerprint"],
            thread_id=thread_id,
            session_id=thread.get("sessionId"),
            endpoint=runtime.socket_path,
            cli_version=runtime.cli_version,
            status="recovered" if recovered else "ready",
            recovery_note=(
                "Recovered into a new Codex thread" if recovered else None
            ),
        )
        event = {
            "type": "thread.recovered" if recovered else "thread.created",
            "origin": "workbench",
            "thread_id": thread_id,
        }
        self.context_service.record_activity(case, event)
        self.context_service.record_provenance(case, event)
        return session, recovered

    def ensure_terminal_session(
        self,
        case_path: str | Path,
    ) -> tuple[AgentSession, bool]:
        case = Path(case_path).expanduser().resolve()
        session, recovered = self.ensure_session(case)
        if not session.thread_id:
            raise CodexThreadUnavailable("active Case has no Codex thread")
        client = self.client_factory(
            session.endpoint or self.lifecycle.ensure().socket_path
        )
        try:
            client.resume_thread(session.thread_id, timeout=20)
            return session, recovered
        except CodexBridgeError as exc:
            if "no rollout found" not in str(exc).lower():
                raise CodexThreadUnavailable(
                    f"Codex thread cannot be resumed: {exc}"
                ) from exc

        owner = f"bridge-bootstrap:{uuid.uuid4()}"
        try:
            self.registry.acquire_turn(
                thread_id=session.thread_id,
                owner=owner,
                client="bridge",
                status="running",
                ttl_seconds=180,
            )
        except RuntimeError as exc:
            raise CodexThreadBusy(str(exc)) from exc
        final_status = "failed"
        try:
            result = client.turn(
                thread_id=session.thread_id,
                text=(
                    "Initialize this persistent PrepFOAM Case session. Read "
                    "AGENTS.md, .prepfoam/agent/context.md, and "
                    ".prepfoam/agent/policy.md. Do not modify files. Reply "
                    "exactly: PrepFOAM Case linked."
                ),
                timeout=180,
            )
            final_status = result.status
            if result.status != "completed":
                raise CodexThreadUnavailable(
                    f"Codex Case session bootstrap ended with {result.status}"
                )
            client.resume_thread(session.thread_id, timeout=20)
            event = {
                "type": "thread.bootstrapped",
                "origin": "bridge",
                "status": "completed",
            }
            self.context_service.record_activity(case, event)
            self.context_service.record_provenance(case, event)
            return session, recovered
        except CodexBridgeError as exc:
            raise CodexThreadUnavailable(
                f"Codex Case session could not be initialized: {exc}"
            ) from exc
        finally:
            self.registry.release_turn(
                session.thread_id,
                owner,
                final_status=final_status,
            )

    def complete(
        self,
        case_path: str | Path,
        system: str,
        user_message: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
        fast_mode: bool = False,
        owner: str | None = None,
    ) -> BridgeTurnResult:
        case = Path(case_path).expanduser().resolve()
        session, recovered = self.ensure_session(case, model=model)
        if not session.thread_id:
            raise CodexThreadUnavailable("active Case has no Codex thread")
        owner = owner or f"workbench:{uuid.uuid4()}"
        try:
            self.registry.acquire_turn(
                thread_id=session.thread_id,
                owner=owner,
                client="workbench",
                ttl_seconds=360,
            )
        except RuntimeError as exc:
            raise CodexThreadBusy(str(exc)) from exc
        latest = user_message.strip()
        prompt = (
            "<prepfoam_turn_instructions>\n"
            + system.strip()
            + "\n</prepfoam_turn_instructions>\n\n"
            + latest
        )
        self.context_service.record_activity(case, {
            "type": "chat.message",
            "origin": "workbench",
            "role": "user",
            "content": latest,
            "thread_id": session.thread_id,
        })
        client = self.client_factory(
            session.endpoint or self.lifecycle.ensure().socket_path
        )
        turn_id_holder: dict[str, str | None] = {"id": None}

        def on_turn_id(turn_id: str) -> None:
            turn_id_holder["id"] = turn_id
            self.registry.heartbeat_turn(
                session.thread_id,
                owner,
                turn_id=turn_id,
                ttl_seconds=360,
            )

        def on_event(event: dict[str, Any]) -> None:
            if event.get("type") != "assistant.delta":
                self.context_service.record_activity(case, {
                    **event,
                    "origin": "workbench",
                    "thread_id": session.thread_id,
                    "turn_id": turn_id_holder["id"],
                })

        final_status = "failed"
        try:
            result = client.turn(
                thread_id=session.thread_id,
                text=prompt,
                model=model,
                reasoning_effort=reasoning_effort,
                fast_mode=fast_mode,
                on_event=on_event,
                on_turn_id=on_turn_id,
            )
            result.recovered = recovered
            final_status = result.status
            self.context_service.record_activity(case, {
                "type": "chat.message",
                "origin": "workbench",
                "role": "assistant",
                "content": result.answer,
                "thread_id": session.thread_id,
                "turn_id": result.turn_id,
            })
            return result
        except Exception as exc:
            self.context_service.record_activity(case, {
                "type": "turn.error",
                "origin": "workbench",
                "thread_id": session.thread_id,
                "turn_id": turn_id_holder["id"],
                "error": str(exc),
            })
            raise
        finally:
            self.registry.release_turn(
                session.thread_id, owner, final_status=final_status
            )

    def interrupt(
        self, case_path: str | Path, owner: str | None = None
    ) -> dict[str, Any]:
        case_result = self.context_service.ensure(case_path, origin="interrupt")
        identity = case_result.context.identity
        session = self.registry.session_for(
            case_result.manifest.case_id, identity["path_fingerprint"]
        )
        if not session or not session.thread_id:
            raise CodexThreadUnavailable("active Case has no Codex thread")
        lease = self.registry.active_turn(session.thread_id)
        if not lease or not lease.turn_id:
            raise CodexThreadBusy("the active thread has no interruptible turn")
        if owner is not None and lease.owner != owner:
            raise CodexThreadBusy("the active turn is owned by another client")
        active_owner = lease.owner
        self.registry.heartbeat_turn(
            session.thread_id,
            active_owner,
            status="interrupting",
            ttl_seconds=90,
        )
        client = self.client_factory(
            session.endpoint or self.lifecycle.ensure().socket_path
        )
        return client.call(
            "turn/interrupt",
            {"threadId": session.thread_id, "turnId": lease.turn_id},
            timeout=20,
        )

    def take_over(self, case_path: str | Path) -> dict[str, Any]:
        case = Path(case_path).expanduser().resolve()
        context = self.context_service.ensure(case, origin="turn-takeover")
        fingerprint = context.context.identity["path_fingerprint"]
        session = self.registry.session_for(context.manifest.case_id, fingerprint)
        if not session or not session.thread_id:
            raise CodexThreadUnavailable("active Case has no Codex thread")
        lease = self.registry.active_turn(session.thread_id)
        if lease is None:
            return {"status": "idle", "previous_client": None}
        if lease.client == "terminal":
            if not lease.process_id or not _terminal_process_matches(
                lease.process_id, case, session.thread_id
            ):
                raise CodexThreadBusy(
                    "Terminal ownership is still active and its process cannot be "
                    "safely identified; exit that Terminal or wait for its lease to expire."
                )
            os.kill(lease.process_id, signal.SIGTERM)
            deadline = time.monotonic() + 8
            while (
                time.monotonic() < deadline
                and Path(f"/proc/{lease.process_id}").exists()
            ):
                time.sleep(0.1)
            if Path(f"/proc/{lease.process_id}").exists():
                raise CodexThreadBusy(
                    "Terminal Codex did not stop; ownership was not released."
                )
        elif lease.turn_id:
            client = self.client_factory(
                session.endpoint or self.lifecycle.ensure().socket_path
            )
            client.call(
                "turn/interrupt",
                {"threadId": session.thread_id, "turnId": lease.turn_id},
                timeout=20,
            )
        self.registry.release_turn(
            session.thread_id, lease.owner, final_status="taken-over"
        )
        event = {
            "type": "turn.taken_over",
            "origin": "workbench",
            "previous_client": lease.client,
            "status": "idle",
        }
        self.context_service.record_activity(case, event)
        self.context_service.record_provenance(case, event)
        return {"status": "idle", "previous_client": lease.client}

    def reset_session(self, case_path: str | Path) -> tuple[AgentSession, bool]:
        case = Path(case_path).expanduser().resolve()
        result = self.context_service.ensure(case, origin="thread-reset")
        fingerprint = result.context.identity["path_fingerprint"]
        current = self.registry.session_for(result.manifest.case_id, fingerprint)
        if current and current.thread_id and self.registry.active_turn(current.thread_id):
            raise CodexThreadBusy("cannot reset a Codex thread while a turn is active")
        self.registry.clear_session(
            result.manifest.case_id,
            fingerprint,
            note="User requested a new Codex thread",
        )
        self.context_service.record_activity(case, {
            "type": "thread.reset",
            "origin": "workbench",
            "previous_thread_id": current.thread_id if current else None,
        })
        return self.ensure_session(case)

    def fork_session(self, case_path: str | Path) -> AgentSession:
        case = Path(case_path).expanduser().resolve()
        result = self.context_service.ensure(case, origin="thread-fork")
        fingerprint = result.context.identity["path_fingerprint"]
        current = self.registry.session_for(result.manifest.case_id, fingerprint)
        if not current or not current.thread_id:
            return self.ensure_session(case)[0]
        if self.registry.active_turn(current.thread_id):
            raise CodexThreadBusy("cannot fork a Codex thread while a turn is active")
        runtime = self.lifecycle.ensure()
        response = self.client_factory(runtime.socket_path).call(
            "thread/fork",
            {
                "threadId": current.thread_id,
                "cwd": str(case),
                "approvalPolicy": "never",
                "sandbox": "read-only",
                "ephemeral": False,
            },
            timeout=45,
        )
        thread = response.get("thread") or {}
        thread_id = str(thread.get("id") or "")
        if not thread_id:
            raise CodexBridgeError("thread/fork returned no thread id")
        session = self.registry.save_session(
            case_id=result.manifest.case_id,
            path_fingerprint=fingerprint,
            thread_id=thread_id,
            session_id=thread.get("sessionId"),
            endpoint=runtime.socket_path,
            cli_version=runtime.cli_version,
            status="ready",
            recovery_note=f"Forked from {current.thread_id}",
        )
        self.context_service.record_activity(case, {
            "type": "thread.forked",
            "origin": "workbench",
            "thread_id": thread_id,
            "parent_thread_id": current.thread_id,
        })
        return session


_BACKEND: CodexAppServerBackend | None = None


def get_codex_bridge() -> CodexAppServerBackend:
    global _BACKEND
    registry = get_agent_registry()
    if _BACKEND is None or _BACKEND.registry.db_path != registry.db_path:
        _BACKEND = CodexAppServerBackend(registry=registry)
    return _BACKEND


def open_terminal_session(case: Path, *, as_json: bool = False) -> int:
    bridge = get_codex_bridge()
    session, recovered = bridge.ensure_terminal_session(case)
    if not session.thread_id or not session.endpoint:
        raise CodexThreadUnavailable(
            "Codex thread or App Server endpoint is unavailable"
        )
    owner = f"terminal:{os.getpid()}:{uuid.uuid4()}"
    waiting = False
    while True:
        try:
            bridge.registry.acquire_turn(
                thread_id=session.thread_id,
                owner=owner,
                client="terminal",
                status="running",
                ttl_seconds=90,
            )
            break
        except RuntimeError:
            if not waiting:
                print(
                    "The shared Codex thread is busy. Waiting for ownership; "
                    "press Ctrl-C to cancel.",
                    file=sys.stderr,
                )
                waiting = True
            try:
                time.sleep(2)
            except KeyboardInterrupt:
                return 130
    if as_json:
        print(json.dumps({
            "schema_version": "prepfoam.agent-open/1.0",
            "case_path": str(case),
            "thread_id": session.thread_id,
            "endpoint": session.endpoint,
            "recovered": recovered,
            "status": "launching",
        }, indent=2))
    env = os.environ.copy()
    env["PREPFOAM_TURN_OWNER"] = owner
    env["PREPFOAM_AGENT_STATE_DIR"] = str(agent_state_root())
    command = [
        "codex",
        "resume",
        "--remote",
        f"unix://{session.endpoint}",
        "-C",
        str(case),
        "--no-alt-screen",
        session.thread_id,
    ]
    process: subprocess.Popen | None = None
    stop_heartbeat = threading.Event()

    def heartbeat() -> None:
        while not stop_heartbeat.wait(20):
            try:
                bridge.registry.heartbeat_turn(
                    session.thread_id,
                    owner,
                    status="running",
                    ttl_seconds=90,
                )
            except RuntimeError:
                break

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    bridge.context_service.record_activity(case, {
        "type": "terminal.session.started",
        "origin": "terminal",
        "thread_id": session.thread_id,
        "status": "running",
    })
    bridge.context_service.record_provenance(case, {
        "type": "terminal.session.started",
        "origin": "terminal",
        "thread_id": session.thread_id,
    })
    try:
        process = subprocess.Popen(command, env=env)
        bridge.registry.heartbeat_turn(
            session.thread_id,
            owner,
            status="running",
            process_id=process.pid,
            ttl_seconds=90,
        )
        return_code = process.wait()
        return return_code
    finally:
        stop_heartbeat.set()
        thread.join(timeout=1)
        bridge.registry.release_turn(
            session.thread_id,
            owner,
            final_status=(
                "idle" if process is not None and process.returncode == 0 else "failed"
            ),
        )
        final_status = (
            "idle" if process is not None and process.returncode == 0 else "failed"
        )
        bridge.context_service.record_activity(case, {
            "type": "terminal.session.ended",
            "origin": "terminal",
            "thread_id": session.thread_id,
            "status": final_status,
            "exit_code": process.returncode if process is not None else None,
        })
        bridge.context_service.record_provenance(case, {
            "type": "terminal.session.ended",
            "origin": "terminal",
            "thread_id": session.thread_id,
            "status": final_status,
        })
