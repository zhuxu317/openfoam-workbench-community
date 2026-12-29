from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.generate_benchmark_completion_report import video_verification


class BenchmarkCompletionReportTests(unittest.TestCase):
    def test_video_verification_requires_a_passing_exact_count(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            media = Path(temporary)
            path = media / "video-verification.json"
            payload = {
                "schema": "prepfoam-benchmark-video-verification-v1",
                "passed": True,
                "manifest_count": 3,
                "passed_count": 3,
                "failed_count": 0,
            }
            path.write_text(json.dumps(payload))
            with patch(
                "scripts.generate_benchmark_completion_report.MEDIA_ROOT", media
            ), patch(
                "scripts.generate_benchmark_completion_report.PROJECT_ROOT", media.parent
            ):
                result = video_verification(3)
                self.assertEqual(result["status"], "passed")
                with self.assertRaisesRegex(RuntimeError, "count"):
                    video_verification(4)

            payload["passed"] = False
            payload["failed_count"] = 1
            path.write_text(json.dumps(payload))
            with patch(
                "scripts.generate_benchmark_completion_report.MEDIA_ROOT", media
            ):
                with self.assertRaisesRegex(RuntimeError, "failures"):
                    video_verification(3)


if __name__ == "__main__":
    unittest.main()
