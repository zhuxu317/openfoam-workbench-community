"""Portable tutorial inputs and Case-owned Project descriptions; never runs tools."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from openfoam_dict import format_generated_foam
from core.case_paths import safe_case_file
from core.config import PROJECT_ROOT
from core.custom_systems import BUILTIN_IDS, CATALOG

PROJECT_FILE = '.prepfoam/project.json'
TUTORIAL_ROOT = PROJECT_ROOT / 'examples/tutorial-projects'
TUTORIAL_KEYS = (
    'fm-cartons-tutorial', 'datacenter-cooling-tutorial', 'car-aero-tutorial',
    'cht-two-layer-tutorial', 'urban-heatwave-campus', 'electronics-cooling-ventola',
    'simple-rotor-tutorial',
)
SYSTEM_IDS = BUILTIN_IDS


class Layout(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    positions: dict[str, tuple[float, float]] = Field(default_factory=dict, max_length=64)
    collapsed: dict[str, bool] = Field(default_factory=dict, max_length=64)
    connections: list[dict[str, str]] = Field(default_factory=list, max_length=128)
    visibleSystems: list[str] = Field(default_factory=list, max_length=64)

    @model_validator(mode='after')
    def bounded(self):
        if (set(self.positions) | set(self.collapsed) | set(self.visibleSystems)) - SYSTEM_IDS:
            raise ValueError('Unknown Project system')
        if any(not 0 <= value <= 100 for point in self.positions.values() for value in point):
            raise ValueError('Project positions must be percentages in [0,100]')
        targets = set()
        ports={p['id']:{**p,'owner':s['id']} for s in CATALOG['systems'] for p in s['ports']}
        for link in self.connections:
            if set(link) != {'source', 'target'}:
                raise ValueError('A connection contains source and target only')
            source, target = link['source'], link['target']
            a,b=ports.get(source),ports.get(target)
            valid=bool(a and b and a['kind']=='out' and b['kind']=='in' and a['data_type']==b['data_type'] and a['owner']!=b['owner'])
            if not valid or target in targets:
                raise ValueError('Invalid or duplicate Project connection')
            targets.add(target)
        return self


class TutorialStep(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=100)
    node: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9_:-]+$')
    description: str = Field(min_length=1, max_length=1000)


class ProjectDescription(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    tutorial_id: str = Field(min_length=1, max_length=80, pattern=r'^[a-z0-9-]+$')
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=1500)
    layout: Layout
    steps: list[TutorialStep] = Field(default_factory=list, max_length=30)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    sources: list[str] = Field(default_factory=list, max_length=15)


def read_project(case: Path) -> dict | None:
    path = safe_case_file(case, PROJECT_FILE)
    if not path.is_file():
        return None
    try:
        if path.stat().st_size > 128_000:
            raise ValueError('Project description exceeds 128 KB')
        return {**ProjectDescription.model_validate_json(path.read_text(encoding='utf-8')).model_dump(mode='json'), 'status': 'available'}
    except ValueError:
        return {'status': 'invalid', 'detail': 'Project description is invalid; default layout is retained.'}


def install_tutorial(case: Path, key: str) -> dict:
    if key not in TUTORIAL_KEYS:
        raise ValueError('Unknown tutorial project')
    source = TUTORIAL_ROOT / key
    manifest = json.loads((source / 'bundle-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('tutorial_id') != key or not isinstance(manifest.get('files'), dict) or len(manifest['files']) > 300:
        raise ValueError('Invalid tutorial bundle manifest')
    files, total = [], 0
    for relative, digest in manifest['files'].items():
        if not isinstance(relative, str) or relative.startswith('/') or '\\' in relative or '..' in relative.split('/') or ':' in relative:
            raise ValueError('Invalid tutorial bundle path')
        path = source / 'case' / relative
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent != source.parent):
            raise ValueError('Tutorial bundle links are unsupported')
        total += path.stat().st_size
        if total > 10_000_000 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Tutorial bundle integrity check failed')
        files.append((path, relative))
    for path, relative in files:
        target = safe_case_file(case, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        if key == 'electronics-cooling-ventola' and relative.split('/')[0] in ('0', 'constant', 'system'):
            data = path.read_bytes()
            if data.startswith(b'FoamFile '):
                target.write_bytes(format_generated_foam(data.decode('utf-8')).encode('utf-8'))
                continue
        shutil.copyfile(path, target)
    if (read_project(case) or {}).get('status') != 'available':
        raise ValueError('Tutorial project description is missing or invalid')
    plan_source = source / 'simulation-plan.json'
    if plan_source.is_file():
        from core.simulation_plan import PlanDocument, read_plan, save_plan
        document = PlanDocument.model_validate_json(plan_source.read_text(encoding='utf-8'))
        save_plan(case, document, read_plan(case)['revision'])
    return json.loads((source / 'workflow.json').read_text(encoding='utf-8'))
