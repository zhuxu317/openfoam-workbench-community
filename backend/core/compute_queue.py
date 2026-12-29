"""Bounded, read-only observations of the canonical rank scheduler; never admission."""
from pathlib import Path
import json
import os
import time

ACTIVE = {"queued", "running", "terminating", "monitor_ended"}

def alive(pid, expected_start_ticks=None):
    try:
        os.kill(int(pid), 0)
        stat = Path(f"/proc/{int(pid)}/stat")
        if not stat.is_file(): return expected_start_ticks is None
        fields = stat.read_text().rsplit(") ", 1)[1].split()
        return fields[0] != "Z" and (expected_start_ticks is None or int(fields[19]) == expected_start_ticks)
    except (OSError, ValueError, TypeError, IndexError):
        return False

def snapshot(project, case, requested_ranks=1):
    root = Path(os.environ.get("PREPFOAM_RANK_STATE", str(project / "benchmark_runs/.rank-scheduler")))
    path = root / "state.json"
    base = {"observed_at": time.time(), "source": "canonical_rank_scheduler", "requested_ranks": requested_ranks,
            "scope": "Read-only rank observation, not solver authorization or guaranteed admission; memory/Slurm/systemd availability is not inferred.",
            "requests": [], "queue_visibility": "unknown", "entry_queue_management": "unsupported", "resource_availability": {"memory": "unknown", "slurm": "unknown", "systemd": "unknown"}}
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8000000:
            return {**base, "state": "unknown", "reason": "scheduler_snapshot_unavailable"}
        stat = path.stat()
        data = json.loads(path.read_text())
        signature = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        if signature(stat) != signature(path.stat()) or not isinstance(data, dict) or not isinstance(data.get("leases"), list):
            raise ValueError()
        limit = data.get("rank_limit")
        leases = data["leases"]
        if any(type(r.get("ranks")) is not int or r["ranks"] < 1 for r in leases): raise ValueError()
        dead = [r for r in leases if "process_guard" not in r and not alive(r.get("owner_pid"))]
        active = sum(r["ranks"] for r in leases if r not in dead)
        guarded = {r["lease_id"]: r for r in leases if "process_guard" in r}
        uncertain = [r for r in guarded.values() if (r.get("process_observation") or {}).get("state", "unknown") == "unknown"]
        requests = data.get("requests")
        if isinstance(requests, list):
            base["queue_visibility"] = "recorded"
            for row in requests[-2000:]:
                # Only exact Case-owned working directories; other workloads expose counts only.
                workdir = Path(row.get("workdir", "")).resolve()
                if workdir != case.resolve() and case.resolve() not in workdir.parents: continue
                value = {k:row[k] for k in ("request_id", "state", "ranks", "submitted_at", "acquired_at", "finished_at", "exit_code", "reason", "log", "resource_report", "wall_seconds_limit", "resource_snapshot", "requested_limits", "enforced_limits", "lease_id", "rank_reservation", "process_state", "monitor_ended_at", "terminal_receipt", "termination_requested_at", "termination_signal", "termination_signal_sent_at", "kill_signal", "kill_signal_sent_at") if k in row}
                if value.get("enforced_limits") is not None:
                    value["enforced_limits"] = {key: item for key, item in value["enforced_limits"].items() if key != "ranks"}
                    if value["enforced_limits"].get("command_timeout_seconds") == 0:
                        value["enforced_limits"].update(command_timeout_seconds=None, timeout_enabled=False)
                if row.get("lease_id") and row.get("acquired_at"):
                    value["rank_reservation"] = {"slots": row["ranks"], "lease_id": row["lease_id"],
                                                  "state": "held" if any(r.get("lease_id") == row["lease_id"] for r in leases) else "released"}
                if row.get("state") in ACTIVE and not alive(row.get("owner_pid"), row.get("owner_start_ticks")):
                    if row.get("lease_id") in guarded:
                        value.update(state="monitor_ended", reason="Reservation retained; process outcome not confirmed")
                    else:
                        value.update(state="owner_exited", reason="Owner not live; terminal outcome unknown")
                base["requests"].append(value)
        state = "unknown"
        reason = "legacy_snapshot_has_no_rank_limit"
        if type(limit) is int and limit > 0:
            state = "resource_unavailable" if requested_ranks > limit else "queued_capacity" if active + requested_ranks > limit else "capacity_available"
            reason = "requested_ranks_exceed_limit" if requested_ranks > limit else "rank_capacity_occupied" if state == "queued_capacity" else "rank_capacity_observed"
        if dead: state, reason = "unknown", "stale_lease_requires_scheduler_reconciliation"
        elif uncertain: state, reason = "unknown", "guarded_reservation_process_state_unknown"
        return {**base, "state": state, "reason": reason, "rank_limit": limit, "active_ranks": active,
                "available_ranks": max(0, limit-active) if type(limit) is int else None,
                "snapshot_mtime": stat.st_mtime, "stale_lease_count": len(dead), "uncertain_reservation_count": len(uncertain)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {**base, "state": "unknown", "reason": "invalid_scheduler_snapshot"}

def job_execution(record):
    extra = getattr(record, "extra", {}) or {}
    state = record.status
    if state == "running" and extra.get("stage") in ("queued", "copying_inputs", "preflight"):
        state = "preparing"
    lifecycle = {}
    if extra.get('managed_admission') is True:
        from core.managed_native import projection
        return {**projection(record),'stage':extra.get('stage'),'log_path':record.log_path}
    if extra.get('kind') == 'native-startup':
        from core.native_supervision import projection
        lifecycle = projection(record)
        state = lifecycle['state']
    return {**lifecycle, "state": state, "queue_management": "unsupported" if extra.get("kind") == "native-startup" else "uncorrelated", "stage": extra.get("stage"), "log_path": record.log_path,
            "requested_limits": (extra.get("plan") or {}).get("limits", {}), "enforced_limits": None, "mpi_ranks": getattr(record, "mpi_ranks", None) or extra.get("n_procs"),
            "return_code": record.return_code, "error": record.error, "finished_at": getattr(record, "finished_at", None),
            "scope": "Job registry observation; running may include preparation and does not certify native solver iterations."}
