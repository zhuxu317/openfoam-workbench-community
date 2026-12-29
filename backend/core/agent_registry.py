from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import time
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def agent_state_root() -> Path:
    override = os.environ.get("PREPFOAM_AGENT_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return (base / "prepfoam").resolve()


def canonical_binding(path: str | Path) -> tuple[str, str]:
    canonical = str(Path(path).expanduser().resolve())
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, digest


@dataclass(frozen=True)
class CaseBinding:
    case_id: str
    canonical_path: str
    path_fingerprint: str
    disposition: str


@dataclass(frozen=True)
class AgentSession:
    case_id: str
    path_fingerprint: str
    thread_id: str | None
    session_id: str | None
    endpoint: str | None
    cli_version: str | None
    status: str
    created_at: str
    last_used_at: str
    recovery_note: str | None


@dataclass(frozen=True)
class TurnLease:
    thread_id: str
    owner: str
    client: str
    turn_id: str | None
    status: str
    heartbeat_at: float
    expires_at: float
    process_id: int | None = None


class AgentRegistry:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else agent_state_root() / "case-bridge.sqlite3"
        self.db_path = self.db_path.expanduser().resolve()
        self._lock = threading.RLock()
        self._initialise()

    def bind_case(self, case_id: str, case_path: str | Path) -> CaseBinding:
        canonical, fingerprint = canonical_binding(case_path)
        now = utc_now()
        with self._lock, self._connect() as connection:
            same_path = connection.execute(
                "SELECT case_id FROM case_bindings WHERE path_fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            if same_path and same_path["case_id"] != case_id:
                case_id = same_path["case_id"]
                disposition = "existing-path"
            else:
                rows = connection.execute(
                    "SELECT canonical_path, path_fingerprint FROM case_bindings WHERE case_id = ?",
                    (case_id,),
                ).fetchall()
                live_other = [
                    row for row in rows
                    if row["path_fingerprint"] != fingerprint
                    and Path(row["canonical_path"]).exists()
                ]
                if live_other:
                    case_id = str(uuid.uuid4())
                    disposition = "copied-case-reidentified"
                elif rows and all(row["path_fingerprint"] != fingerprint for row in rows):
                    disposition = "moved-case-rebound"
                else:
                    disposition = "bound"
            connection.execute(
                """
                INSERT INTO case_bindings (
                    case_id, canonical_path, path_fingerprint, created_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(path_fingerprint) DO UPDATE SET
                    case_id = excluded.case_id,
                    canonical_path = excluded.canonical_path,
                    last_seen_at = excluded.last_seen_at
                """,
                (case_id, canonical, fingerprint, now, now),
            )
        return CaseBinding(case_id, canonical, fingerprint, disposition)

    def session_for(self, case_id: str, path_fingerprint: str) -> AgentSession | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE case_id = ? AND path_fingerprint = ?",
                (case_id, path_fingerprint),
            ).fetchone()
        return self._session(row) if row else None

    def save_session(
        self,
        *,
        case_id: str,
        path_fingerprint: str,
        thread_id: str | None,
        session_id: str | None = None,
        endpoint: str | None = None,
        cli_version: str | None = None,
        status: str = "ready",
        recovery_note: str | None = None,
    ) -> AgentSession:
        now = utc_now()
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions (
                    case_id, path_fingerprint, thread_id, session_id, endpoint,
                    cli_version, status, created_at, last_used_at, recovery_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id, path_fingerprint) DO UPDATE SET
                    thread_id = excluded.thread_id,
                    session_id = excluded.session_id,
                    endpoint = excluded.endpoint,
                    cli_version = excluded.cli_version,
                    status = excluded.status,
                    last_used_at = excluded.last_used_at,
                    recovery_note = excluded.recovery_note
                """,
                (
                    case_id, path_fingerprint, thread_id, session_id, endpoint,
                    cli_version, status, now, now, recovery_note,
                ),
            )
        session = self.session_for(case_id, path_fingerprint)
        if session is None:
            raise RuntimeError("failed to persist Codex session")
        return session

    def mark_session(self, case_id: str, path_fingerprint: str, status: str, note: str | None = None) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """UPDATE sessions SET status = ?, recovery_note = ?, last_used_at = ?
                   WHERE case_id = ? AND path_fingerprint = ?""",
                (status, note, utc_now(), case_id, path_fingerprint),
            )

    def clear_session(
        self, case_id: str, path_fingerprint: str, *, note: str
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """UPDATE sessions
                   SET thread_id = NULL, session_id = NULL, status = 'reset',
                       recovery_note = ?, last_used_at = ?
                   WHERE case_id = ? AND path_fingerprint = ?""",
                (note, utc_now(), case_id, path_fingerprint),
            )

    def acquire_turn(
        self,
        *,
        thread_id: str,
        owner: str,
        client: str,
        turn_id: str | None = None,
        status: str = "running",
        ttl_seconds: float = 90.0,
        force: bool = False,
        process_id: int | None = None,
    ) -> TurnLease:
        now = time()
        expires = now + ttl_seconds
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM turn_leases WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            if row and row["expires_at"] > now and row["owner"] != owner and not force:
                raise RuntimeError(
                    f"Codex thread is busy in {row['client']} "
                    f"(owner={row['owner']}, status={row['status']})"
                )
            connection.execute(
                """
                INSERT INTO turn_leases (
                    thread_id, owner, client, turn_id, status, heartbeat_at,
                    expires_at, process_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    owner = excluded.owner,
                    client = excluded.client,
                    turn_id = excluded.turn_id,
                    status = excluded.status,
                    heartbeat_at = excluded.heartbeat_at,
                    expires_at = excluded.expires_at,
                    process_id = excluded.process_id
                """,
                (
                    thread_id, owner, client, turn_id, status, now, expires,
                    process_id,
                ),
            )
        return TurnLease(
            thread_id, owner, client, turn_id, status, now, expires, process_id
        )

    def heartbeat_turn(
        self,
        thread_id: str,
        owner: str,
        *,
        status: str | None = None,
        turn_id: str | None = None,
        ttl_seconds: float = 90.0,
        process_id: int | None = None,
    ) -> TurnLease:
        now = time()
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM turn_leases WHERE thread_id = ? AND owner = ?",
                (thread_id, owner),
            ).fetchone()
            if not row:
                raise RuntimeError("turn ownership was lost")
            next_status = status or row["status"]
            next_turn = turn_id if turn_id is not None else row["turn_id"]
            next_process = (
                process_id if process_id is not None else row["process_id"]
            )
            expires = now + ttl_seconds
            connection.execute(
                """UPDATE turn_leases
                   SET status = ?, turn_id = ?, heartbeat_at = ?, expires_at = ?,
                       process_id = ?
                   WHERE thread_id = ? AND owner = ?""",
                (
                    next_status, next_turn, now, expires, next_process,
                    thread_id, owner,
                ),
            )
        return TurnLease(
            thread_id, owner, row["client"], next_turn, next_status, now,
            expires, next_process,
        )

    def release_turn(self, thread_id: str, owner: str, *, final_status: str = "idle") -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT client FROM turn_leases WHERE thread_id = ? AND owner = ?",
                (thread_id, owner),
            ).fetchone()
            deleted = connection.execute(
                "DELETE FROM turn_leases WHERE thread_id = ? AND owner = ?",
                (thread_id, owner),
            ).rowcount
            if row:
                connection.execute(
                    "INSERT INTO lease_history(thread_id, owner, client, status, finished_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (thread_id, owner, row["client"], final_status, utc_now()),
                )
        return bool(deleted)

    def active_turn(self, thread_id: str) -> TurnLease | None:
        now = time()
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM turn_leases WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            if row and row["expires_at"] <= now:
                connection.execute("DELETE FROM turn_leases WHERE thread_id = ?", (thread_id,))
                row = None
        return TurnLease(**dict(row)) if row else None

    def describe(self, case_id: str, path_fingerprint: str) -> dict[str, Any]:
        session = self.session_for(case_id, path_fingerprint)
        lease = self.active_turn(session.thread_id) if session and session.thread_id else None
        return {
            "session": session.__dict__ if session else None,
            "turn": lease.__dict__ if lease else None,
        }

    def _initialise(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.db_path.parent.chmod(0o700)
        except OSError:
            pass
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS case_bindings (
                    case_id TEXT NOT NULL,
                    canonical_path TEXT NOT NULL,
                    path_fingerprint TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS case_bindings_case_idx ON case_bindings(case_id);
                CREATE TABLE IF NOT EXISTS sessions (
                    case_id TEXT NOT NULL,
                    path_fingerprint TEXT NOT NULL,
                    thread_id TEXT,
                    session_id TEXT,
                    endpoint TEXT,
                    cli_version TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL,
                    recovery_note TEXT,
                    PRIMARY KEY(case_id, path_fingerprint)
                );
                CREATE TABLE IF NOT EXISTS turn_leases (
                    thread_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    client TEXT NOT NULL,
                    turn_id TEXT,
                    status TEXT NOT NULL,
                    heartbeat_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    process_id INTEGER
                );
                CREATE TABLE IF NOT EXISTS lease_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    client TEXT NOT NULL,
                    status TEXT NOT NULL,
                    finished_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(turn_leases)")
            }
            if "process_id" not in columns:
                connection.execute(
                    "ALTER TABLE turn_leases ADD COLUMN process_id INTEGER"
                )
        try:
            self.db_path.chmod(0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=15)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _session(row: sqlite3.Row) -> AgentSession:
        return AgentSession(**dict(row))


_REGISTRY: AgentRegistry | None = None
_REGISTRY_LOCK = threading.Lock()


def get_agent_registry() -> AgentRegistry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        expected = (agent_state_root() / "case-bridge.sqlite3").resolve()
        if _REGISTRY is None or _REGISTRY.db_path != expected:
            _REGISTRY = AgentRegistry(expected)
        return _REGISTRY
