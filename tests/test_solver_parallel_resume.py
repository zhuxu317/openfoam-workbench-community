from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import _parallel_resume_decomposition_error, _write_decompose_par_dict


class ParallelResumeDecompositionTests(unittest.TestCase):
    def test_generated_decompose_dictionary_uses_tutorial_format(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            _write_decompose_par_dict(case, 8)
            dictionary = (case / "system" / "decomposeParDict").read_text()
            self.assertTrue(dictionary.startswith("/*--------------------------------*- C++ -*"))
            self.assertIn("Version:  v2206", dictionary)
            self.assertIn("    object      decomposeParDict;", dictionary)
            self.assertIn("numberOfSubdomains  8;", dictionary)
            self.assertTrue(dictionary.endswith("// ************************************************************************* //\n"))

    def test_matching_contiguous_processor_set_is_accepted(self) -> None:
        paths = [Path(f"processor{index}") for index in range(8)]
        self.assertIsNone(_parallel_resume_decomposition_error(paths, 8))

    def test_different_requested_rank_count_is_rejected(self) -> None:
        paths = [Path(f"processor{index}") for index in range(8)]
        error = _parallel_resume_decomposition_error(paths, 16)
        self.assertIn("requested 16 ranks", error)
        self.assertIn("processor indices [0, 1, 2, 3, 4, 5, 6, 7]", error)

    def test_missing_processor_index_is_rejected(self) -> None:
        paths = [Path("processor0"), Path("processor2"), Path("processor3")]
        error = _parallel_resume_decomposition_error(paths, 3)
        self.assertIn("processor indices [0, 2, 3]", error)


if __name__ == "__main__":
    unittest.main()
