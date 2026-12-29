from pathlib import Path
import hashlib
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from core import case_paths, external_tools, fluent_mesh_exchange


def test_registration_distinguishes_detected_software_and_external_profiles(tmp_path, monkeypatch):
    monkeypatch.setattr(case_paths, 'DEFAULT_CASES_ROOT', tmp_path)
    monkeypatch.setenv('PREPFOAM_PLUGIN_DB', str(tmp_path / 'test.sqlite'))
    monkeypatch.setattr(external_tools, 'discover', lambda: {'freecad': {'version': '1.1.3'}})
    empty = external_tools.inventory()
    local = external_tools.Registration(product='freecad', location='workbench')
    preview = external_tools.register(local, empty['revision'], preview=True)
    assert preview['profile']['status'] == 'detected'
    assert external_tools.inventory()['profiles'] == []
    added = external_tools.register(local, empty['revision'])
    assert added['profiles'][0]['version'] == '1.1.3'
    fluent = external_tools.Registration(product='fluent', location='external', host='CAD workstation')
    with pytest.raises(HTTPException) as stale:
        external_tools.register(fluent, empty['revision'])
    assert stale.value.status_code == 409
    updated = external_tools.register(fluent, added['revision'])
    assert updated['profiles'][-1]['status'] == 'file_exchange'
    repeat = external_tools.register(fluent, updated['revision'])
    assert repeat == updated


def test_external_mesh_never_replaces_native_mesh(tmp_path):
    constant = tmp_path / 'constant'
    constant.mkdir()
    target = fluent_mesh_exchange._empty_target(tmp_path)
    assert target == constant / 'polyMesh'
    target.mkdir()
    points = target / 'points'
    points.write_text('existing mesh')
    with pytest.raises(HTTPException) as blocked:
        fluent_mesh_exchange._empty_target(tmp_path)
    assert blocked.value.status_code == 409
    assert points.read_text() == 'existing mesh'


def test_external_mesh_rejects_binary_before_openfoam(tmp_path, monkeypatch):
    msh = tmp_path / 'binary.msh'
    msh.write_bytes(b'\x89HDF\r\n')
    monkeypatch.setattr(fluent_mesh_exchange, '_run', lambda *args: pytest.fail('must not launch OpenFOAM'))
    with pytest.raises(HTTPException) as blocked:
        fluent_mesh_exchange._convert(tmp_path, msh, {}, 1, hashlib.sha256(msh.read_bytes()).hexdigest())
    assert blocked.value.status_code == 415
    assert not (tmp_path / 'system').exists()
