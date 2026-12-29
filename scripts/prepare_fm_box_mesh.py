#!/usr/bin/env python3
"""Write only a coarse geometry trial deck from a versioned configuration.

This script never claims solver preparation and never runs OpenFOAM. Use an
inputs-only Case copy; existing files are rejected rather than overwritten.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from core.case_configuration import read_config
from core.fm_box_mesh import plan, plan_interface_trial


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--cell-size', type=float, default=0.2)
    parser.add_argument('--surface-level', type=int, default=1)
    parser.add_argument('--max-cells', type=int, default=750_000)
    parser.add_argument('--snap', action='store_true')
    parser.add_argument('--local-refinement-box', type=float, nargs=6, metavar=('X0','Y0','Z0','X1','Y1','Z1'))
    parser.add_argument('--local-refinement-level', type=int, default=0)
    parser.add_argument('--central-flue-y', type=float, nargs=2, metavar=('Y_MIN', 'Y_MAX'))
    parser.add_argument('--central-flue-cells', type=int, default=3)
    parser.add_argument('--interface-trial', action='store_true', help='Write only faceZone/solid extrusion trial decks')
    parser.add_argument('--promote-visual-as-trial-envelope', action='store_true')
    args = parser.parse_args()
    case = args.case.resolve(strict=True)
    config = read_config(case)
    if config is None:
        parser.error('Case has no versioned configuration')
    if args.interface_trial:
        if not (case / 'constant/polyMesh/boundary').is_file():
            parser.error('An existing mesh with grouped patches is required for the interface trial')
        files, manifest = plan_interface_trial(config)
        manifest_name = 'system/fmInterfaceTrial.json'
    else:
        refinement_box = None
        if args.local_refinement_box is not None:
            refinement_box = (args.local_refinement_box[:3], args.local_refinement_box[3:])
        files, manifest = plan(config, cell_size_m=args.cell_size,
                               surface_level=args.surface_level, max_cells=args.max_cells,
                               promote_visual=args.promote_visual_as_trial_envelope,
                               snap=args.snap, local_refinement_box=refinement_box,
                               local_refinement_level=args.local_refinement_level,
                               central_flue_y=args.central_flue_y,
                               central_flue_cells=args.central_flue_cells)
        manifest_name = 'system/fmBoxMeshTrial.json'
    outputs = {case / name: content for name, content in files.items()}
    outputs[case / manifest_name] = json.dumps(manifest, indent=2) + '\n'
    conflicting = [str(path) for path, content in outputs.items()
                   if path.is_symlink() or (path.exists() and (not path.is_file() or path.read_text() != content))]
    if conflicting:
        parser.error('Refusing to overwrite different native inputs: ' + ', '.join(conflicting))
    written = []
    for path, content in outputs.items():
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        written.append(str(path))
    print(json.dumps({'written': written, **manifest}, indent=2))


if __name__ == '__main__':
    main()
