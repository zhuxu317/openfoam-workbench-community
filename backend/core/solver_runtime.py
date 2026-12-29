from __future__ import annotations

from pathlib import Path

from core.solver_log import downsample_residuals, parse_residuals


def residual_payload(log_text: str, max_points: int = 2000) -> dict:
    steps = parse_residuals(log_text)
    sampled = downsample_residuals(steps, max_points)
    return {
        'timesteps': sampled,
        'current_time': steps[-1]['time'] if steps else 0.0,
        'n_steps': len(steps),
        'returned_steps': len(sampled),
    }


def case_log_status(log_text: str, registered_status: str | None = None) -> str:
    if registered_status:
        return registered_status
    tail = log_text[-2000:]
    if 'FOAM FATAL' in tail or '[error]' in tail.lower():
        return 'failed'
    if '[ready]' in tail:
        return 'done'
    steps = parse_residuals(log_text)
    if len(steps) > 2 and (
        log_text.rstrip().endswith('End')
        or 'Finalising parallel run' in tail
    ):
        return 'postprocess_pending'
    if len(steps) > 0:
        return 'running'
    return 'starting'


def latest_solver_log(case: Path) -> Path:
    candidates = {
        case / 'log.solver.txt',
        case / 'log.fireFoam',
        *case.glob('log.fireFoam*.txt'),
    }
    available = [path for path in candidates if path.is_file()]
    return max(available, key=lambda path: path.stat().st_mtime_ns) \
        if available else case / 'log.solver.txt'