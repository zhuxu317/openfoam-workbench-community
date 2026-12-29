import errno
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import quickstart


@unittest.skipUnless(os.name == 'posix', 'Quickstart runs on POSIX')
class QuickStartTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.frontend = self.root / 'frontend'
        self.frontend.mkdir()
        self.config = self.root / '.workbench-machine.json'
        self.marker = self.root / '.workbench-web-installing'
        self.venv = self.root / '.venv'
        paths = patch.multiple(quickstart, ROOT=self.root, CONFIG=self.config,
                               PYTHON=self.venv / 'bin/python', FRONTEND=self.frontend)
        paths.start()
        self.addCleanup(paths.stop)

    @patch('scripts.quickstart.subprocess.run')
    def test_existing_config_prevents_any_install(self, run):
        self.config.write_text('user configuration')
        quickstart.install()
        run.assert_not_called()
        self.assertEqual(self.config.read_text(), 'user configuration')

    @patch('scripts.quickstart.subprocess.run')
    def test_unknown_existing_directory_is_not_rebuilt(self, run):
        self.venv.mkdir()
        with self.assertRaisesRegex(ValueError, 'fresh folder'):
            quickstart.install()
        self.assertFalse(self.marker.exists())
        self.marker.write_text('unrelated installation')
        with self.assertRaisesRegex(ValueError, 'another folder'):
            quickstart.install()
        run.assert_not_called()

    @patch('scripts.quickstart.subprocess.run')
    def test_interrupted_install_can_resume_in_place(self, run):
        run.side_effect = [None, subprocess.CalledProcessError(1, 'pip')]
        with self.assertRaises(subprocess.CalledProcessError):
            quickstart.install()
        self.assertTrue(self.marker.exists())
        self.venv.mkdir()
        run.reset_mock(side_effect=True)
        quickstart.install()
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[2][:2], ['npm', 'ci'])
        self.assertEqual(commands[3], ['npm', 'run', 'build'])
        self.assertIn('init', commands[4])
        self.assertEqual(len(commands), 5)
        self.assertFalse(self.marker.exists())

    @patch('scripts.quickstart.subprocess.run')
    def test_retry_does_not_follow_redirected_installation(self, run):
        self.marker.write_text(str(self.root))
        (self.frontend / 'dist').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            quickstart.install()
        run.assert_not_called()

    def test_occupied_ports_fall_back_to_distinct_loopback_ports(self):
        with socket.socket() as web, socket.socket() as api:
            for sock, port in ((web, 5173), (api, 8000)):
                try:
                    sock.bind(('127.0.0.1', port))
                except OSError as error:
                    if error.errno != errno.EADDRINUSE:
                        raise
            ports = quickstart.ports()
            self.assertEqual(len(set(ports)), 2)
            self.assertFalse({5173, 8000}.intersection(ports))
