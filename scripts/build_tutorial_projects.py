#!/usr/bin/env python3
"""Rebuild the three bounded build123d tutorial bundles; no mesh or solver."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from core.geometry_studio import GeometrySession, import_revision, open_session
from core.tutorial_projects import TUTORIAL_KEYS, TUTORIAL_ROOT, ProjectDescription


CAD_TEMPLATES = tuple(key for key in TUTORIAL_KEYS if (TUTORIAL_ROOT / key / 'model.cad.py').is_file())


def build(key):
    if key not in CAD_TEMPLATES:
        raise ValueError(f'No editable build123d source for {key}')
    source = TUTORIAL_ROOT / key
    spec = json.loads((source / 'source-parameters.json').read_text())
    destination = source / 'case'
    project = ProjectDescription.model_validate_json((destination / '.prepfoam/project.json').read_text())
    with tempfile.TemporaryDirectory(prefix='ofw-tutorial-cad-') as temporary:
        case = Path(temporary)
        session = open_session(case, 'tutorial-asset-build', 'build123d', None)
        studio = GeometrySession(case, session['session_id'])
        studio.state['history'][0]['spec']['tolerance'] = 0.003
        studio.apply_source((source / 'model.cad.py').read_bytes().decode('utf-8'), spec)
        committed = studio.commit()
        import_revision(case, committed['revision'], None)
        for name in ('active.json', 'revisions', 'exports'):
            item = case / 'geometry' / name
            target = destination / 'geometry' / name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
    files = {path.relative_to(destination).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in sorted(destination.rglob('*')) if path.is_file()}
    size = sum(path.stat().st_size for path in destination.rglob('*') if path.is_file())
    if size > 10_000_000:
        raise ValueError('Tutorial exceeds bounded copy size')
    (source / 'bundle-manifest.json').write_text(json.dumps({'schema_version': 1, 'tutorial_id': project.tutorial_id, 'files': files}, indent=2) + '\n')
    print(json.dumps({'tutorial': key, 'files': len(files), 'bytes': size, 'bodies': committed['body_count'], 'revision': committed['revision']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', choices=CAD_TEMPLATES)
    arguments = parser.parse_args()
    for template in ([arguments.template] if arguments.template else CAD_TEMPLATES):
        build(template)
