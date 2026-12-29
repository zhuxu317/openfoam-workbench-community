from __future__ import annotations

import os
import unittest

from scripts.monitor_external_process_resources import (
    process_tree_snapshot,
    vm_hwm_kib,
)


class ExternalProcessResourceMonitorTests(unittest.TestCase):
    def test_current_process_snapshot_has_rss_and_lifetime_hwm(self) -> None:
        snapshot = process_tree_snapshot(os.getpid())
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertIn(os.getpid(), snapshot["pids"])
        self.assertGreater(snapshot["rss_kib"], 0)
        self.assertGreaterEqual(snapshot["sum_process_vm_hwm_kib_upper_bound"], snapshot["rss_kib"])

    def test_missing_process_has_no_snapshot(self) -> None:
        self.assertIsNone(process_tree_snapshot(2_147_483_647))
        self.assertEqual(vm_hwm_kib(2_147_483_647), 0)


if __name__ == "__main__":
    unittest.main()
