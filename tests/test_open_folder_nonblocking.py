from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.case import (
    OpenFolderRequest,
    _reap_vscode_cli,
    open_case_folder,
)


class OpenFolderNonblockingTests(unittest.TestCase):
    @patch("api.case.threading.Thread")
    @patch("api.case.subprocess.Popen")
    @patch("api.case._active_remote_vscode")
    @patch("api.case._validate_case")
    def test_remote_request_returns_after_process_spawn(
        self,
        validate_case: MagicMock,
        active_remote: MagicMock,
        popen: MagicMock,
        thread: MagicMock,
    ) -> None:
        case = Path("/data/cases/rack")
        executable = Path("/vscode/bin/remote-cli/code")
        socket = Path("/run/user/1/vscode-ipc-current.sock")
        validate_case.return_value = case
        active_remote.return_value = executable, socket
        process = popen.return_value
        process.pid = 1234

        with patch.dict(os.environ, {"SSH_CONNECTION": "client server"}, clear=False):
            response = open_case_folder(OpenFolderRequest(case_path=str(case)))

        self.assertTrue(response.opened)
        self.assertEqual("vscode_remote_ssh", response.mode)
        self.assertIn("Opening requested", response.message)
        command = popen.call_args.args[0]
        environment = popen.call_args.kwargs["env"]
        self.assertEqual([str(executable), "--new-window", str(case)], command)
        self.assertEqual(str(socket), environment["VSCODE_IPC_HOOK_CLI"])
        thread.return_value.start.assert_called_once_with()
        process.wait.assert_not_called()

    @patch("api.case._request_vscode_folder", side_effect=OSError("spawn failed"))
    @patch("api.case._active_remote_vscode")
    @patch("api.case._validate_case")
    def test_spawn_failure_returns_server_path(
        self,
        validate_case: MagicMock,
        active_remote: MagicMock,
        request_folder: MagicMock,
    ) -> None:
        case = Path("/data/cases/rack")
        validate_case.return_value = case
        active_remote.return_value = Path("/vscode/code"), Path("/tmp/vscode.sock")

        with patch.dict(os.environ, {"SSH_CONNECTION": "client server"}, clear=False):
            response = open_case_folder(OpenFolderRequest(case_path=str(case)))

        self.assertFalse(response.opened)
        self.assertEqual(str(case), response.case_path)
        self.assertIn("spawn failed", response.message)

    def test_stuck_cli_is_terminated_without_touching_vscode_server(self) -> None:
        process = MagicMock()
        process.wait.side_effect = [
            __import__("subprocess").TimeoutExpired("code", 15),
            None,
        ]

        _reap_vscode_cli(process)

        process.terminate.assert_called_once_with()
        process.kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
