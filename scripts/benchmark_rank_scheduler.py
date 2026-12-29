#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import json
import math
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_ROOT = PROJECT_ROOT / "benchmark_runs" / ".rank-scheduler"
sys.path.insert(0, str(PROJECT_ROOT))
from scripts.compute_pool_policy import HostPolicy, PoolIdentityError, pool_identity
from scripts import owned_unit


class OwnedFinalizeCommitError(RuntimeError):
    def __init__(self, observation):
        super().__init__('Owned completion commit uncertain; original handles retained')
        self.commit_observation = observation


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def physical_core_count() -> int:
    override = os.environ.get("PREPFOAM_PHYSICAL_CORES")
    if override:
        return max(1, int(override))
    output = subprocess.check_output(
        ["lscpu", "-p=CORE,SOCKET"], text=True, stderr=subprocess.DEVNULL
    )
    cores = {
        tuple(line.split(",")[:2])
        for line in output.splitlines()
        if line and not line.startswith("#")
    }
    return len(cores) or (os.cpu_count() or 1)


def rank_limit() -> int:
    configured = int(os.environ.get("PREPFOAM_RANK_LIMIT", "64"))
    return min(64, physical_core_count(), max(1, configured))


def state_root() -> Path:
    return Path(os.environ.get("PREPFOAM_RANK_STATE", DEFAULT_STATE_ROOT)).resolve()


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        stat = Path("/proc/{}/stat".format(pid))
        if stat.is_file() and stat.read_text().split()[2] == "Z":
            return False
        return True
    except (ProcessLookupError, PermissionError):
        return False


ACTIVE_REQUESTS = {"queued", "running", "terminating", "monitor_ended"}


def process_identity(pid):
    try:
        fields = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(") ", 1)[1].split()
        return {"pid": int(pid), "state": fields[0], "pgid": int(fields[2]),
                "session_id": int(fields[3]), "start_ticks": int(fields[19])}
    except (FileNotFoundError, ProcessLookupError):
        return None


def process_start_ticks(pid):
    try:
        identity = process_identity(pid)
        return identity["start_ticks"] if identity else None
    except (OSError, ValueError, IndexError, TypeError):
        return None


def request_owner_alive(request):
    token = request.get("owner_start_ticks")
    return process_alive(int(request["owner_pid"])) and (token is None or token == process_start_ticks(request["owner_pid"]))


def process_group_observation(guard):
    """A stable leader or previously seen member anchors group identity; never signal an unanchored group."""
    unknown = {"state": "unknown", "reason": "process_group_identity_unconfirmed", "safe_to_signal": False}
    if not guard or guard.get("start_ticks") is None:
        return unknown
    try:
        leader = process_identity(guard["pid"])
        if leader and any(leader[key] != guard[key] for key in ("start_ticks", "pgid", "session_id")):
            return unknown
        members = []
        for path in Path("/proc").iterdir():
            if not path.name.isdigit(): continue
            identity = process_identity(int(path.name))
            if identity and identity["pgid"] == guard["pgid"] and identity["session_id"] == guard["session_id"] and identity["state"] != "Z":
                members.append(identity)
        anchored = bool(leader) or any(
            member["pid"] == anchor["pid"] and member["start_ticks"] == anchor["start_ticks"]
            for member in members for anchor in guard.get("anchors", [])
        )
        if members and not anchored: return unknown
        return {"state": "live" if members else "gone", "reason": "group_members_observed" if members else "no_live_group_members",
                "safe_to_signal": bool(leader), "members": members}
    except (OSError, ValueError, IndexError, TypeError, KeyError):
        return unknown


class UnsupportedProcessGroup(RuntimeError):
    pass


def new_process_guard(pid, kind):
    identity = process_identity(pid)
    if not identity: raise RuntimeError("Cannot identify process group leader")
    if kind == "adopted_group" and identity["pgid"] == os.getpgrp():
        raise UnsupportedProcessGroup("Unsupported adoption of the monitor's process group; use an isolated external process group")
    return {"kind": kind, **{key: identity[key] for key in ("pid", "start_ticks", "pgid", "session_id")},
            "anchors": [identity], "recorded_at": now()}


def read_state(path: Path) -> dict:
    if not path.is_file():
        if path.exists(): raise PoolIdentityError("Existing state is not a regular file; refusing to reset")
        return {"schema_version": 1, "leases": [], "events": []}
    try:
        state = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError) as error:
        raise PoolIdentityError(f"Cannot read existing pool state; refusing to reset: {error}") from error
    if (not isinstance(state, dict) or type(state.get("schema_version")) is not int
            or state["schema_version"] not in (1, 2)
            or not isinstance(state.get("leases"), list) or not isinstance(state.get("events"), list)
            or (state["schema_version"] == 2 and "requests" not in state)
            or not isinstance(state.get("requests", []), list)):
        raise PoolIdentityError("Existing pool state schema/leases/events/requests are invalid; refusing to reset")
    state.setdefault("requests", [])
    return state


def sync_state_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def guard_observation(guard, state):
    if isinstance(guard, dict) and guard.get("kind") == "owned_unit":
        if not owned_unit.binding_matches(guard.get("binding"), state, state_root(), Path(__file__)):
            return owned_unit.unknown("managed_pool_binding_mismatch")
        return owned_unit.observe(guard)
    if not isinstance(guard, dict) or guard.get("kind") not in (None, "owned_group", "adopted_group"):
        return owned_unit.unknown("unsupported_or_broken_guard")
    return process_group_observation(guard)


def atomic_write_json(path: Path, payload: dict, durable=False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    with temporary.open("w") as output:
        output.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if durable: output.flush(); os.fsync(output.fileno())
    temporary.replace(path)
    if durable: sync_state_directory(path.parent)


@contextmanager
def locked_state(durable=False, _commit_failed=None) -> Iterator[tuple[Path, dict]]:
    root = state_root()
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / "state.lock"
    state_path = root / "state.json"
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        existing = state_path.exists()
        state = read_state(state_path)
        capacity = rank_limit()
        identity = pool_identity(state, root, capacity, uuid.uuid4().hex, existing=existing)
        state.setdefault("requests", [])
        durable = durable or any(isinstance(row.get("process_guard"), dict) and row["process_guard"].get("kind") == "owned_unit" for row in state["leases"])
        expired = []
        requests = {request["request_id"]: request for request in state["requests"]}
        for lease in state["leases"]:
            guard = lease.get("process_guard")
            managed_request = requests.get(lease["lease_id"], {})
            if lease.get("held_release_required") is True or managed_request.get("held_release_required") is True:
                if not request_owner_alive(lease):
                    managed_request.update(state="monitor_ended", finished_at=None,
                        reason="managed_owner_lost_completion_unknown", process_state="unknown")
                continue
            if "process_guard" in lease:
                observed = guard_observation(guard, state)
                lease["process_observation"] = {"at": now(), **observed}
                if observed["state"] == "live" and "members" in observed: guard["anchors"] = observed["members"]
                owner_live = request_owner_alive(lease)
                release_requested = lease.get("release_requested") or (isinstance(guard, dict) and guard.get("release_requested"))
                is_unit = isinstance(guard, dict) and guard.get("kind") == "owned_unit"
                if not owner_live or (release_requested and not is_unit):
                    if observed["state"] == "gone":
                        expired.append(lease)
                        if lease["lease_id"] in requests:
                            if isinstance(guard, dict) and guard.get("kind") == "owned_unit":
                                requests[lease["lease_id"]].update(owned_unit.terminal(guard, requests[lease["lease_id"]], observed))
                            else:
                                requests[lease["lease_id"]].update(state="released", finished_at=now(),
                                    reason="guarded_group_exit_observed", process_state="gone",
                                    terminal_receipt={"kind": "group_exit_observation", "observed_at": now(), "exit_code": None})
                    elif lease["lease_id"] in requests:
                        requests[lease["lease_id"]].update(state="monitor_ended", finished_at=None,
                            reason="reservation_retained_until_group_exit", process_state=observed["state"])
            elif not process_alive(int(lease["owner_pid"])):
                expired.append(lease)
        if expired:
            expired_ids = {lease["lease_id"] for lease in expired}
            state["leases"] = [lease for lease in state["leases"] if lease["lease_id"] not in expired_ids]
            state["events"].extend({
                "at": now(), "event": "expired", "lease_id": lease["lease_id"],
                "ranks": lease["ranks"], "owner_pid": lease["owner_pid"],
            } for lease in expired)
        retained = {lease["lease_id"] for lease in state["leases"] if "process_guard" in lease}
        for request in state["requests"]:
            if request.get("state") in ACTIVE_REQUESTS and request["request_id"] not in retained and not request_owner_alive(request):
                request.update(state="owner_exited", finished_at=now(), reason="Owner exited without a terminal receipt; exit code unknown")
        terminal = [r for r in state["requests"] if r.get("state") not in ACTIVE_REQUESTS]
        live = [r for r in state["requests"] if r.get("state") in ACTIVE_REQUESTS]
        state["requests"] = terminal[-2000:] + live
        state["rank_limit"] = capacity
        state["pool_identity"] = identity
        state["events"] = state["events"][-2000:]
        yield state_path, state
        try:
            atomic_write_json(state_path, state, durable=durable)
        except OSError as error:
            if _commit_failed is not None: _commit_failed(state_path, state, error)
            raise
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def memory_available_bytes() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return 0


def resource_guard(ranks: int, workdir: Path) -> dict:
    available_memory = memory_available_bytes()
    required_memory = max(8 * 1024**3, ranks * 256 * 1024**2)
    disk = shutil.disk_usage(workdir)
    if available_memory < required_memory:
        raise RuntimeError(
            f"insufficient available memory: {available_memory / 1024**3:.1f} GiB; "
            f"guard requires {required_memory / 1024**3:.1f} GiB"
        )
    if disk.free < 20 * 1024**3:
        raise RuntimeError(f"insufficient free disk: {disk.free / 1024**3:.1f} GiB")
    return {
        "required_available_memory_bytes": required_memory,
        "required_free_disk_bytes": 20 * 1024**3,
        "available_memory_bytes": available_memory,
        "free_disk_bytes": disk.free,
        "load_average": list(os.getloadavg()),
    }


def external_mpi_processes() -> list[dict]:
    output = subprocess.check_output(
        ["ps", "-eo", "pid=,ppid=,comm=,args="], text=True
    )
    launchers = {"mpirun", "mpiexec", "orterun", "prterun"}
    rows = []
    for line in output.splitlines():
        fields = line.strip().split(None, 3)
        if len(fields) < 3:
            continue
        pid, ppid, command = int(fields[0]), int(fields[1]), fields[2]
        if command not in launchers or pid == os.getpid():
            continue
        rows.append({
            "pid": pid,
            "ppid": ppid,
            "command": command,
            "args": fields[3] if len(fields) == 4 else command,
        })
    return rows


def external_process_matches_lease(process: dict, lease: dict) -> bool:
    try:
        cwd = Path(f"/proc/{int(process['pid'])}/cwd").resolve()
    except (FileNotFoundError, PermissionError, OSError):
        return False
    ranks = int(lease["ranks"])
    return cwd == Path(lease["workdir"]).resolve() and bool(
        re.search(r"(?:^|\s)-(?:np|n)\s+{}(?:\s|$)".format(ranks), process["args"])
    )


class RankLease:
    def __init__(
        self,
        ranks: int,
        label: str,
        workdir: Path,
        wait_seconds: float = 0,
        adopt_external_pid: int | None = None,
    ):
        self.ranks = int(ranks)
        self.label = label
        self.workdir = workdir.resolve()
        self.wait_seconds = wait_seconds
        self.adopt_external_pid = adopt_external_pid
        self.lease_id = str(uuid.uuid4())
        self.resources: dict = {}
        self.observation: dict = {}

    def observe(self, **values):
        with locked_state() as (_, state):
            request = next((r for r in state["requests"] if r["request_id"] == self.lease_id), None)
            if request is None:
                request = {"request_id": self.lease_id, "owner_pid": os.getpid(), "owner_start_ticks": process_start_ticks(os.getpid()), "label": self.label,
                           "workdir": str(self.workdir), "ranks": self.ranks, "submitted_at": now(),
                           "wait_seconds": self.wait_seconds, **self.observation}
                state["requests"].append(request)
            lease = next((row for row in state["leases"] if row["lease_id"] == self.lease_id), None)
            managed = request.get("managed_allocation") is not None or (lease and isinstance(lease.get("process_guard"), dict) and lease["process_guard"].get("kind") == "owned_unit")
            if request.get("held_release_required") is True:
                raise owned_unit.UnitProtocolError("Strict managed requests use only their fixed lifecycle methods")
            if managed:
                if lease is None or request.get("terminal_receipt") is not None or request.get("finished_at") is not None:
                    raise owned_unit.UnitProtocolError("Managed terminal/allocation identity is immutable after release")
                reserved = {"parent_wait_receipt", "stop_reason", "process_guard", "terminal_receipt", "exit_code",
                    "finished_at", "owned_worker", "managed_allocation", "request_id", "lease_id", "owner_pid",
                    "owner_start_ticks", "ranks", "workdir", "label", "submitted_at", "acquired_at", "wait_seconds",
                    "rank_reservation", "allocation_id", "job_id", "binding", "policy_id", "policy_revision"}
                if values.get("state", "running") not in {"running", "terminating", "monitor_ended"} or reserved.intersection(values):
                    raise owned_unit.UnitProtocolError("Owned-unit lifecycle evidence requires its fixed methods")
                if (request.get("stop_reason") or request.get("state") in {"terminating", "monitor_ended"}) and values.get("state") == "running":
                    raise owned_unit.UnitProtocolError("Late observation cannot revive a stopped/unknown allocation")
            request.update(values)
            self._observed_state = request.get("state")

    def acquire(self) -> "RankLease":
        try:
            return self._acquire()
        except UnsupportedProcessGroup as error:
            self.observe(state="unsupported", finished_at=now(), reason=str(error))
            raise
        except Exception as error:
            if getattr(self, "_observed_state", None) == "queued":
                self.observe(state="resource_unavailable", finished_at=now(), reason=str(error))
            raise

    def _acquire(self) -> "RankLease":
        if self.ranks < 1 or self.ranks > rank_limit():
            self.observe(state="rejected", finished_at=now(), reason="requested_ranks_exceed_limit")
            raise ValueError(f"requested ranks={self.ranks}; global limit={rank_limit()}")
        try:
            self.resources = resource_guard(self.ranks, self.workdir)
        except Exception as error:
            self.observe(state="resource_unavailable", finished_at=now(), reason=str(error))
            raise
        self.observe(state="queued", reason="awaiting_rank_lease", resource_snapshot=self.resources)
        deadline = time.monotonic() + self.wait_seconds
        while True:
            with locked_state() as (_, state):
                used = sum(int(lease["ranks"]) for lease in state["leases"])
                if used + self.ranks <= rank_limit():
                    external = (
                        external_mpi_processes()
                        if used == 0 or self.adopt_external_pid is not None
                        else []
                    )
                    adopted = []
                    if self.adopt_external_pid is not None:
                        adopted = [
                            row for row in external if row["pid"] == self.adopt_external_pid
                        ]
                        if len(adopted) != 1:
                            raise RuntimeError(
                                "requested external MPI adoption pid={} was not found".format(
                                    self.adopt_external_pid
                                )
                            )
                        if not external_process_matches_lease(adopted[0], {
                            "workdir": str(self.workdir), "ranks": self.ranks
                        }):
                            raise RuntimeError(
                                "external MPI adoption does not match workdir/ranks: pid={} args={}".format(
                                    self.adopt_external_pid, adopted[0]["args"]
                                )
                            )
                        external = [
                            row for row in external if row["pid"] != self.adopt_external_pid
                        ]
                        external = [
                            row for row in external
                            if not any(
                                external_process_matches_lease(row, existing)
                                for existing in state["leases"]
                            )
                        ]
                    if external:
                        summary = "; ".join(
                            f"pid={row['pid']} {row['command']}" for row in external
                        )
                        raise RuntimeError(
                            "untracked MPI launcher(s) already active; refusing to claim "
                            f"an auditable global rank total: {summary}"
                        )
                    self.resources["external_mpi_launchers_at_acquire"] = external
                    self.resources["adopted_external_mpi"] = adopted
                    lease = {
                        "lease_id": self.lease_id,
                        "owner_pid": os.getpid(),
                        "owner_start_ticks": process_start_ticks(os.getpid()),
                        "ranks": self.ranks,
                        "label": self.label,
                        "workdir": str(self.workdir),
                        "acquired_at": now(),
                        "omp_num_threads": 1,
                        "resource_snapshot": self.resources,
                        "adopted_external_pid": self.adopt_external_pid,
                    }
                    if self.adopt_external_pid is not None:
                        lease["process_guard"] = new_process_guard(self.adopt_external_pid, "adopted_group")
                    request = next(r for r in state["requests"] if r["request_id"] == self.lease_id)
                    request.update(state="running", acquired_at=now(), lease_id=self.lease_id, reason="rank_lease_acquired")
                    state["leases"].append(lease)
                    state["events"].append({"at": now(), "event": "acquire", **lease})
                    return self
            if time.monotonic() >= deadline:
                self.observe(state="queue_timeout", finished_at=now(), reason="rank_wait_timeout")
                raise TimeoutError(
                    f"rank capacity unavailable for {self.ranks} ranks within {self.wait_seconds:.1f}s"
                )
            time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))

    def _managed_request(self, state, policy, token, *, owner=True):
        binding = owned_unit.binding_for(policy)
        if not owned_unit.binding_matches(binding, state, state_root(), Path(__file__)):
            raise owned_unit.UnitProtocolError("Exact managed pool/source binding unavailable")
        rows = [row for row in state["requests"] if row.get("request_id") == self.lease_id]
        if len(rows) != 1:
            raise owned_unit.UnitProtocolError("Managed request must be unique")
        request = rows[0]
        if (any(type(request.get(key)) is not int or request[key] <= 0 for key in
                    ("owner_pid", "owner_start_ticks", "ranks", "memory_mib"))
                or not owned_unit._binding_valid(request.get("binding"))
                or request.get("admission_token") != token or request.get("held_release_required") is not True
                or request.get("ranks") != self.ranks or request.get("workdir") != str(self.workdir)
                or request.get("label") != self.label or request.get("binding") != binding):
            raise owned_unit.UnitProtocolError("Managed request identity changed")
        if owner and (request.get("owner_pid") != os.getpid()
                or type(request.get("owner_start_ticks")) is not int
                or request["owner_start_ticks"] <= 0
                or request["owner_start_ticks"] != process_start_ticks(os.getpid())):
            raise owned_unit.UnitProtocolError("Managed owner epoch changed")
        fixed = getattr(self, "_managed_fixed", None)
        if owner and fixed is not None and any(json.dumps(request.get(key),sort_keys=True,allow_nan=False) != json.dumps(value,sort_keys=True,allow_nan=False) for key,value in fixed.items()):
            raise owned_unit.UnitProtocolError("Managed fixed request bounds changed")
        return request

    def _managed_lease(self, state, request):
        rows = [row for row in state["leases"] if row.get("lease_id") == self.lease_id]
        if len(rows) != 1 or request.get("lease_id") != self.lease_id:
            raise owned_unit.UnitProtocolError("Managed lease/request pairing is not unique")
        lease = rows[0]
        if (lease.get("held_release_required") is not True or request.get("held_release_required") is not True
                or any(type(lease.get(key)) is not int or lease[key] <= 0
                    or type(request.get(key)) is not int or lease[key] != request[key]
                    for key in ("owner_pid", "owner_start_ticks", "ranks", "memory_mib"))
                or any(type(lease.get(key)) is not str or lease.get(key) != request.get(key)
                    for key in ("workdir", "label"))):
            raise owned_unit.UnitProtocolError("Managed lease ownership/bounds changed")
        guard = lease.get("process_guard");intent = request.get("intent")
        immutable = ("kind", "schema_version", "allocation_id", "job_id", "unit_name", "description", "binding", "ranks", "completion_mode")
        if (not owned_unit._intent_valid(guard) or not owned_unit._intent_valid(intent)
                or any(guard.get(key) != intent.get(key) for key in immutable)
                or guard.get("completion_mode") != "held_parent_wait"
                or (guard["stage"] == "bound" and not owned_unit._full_valid(guard))
                or (guard["stage"] == "intent" and guard != intent)):
            raise owned_unit.UnitProtocolError("Managed immutable guard identity changed")
        return lease

    def submit_owned(self, policy, token, allocation_id, job_id, *, memory_mib, budget, log):
        if (not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token)
                or type(memory_mib) is not int or not 0 < memory_mib <= self.ranks * policy.memory_per_rank_mib):
            raise owned_unit.UnitProtocolError("Invalid fixed managed request")
        if type(policy) is not HostPolicy or not 0 < self.ranks <= policy.rank_limit:
            raise owned_unit.UnitProtocolError("Explicit typed host policy required")
        checked = policy.check_request(ranks=self.ranks, memory_mib=memory_mib,
            **{key:budget[key] for key in ("queue_seconds", "controller_seconds", "bootstrap_seconds", "compute_seconds", "cleanup_seconds")})
        if (type(self.wait_seconds) not in (int, float) or not math.isfinite(self.wait_seconds)
                or not 0 < self.wait_seconds == checked.queue_seconds <= policy.max_total_seconds
                or checked.controller_seconds+checked.unit_runtime_seconds > policy.max_unit_runtime_seconds
                or checked.total_seconds+checked.controller_seconds > policy.max_total_seconds):
            raise owned_unit.UnitProtocolError("Managed service/whole-job envelope exceeds policy")
        guard = owned_unit.intent(policy, allocation_id, job_id, self.ranks)
        guard["completion_mode"] = "held_parent_wait"
        if set(budget) != {"queue_seconds", "controller_seconds", "bootstrap_seconds", "compute_seconds", "cleanup_seconds"}:
            raise owned_unit.UnitProtocolError("Unknown managed fixed budget keys")
        normalized = {key:getattr(checked,key) for key in ("queue_seconds", "controller_seconds", "bootstrap_seconds",
            "compute_seconds", "cleanup_seconds", "unit_stop_seconds", "outer_overhead_seconds")}
        normalized.update(service_runtime_seconds=checked.controller_seconds+checked.unit_runtime_seconds,
            total_seconds=checked.total_seconds, os_envelope_seconds=checked.total_seconds+checked.controller_seconds)
        fixed = {"intent":guard, "memory_mib":memory_mib, "budget":normalized,
            "log":str(Path(log).resolve()), "wait_seconds":checked.queue_seconds}
        epoch = process_start_ticks(os.getpid())
        if type(epoch) is not int or epoch <= 0:
            raise owned_unit.UnitProtocolError("Actual managed owner epoch unavailable")
        with locked_state(durable=True) as (_, state):
            if not owned_unit.binding_matches(guard["binding"], state, state_root(), Path(__file__)):
                raise owned_unit.UnitProtocolError("Exact managed pool/source binding unavailable")
            if any(row.get("request_id") == self.lease_id for row in state["requests"]):
                request = self._managed_request(state, policy, token)
                if any(json.dumps(request.get(key),sort_keys=True,allow_nan=False) != json.dumps(value,sort_keys=True,allow_nan=False) for key,value in fixed.items()):
                    raise owned_unit.UnitProtocolError("Managed request cannot be resubmitted with different bounds")
                self._managed_fixed = json.loads(json.dumps(fixed))
                return dict(request)
            request = {"request_id": self.lease_id, "owner_pid": os.getpid(), "owner_start_ticks": epoch,
                "label": self.label, "workdir": str(self.workdir), "ranks": self.ranks,
                "state": "queued", "submitted_at": now(), "wait_seconds": checked.queue_seconds,
                "queue_deadline_monotonic": time.monotonic()+self.wait_seconds,
                "binding": guard["binding"], "intent": guard, "admission_token": token,
                "held_release_required": True, "memory_mib": memory_mib, "budget": normalized,
                "dispatch_started": False, "finished_at": None, "terminal_receipt": None,
                "log": fixed["log"], "reason": "awaiting_managed_rank_lease"}
            state["requests"].append(request)
            self._managed_fixed = json.loads(json.dumps(fixed))
            return dict(request)

    def try_acquire_owned(self, policy, token):
        with locked_state(durable=True) as (_, state):
            request = self._managed_request(state, policy, token)
            matches = [row for row in state["leases"] if row.get("lease_id") == self.lease_id]
            if matches:
                lease = self._managed_lease(state, request)
                return {"state": "leased", "guard": lease["process_guard"], "request": dict(request)}
            if request["state"] != "queued": return {"state": request["state"], "request": dict(request)}
            if request.get("stop_reason"):
                raise owned_unit.UnitProtocolError("Stopped queued request cannot acquire")
            if time.monotonic() >= request["queue_deadline_monotonic"]:
                request.update(state="queue_timeout", finished_at=now(), reason="rank_wait_timeout")
                return {"state": "queue_timeout", "request": dict(request)}
            used = sum(row["ranks"] for row in state["leases"])
            if used+self.ranks > policy.rank_limit:
                request["reason"] = "rank_capacity_occupied"
                return {"state": "queued", "request": dict(request)}
            if any(row.get("held_release_required") is not True for row in state["leases"]):
                request["reason"] = "active_workload_aggregate_limits_unknown"
                return {"state": "queued", "request": dict(request)}
            try:
                resources = resource_guard(self.ranks, self.workdir)
                external = external_mpi_processes()
                if external: raise RuntimeError("untracked MPI launcher prevents managed admission")
            except Exception as error:
                request.update(state="resource_unavailable", finished_at=now(), reason=str(error))
                return {"state": "resource_unavailable", "request": dict(request)}
            reserved = sum(row.get("memory_mib", policy.memory_per_rank_mib*row["ranks"])*1024**2 for row in state["leases"])
            if resources.get("available_memory_bytes", 0) < reserved+request["memory_mib"]*1024**2+policy.headroom_bytes:
                request.update(reason="reserved_memory_headroom_occupied", resource_snapshot=resources)
                return {"state": "queued", "request": dict(request)}
            guard = request["intent"]
            lease = {"lease_id": self.lease_id, "owner_pid": os.getpid(),
                "owner_start_ticks": request["owner_start_ticks"], "ranks": self.ranks, "label": self.label,
                "workdir": str(self.workdir), "acquired_at": now(), "resource_snapshot": resources,
                "memory_mib": request["memory_mib"], "held_release_required": True, "process_guard": guard}
            state["leases"].append(lease)
            request.update(state="running", lease_id=self.lease_id, acquired_at=lease["acquired_at"],
                reason="managed_rank_lease_acquired", resource_snapshot=resources,
                managed_allocation={"kind":"owned_unit", "allocation_id":guard["allocation_id"], "job_id":guard["job_id"],
                    "binding":guard["binding"], "ranks":guard["ranks"]})
            state["events"].append({"at": now(), "event": "acquire", **lease})
            return {"state": "leased", "guard": guard, "request": dict(request)}

    def cancel_owned_request(self, policy, token, reason="cancelled"):
        if reason not in {"cancelled", "wall_timeout", "bootstrap_timeout", "supervision_lost"}:
            raise owned_unit.UnitProtocolError("Unknown managed stop reason")
        with locked_state(durable=True) as (_, state):
            request = self._managed_request(state, policy, token, owner=False)
            if request.get("terminal_receipt") is not None or request.get("finished_at") is not None:
                return dict(request)
            matches = [row for row in state["leases"] if row.get("lease_id") == self.lease_id]
            request.setdefault("stop_reason", reason)
            if not matches and request["state"] == "queued":
                request.update(state="cancelled", finished_at=now(), reason=reason,
                    terminal_receipt={"kind":"managed_queued_cancelled", "worker_started":False, "unit_dispatched":False})
            elif len(matches) == 1:
                self._managed_lease(state, request)
                request.update(state="terminating", reason=reason)
            else: raise owned_unit.UnitProtocolError("Unknown managed cancel boundary")
            return dict(request)

    def begin_owned_dispatch(self, policy, token):
        with locked_state(durable=True) as (_, state):
            request = self._managed_request(state, policy, token)
            matches = [self._managed_lease(state, request)]
            if (len(matches) != 1 or matches[0].get("process_guard") != request["intent"]
                    or request.get("dispatch_started") or request.get("stop_reason")
                    or request.get("finished_at") is not None):
                raise owned_unit.UnitProtocolError("Managed dispatch already stopped/started or changed")
            request.update(dispatch_started=True, dispatch_started_at=now(), reason="managed_unit_dispatch_started")
            return dict(request)

    def abandon_owned_before_dispatch(self, policy, token, reason="cancelled"):
        with locked_state(durable=True) as (_, state):
            request = self._managed_request(state, policy, token)
            matches = [self._managed_lease(state, request)]
            if (len(matches) != 1 or request.get("dispatch_started") is not False
                    or matches[0].get("process_guard") != request["intent"]):
                raise owned_unit.UnitProtocolError("Cannot abandon a possibly dispatched unit")
            request.update(state="failed", finished_at=now(), reason=reason,
                terminal_receipt={"kind":"managed_owner_no_dispatch", "owner_pid":os.getpid(),
                    "owner_start_ticks":request["owner_start_ticks"], "unit_dispatched":False, "worker_started":False})
            state["leases"] = [row for row in state["leases"] if row["lease_id"] != self.lease_id]
            state["events"].append({"at":now(), "event":"managed_no_dispatch_release", "lease_id":self.lease_id,
                "owner_pid":os.getpid(), "ranks":self.ranks, "label":self.label})
            return dict(request)


    def bind_process_guard(self, guard):
        with locked_state() as (_, state):
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            if (isinstance(lease.get("process_guard"), dict) and lease["process_guard"].get("kind") == "owned_unit") or (isinstance(guard, dict) and guard.get("kind") == "owned_unit"):
                raise owned_unit.UnitProtocolError("Owned-unit guards require the managed binding methods")
            lease["process_guard"] = guard

    def bind_owned_unit_intent(self, policy, allocation_id, job_id):
        guard = owned_unit.intent(policy, allocation_id, job_id, self.ranks)
        with locked_state(durable=True) as (_, state):
            if not owned_unit.binding_matches(guard["binding"], state, state_root(), Path(__file__)):
                raise owned_unit.UnitProtocolError("Exact managed canonical binding unavailable")
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            if "process_guard" in lease or lease["ranks"] != self.ranks or lease["owner_pid"] != os.getpid() or not request_owner_alive(lease):
                raise owned_unit.UnitProtocolError("Lease owner/intent already changed")
            lease["process_guard"] = guard
            request = next(row for row in state["requests"] if row["request_id"] == self.lease_id)
            request["managed_allocation"] = {"kind": "owned_unit", "allocation_id": allocation_id,
                "job_id": job_id, "binding": guard["binding"], "ranks": self.ranks}
        return guard

    def bind_owned_unit_identity(self, expected_intent, controller_identity):
        with locked_state(durable=True) as (_, state):
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            if lease.get("process_guard") != expected_intent or lease["owner_pid"] != os.getpid() or not request_owner_alive(lease):
                raise owned_unit.UnitProtocolError("Stale controller binding")
            fresh = owned_unit.ReadOnlySystemd().capture(expected_intent)
            bound = owned_unit.bind_identity(expected_intent, fresh)
            if bound["identity"]["controller"] != controller_identity:
                raise owned_unit.UnitProtocolError("MainPID handshake identity mismatch")
            lease["process_guard"] = bound
        return bound

    def bind_owned_worker(self, worker):
        with locked_state(durable=True) as (_, state):
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            guard = lease.get("process_guard")
            if not owned_unit._full_valid(guard) or guard.get("owned_worker") is not None:
                raise owned_unit.UnitProtocolError("Worker binding requires an unchanged full unit guard")
            candidate = {**guard, "owned_worker": {key:worker[key] for key in ("pid", "start_ticks", "uid")}}
            observed = guard_observation(candidate, state)
            if observed["state"] != "live" or observed.get("worker_alive") is not True:
                raise owned_unit.UnitProtocolError("Worker identity is not live inside this owned unit")
            lease["process_guard"] = candidate

    def record_owned_parent_wait(self, receipt):
        with locked_state(durable=True) as (_, state):
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            guard = lease.get("process_guard")
            if not isinstance(guard, dict) or not guard.get("owned_worker"):
                raise owned_unit.UnitProtocolError("No bound worker")
            validated = owned_unit.validate_parent_wait(guard, receipt)
            request = next(row for row in state["requests"] if row["request_id"] == self.lease_id)
            if request.get("parent_wait_receipt") not in (None, validated):
                raise owned_unit.UnitProtocolError("Actual parent-wait result cannot change")
            request["parent_wait_receipt"] = validated

    def request_owned_stop(self, reason):
        if reason not in ("cancelled", "wall_timeout", "bootstrap_timeout", "supervision_lost"):
            raise owned_unit.UnitProtocolError("Unknown stop reason")
        with locked_state(durable=True) as (_, state):
            lease = next(row for row in state["leases"] if row["lease_id"] == self.lease_id)
            if not isinstance(lease.get("process_guard"), dict) or lease["process_guard"].get("kind") != "owned_unit":
                raise owned_unit.UnitProtocolError("Not an owned allocation")
            request = next(row for row in state["requests"] if row["request_id"] == self.lease_id)
            request.setdefault("stop_reason", reason)
            request.update(state="terminating", reason="stop_requested_no_signal_transport")

    def finalize_owned_with_handle(self, expected_guard, handle):
        owned_unit._require_held(handle, expected_guard)
        held = False
        commit_failure = None
        before_bytes = None
        def readback(path, state, error):
            nonlocal commit_failure
            expected = (json.dumps(state, indent=2, sort_keys=True) + "\n").replace("\n", os.linesep).encode()
            commit_failure = {"state": "unknown_commit", "error": type(error).__name__,
                "handles_retained": True, "blind_restore": False}
            try:
                current = path.read_bytes()
                commit_failure.update(actual_sha256=hashlib.sha256(current).hexdigest(),
                    phase="not_published" if current == before_bytes else
                    "published_visible_durability_unknown" if current == expected else "readback_unknown")
            except OSError as read_error:
                commit_failure.update(phase="readback_unknown", read_error=type(read_error).__name__)
        try:
            with locked_state(durable=True, _commit_failed=readback) as (path, state):
                matches = [row for row in state["leases"] if row["lease_id"] == self.lease_id]
                requests = [row for row in state["requests"] if row["request_id"] == self.lease_id]
                request = requests[0] if len(requests) == 1 else None
                if (len(matches) != 1 or request is None or matches[0].get("process_guard") != expected_guard
                        or request.get("lease_id") != self.lease_id or expected_guard["ranks"] != self.ranks
                        or request.get("state") not in {"running", "terminating", "monitor_ended"}
                        or request.get("finished_at") is not None or request.get("terminal_receipt") is not None
                        or matches[0]["owner_pid"] != os.getpid() or matches[0]["ranks"] != self.ranks
                        or not request_owner_alive(matches[0])
                        or any(type(matches[0].get(key)) is not int or matches[0][key] <= 0
                            or type(request.get(key)) is not int for key in ("owner_pid", "owner_start_ticks", "ranks"))
                        or matches[0]["owner_start_ticks"] != process_start_ticks(os.getpid())
                        or any(request.get(key) != matches[0].get(key) for key in
                            ("owner_pid", "owner_start_ticks", "ranks", "workdir", "label"))
                        or request.get("managed_allocation") != {"kind": "owned_unit",
                            "allocation_id": expected_guard["allocation_id"], "job_id": expected_guard["job_id"],
                            "binding": expected_guard["binding"], "ranks": expected_guard["ranks"]}
                        or not owned_unit.binding_matches(expected_guard["binding"], state, state_root(), Path(__file__))):
                    raise owned_unit.UnitProtocolError("Stale allocation/guard/owner completion CAS")
                if matches[0].get("held_release_required") is True or request.get("held_release_required") is True:
                    if (matches[0].get("held_release_required") is not True or request.get("held_release_required") is not True
                            or expected_guard.get("completion_mode") != "held_parent_wait"):
                        raise owned_unit.UnitProtocolError("Strict held release marker changed")
                    owned_unit.validate_parent_wait(expected_guard, request.get("parent_wait_receipt"))
                handle._lock.acquire()
                held = True
                owned_unit._require_held(handle, expected_guard)
                before_bytes = path.read_bytes()
                observed = handle.observe(expected_guard)
                if observed["state"] != "gone":
                    matches[0]["process_observation"] = {"at": now(), **observed}
                    request.update(process_state="unknown", reason="original_held_completion_unavailable")
                    return {"state": "held_unknown", "terminal_committed": False, "lease_released": False,
                        "fd_cleanup": {"state": "retained", "retry": False}}
                result = owned_unit.terminal_from_held(expected_guard, request, observed)
                request.update(result)
                state["leases"] = [row for row in state["leases"] if row["lease_id"] != self.lease_id]
                state["events"].append({"at": now(), "event": "owned_unit_finalized", "lease_id": self.lease_id,
                    "owner_pid": matches[0]["owner_pid"], "ranks": self.ranks, "label": matches[0]["label"],
                    "proof_kind": "original_owned_cgroup_removed"})
        except OSError:
            if commit_failure is not None: raise OwnedFinalizeCommitError(commit_failure)
            raise
        finally:
            if held: handle._lock.release()
        try:
            cleanup = handle.close()
        except Exception as error:
            cleanup = {"state": "unknown", "errors": [{"error": type(error).__name__, "detail": str(error)}], "retry": False}
        return {"state": "committed", "terminal_committed": True, "lease_released": True,
            "terminal": result, "fd_cleanup": cleanup}

    def release(self, outcome: str = "released") -> bool:
        with locked_state() as (_, state):
            matches = [lease for lease in state["leases"] if lease["lease_id"] == self.lease_id]
            request = next((row for row in state["requests"] if row["request_id"] == self.lease_id), None)
            if any(row.get("held_release_required") is True for row in matches) or (request and request.get("held_release_required") is True):
                raise owned_unit.UnitProtocolError("Strict managed reservations require original held proof and actual parent wait")
            for lease in matches:
                guard = lease.get("process_guard")
                if "process_guard" in lease:
                    observed = guard_observation(guard, state)
                    if observed["state"] != "gone":
                        lease["release_requested"] = True
                        if isinstance(guard, dict): guard["release_requested"] = True
                        if observed["state"] == "live" and "members" in observed: guard["anchors"] = observed["members"]
                        if request is not None:
                            is_unit = isinstance(guard, dict) and guard.get("kind") == "owned_unit"
                            request.update(state="terminating" if is_unit and request.get("stop_reason") else "monitor_ended",
                                monitor_ended_at=now(), finished_at=None,
                                reason="reservation_retained_until_unit_empty" if is_unit else "reservation_retained_until_group_exit",
                                process_state=observed["state"])
                        return False
                    if request is not None and isinstance(guard, dict) and guard.get("kind") == "owned_unit":
                        if not request.get("parent_wait_receipt") and outcome != "failed":
                            lease["release_requested"] = True
                            request.update(state="monitor_ended", reason="awaiting_parent_wait_handoff", process_state="gone")
                            return False
                        if outcome == "failed": request.setdefault("stop_reason", "monitor_failed")
                        request.update(owned_unit.terminal(guard, request, observed))
                    elif request is not None and not request.get("terminal_receipt"):
                        request.update(state="failed" if outcome == "failed" else "released", finished_at=now(),
                            reason="guarded_group_exit_observed", process_state="gone",
                            terminal_receipt={"kind": "group_exit_observation", "observed_at": now(), "exit_code": None})
            state["leases"] = [lease for lease in state["leases"] if lease["lease_id"] != self.lease_id]
            if matches:
                state["events"].append({"at": now(), "event": outcome, "lease_id": self.lease_id,
                    "ranks": self.ranks, "owner_pid": os.getpid(), "label": self.label})
            if request is not None and not request.get("terminal_receipt"):
                request.update(state="failed" if outcome == "failed" else "released", finished_at=now(), reason=outcome)
            return True

    def __enter__(self) -> "RankLease":
        return self.acquire()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.release("failed" if exc_type else "release")


def parse_time_report(path: Path) -> dict:
    result = {}
    if not path.is_file():
        return result
    try:
        payload = json.loads(path.read_text())
        if isinstance(payload, dict):
            return payload
    except (json.JSONDecodeError, OSError):
        pass
    for line in path.read_text(errors="replace").splitlines():
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        if key == "Maximum resident set size (kbytes)":
            result["max_rss_kib"] = int(value)
        elif key == "Elapsed (wall clock) time (h:mm:ss or m:ss)":
            result["time_report_elapsed"] = value
        elif key == "File system outputs":
            result["filesystem_outputs"] = int(value)
    return result


def sample_process_tree(process: subprocess.Popen, stop: threading.Event, result: dict) -> None:
    try:
        import psutil
    except ImportError:
        result["resource_sampler"] = "unavailable"
        return
    result["resource_sampler"] = f"psutil-{psutil.__version__}"
    peak_rss = 0
    peak_processes = 0
    read_bytes = 0
    write_bytes = 0
    while not stop.is_set():
        try:
            root = psutil.Process(process.pid)
            processes = [root, *root.children(recursive=True)]
            rss = 0
            for child in processes:
                try:
                    rss += child.memory_info().rss
                    io = child.io_counters()
                    read_bytes = max(read_bytes, io.read_bytes)
                    write_bytes = max(write_bytes, io.write_bytes)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            peak_rss = max(peak_rss, rss)
            peak_processes = max(peak_processes, len(processes))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        stop.wait(0.2)
    result.update({
        "max_rss_kib": peak_rss // 1024,
        "peak_process_count": peak_processes,
        "read_bytes_sampled": read_bytes,
        "write_bytes_sampled": write_bytes,
    })


def update_run_manifest(path: Path, record: dict) -> None:
    lock_path = path.with_suffix(path.suffix + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        manifest = json.loads(path.read_text()) if path.is_file() else {"runs": []}
        manifest.setdefault("runs", []).append(record)
        atomic_write_json(path, manifest)


def wait_owned_group(process, guard, lease, timeout, pending_signal):
    deadline = time.monotonic() + timeout if timeout else None
    termination_deadline = None
    timed_out = False
    sent_kill = False
    # Keep the leader unreaped until its group is empty: its PID anchors the group against reuse.
    while True:
        observed = process_group_observation(guard)
        if observed["state"] == "gone":
            return process.wait(), timed_out
        if observed["state"] == "unknown":
            raise RuntimeError("Process-group observation unknown; rank reservation retained")
        expired = deadline is not None and time.monotonic() >= deadline
        if termination_deadline is None and (expired or pending_signal[0]):
            timed_out = expired
            lease.observe(state="terminating", reason="wall_timeout" if expired else "signal_forwarded",
                          termination_requested_at=now(), process_state="live")
            if not observed["safe_to_signal"]: raise RuntimeError("Cannot safely signal process group; reservation retained")
            signum = signal.SIGTERM if expired else pending_signal[0]
            try:
                os.killpg(guard["pgid"], signum)
                lease.observe(termination_signal=int(signum), termination_signal_sent_at=now())
            except ProcessLookupError:
                pass
            termination_deadline = time.monotonic() + 30
        if termination_deadline is not None and time.monotonic() >= termination_deadline and not sent_kill:
            if not observed["safe_to_signal"]: raise RuntimeError("Cannot safely kill process group; reservation retained")
            try:
                os.killpg(guard["pgid"], signal.SIGKILL)
                lease.observe(kill_signal=int(signal.SIGKILL), kill_signal_sent_at=now())
            except ProcessLookupError:
                pass
            sent_kill = True
        time.sleep(0.05)


def run_controlled(args: argparse.Namespace) -> int:
    command = list(args.command)
    if command and command[0] == "--": command = command[1:]
    if not command: raise SystemExit("controlled run requires a command after --")
    workdir = Path(args.workdir).resolve()
    log_path = Path(args.log).resolve()
    resource_path = log_path.with_suffix(log_path.suffix + ".resources")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = now()
    start_clock = time.monotonic()
    lease = RankLease(args.ranks, args.label, workdir, args.wait)
    lease.observation = {"log": str(log_path), "resource_report": str(resource_path), "wall_seconds_limit": args.timeout,
                         "requested_limits": {"ranks": args.ranks, "command_timeout_seconds": args.timeout}}
    sampler_stop = threading.Event()
    sampled_resources = {}
    sampler = None
    pending_signal = [None]
    def forward(signum, _frame): pending_signal[0] = signum
    old_handlers = {signum: signal.signal(signum, forward) for signum in (signal.SIGINT, signal.SIGTERM)}
    try:
        with lease:
            environment = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
            gnu_time = Path("/usr/bin/time")
            timed_command = [str(gnu_time), "-v", "-o", str(resource_path), *command] if gnu_time.is_file() else command
            with log_path.open("w") as log:
                process = subprocess.Popen(timed_command, cwd=workdir, env=environment, stdout=log,
                                           stderr=subprocess.STDOUT, start_new_session=True, text=True)
                # Persist an unknown guard first: even identity-read failure must not free a started process's ranks.
                lease.bind_process_guard({"kind": "owned_group", "pid": process.pid, "pgid": process.pid,
                                          "session_id": process.pid, "start_ticks": None})
                guard = new_process_guard(process.pid, "owned_group")
                lease.bind_process_guard(guard)
                if not gnu_time.is_file():
                    sampler = threading.Thread(target=sample_process_tree, args=(process, sampler_stop, sampled_resources), daemon=True)
                    sampler.start()
                lease.observe(state="running", reason="process_started", process_pid=process.pid,
                              rank_reservation={"slots": args.ranks, "lease_id": lease.lease_id},
                              enforced_limits={"command_timeout_seconds": args.timeout or None, "timeout_enabled": bool(args.timeout), "termination_grace_seconds": 30})
                native_code, timed_out = wait_owned_group(process, guard, lease, args.timeout, pending_signal)
                return_code = 124 if timed_out else native_code
                lease.observe(state="finished" if return_code == 0 else "failed", finished_at=now(), exit_code=return_code,
                    reason="wall_timeout" if timed_out else "command_exited", process_state="gone",
                    terminal_receipt={"kind": "owned_group_exit", "observed_at": now(), "leader_exit_code": native_code,
                                      "process_group_gone": True, "exit_code": return_code})
    finally:
        sampler_stop.set()
        if sampler:
            sampler.join(timeout=2)
            sampled_resources["elapsed_wall_seconds"] = round(time.monotonic() - start_clock, 3)
            resource_path.write_text(json.dumps(sampled_resources, indent=2) + "\n")
        for signum, handler in old_handlers.items(): signal.signal(signum, handler)
    record = {"request_id": lease.lease_id, "label": args.label, "command": command, "workdir": str(workdir),
        "ranks": args.ranks, "omp_num_threads": 1, "started_at": started, "ended_at": now(),
        "wall_seconds": round(time.monotonic() - start_clock, 3), "exit_code": return_code,
        "log": str(log_path), "resource_report": str(resource_path), "resource_snapshot": lease.resources,
        **parse_time_report(resource_path)}
    if args.manifest: update_run_manifest(Path(args.manifest).resolve(), record)
    return return_code


def monitor_adopted(args: argparse.Namespace) -> int:
    workdir = Path(args.workdir).resolve()
    log_path = Path(args.log).resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = now()
    start_clock = time.monotonic()
    timed_out = False
    with RankLease(args.ranks, args.label, workdir, args.wait, adopt_external_pid=args.pid) as lease, log_path.open("a", buffering=1) as log:
        lease.observe(log=str(log_path), rank_reservation={"slots": args.ranks, "lease_id": lease.lease_id})
        with locked_state() as (_, state):
            guard = next(row["process_guard"] for row in state["leases"] if row["lease_id"] == lease.lease_id)
        log.write(f"[adopt] {started} pid={args.pid} ranks={args.ranks}\n")
        while True:
            observed = process_group_observation(guard)
            if observed["state"] == "gone": break
            elapsed = time.monotonic() - start_clock
            if args.timeout and elapsed >= args.timeout:
                timed_out = True
                log.write(f"[adopt] monitor ended; external process untouched and reservation retained ({observed['state']})\n")
                break
            log.write(f"[adopt] elapsed={elapsed:.3f}s pid={args.pid} state={observed['state']}\n")
            time.sleep(min(args.poll, max(0.01, args.timeout-elapsed)) if args.timeout else args.poll)
    record = {"request_id": lease.lease_id, "label": args.label, "mode": "adopt_external_mpi", "external_pid": args.pid,
        "command": None, "workdir": str(workdir), "ranks": args.ranks, "omp_num_threads": 1,
        "started_at": started, "ended_at": now(), "wall_seconds": round(time.monotonic()-start_clock, 3),
        "exit_code": None, "monitor_timed_out": timed_out, "external_process_exit_observed": not timed_out,
        "external_process_alive_at_end": observed["state"] != "gone", "process_observation": observed,
        "log": str(log_path), "resource_snapshot": lease.resources}
    if args.manifest: update_run_manifest(Path(args.manifest).resolve(), record)
    return 124 if timed_out else 0


def print_status() -> int:
    with locked_state() as (_, state):
        payload = {
            "rank_limit": rank_limit(),
            "physical_cores": physical_core_count(),
            "active_ranks": sum(int(lease["ranks"]) for lease in state["leases"]),
            "leases": state["leases"],
            "external_mpi_launchers": external_mpi_processes(),
            "state_root": str(state_root()),
        }
    print(json.dumps(payload, indent=2))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Global, auditable MPI rank scheduler for prepFoam Benchmarks")
    sub = root.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    run = sub.add_parser("run")
    run.add_argument("--ranks", type=int, required=True)
    run.add_argument("--label", required=True)
    run.add_argument("--workdir", required=True)
    run.add_argument("--log", required=True)
    run.add_argument("--manifest")
    run.add_argument("--wait", type=float, default=0)
    run.add_argument("--timeout", type=float, default=0)
    run.add_argument("command", nargs=argparse.REMAINDER)
    adopt = sub.add_parser("adopt")
    adopt.add_argument("--ranks", type=int, required=True)
    adopt.add_argument("--label", required=True)
    adopt.add_argument("--workdir", required=True)
    adopt.add_argument("--pid", type=int, required=True)
    adopt.add_argument("--log", required=True)
    adopt.add_argument("--manifest")
    adopt.add_argument("--wait", type=float, default=0)
    adopt.add_argument("--poll", type=float, default=30)
    adopt.add_argument("--timeout", type=float, default=0)
    return root


def main() -> int:
    args = parser().parse_args()
    if args.action == "status":
        return print_status()
    if args.action == "adopt":
        return monitor_adopted(args)
    return run_controlled(args)


if __name__ == "__main__":
    raise SystemExit(main())
