import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "scripts" / "copilot_reference_worker.py"


def png_bytes(size=2):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    pixels = b"".join(b"\x00" + (b"\xff\x00\x00" if row < size // 2 else b"\x00\xff\x00") * size for row in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def pdf_bytes(pages=1):
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {pages} /Kids [{' '.join(f'{i + 3} 0 R' for i in range(pages))}] >>".encode()]
    objects += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Resources << >> >>"] * pages
    data = b"%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(data)
    data += f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
    return data + f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


@unittest.skipUnless(os.environ.get("PREPFOAM_REFERENCE_PYTHON"),
                     "isolated conversion integration: set PREPFOAM_REFERENCE_PYTHON to viz311 Python")
class ReferenceWorkerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_worker(self, suffix, content, expected=0):
        source = self.root / ("input" + suffix)
        source.write_bytes(content)
        before = hashlib.sha256(content).hexdigest()
        output = self.root / "converted"
        result = subprocess.run([os.environ["PREPFOAM_REFERENCE_PYTHON"], str(WORKER),
                                 str(source), str(output)], capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
        status = json.loads(result.stdout)
        self.assertEqual(status["ok"], expected == 0)
        self.assertNotIn(str(self.root), result.stdout)
        return output

    def test_image_normalizes_without_paths_and_preserves_original(self):
        output = self.run_worker(".png", png_bytes())
        text = (output / "manifest.json").read_text()
        manifest = json.loads(text)
        self.assertEqual(manifest["original_size_px"], [2, 2])
        self.assertEqual(manifest["visuals"], ["page-001.png"])
        self.assertNotIn(str(self.root), text)

    def test_disguised_image_rejected_without_manifest(self):
        output = self.run_worker(".jpg", png_bytes(), expected=1)
        self.assertFalse((output / "manifest.json").exists())

    def test_corrupt_image_rejected_without_manifest(self):
        output = self.run_worker(".png", b"not an image", expected=1)
        self.assertFalse((output / "manifest.json").exists())

    def test_output_directory_cannot_be_overwritten(self):
        output = self.root / "converted"
        output.mkdir()
        (output / "manifest.json").write_text("existing")
        self.run_worker(".png", png_bytes(), expected=1)
        self.assertEqual((output / "manifest.json").read_text(), "existing")

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("pdfinfo", "pdftoppm", "pdftotext")),
                         "Poppler reference conversion tools are required")
    def test_pdf_page_limit_is_explicit(self):
        output = self.run_worker(".pdf", pdf_bytes(10))
        manifest = json.loads((output / "manifest.json").read_text())
        self.assertEqual(manifest["pages_total"], 10)
        self.assertEqual(manifest["pages_processed"], 8)
        self.assertTrue(manifest["pages_truncated"])
        self.assertEqual(len(manifest["visuals"]), 8)
        self.assertEqual(len(list(output.iterdir())), 9)
