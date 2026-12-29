"""Bounded source syntax and opt-in native CAD expression acceptance."""
import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

definition = importlib.util.spec_from_file_location('cad_source', Path(__file__).resolve().parents[1] / 'scripts/geometry_source.py')
source = importlib.util.module_from_spec(definition)
definition.loader.exec_module(source)


class SourceSyntaxTests(unittest.TestCase):
    def test_packaged_source_examples_match_their_exact_utf8_hashes(self):
        examples = Path(__file__).resolve().parents[1] / 'examples/geometry-studio'
        for path in examples.glob('*/model-spec.json'):
            spec = json.loads(path.read_text(encoding='utf-8'))
            if not spec.get('source'): continue
            definition = spec['source']; data = (path.parent / definition['file']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), definition['sha256'])
            source.validate_source(data.decode('utf-8'))
    def test_cad_source_rejects_python_execution_and_private_interfaces(self):
        for text in ['import os', 'from pathlib import Path', 'while True: pass',
                     'result = Box.__class__', 'result = __import__("os")',
                     'result = (lambda: 1)()', 'def execute():\n    pass', 'class Escape: pass',
                     'result = Box(**params)']:
            with self.subTest(source=text), self.assertRaises(source.SourceError):
                source.validate_source(text)

    def test_validated_source_is_an_ast_not_compiled_python(self):
        tree = source.validate_source('from build123d import *\nwith BuildPart() as part:\n    Box(params["length"], 2, 3)\nresult = {"bracket": part.part}')
        self.assertEqual(type(tree).__name__, 'Module')
        self.assertEqual(len(tree.body), 3)


@unittest.skipUnless(importlib.util.find_spec('build123d'), 'Explicit native CAD source gate')
class NativeSourceTests(unittest.TestCase):
    def test_context_fillets_and_named_multi_body_source(self):
        result = source.evaluate_source('''from build123d import *
with BuildPart() as bracket:
    Box(params["length"], 2, 3)
    fillet(bracket.edges().filter_by(Axis.Z), radius=0.1)
result = {"bracket": bracket.part}
''', {'length': 1.0}, {})
        self.assertTrue(result['bracket'].is_valid)
        self.assertLess(result['bracket'].volume, 6)
        self.assertGreater(result['bracket'].volume, 5.9)
        multi = source.evaluate_source('result = {f"rib_{i}": Pos(i * 2, 0, 0) * Box(1, 1, 1) for i in range(params["count"])}', {'count': 3}, {})
        self.assertEqual(set(multi), {'rib_0', 'rib_1', 'rib_2'})
        self.assertAlmostEqual(multi['rib_2'].center().X, 4)

    def test_imported_shapes_can_be_edited_without_file_or_process_interfaces(self):
        from build123d import Box
        shape = Box(1, 2, 3)
        result = source.evaluate_source('result = {"bracket": fillet(inputs["part"].edges().filter_by(Axis.Z), radius=params["rounding"])}', {'rounding': .1}, {'part': shape})
        self.assertLess(result['bracket'].volume, shape.volume)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'must-not-exist'
            for text in [f'open({str(path)!r}, "w")\nresult = Box(1,1,1)', 'result = Box(1,1,1).wrapped',
                         'result = Box(1,1,1).export_stl("file.stl")',
                         'result = {f"p_{i}": Box(1,1,1) for i in range(1001)}',
                         'result = Box(1,1,1)']:
                with self.subTest(source=text), self.assertRaises(source.SourceError):
                    source.evaluate_source(text, {'unused': 1}, {})
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
