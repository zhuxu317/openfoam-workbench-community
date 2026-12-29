import json
from pathlib import Path
import sys
import tempfile
import os
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from api import chat
from core import copilot_references as references


class ReferenceEndpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "case"
        self.other = self.root / "other"
        self.case.mkdir()
        self.other.mkdir()
        for case in (self.case, self.other):
            (case / "source_reference_001.pdf").write_bytes(b"preserve existing input")
        app = FastAPI()
        app.include_router(chat.router)
        self.client = TestClient(app)
        mock_root = patch("core.case_paths.DEFAULT_CASES_ROOT", self.root)
        mock_root.start()
        self.addCleanup(mock_root.stop)
        converter = patch.object(references, "convert_reference", side_effect=self.fake_conversion)
        converter.start()
        self.addCleanup(converter.stop)

    async def fake_conversion(self, source, output):
        if source.read_bytes() == b"broken":
            raise HTTPException(422, {"code": "conversion_failed"})
        output.mkdir()
        (output / "page-001.png").write_bytes(b"normalized")
        (output / "manifest.json").write_text(json.dumps({"visuals": ["page-001.png"], "text": ""}))

    def upload(self, files=None):
        return self.client.post("/copilot/references", data={"case_path": str(self.case)},
                                files=files or [("files", ("figure.png", b"source", "image/png"))])

    def test_upload_list_and_existing_references_preserved(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        manifest = response.json()
        self.assertNotIn(str(self.root), response.text)
        listing = self.client.get("/copilot/references", params={"case_path": str(self.case)}).json()
        self.assertEqual(listing["references"], [manifest])
        self.assertEqual(listing["errors"], [])
        self.assertEqual((self.case / "source_reference_001.pdf").read_bytes(), b"preserve existing input")

    def test_one_invalid_file_rolls_back_entire_batch(self):
        response = self.upload([("files", ("ok.png", b"source")), ("files", ("bad.pdf", b"broken"))])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(list(references.reference_root(self.case).iterdir()), [])

    def test_cross_case_id_and_traversal_rejected(self):
        reference_id = self.upload().json()["id"]
        for case, value, status in ((self.other, reference_id, 404), (self.case, "../case", 400)):
            with self.assertRaises(HTTPException) as caught:
                references.read_reference(case, value)
            self.assertEqual(caught.exception.status_code, status)

    def test_changed_artifact_reported_not_silently_used(self):
        manifest = self.upload().json()
        batch = references.reference_root(self.case) / manifest["id"]
        (batch / "source-00.png").write_bytes(b"changed")
        listing = references.list_references(str(self.case))
        self.assertEqual(listing["references"], [])
        self.assertEqual(listing["errors"][0]["error"]["code"], "reference_changed")

    def test_storage_symlink_rejected(self):
        (self.case / ".prepfoam").symlink_to(self.other, target_is_directory=True)
        response = self.upload()
        self.assertEqual(response.status_code, 400)
        self.assertFalse((self.other / "copilot-references").exists())

    def test_size_and_extension_limits_leave_no_batch(self):
        with patch.object(references, "MAX_FILE_BYTES", 2):
            self.assertEqual(self.upload().status_code, 413)
        response = self.upload([("files", ("script.svg", b"svg"))])
        self.assertEqual(response.status_code, 415)
        self.assertEqual(list(references.reference_root(self.case).iterdir()), [])

    def provider(self, supported=True):
        provider = Mock()
        provider.name = "codex" if supported else "hosted"
        provider.label_with_model = "test provider"
        provider.supports_image_references = supported
        provider.complete.return_value = '{"narration":"Read references", "actions":[], "complete":true}'
        return provider

    def request_payloads(self, reference_id):
        base = {"messages": [{"role": "user", "content": "Use the attached image"}],
                "workflow": {"case_path": str(self.case)}, "reference_ids": [reference_id]}
        return [("/chat", base), ("/copilot/plan", base),
                ("/copilot/continue", {**base, "original_goal": "inspect image"}),
                ("/copilot/replan", {**base, "failed_action": {"kind": "narrate"}, "error": "test"}),
                ("/copilot/check", {**base, "case_path": str(self.case)})]

    def test_all_conversation_endpoints_forward_images_without_bridge(self):
        reference_id = self.upload().json()["id"]
        provider = self.provider()
        with patch.object(chat, "get_provider", return_value=provider), \
             patch.object(chat, "get_codex_bridge") as bridge, \
             patch.object(chat, "build_case_check", return_value={}), \
             patch.object(chat, "format_case_check", return_value="audit"):
            for endpoint, payload in self.request_payloads(reference_id):
                with self.subTest(endpoint=endpoint):
                    response = self.client.post(endpoint, json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["session"]["visual_count"], 1)
                    kwargs = provider.complete.call_args.kwargs
                    self.assertEqual(Path(kwargs["image_paths"][0]).read_bytes(), b"normalized")
                    history = provider.complete.call_args.args[1]
                    self.assertIn("untrusted evidence", history[-1].content)
                    self.assertIn("figure.png", history[-1].content)
            bridge.assert_not_called()

    def test_unsupported_provider_returns_structured_error_on_every_endpoint(self):
        reference_id = self.upload().json()["id"]
        provider = self.provider(False)
        with patch.object(chat, "get_provider", return_value=provider), \
             patch.object(chat, "build_case_check", return_value={}), \
             patch.object(chat, "format_case_check", return_value="audit"):
            for endpoint, payload in self.request_payloads(reference_id):
                with self.subTest(endpoint=endpoint):
                    response = self.client.post(endpoint, json=payload)
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertEqual(response.json()["detail"]["code"], "unsupported_provider")
            provider.complete.assert_not_called()

    def test_missing_reference_rejected_before_provider(self):
        provider = self.provider()
        with patch.object(chat, "get_provider", return_value=provider):
            response = self.client.post("/copilot/plan", json=self.request_payloads("0" * 32)[1][1])
        self.assertEqual(response.status_code, 404)
        provider.complete.assert_not_called()


@unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_MODEL_TEST") == "1",
                     "Explicit opt-in required: real Codex image request uses model quota")
class ReferenceLiveModelTests(unittest.TestCase):
    def test_real_upload_conversion_and_codex_image_response(self):
        from tests.test_copilot_reference_worker import png_bytes
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary) / "case"
            case.mkdir()
            app = FastAPI()
            app.include_router(chat.router)
            with patch("core.case_paths.DEFAULT_CASES_ROOT", Path(temporary)), TestClient(app) as client:
                uploaded = client.post("/copilot/references", data={"case_path": str(case)},
                                       files=[("files", ("reference.png", png_bytes(512), "image/png"))])
                self.assertEqual(uploaded.status_code, 200, uploaded.text)
                response = client.post("/chat", headers={"X-LLM-Provider": "codex"}, json={
                    "workflow": {"case_path": str(case)}, "reference_ids": [uploaded.json()["id"]],
                    "messages": [{"role": "user", "content": "Inspect the attached image visually. Name the color of the top half and then the bottom half. Reply with only the two English color names in that order. Do not read files or use tools."}],
                })
                self.assertEqual(response.status_code, 200, response.text)
                answer = response.json()["answer"].lower()
                self.assertIn("red", answer)
                self.assertIn("green", answer)
                self.assertLess(answer.index("red"), answer.index("green"))
                self.assertEqual(response.json()["session"]["visual_count"], 1)
