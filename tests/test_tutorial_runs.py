import tempfile
import unittest
from pathlib import Path

from scripts.verify_tutorial_runs import heat_flows, sample_rows, verify_files


class TutorialEvidenceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.table = self.root / 'samples.dat'

    def test_require_complete_finite_samples(self):
        first = '# probe\n10 (3 0 0)\n'
        self.table.write_text(first + '20 (4 0 0)\n')
        self.assertEqual(sample_rows(self.table, 3, 20, 10)[1], [4, 0, 0])
        for last in ('', '20 (4 nan 0)', '10 (4 0 0)', '20 (4 0)'):
            self.table.write_text(first + last)
            with self.assertRaises(ValueError):
                sample_rows(self.table, 3, 20, 10)

    def test_flux_requires_both_sides_with_correct_sign_and_time(self):
        source = '1 heat_source 10 10 2\n'
        self.table.write_text(source + '1 aluminium_to_air -10 -10 -2')
        self.assertEqual(heat_flows(self.table, 1)['aluminium_to_air'], -2)
        for other in ('', '1 aluminium_to_air 10 10 2', '2 aluminium_to_air -10 -10 -2'):
            self.table.write_text(source + other)
            with self.assertRaises(ValueError):
                heat_flows(self.table, 1)

    def test_reject_modified_input_and_mislabelled_log_before_checking_mesh(self):
        self.table.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'differs'):
            verify_files(self.root, {self.table.name: b'original'}, '2206', 'simpleFoam', 1, {})
        (self.root / 'log.simpleFoam').write_text('OPENFOAM=2206\nExec : pimpleFoam\nTime = 1\nEnd\n')
        with self.assertRaisesRegex(ValueError, 'simpleFoam'):
            verify_files(self.root, {}, '2206', 'simpleFoam', 1, {})
