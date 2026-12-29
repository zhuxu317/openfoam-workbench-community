import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


PATH = Path(__file__).resolve().parents[1] / 'scripts/audit_fm_interfaces.py'
SPEC = importlib.util.spec_from_file_location('audit_fm_interfaces', PATH)
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class FmInterfaceAuditTests(unittest.TestCase):
    def test_solid_cell_count_uses_owner_labels_not_header_note(self):
        with tempfile.TemporaryDirectory() as directory:
            mesh = Path(directory)
            (mesh / 'owner').write_text('FoamFile\n{\n note "nCells:19";\n}\n3\n(\n0\n19\n2\n)\n')
            self.assertEqual(AUDIT.solid_cell_count(mesh), 20)

    def test_positive_volume_requires_mesh_ok_and_positive_minimum(self):
        case = Path('/trial')
        with patch.object(AUDIT.subprocess, 'run', return_value=subprocess.CompletedProcess(
                [], 0, 'Min volume = 1.9538e-05. Max volume = 2e-05. Cell volumes OK.\nMesh OK.\n', '')):
            result = AUDIT.volume_check(case, 'cardboardRegion')
        self.assertTrue(result['mesh_ok'])
        self.assertEqual(result['minimum_volume_m3'], 1.9538e-5)
        for output in ('Min volume = -1e-5.\nMesh OK.', 'Min volume = 1e-5.\nFailed 1 mesh checks.'):
            with patch.object(AUDIT.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, output, '')):
                self.assertFalse(AUDIT.volume_check(case, 'cardboardRegion')['mesh_ok'])

    def test_surface_coverage_rejects_zero_face_body(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / '.prepfoam_configuration.json').write_text(json.dumps({
                'geometry': {'boxes': [{'name': 'Carton'}, {'name': 'Pallet'}]}}))
            source = case / 'boundary'
            source.write_text('FoamFile { format ascii; }\n2\n(\n'
                              'Carton\n{ type wall; nFaces 6; startFace 0; }\n'
                              'Pallet\n{ type wall; nFaces 0; startFace 6; }\n)\n')
            result = AUDIT.source_surface_coverage(case, source)
            self.assertFalse(result['passed'])
            self.assertEqual(result['covered_bodies'], 1)
            self.assertEqual(result['zero_face'], ['Pallet'])


if __name__ == '__main__':
    unittest.main()
