"""Run explicitly in the configured CAD Python; no OpenFOAM or saved Case is touched."""
from __future__ import annotations

import importlib.util
import json
import struct
import shutil
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
definition = importlib.util.spec_from_file_location('studio_worker', ROOT / 'scripts/geometry_studio_worker.py')
worker = importlib.util.module_from_spec(definition)
definition.loader.exec_module(worker)


@unittest.skipUnless(importlib.util.find_spec('build123d'), 'Requires the explicit build123d CAD environment')
class Build123dOperationTests(unittest.TestCase):
    def test_source_body_transform_changes_only_target_and_replays_after_dimensions(self):
        import hashlib
        code='from build123d import *\nresult = {"rack_a": Box(params["height"], 1, 1), "rack_b": Pos(4, 0, 0) * Box(1, 1, 1)}'
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'source.cad.py';path.write_text(code)
            digest=hashlib.sha256(code.encode()).hexdigest()
            source={'language':'build123d-safe-v1','file':'source-'+digest+'.cad.py','sha256':digest,'parameters':{'height':{'value':2,'unit':'m'}}}
            self.build([],files={source['file']:path},source=source)
            original={body['id']:body for body in json.loads((self.output/'preview.json').read_text())['bodies']}
            operations=[{'type':'translate','id':'move_rack','target':'rack_a','vector':[0,3,0]},
                        {'type':'rotate','id':'rotate_rack','target':'rack_a','axis':[0,0,1],'angle':90,'origin':[0,3,0]},
                        {'type':'scale','id':'scale_rack','target':'rack_a','vector':[2,1,1],'origin':[0,3,0]}]
            self.build(operations,files={source['file']:path},source=source)
            moved={body['id']:body for body in json.loads((self.output/'preview.json').read_text())['bodies']}
            self.assertEqual(moved['rack_b']['bounds'],original['rack_b']['bounds'])
            self.assertNotEqual(moved['rack_a']['bounds'],original['rack_a']['bounds'])
            self.assertAlmostEqual(moved['rack_a']['volume'],original['rack_a']['volume']*2,places=6)
            source['parameters']['height']['value']=3
            self.build(operations,files={source['file']:path},source=source)
            changed={body['id']:body for body in json.loads((self.output/'preview.json').read_text())['bodies']}
            self.assertAlmostEqual(changed['rack_a']['volume'],6,places=6)
            self.assertEqual(changed['rack_b']['bounds'],original['rack_b']['bounds'])

    def test_source_boolean_really_changes_volume_and_missing_targets_fail(self):
        import hashlib
        code='from build123d import *\nresult = {"outer": Box(2, 2, 2), "tool": Box(1, 1, 1)}'
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'source.cad.py';path.write_text(code)
            digest=hashlib.sha256(code.encode()).hexdigest()
            source={'language':'build123d-safe-v1','file':'source-'+digest+'.cad.py','sha256':digest,'parameters':{}}
            result=self.build([{'type':'cut','id':'cut','operands':['outer','tool']}],files={source['file']:path},source=source)
            self.assertAlmostEqual(result['volume'],7,places=6)
            with self.assertRaisesRegex(ValueError,'unavailable'):
                self.build([{'type':'translate','id':'move','target':'missing','vector':[1,0,0]}],files={source['file']:path},source=source)

    def build(self, operations, files=None, previous=None, **options):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        output = Path(directory.name)
        for name, source in (files or {}).items():
            shutil.copy2(source, output / name)
        if previous:
            (output / 'previous-topology.json').write_text(json.dumps(previous))
        spec = {'units': 'm', 'tolerance': .03, 'operations': operations, 'patches': {}, 'groups': {}, **options}
        worker.build_build123d(spec, output)
        self.assertTrue((output / 'model.glb').is_file())
        result = json.loads((output / 'validation.json').read_text())
        self.assertEqual(result['status'], 'passed', result)
        self.output = output
        return result

    def test_step_assembly_preserves_bodies_and_encoded_units(self):
        from build123d import Align, Box, Compound, Pos, Unit, export_step
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'assembly.step'
            first = Box(10, 20, 30, align=(Align.MIN,) * 3); first.label = 'Bracket'
            second = Pos(40, 0, 0) * Box(10, 20, 30, align=(Align.MIN,) * 3); second.label = 'Cap'
            export_step(Compound(children=[first, second]), path, unit=Unit.MM)
            result = self.build([], files={'assembly.step': path}, assets=[{'id': 'assembly', 'file': 'assembly.step', 'format': 'step', 'label': 'Assembly', 'units': 'm'}], tolerance=.0001)
            self.assert_bounds(result, [0, 0, 0], [.05, .02, .03])
            for actual, expected in zip(result['bounds']['max'], [.05, .02, .03]):
                self.assertAlmostEqual(actual, expected, places=6)
            preview = json.loads((self.output / 'preview.json').read_text())
            self.assertEqual(len(preview['bodies']), 2)
            self.assertEqual({body['id'] for body in preview['bodies']}, {'assembly_part_0001', 'assembly_part_0002'})
            self.assertEqual({body['label'] for body in preview['bodies']}, {'Bracket', 'Cap'})
            self.assertAlmostEqual(result['volume'], .000012, places=9)
            self.assertTrue((self.output / 'model.brep').exists())

    def test_step_nested_assembly_keeps_parent_placement(self):
        from build123d import Box, Compound, Pos, Unit, export_step
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nested.step'
            part = Pos(20, 0, 0) * Box(10, 10, 10); part.label = 'Bracket'
            group = Pos(100, 0, 0) * Compound(children=[part], label='Subassembly')
            export_step(Compound(children=[group]), path, unit=Unit.MM)
            result = self.build([], files={'nested.step': path}, assets=[{'id': 'assembly', 'file': 'nested.step', 'format': 'step', 'label': 'Assembly', 'units': 'm'}], tolerance=.0001)
            self.assertAlmostEqual(result['bounds']['min'][0], .115, places=6)
            self.assertAlmostEqual(result['bounds']['max'][0], .125, places=6)

    def test_multiple_cad_assets_append_and_can_be_transformed(self):
        from build123d import Box, Unit, export_step
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'part.step'
            export_step(Box(1, 1, 1), path, unit=Unit.M)
            result = self.build([{'type': 'translate', 'id': 'move', 'target': 'b', 'vector': [3, 0, 0]}], files={'a.step': path, 'b.step': path}, assets=[{'id': key, 'file': key + '.step', 'format': 'step', 'label': key, 'units': 'm'} for key in ['a', 'b']])
            self.assertAlmostEqual(result['volume'], 2, places=4)
            preview = json.loads((self.output / 'preview.json').read_text())
            self.assertEqual({body['id'] for body in preview['bodies']}, {'a', 'b'})
            self.assertAlmostEqual(preview['bounds']['max'][0], 3.5, places=5)

    def test_face_assignment_survives_retessellation_but_moved_face_requires_review(self):
        operations = [{'type': 'box', 'id': 'box', 'size': [1, 2, 3]}]
        self.build(operations)
        previous_faces = json.loads((self.output / 'preview.json').read_text())['faces']
        face_id = previous_faces[0]['id']
        previous = {'spec': {'units': 'm', 'patches': {face_id: 'inlet'}}, 'faces': previous_faces}
        self.build(operations, patches={face_id: 'inlet'}, previous=previous, tolerance=.01)
        spec = json.loads((self.output / 'model-spec.json').read_text())
        self.assertEqual(spec['patches'], {face_id: 'inlet'})
        self.assertEqual(spec['unresolved_patches'], [])
        self.build(operations + [{'type': 'translate', 'id': 'move', 'target': 'box', 'vector': [1, 0, 0]}], patches={face_id: 'inlet'}, previous=previous)
        spec = json.loads((self.output / 'model-spec.json').read_text())
        self.assertEqual(spec['patches'], {})
        self.assertEqual(spec['unresolved_patches'][0]['patch'], 'inlet')

    def test_cad_faces_are_not_render_triangles_and_glb_carries_the_same_ids(self):
        self.build([{'type': 'cylinder', 'id': 'tube', 'radius': 1, 'height': 4}])
        preview = json.loads((self.output / 'preview.json').read_text())
        self.assertEqual(len(preview['faces']), 3)
        known = {face['id'] for face in preview['faces']}
        self.assertEqual(set(preview['triangle_face_ids']), known)
        self.assertGreater(len(preview['triangles']), 3)
        self.assertEqual(set(preview['bodies'][0]['face_ids']), known)
        for body in preview['bodies']:
            binary = (self.output / body['surface_artifact']).read_bytes()
            self.assertEqual(len(binary), 84 + body['triangle_count'] * 50)
            self.assertEqual(struct.unpack_from('<I', binary, 80)[0], body['triangle_count'])
        self.assertTrue(all(face['area'] > 0 and face['entity_kind'] == 'cad_face' for face in preview['faces']))
        glb = (self.output / 'model.glb').read_bytes()
        length = struct.unpack_from('<I', glb, 12)[0]
        document = json.loads(glb[20:20 + length])
        face_nodes = [node for node in document['nodes'] if node.get('extras', {}).get('workbench', {}).get('kind') == 'face']
        self.assertEqual({node['name'] for node in face_nodes}, known)
        for node in face_nodes:
            self.assertEqual(node['extras']['workbench']['body_id'], 'tube')
            for primitive in document['meshes'][node['mesh']]['primitives']:
                self.assertEqual(document['materials'][primitive['material']]['name'], node['name'])

    def test_default_wall_export_is_not_reported_as_reviewed_boundary_coverage(self):
        result = self.build([{'type': 'box', 'id': 'box', 'size': [1, 2, 3]}])
        self.assertEqual(result['patch_coverage'], 0)
        self.assertTrue(result['boundary_review_required'])
        patch_map = json.loads((self.output / 'patch-map.json').read_text())
        self.assertEqual(len(patch_map['unassigned_faces']), 6)
        self.assertFalse(patch_map['default_patch_is_classification'])

    def test_unit_conversion_is_explicit_in_stl_export(self):
        for units, size in [('m', 1), ('cm', 100), ('mm', 1000)]:
            self.build([{'type': 'box', 'id': 'box', 'size': [size, size, size]}], units=units, tolerance=size / 100)
            import trimesh
            surface = trimesh.load(self.output / 'surface.stl', force='mesh')
            self.assertAlmostEqual(float(surface.bounds[1][0]), 1, places=5)

    def assert_bounds(self, result, lower, upper):
        for key, values in [('min', lower), ('max', upper)]:
            for actual, expected in zip(result['bounds'][key], values):
                self.assertAlmostEqual(actual, expected, delta=.06)

    def test_cylinder_direction_changes_its_actual_axis_and_origin(self):
        result = self.build([{'type': 'cylinder', 'id': 'tube', 'radius': 1, 'height': 4,
                              'origin': [5, 6, 7], 'direction': [1, 0, 0]}])
        self.assert_bounds(result, [5, 5, 6], [9, 7, 8])

    def test_rotate_translate_and_nonuniform_scale_replay_in_order(self):
        result = self.build([
            {'type': 'box', 'id': 'box', 'size': [1, 2, 3]},
            {'type': 'rotate', 'id': 'turn', 'target': 'box', 'axis': [0, 0, 1], 'angle': 90},
            {'type': 'translate', 'id': 'move', 'target': 'box', 'vector': [5, 0, 0]},
            {'type': 'scale', 'id': 'stretch', 'target': 'box', 'vector': [2, 1, 1]},
        ])
        self.assert_bounds(result, [6, 0, 0], [10, 1, 3])
        self.assertAlmostEqual(result['volume'], 12, places=4)

    def test_rectangular_extrusion_uses_all_three_dimensions(self):
        result = self.build([{'type': 'extrude', 'id': 'extrusion', 'size': [1, 2, 3], 'origin': [2, 3, 4]}])
        self.assert_bounds(result, [2, 3, 4], [3, 5, 7])
        self.assertAlmostEqual(result['volume'], 6, places=4)

    def test_requested_boolean_has_the_expected_volume(self):
        for operation, volume in [('union', 12), ('cut', 4), ('intersection', 4)]:
            with self.subTest(operation=operation):
                result = self.build([
                    {'type': 'box', 'id': 'a', 'size': [2, 2, 2]},
                    {'type': 'box', 'id': 'b', 'size': [2, 2, 2], 'origin': [1, 0, 0]},
                    {'type': operation, 'id': 'result', 'operands': ['a', 'b']},
                ])
                self.assertAlmostEqual(result['volume'], volume, places=4)

    def test_capabilities_advertise_the_implemented_transformations(self):
        report = worker.capabilities('build123d')
        self.assertTrue(report['available'], report)
        self.assertTrue({'translate', 'rotate', 'scale', 'extrude'}.issubset(report['operations']))

    def test_shape_display_and_semantic_fingerprints_are_independent(self):
        operations = [{'type': 'cylinder', 'id': 'tube', 'radius': 1, 'height': 4}]
        def fingerprint(): return json.loads((self.output / 'geometry-fingerprints.json').read_text())
        self.build(operations, tolerance=.08); coarse = fingerprint()
        self.build(operations, tolerance=.00001); fine = fingerprint()
        self.assertEqual(coarse['shape_hash'], fine['shape_hash'])
        self.assertNotEqual(coarse['discretization_hash'], fine['discretization_hash'])
        self.assertEqual(coarse['semantic_hash'], fine['semantic_hash'])
        self.build(operations, tolerance=.00001, patches={'tube:face:0000': 'inlet'}, groups={'inlet': 'inlet'})
        classified = fingerprint()
        self.assertEqual(classified['shape_hash'], fine['shape_hash'])
        self.assertEqual(classified['discretization_hash'], fine['discretization_hash'])
        self.assertNotEqual(classified['semantic_hash'], fine['semantic_hash'])

    def test_imported_cad_clean_and_body_removal_keep_the_original_source(self):
        from build123d import Box, Unit, export_step
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'part.step'
            export_step(Box(1, 1, 1), path, unit=Unit.M)
            source_bytes = path.read_bytes()
            result = self.build([{'type': 'clean', 'id': 'clean1', 'target': 'imported'},
                                 {'type': 'box', 'id': 'discard', 'size': [1, 1, 1], 'origin': [3, 0, 0]},
                                 {'type': 'remove', 'id': 'remove1', 'target': 'discard'}],
                                files={'part.step': path}, assets=[{'id': 'imported', 'file': 'part.step', 'format': 'step', 'label': 'Bracket', 'units': 'm'}])
            self.assertAlmostEqual(result['volume'], 1, places=4)
            self.assertEqual((self.output / 'part.step').read_bytes(), source_bytes)
            self.assertEqual(len(json.loads((self.output / 'preview.json').read_text())['bodies']), 1)
            self.assertEqual(result['meshability'], 'requires-native-mesh-check')
            self.assertIn('CFD volume mesh quality', result['not_checked'])

    def test_mesh_import_formats_respect_unitless_source_units_and_keep_limited_capabilities(self):
        import trimesh
        with tempfile.TemporaryDirectory() as directory:
            for format in ['stl', 'obj', 'ply']:
                path = Path(directory) / ('part.' + format)
                trimesh.creation.box(extents=[20, 10, 10]).export(str(path))
                result = self.build([{'type': 'translate', 'id': 'move', 'target': 'imported', 'vector': [1, 0, 0]}],
                                    files={path.name: path}, assets=[{'id': 'imported', 'file': path.name, 'format': format, 'label': 'Surface', 'units': 'mm'}], tolerance=.0001)
                self.assertAlmostEqual(result['bounds']['min'][0], .99, places=5)
                self.assertAlmostEqual(result['bounds']['max'][0], 1.01, places=5)
                preview = json.loads((self.output / 'preview.json').read_text())
                self.assertEqual(preview['bodies'][0]['capabilities'], ['inspect', 'placement'])
                self.assertTrue(all(face['entity_kind'] == 'mesh_surface' for face in preview['faces']))
                self.assertEqual(result['solid_count'], 0)
                self.assertEqual(result['body_count'], 1)
                self.assertEqual(result['mesh_body_count'], 1)
                self.assertFalse((self.output / 'model.brep').exists())

    def test_unsupported_gear_pressure_angle_is_rejected_instead_of_ignored(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(ValueError, 'pressure_angle'):
            worker.build_build123d({'units': 'm', 'tolerance': .03, 'operations': [
                {'type': 'gear', 'id': 'gear', 'teeth': 20, 'module': 1, 'height': 1, 'pressure_angle': 25},
            ]}, Path(directory))


if __name__ == '__main__':
    unittest.main()
