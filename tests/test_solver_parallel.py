import tempfile
import unittest
from pathlib import Path

from backend.core.solver_parallel import (
    missing_decomposed_region_restart_fields,
    parallel_resume_decomposition_error,
)


class SolverParallelTests(unittest.TestCase):
    def test_resume_requires_contiguous_original_processor_indices(self):
        self.assertIsNone(parallel_resume_decomposition_error([Path('processor0'), Path('processor1')], 2))
        error = parallel_resume_decomposition_error([Path('processor0'), Path('processor2')], 2)
        self.assertIn('requested 2 ranks', error)
        self.assertIn('[0, 2]', error)

    def test_restart_field_projection_reports_missing_region_and_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / '3' / 'region0').mkdir(parents=True)
            (case / '3' / 'region0' / 'T').write_text('field')
            (case / 'processor0').mkdir()
            (case / 'processor1' / '3' / 'region0').mkdir(parents=True)
            missing = missing_decomposed_region_restart_fields(
                case, [case / 'processor0', case / 'processor1'], ['region0', 'solid0'], 3.0,
            )
            self.assertEqual(missing, [
                'processor0/3/region0/T',
                'processor1/3/region0/T',
                '3/solid0 (reconstructed region missing)',
            ])


if __name__ == '__main__':
    unittest.main()
