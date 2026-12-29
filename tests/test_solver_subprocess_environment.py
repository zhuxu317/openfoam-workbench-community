from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import solver


class SolverSubprocessEnvironmentTests(unittest.TestCase):
    def test_openfoam_subprocess_forces_single_openmp_thread(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            process = Mock(pid=1234)
            process.wait.return_value = 0
            with (
                patch.object(solver.subprocess, "Popen", return_value=process) as popen,
                patch.object(solver.jobs, "attach_current_process"),
            ):
                return_code = solver._shell(io.StringIO(), "fireFoam -case .", case)

        self.assertEqual(return_code, 0)
        self.assertEqual(popen.call_args.kwargs["env"]["OMP_NUM_THREADS"], "1")


if __name__ == "__main__":
    unittest.main()
