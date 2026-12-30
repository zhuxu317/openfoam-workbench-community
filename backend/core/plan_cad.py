"""Build only the bundled car geometry, with no access to Case source code."""
import base64
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading

from fastapi import HTTPException
from pydantic import Field

from core import case_access
from core.config import PROJECT_ROOT
from core.interactive_plan import Revision
from core.plan_design import Strict
from core.tutorial_projects import read_project

_lock = threading.Lock()


class CarPreview(Strict):
    case_path: str
    case_revision: Revision
    body_length_m: float = Field(strict=True, ge=4.2, le=5.2)
    cabin_height_m: float = Field(strict=True, ge=0.35, le=0.95)


def program():
    binary = Path(os.environ.get('PREPFOAM_PROJECT_FREECAD_PYTHON', ''))
    if binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK):
        return binary
    return None


def _build(binary, request):
    script = PROJECT_ROOT / 'scripts' / 'project_car_cad.py'
    with TemporaryDirectory(prefix='workbench-car-') as directory:
        home, tmp, output = (Path(directory).resolve()/name for name in ('home', 'tmp', 'output'))
        for path in (home, tmp, output):
            path.mkdir(mode=0o700)
        subprocess.run([str(binary), '-I', str(script), '--length', str(request.body_length_m),
                        '--height', str(request.cabin_height_m)], cwd=output, check=True, timeout=45,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={'HOME': str(home), 'FREECAD_USER_HOME': str(home), 'TMPDIR': str(tmp),
                            'PATH': '/usr/bin:/bin'})
        files = {}
        for ext in ('stl', 'step'):
            path = output / ('car.'+ext)
            if path.is_symlink() or not path.is_file() or not 80 < path.stat().st_size < 4_000_000:
                raise ValueError('Unexpected CAD artifact')
            files[ext] = base64.b64encode(path.read_bytes()).decode('ascii')
        return files


def preview(case, request):
    binary = program()
    if not binary:
        raise HTTPException(422, 'Configure the FreeCAD Python runtime on the local Workbench first.')
    with case_access.case_lock(case):
        case_access.check_revision(case, request.case_revision)
        if (read_project(case) or {}).get('tutorial_id') != 'car-aero-tutorial':
            raise HTTPException(422, 'Use a Car aerodynamics tutorial copy.')
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, 'Wait for the active CAD preview to finish.')
    try:
        files = _build(binary, request)
        with case_access.case_lock(case):
            case_access.check_revision(case, request.case_revision)
        return files
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(422, 'Check the local FreeCAD installation and car dimensions.') from exc
    finally:
        _lock.release()
