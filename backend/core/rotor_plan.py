"""Strictly bounded edits for the original Workbench sliding-mesh rotor."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

from fastapi import HTTPException

from core.case_configuration import safe_path
from core.plan_design import Design
from core.tutorial_projects import TUTORIAL_ROOT, read_project

ROTOR_ID = 'simple-rotor-tutorial'
MOTION = 'constant/dynamicMeshDict'
INPUTS = (
    '0/U', '0/p', MOTION, 'constant/transportProperties', 'constant/turbulenceProperties',
    'system/blockMeshDict', 'system/controlDict', 'system/fvSchemes', 'system/fvSolution',
)
_SPEED = re.compile(rb'^omega (-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?);$', re.MULTILINE)


def _bounded(omega: float) -> float:
    if not math.tau / 60 <= abs(omega) <= 2 * math.tau:
        raise HTTPException(422, 'Set a signed rotor speed of 1 to 120 rpm in either direction.')
    return omega


def _with_speed(template: bytes, omega: float) -> bytes:
    return _SPEED.sub(f'omega {_bounded(omega)};'.encode('ascii'), template)


def rotor_inputs(case: Path) -> dict[str, bytes]:
    """Reconstruct trusted inputs, allowing only the single signed speed literal to vary."""
    if (read_project(case) or {}).get('tutorial_id') != ROTOR_ID:
        raise HTTPException(422, 'Select the four-blade rotor tutorial.')
    source = TUTORIAL_ROOT / ROTOR_ID
    digests = json.loads((source / 'bundle-manifest.json').read_text(encoding='utf-8'))['files']
    files = {}
    for folder in ('0', 'system', 'constant'):
        root = safe_path(case, folder)
        if not root.is_dir():
            raise HTTPException(422, f'Restore the rotor tutorial folder {folder}.')
        for entry in root.iterdir():
            name = entry.relative_to(case).as_posix()
            if name == 'constant/polyMesh' and safe_path(case, name).is_dir():
                continue  # A previously generated mesh is never copied into the staged inputs.
            if name not in INPUTS:
                raise HTTPException(422, f'Review the additional rotor input {name} separately.')
    for name in INPUTS:
        template = (source / 'case' / name).read_bytes()
        if hashlib.sha256(template).hexdigest() != digests[name]:
            raise HTTPException(422, f'Restore the bundled rotor template {name}.')
        path = safe_path(case, name)
        error = f'Review {name}. Only the angular speed can differ from the rotor template.'
        if not path.is_file() or path.stat().st_size > len(template) + 32:
            raise HTTPException(422, error)
        content = path.read_bytes()
        if name == MOTION:
            match = _SPEED.search(content)
            if not match:
                raise HTTPException(422, error)
            template = _with_speed(template, float(match[1]))
        if content != template:
            raise HTTPException(422, error)
        files[name] = template
    return files


def compile_rotor(case: Path, design: Design) -> dict[str, str]:
    if (design.model != 'mixer' or set(design.values) != {'omega_rad_s'}
            or design.objects or design.sweep):
        raise HTTPException(422, 'Use one rotor speed without feeds or sweeps in this closed tank.')
    current = rotor_inputs(case)[MOTION]
    omega = _bounded(design.values['omega_rad_s'])
    # Converting an unchanged speed to rpm and back can shift the last bit.
    if math.isclose(float(_SPEED.search(current)[1]), omega, rel_tol=1e-15):
        return {}
    return {MOTION: _with_speed(current, omega).decode('ascii')}
