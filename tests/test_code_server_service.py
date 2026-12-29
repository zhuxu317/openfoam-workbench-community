from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('workbench_code_server',
    Path(__file__).resolve().parents[1] / 'scripts/workbench_code_server.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class CodeServerServiceTests(unittest.TestCase):
    def test_managed_install_is_loopback_password_protected_and_non_destructive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); cases = root / 'cases'; cases.mkdir()
            config = root / 'config/code-server.yaml'; unit = root / 'unit/openfoam-workbench-code-server.service'
            arguments = ['workbench_code_server.py', 'install', '--port', '8680', '--workspace-root', str(cases)]
            with patch.object(module, 'CONFIG', config), patch.object(module, 'UNIT', unit), \
                    patch.object(module, 'binary_path', return_value=(Path('/usr/bin/code-server'), '4.23.1')), \
                    patch.object(module, 'run') as systemctl, patch.object(sys, 'argv', arguments):
                module.main()
                self.assertIn('bind-addr: 127.0.0.1:8680', config.read_text())
                self.assertIn('auth: password', config.read_text())
                self.assertEqual(config.stat().st_mode & 0o777, 0o600)
                self.assertIn(str(cases), unit.read_text())
                self.assertNotIn('password:', unit.read_text())
                with self.assertRaises(SystemExit):
                    module.main()
                self.assertEqual(systemctl.call_count, 2)
            with patch.object(module, 'CONFIG', config), patch.object(module, 'UNIT', unit), \
                    patch.object(module, 'run') as systemctl, patch.object(sys, 'argv', ['tool', 'remove']):
                module.main()
                self.assertFalse(unit.exists())
                self.assertTrue(config.exists())
                self.assertEqual(systemctl.call_count, 2)
