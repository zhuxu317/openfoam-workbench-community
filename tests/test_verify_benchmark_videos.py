from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.verify_benchmark_videos import verify_manifest, verify_tree


def manifest(video: str = "result.mp4") -> dict:
    return {
        "video": video,
        "codec": "H.264",
        "pixel_format": "yuv420p",
        "resolution": [1920, 1080],
        "fps": 15,
        "camera": {"parallel_projection": True},
        "color_range": {"mode": "fixed", "minimum": 290.0, "maximum": 900.0},
        "source_hash": {"algorithm": "sha256", "value": "a" * 64},
        "case_id": "case",
        "run_id": "run",
        "variant": "medium",
        "region": "region0",
        "field": "T",
        "time_range_s": [0.0, 10.0],
    }


class BenchmarkVideoVerificationTests(unittest.TestCase):
    def test_manifest_and_independent_probe_must_both_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "result.mp4").write_bytes(b"video")
            path = root / "video-manifest.json"
            path.write_text(json.dumps(manifest()))
            stream = {
                "codec_name": "h264", "width": 1920, "height": 1080,
                "pix_fmt": "yuv420p", "r_frame_rate": "15/1",
            }
            with patch("scripts.verify_benchmark_videos.probe_video", return_value=stream):
                row = verify_manifest(path)
            self.assertTrue(row["passed"])

            stream["width"] = 1280
            with patch("scripts.verify_benchmark_videos.probe_video", return_value=stream):
                row = verify_manifest(path)
            self.assertFalse(row["passed"])
            self.assertTrue(any("width" in value for value in row["failures"]))

    def test_tree_refuses_an_empty_media_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "no video manifests"):
                verify_tree(Path(temporary))


if __name__ == "__main__":
    unittest.main()
