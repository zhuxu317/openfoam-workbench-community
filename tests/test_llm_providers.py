from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.llm_providers import ChatMessage, CodexProvider
from core import llm_providers
from api import vision


class CodexProviderTests(unittest.TestCase):
    def test_only_codex_can_be_selected_without_provider_fallback(self):
        provider = CodexProvider('/unused/codex')
        with patch.dict(llm_providers._REGISTRY, {'codex': provider}, clear=True):
            for name in (None, '', 'codex'):
                self.assertIs(provider, llm_providers.get_provider(name))
            for name in ('hosted', 'claude-code', 'other'):
                with self.assertRaises(HTTPException) as error:
                    llm_providers.get_provider(name)
                self.assertEqual(422, error.exception.status_code)
                self.assertEqual('unsupported_provider', error.exception.detail['code'])

    def test_missing_codex_is_unavailable_not_alternative_provider(self):
        with patch.dict(llm_providers._REGISTRY, {}, clear=True), patch.object(llm_providers, '_first_binary_on_path', return_value=None):
            self.assertEqual([], llm_providers.available_providers())
            with self.assertRaises(HTTPException) as error:
                llm_providers.get_provider()
            self.assertEqual(503, error.exception.status_code)
            self.assertEqual('codex_unavailable', error.exception.detail['code'])

    def test_large_prompt_is_sent_over_stdin(self) -> None:
        process = MagicMock()
        process.communicate.return_value = ("response", "")
        process.returncode = 0
        system = "S" * 200_000
        history = [ChatMessage(role="user", content="How do I use this software?")]

        provider = CodexProvider("/tmp/codex")
        with (
            patch.object(provider, "resolve_options", return_value=("gpt-test", "high", False)),
            patch("core.llm_providers.subprocess.Popen", return_value=process) as popen,
        ):
            result = provider.complete(system, history, timeout=30)

        command = popen.call_args.args[0]
        self.assertEqual("-", command[-1])
        self.assertLess(sum(len(str(item)) for item in command), 1_000)
        self.assertEqual("response", result)
        prompt = process.communicate.call_args.kwargs["input"]
        self.assertIn(system, prompt)
        self.assertIn("How do I use this software?", prompt)
        self.assertEqual(30, process.communicate.call_args.kwargs["timeout"])
        self.assertEqual(-1, popen.call_args.kwargs["stdin"])


class CodexImageAnalysisTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(vision.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_image_calls_codex_in_worker_and_removes_temporary_reference(self):
        observed = []
        def complete(system, messages, **options):
            self.assertEqual('Inspect this', messages[0].content)
            source = Path(options['image_paths'][0])
            observed.append(source)
            self.assertEqual(b'image-bytes', source.read_bytes())
            self.assertEqual('test-model', options['model'])
            self.assertEqual('high', options['reasoning_effort'])
            self.assertTrue(options['fast_mode'])
            return 'Observed geometry'
        provider = MagicMock(default_model='default-model')
        provider.complete.side_effect = complete
        with patch.object(vision, 'get_provider', return_value=provider):
            response = self.client.post('/vision/analyze', files={'image': ('image.png', b'image-bytes', 'image/png')},
                data={'prompt': 'Inspect this'}, headers={'X-LLM-Model': 'test-model', 'X-LLM-Reasoning': 'high', 'X-LLM-Fast': 'true'})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('test-model', response.json()['model'])
        self.assertEqual('Observed geometry', response.json()['answer'])
        self.assertEqual(1, provider.complete.call_count)
        self.assertFalse(observed[0].exists())

    def test_upload_validation_precedes_provider_and_errors_cleanup(self):
        with patch.object(vision, 'get_provider') as provider:
            for data, content_type, status in ((b'', 'image/png', 400), (b'file', 'text/plain', 415), (b'x' * 10_000_001, 'image/png', 413)):
                response = self.client.post('/vision/analyze', files={'image': ('image', data, content_type)}, data={'prompt': 'Inspect'})
                self.assertEqual(status, response.status_code)
            provider.assert_not_called()
        observed = []
        def failed(*args, **kwargs):
            observed.append(Path(kwargs['image_paths'][0]))
            raise RuntimeError('test provider failure')
        with patch.object(vision, 'get_provider', return_value=MagicMock(complete=failed)):
            response = self.client.post('/vision/analyze', files={'image': ('image.png', b'bytes', 'image/png')}, data={'prompt': 'Inspect'})
        self.assertEqual(502, response.status_code)
        self.assertFalse(observed[0].exists())


if __name__ == "__main__":
    unittest.main()
