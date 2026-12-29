"""Check an independent native Ventola mesh, then copy it into a NEW disposable tutorial only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from core import case_access, case_configuration as configuration, ventola_mesh
from core.tutorial_projects import install_tutorial


def import_copy(source, destination):
    if destination.is_symlink() or destination.exists():
        raise ValueError('Choose a new test Case path. Existing folders cannot be used.')
    if source == destination or destination.is_relative_to(source):
        raise ValueError('Choose a separate destination outside the source tree.')
    destination.mkdir(mode=0o700)
    try:
        workflow = install_tutorial(destination, ventola_mesh.VENTOLA)
        config = configuration.read_config(destination)
        workflow['caseName'] = destination.name
        workflow['geometry'].update(case_path=str(destination), case_name=destination.name)
        workflow['solverConfig'] = configuration.solver_profile_workflow(config, None)
        meta = {'schema_version': '1', 'case_name': destination.name, 'workflow': workflow}
        (destination / configuration.META_FILE).write_text(configuration.encode(meta))
        for name, text in configuration.plan_configuration(destination, config, rebuild_geometry=True).items():
            (destination / name).write_text(text)
        # Materialize the Case's portable STL metadata before pinning its mesh revision.
        from api.case import _build_workflow_patch, _persist_portable_case_asset_urls, _persist_reconciled_geometry
        meta = json.loads((destination / configuration.META_FILE).read_text())
        _persist_portable_case_asset_urls(destination, meta)
        _persist_reconciled_geometry(destination, meta, _build_workflow_patch(destination, meta, adopt_tutorial=False))
        ventola_mesh.publish(destination, source, case_access.revision(destination))
        evidence = ventola_mesh.evidence(destination)
        if not evidence or not evidence.get('preview'):
            raise ValueError('The independent copy failed readback.')
        return {'case_path': str(destination), 'source': evidence['source'], 'cells': evidence['cells'],
                'regions': evidence['regional_checks'], 'surfaces': len(evidence['preview']['patches'])}
    except Exception:
        shutil.rmtree(destination)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--confirm-copy', action='store_true')
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    if args.confirm_copy:
        if not args.destination or args.destination.is_symlink():
            parser.error('Choose a new test Case destination.')
        result = import_copy(source, args.destination.resolve())
    else:
        with tempfile.TemporaryDirectory() as temp:
            files = ventola_mesh._stage(source, Path(temp).resolve())
        result = {'source': str(source), 'surfaces': len(files), 'status': 'checked_only'}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
