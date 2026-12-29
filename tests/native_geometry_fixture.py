"""Create an independent real-CAD display fixture; print its temporary path."""
import importlib.util
import json
from pathlib import Path
import tempfile

root = Path(__file__).resolve().parents[1]
definition = importlib.util.spec_from_file_location('worker', root / 'scripts/geometry_studio_worker.py')
worker = importlib.util.module_from_spec(definition)
definition.loader.exec_module(worker)
def display_fixture():
    output = Path(tempfile.mkdtemp(prefix='ofw-native-cad-display-'))
    worker.build_build123d({'schema_version': 2, 'document_id': 'gd_' + 'a' * 32, 'units': 'm', 'tolerance': .01,
        'assets': [], 'operations': [{'id': 'bracket', 'type': 'box', 'size': [2, 1, 1]}], 'patches': {}, 'groups': {}}, output)
    tiny = output / 'tiny'
    tiny.mkdir()
    worker.build_build123d({'schema_version': 2, 'document_id': 'gd_' + 'b' * 32, 'units': 'm', 'tolerance': .0001,
        'assets': [], 'operations': [{'id': 'bracket', 'type': 'box', 'size': [.02, .01, .01]}], 'patches': {}, 'groups': {}}, tiny)
    located = output / 'located'
    located.mkdir()
    source = root / 'examples/geometry-studio/filleted-bracket'
    spec = json.loads((source / 'model-spec.json').read_text())
    spec['source']['parameters']['length']['value'] = 60
    import shutil
    shutil.copy2(source / spec['source']['file'], located / spec['source']['file'])
    worker.build_build123d(spec, located)
    return {'fixture': str(output), 'faces': len(json.loads((output / 'preview.json').read_text())['faces'])}


def benchmark():
    import hashlib
    import time
    from build123d import Box, Compound, Cylinder, Pos, Unit, export_step, __version__
    output = Path(tempfile.mkdtemp(prefix='ofw-native-cad-benchmark-'))
    shapes = []
    for index in range(32):
        part = Pos((index % 8) * 30, (index // 8) * 30, 0) * (Cylinder(5, 20) if index < 20 else Box(10, 10, 20))
        part.label = f'Part {index + 1}'
        shapes.append(part)
    source = output / 'assembly.step'
    export_step(Compound(children=shapes), source, unit=Unit.MM)
    spec = {'schema_version': 2, 'document_id': 'gd_' + 'c' * 32, 'units': 'm', 'tolerance': .00005,
            'operations': [], 'patches': {}, 'groups': {}, 'assets': [{'id': 'assembly', 'file': source.name,
            'format': 'step', 'label': '32-part assembly', 'units': 'mm', 'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}]}
    durations = []
    for _ in range(3):
        start = time.monotonic(); worker.build_build123d(spec, output); durations.append(round(time.monotonic() - start, 4))
    entities = json.loads((output / 'entity-map.json').read_text())
    sizes = {name: (output / name).stat().st_size for name in ['assembly.step', 'preview.json', 'entity-map.json', 'model.glb', 'surface.stl']}
    report = {'fixture': str(output), 'kernel': 'build123d ' + __version__, 'bodies': len(entities['bodies']),
              'faces': len(entities['faces']), 'triangles': entities['triangle_count'], 'bytes': sizes,
              'body_display_stl_bytes': sum((output / body['surface_artifact']).stat().st_size for body in entities['bodies']),
              'kernel_rebuild_seconds': durations,
              'entity_index_reduction_percent': round((1 - sizes['entity-map.json'] / sizes['preview.json']) * 100, 2),
              'scope': 'Isolated native worker/component bytes. Not browser FPS, HTTP transfer or full-app memory qualification.'}
    (output / 'benchmark.json').write_text(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--benchmark', action='store_true')
    args = parser.parse_args()
    print(json.dumps(benchmark() if args.benchmark else display_fixture()))
