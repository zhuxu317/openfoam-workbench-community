from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import openscad


class DatabaseReferenceBrowserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "database"
        self.database.mkdir()
        app = FastAPI()
        app.include_router(openscad.router)
        self.client = TestClient(app)
        self.database_patch = patch.object(openscad, "DATABASE_ROOT", self.database.resolve())
        self.database_patch.start()

    def tearDown(self) -> None:
        self.database_patch.stop()
        self.temporary_directory.cleanup()

    def test_lists_only_direct_supported_entries(self) -> None:
        (self.database / "rack_case").mkdir()
        (self.database / "rack_case" / "nested.png").write_bytes(b"nested image payload that is not scanned")
        (self.database / "figure.png").write_bytes(b"a valid image payload for selection")
        (self.database / "notes.md").write_text("reference notes long enough to select")
        (self.database / "solver.log").write_text("not a supported reference")
        (self.database / ".hidden.pdf").write_bytes(b"hidden reference payload")

        response = self.client.get("/openscad/database/entries")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["path"], "")
        self.assertEqual(
            [(entry["kind"], entry["name"]) for entry in payload["entries"]],
            [("directory", "rack_case"), ("file", "figure.png"), ("file", "notes.md")],
        )
        self.assertNotIn("nested.png", [entry["name"] for entry in payload["entries"]])

    def test_navigates_and_downloads_a_supported_file(self) -> None:
        case = self.database / "benchmark"
        case.mkdir()
        content = b"server-side reference image payload"
        (case / "Fig 1.png").write_bytes(content)

        listing = self.client.get("/openscad/database/entries", params={"path": "benchmark"})
        download = self.client.get(
            "/openscad/database/file",
            params={"path": "benchmark/Fig 1.png"},
        )

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["parent"], "")
        self.assertTrue(listing.json()["entries"][0]["selectable"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, content)
        self.assertEqual(download.headers["content-type"], "image/png")

    def test_rejects_traversal_absolute_paths_and_outside_symlinks(self) -> None:
        outside = Path(self.temporary_directory.name) / "outside.pdf"
        outside.write_bytes(b"outside data that must never be served")
        (self.database / "escape.pdf").symlink_to(outside)

        traversal = self.client.get(
            "/openscad/database/file",
            params={"path": "../outside.pdf"},
        )
        absolute = self.client.get(
            "/openscad/database/file",
            params={"path": str(outside)},
        )
        listing = self.client.get("/openscad/database/entries")

        self.assertEqual(traversal.status_code, 403)
        self.assertEqual(absolute.status_code, 403)
        self.assertNotIn("escape.pdf", [entry["name"] for entry in listing.json()["entries"]])

    def test_marks_oversize_file_as_unselectable(self) -> None:
        large = self.database / "large.pdf"
        with large.open("wb") as stream:
            stream.truncate(openscad.MAX_REFERENCE_FILE_BYTES + 1)

        response = self.client.get("/openscad/database/entries")
        entry = response.json()["entries"][0]

        self.assertFalse(entry["selectable"])
        self.assertIn("40 MB", entry["reason"])
        download = self.client.get("/openscad/database/file", params={"path": "large.pdf"})
        self.assertEqual(download.status_code, 413)


if __name__ == "__main__":
    unittest.main()
