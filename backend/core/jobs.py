"""Persistent registry for background OpenFOAM and mesh jobs."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Literal

Status = Literal["running", "done", "failed", "not_found"]


@dataclass
class JobRecord:
    id: str
    status: Status
    log_path: str
    case_path: str
    started_at: float
    finished_at: float | None = None
    return_code: int | None = None
    error: str | None = None
    extra: dict = field(default_factory=dict)
    owner_pid: int | None = None
    process_pid: int | None = None
    process_command: str | None = None
    process_cwd: str | None = None
    mpi_ranks: int | None = None
    recovered_at: float | None = None
    native_execution: dict | None = None
    managed_admission: dict | None = None


@dataclass(frozen=True)
class _ProcessInfo:
    pid: int
    start_ticks: int
    state: str
    cwd: str
    command: str


class JobRegistry:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._initialise()

    def new(self, case_path: str, log_path: str, **extra) -> JobRecord:
        now = time()
        owner = _process_info(os.getpid())
        record = JobRecord(
            id=uuid.uuid4().hex[:12],
            status="running",
            log_path=str(Path(log_path).resolve()),
            case_path=str(Path(case_path).resolve()),
            started_at=now,
            extra=extra,
            owner_pid=os.getpid(),
        )
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO jobs (
                    id, status, log_path, case_path, started_at, extra_json,
                    owner_pid, owner_start_ticks, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.status,
                    record.log_path,
                    record.case_path,
                    record.started_at,
                    json.dumps(extra, default=str, separators=(",", ":")),
                    record.owner_pid,
                    owner.start_ticks if owner else None,
                    now,
                ),
            )
        return record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            row = self._fetch(job_id)
            if row is None:
                return None
            if json.loads(row["extra_json"]).get("managed_admission") is True:
                pass  # Managed GET is a persisted projection; no process observation or reconciliation.
            elif json.loads(row["extra_json"]).get("kind") == "native-startup":
                from core.native_supervision import observe
                observe(self, row)
                row = self._fetch(job_id)
            elif row["status"] == "running":
                self._reconcile(row)
                row = self._fetch(job_id)
            elif _recoverable_serial_completion(row):
                self.finish(row["id"], 0)
                row = self._fetch(job_id)
            return self._record(row) if row is not None else None

    def finish(self, job_id: str, return_code: int, error: str | None = None) -> None:
        from core.native_supervision import read
        row=self._fetch(job_id)
        if row and json.loads(row["extra_json"]).get("managed_admission") is True:
            raise ValueError("Managed admission requires outside held-FD finalization")
        from core.managed_native import read as managed_read
        if managed_read(self,job_id) is not None:raise ValueError("Managed admission requires outside held-FD finalization")
        if read(self, job_id) is not None:
            raise ValueError("Native execution requires a verified terminal receipt")
        now = time()
        status = "done" if return_code == 0 and error is None else "failed"
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = ?, return_code = ?, finished_at = ?, error = ?,
                    process_pid = NULL, process_start_ticks = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (status, return_code, now, error, now, job_id),
            )

    def update_extra(self, job_id: str, **updates) -> JobRecord:
        now = time()
        from core.managed_native import read as managed_read
        if managed_read(self,job_id) is not None and set(updates)&{"managed_admission","kind","plan","input_revision","operation_id"}:
            raise ValueError("Managed allocation ownership/review fields are immutable")
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT extra_json FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            try:
                extra = json.loads(row["extra_json"])
            except (TypeError, json.JSONDecodeError):
                extra = {}
            extra.update(updates)
            connection.execute(
                "UPDATE jobs SET extra_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(extra, default=str, separators=(",", ":")), now, job_id),
            )
        record = self.get(job_id)
        if record is None:
            raise KeyError(job_id)
        return record

    def all_jobs(self) -> list[JobRecord]:
        with self._lock:
            with self._connect() as connection:
                job_ids = [
                    row["id"]
                    for row in connection.execute(
                        "SELECT id FROM jobs ORDER BY started_at"
                    ).fetchall()
                ]
            return [record for job_id in job_ids if (record := self.get(job_id))]

    def latest_for_case(
        self,
        case_path: str | Path,
        *,
        kinds: set[str] | None = None,
        result_key: str | None = None,
    ) -> JobRecord | None:
        resolved = str(Path(case_path).resolve())
        with self._lock, self._connect() as connection:
            job_ids = [
                row["id"]
                for row in connection.execute(
                    "SELECT id FROM jobs WHERE case_path = ? ORDER BY started_at DESC",
                    (resolved,),
                ).fetchall()
            ]
        for job_id in job_ids:
            record = self.get(job_id)
            if record is None:
                continue
            kind = str(record.extra.get("kind") or "solver")
            if (kinds is None or kind in kinds) and (not result_key or (record.extra.get('result') or {}).get(result_key)):
                return record
        return None

    def attach_process(
        self,
        job_id: str,
        pid: int,
        *,
        cwd: str | Path | None = None,
        command: str | None = None,
        mpi_ranks: int | None = None,
        recovered: bool = False,
    ) -> JobRecord:
        info = _process_info(pid)
        if info is None or info.state == "?":
            raise ProcessLookupError(pid)
        now = time()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE jobs
                SET process_pid = ?, process_start_ticks = ?, process_cwd = ?,
                    process_command = ?, mpi_ranks = ?, recovered_at = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (
                    pid,
                    info.start_ticks,
                    str(Path(cwd).resolve()) if cwd else info.cwd,
                    command or info.command,
                    mpi_ranks if mpi_ranks is not None else _mpi_ranks(command or info.command),
                    now if recovered else None,
                    now,
                    job_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(job_id)
        record = self.get(job_id)
        if record is None:
            raise KeyError(job_id)
        return record

    def _initialise(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            from core.managed_native import initialise
            initialise(connection)
            connection.execute("CREATE TABLE IF NOT EXISTS native_executions (job_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL)")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    log_path TEXT NOT NULL,
                    case_path TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    return_code INTEGER,
                    error TEXT,
                    extra_json TEXT NOT NULL DEFAULT '{}',
                    owner_pid INTEGER,
                    owner_start_ticks INTEGER,
                    process_pid INTEGER,
                    process_start_ticks INTEGER,
                    process_cwd TEXT,
                    process_command TEXT,
                    mpi_ranks INTEGER,
                    recovered_at REAL,
                    updated_at REAL NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs(status, started_at)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _fetch(self, job_id: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()

    def _record(self, row: sqlite3.Row) -> JobRecord:
        from core.native_supervision import read as native_read
        from core.managed_native import read as managed_read
        try:
            extra = json.loads(row["extra_json"])
        except (TypeError, json.JSONDecodeError):
            extra = {}
        return JobRecord(
            id=row["id"],
            status=row["status"],
            log_path=row["log_path"],
            case_path=row["case_path"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            return_code=row["return_code"],
            error=row["error"],
            extra=extra,
            owner_pid=row["owner_pid"],
            process_pid=row["process_pid"],
            process_command=row["process_command"],
            process_cwd=row["process_cwd"],
            mpi_ranks=row["mpi_ranks"],
            recovered_at=row["recovered_at"],
            native_execution=native_read(self, row['id']),
            managed_admission=managed_read(self,row['id']),
        )

    def _reconcile(self, row: sqlite3.Row) -> None:
        process_pid = row["process_pid"]
        if process_pid is not None:
            process = _process_info(process_pid)
            if process and process.state == "?":
                return
            if (
                process is not None
                and process.state != "Z"
                and process.start_ticks == row["process_start_ticks"]
                and _same_path(process.cwd, row["process_cwd"] or row["case_path"])
            ):
                if row["owner_pid"] != os.getpid() and row["recovered_at"] is None:
                    self._mark_recovered(row["id"])
                return

        owner = _process_info(row["owner_pid"]) if row["owner_pid"] else None
        owner_alive = bool(
            owner
            and owner.state != "Z"
            and owner.start_ticks == row["owner_start_ticks"]
        )
        if owner_alive or (owner and owner.state == "?"):
            return

        if json.loads(row["extra_json"]).get("kind") == "channel-verification":
            # Never infer success from a completed intermediate OpenFOAM log.
            self.finish(row["id"], -1, "Channel supervisor exited without a completion receipt")
            return

        candidate = _find_case_process(
            Path(row["case_path"]),
            application=_application(row),
        )
        if candidate is not None:
            try:
                self.attach_process(
                    row["id"],
                    candidate.pid,
                    cwd=candidate.cwd,
                    command=candidate.command,
                    mpi_ranks=_mpi_ranks(candidate.command) or _configured_ranks(row),
                    recovered=row["owner_pid"] != os.getpid(),
                )
                return
            except ProcessLookupError:
                pass

        completion = _log_completion(Path(row["log_path"]))
        if completion == "done":
            self.finish(row["id"], 0)
        elif completion == "failed":
            self.finish(row["id"], -1, "Recovered OpenFOAM process failed; inspect the job log")
        elif completion == "postprocess_pending":
            if (_configured_ranks(row) or 1) <= 1:
                self.finish(row["id"], 0)
            else:
                self.finish(
                    row["id"],
                    -1,
                    "OpenFOAM solver exited after the API worker restarted, but the "
                    "Python pipeline did not complete reconstruction/post-processing; "
                    "use the parallel-results recovery action before loading Results",
                )
        else:
            self.finish(
                row["id"],
                -1,
                "API restarted, but no matching OpenFOAM process could be re-attached",
            )

    def _mark_recovered(self, job_id: str) -> None:
        now = time()
        with self._connect() as connection:
            connection.execute(
                "UPDATE jobs SET recovered_at = ?, updated_at = ? WHERE id = ?",
                (now, now, job_id),
            )


def _default_db_path() -> Path:
    configured = os.getenv("PREPFOAM_JOB_DB")
    if configured:
        return Path(configured).expanduser().resolve()
    cases = os.getenv("PREPFOAM_CASES_ROOT")
    root = Path(cases).expanduser().resolve() if cases else Path(__file__).resolve().parents[2] / "data" / "cases"
    return root / ".prepfoam" / "jobs.sqlite3"


def _process_info(pid: int) -> _ProcessInfo | None:
    if sys.platform == "darwin":
        import psutil
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                if process.status() == psutil.STATUS_ZOMBIE:
                    return None
                return _ProcessInfo(pid, round(process.create_time() * 1_000_000),
                                    "R", process.cwd(), " ".join(process.cmdline()))
        except (psutil.NoSuchProcess, ValueError):
            return None
        except psutil.AccessDenied:
            # Unknown cannot establish ownership, but also cannot prove exit.
            return _ProcessInfo(pid, -1, "?", "", "")
    proc_dir = Path("/proc") / str(pid)
    try:
        stat = (proc_dir / "stat").read_text()
        closing_parenthesis = stat.rfind(")")
        fields = stat[closing_parenthesis + 2 :].split()
        command = (proc_dir / "cmdline").read_bytes().replace(b"\0", b" ").decode(
            errors="replace"
        ).strip()
        return _ProcessInfo(
            pid=pid,
            state=fields[0],
            start_ticks=int(fields[19]),
            cwd=str((proc_dir / "cwd").resolve()),
            command=command,
        )
    except (FileNotFoundError, PermissionError, ProcessLookupError, ValueError, OSError):
        return None


def _find_case_process(case_path: Path, application: str | None) -> _ProcessInfo | None:
    case = case_path.resolve()
    candidates: list[tuple[int, _ProcessInfo]] = []
    if sys.platform == "darwin":
        import psutil
        pids = psutil.pids()
    else:
        pids = (int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit())
    for pid in pids:
        if pid == os.getpid():
            continue
        info = _process_info(pid)
        if info is None or info.state in ("Z", "?") or not _same_path(info.cwd, str(case)):
            continue
        command = info.command
        solver_match = bool(
            application
            and re.search(
                rf"(?:^|[ /]){re.escape(application)}(?: |$)",
                command,
            )
        )
        openfoam_match = any(
            marker in command
            for marker in (
                "mpirun",
                "mpiexec",
                "Foam",
                "foam",
                "snappyHexMesh",
                "decomposePar",
            )
        )
        if not (solver_match or openfoam_match):
            continue
        score = 0
        if command.startswith("bash -c "):
            score += 40
        if "mpirun" in command or "mpiexec" in command:
            score += 30
        if solver_match:
            score += 20
        candidates.append((score, info))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1].pid))
    return candidates[0][1]


def _same_path(left: str, right: str) -> bool:
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return False


def _application(row: sqlite3.Row) -> str | None:
    try:
        return json.loads(row["extra_json"]).get("application")
    except (TypeError, json.JSONDecodeError):
        return None


def _configured_ranks(row: sqlite3.Row) -> int | None:
    try:
        extra = json.loads(row["extra_json"])
    except (TypeError, json.JSONDecodeError):
        return None
    value = extra.get("n_procs", extra.get("nproc"))
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _recoverable_serial_completion(row: sqlite3.Row) -> bool:
    return bool(
        row["status"] == "failed"
        and (_configured_ranks(row) or 1) <= 1
        and "did not complete reconstruction/post-processing" in str(row["error"] or "")
        and _log_completion(Path(row["log_path"])) == "postprocess_pending"
    )


def _mpi_ranks(command: str) -> int | None:
    match = re.search(r"(?:^|\s)-(?:np|n)\s+(\d+)(?:\s|$)", command)
    return int(match.group(1)) if match else None


def _log_completion(
    log_path: Path,
) -> Literal["done", "failed", "postprocess_pending", "unknown"]:
    try:
        tail = log_path.read_text(errors="replace")[-16_000:]
    except OSError:
        return "unknown"
    lowered = tail.lower()
    failure_markers = (
        "foam fatal",
        "floating point exception",
        "mpi_abort",
        "[error]",
    )
    if any(marker in lowered for marker in failure_markers):
        return "failed"
    if "[ready]" in tail:
        return "done"
    if "Finalising parallel run" in tail or tail.rstrip().endswith("End"):
        return "postprocess_pending"
    return "unknown"


_REGISTRY = JobRegistry(_default_db_path())
_CURRENT_JOB = threading.local()


def new(case_path: str, log_path: str, **extra) -> JobRecord:
    return _REGISTRY.new(case_path, log_path, **extra)


def get(job_id: str) -> JobRecord | None:
    return _REGISTRY.get(job_id)


def finish(job_id: str, return_code: int, error: str | None = None) -> None:
    _REGISTRY.finish(job_id, return_code, error)


def update_extra(job_id: str, **updates) -> JobRecord:
    return _REGISTRY.update_extra(job_id, **updates)


def history_available() -> bool:
    # A probe must never create a new empty registry or reconcile a running job.
    from contextlib import closing
    try:
        uri = _REGISTRY.db_path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.execute('SELECT id, status FROM jobs LIMIT 1').fetchone()
        return True
    except (OSError, sqlite3.Error):
        return False


def all_jobs() -> list[JobRecord]:
    return _REGISTRY.all_jobs()


def latest_for_case(
    case_path: str | Path,
    *,
    kinds: set[str] | None = None,
    result_key: str | None = None,
) -> JobRecord | None:
    return _REGISTRY.latest_for_case(case_path, kinds=kinds, result_key=result_key)


def attach_process(
    job_id: str,
    pid: int,
    *,
    cwd: str | Path | None = None,
    command: str | None = None,
    mpi_ranks: int | None = None,
    recovered: bool = False,
) -> JobRecord:
    return _REGISTRY.attach_process(
        job_id,
        pid,
        cwd=cwd,
        command=command,
        mpi_ranks=mpi_ranks,
        recovered=recovered,
    )


def bind_current(job_id: str) -> None:
    _CURRENT_JOB.id = job_id


def unbind_current() -> None:
    if hasattr(_CURRENT_JOB, "id"):
        del _CURRENT_JOB.id


def attach_current_process(
    pid: int,
    *,
    cwd: str | Path | None = None,
    command: str | None = None,
    mpi_ranks: int | None = None,
) -> JobRecord | None:
    job_id = getattr(_CURRENT_JOB, "id", None)
    if job_id is None:
        return None
    return attach_process(
        job_id,
        pid,
        cwd=cwd,
        command=command,
        mpi_ranks=mpi_ranks,
    )
