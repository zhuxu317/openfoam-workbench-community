from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import subprocess
from threading import Lock

from core.config import PROJECT_ROOT, settings
from core.native_geometry_preview import PREVIEW_MAX_BYTES, preview_path


_log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="native-preview")
_lock = Lock()
_pending = {}


def _exists(target):
    return target.is_file() and 0 < target.stat().st_size <= PREVIEW_MAX_BYTES


def _build(case, target):
    try:
        if preview_path(case) != target:
            return False
        subprocess.run(
            [settings.prepfoam_viz_python, str(PROJECT_ROOT / "scripts" / "build_native_geometry_preview.py"),
             str(case), "--expected", target.name],
            check=True, capture_output=True, text=True, timeout=300,
        )
        return _exists(target)
    except subprocess.CalledProcessError as error:
        _log.warning("Native preview failed for %s: %s", case.name, (error.stderr or "").strip()[-800:])
    except (OSError, subprocess.TimeoutExpired) as error:
        _log.warning("Native preview failed for %s: %s", case.name, error)
    return False


def request_native_preview(case: Path, *, retry=False):
    """Return the current derived artifact or schedule its version once."""
    try:
        target = preview_path(case)
        if target is None or not target.resolve().is_relative_to(case):
            return "unavailable", None
        if _exists(target):
            return "ready", target
        with _lock:
            entry = _pending.get(case)
            if entry:
                previous, future = entry
                if previous == target:
                    if not future.done():
                        return "pending", None
                    if _exists(target):
                        return "ready", target
                    if not retry:
                        return "failed", None
                else:
                    future.cancel()
            _pending[case] = target, _pool.submit(_build, case, target)
        return "pending", None
    except (OSError, RuntimeError) as error:
        _log.warning("Native preview could not be scheduled for %s: %s", case.name, error)
        return "failed", None
