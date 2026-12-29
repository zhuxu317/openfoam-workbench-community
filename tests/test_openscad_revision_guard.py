import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from api import openscad
from core import case_paths
from core.case_access import revision


class OpenScadRevisionGuardTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / 'review'
        self.case.mkdir()
        self.source = self.case / 'freeform.scad'
        self.source.write_text('height = 1; module Box() { cube([1,1,height]); }\n')
        self.original_revision = revision(self.case)
        self.source.write_text('height = 20; module Box() { cube([1,1,height]); }\n')
        self.root_patch = patch.object(openscad, 'CASES_ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.case_root_patch = patch.object(case_paths, 'DEFAULT_CASES_ROOT', self.root)
        self.case_root_patch.start()
        self.addCleanup(self.case_root_patch.stop)

    def test_stale_geometry_preview_rejects_before_overwriting_scad(self):
        original = self.source.read_bytes()
        with self.assertRaises(HTTPException) as caught:
            openscad.preview_csg(openscad.PreviewRequest(case_name='review',
                case_path=str(self.case), scad_code='module Box() { cube(3); }', expected_revision=self.original_revision))
        self.assertEqual(409, caught.exception.status_code, caught.exception.detail)
        self.assertEqual(original, self.source.read_bytes())

    def test_stale_parameter_and_mesh_requests_reject_before_writes_or_jobs(self):
        with self.assertRaises(HTTPException) as caught:
            openscad.update_parameters(openscad.ParameterUpdateRequest(case_name='review',
                case_path=str(self.case), values={'height': 3}, expected_revision=self.original_revision))
        self.assertEqual(409, caught.exception.status_code)
        with self.assertRaises(HTTPException) as caught:
            openscad.start_mesh_job(openscad.MeshRequest(case_name='review',
                case_path=str(self.case), expected_revision=self.original_revision))
        self.assertEqual(409, caught.exception.status_code)
        self.assertFalse((self.case / 'log.prepfoamMesh').exists())
        self.assertIn('height = 20', self.source.read_text())


if __name__ == '__main__':
    unittest.main()
