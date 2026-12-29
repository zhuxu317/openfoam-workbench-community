import unittest

from backend.core.solver_pause import update_stop_at


class SolverPauseTests(unittest.TestCase):
    def test_replaces_existing_stop_at_once(self):
        source = 'application fireFoam;\nstopAt endTime;\nstopAt endTime;\n'
        self.assertEqual(
            update_stop_at(source, 'writeNow'),
            'application fireFoam;\nstopAt writeNow;\nstopAt endTime;\n',
        )

    def test_appends_stop_at_when_dictionary_has_none(self):
        self.assertEqual(
            update_stop_at('application fireFoam;\n', 'nextWrite'),
            'application fireFoam;\n\nstopAt nextWrite;\n',
        )

    def test_preserves_existing_body_and_only_changes_first_entry(self):
        source = 'stopAt adjustableRunTime;\nwriteControl timeStep;\n'
        updated = update_stop_at(source, 'nextWrite')
        self.assertIn('writeControl timeStep;', updated)
        self.assertEqual(updated.count('stopAt'), 1)


if __name__ == '__main__':
    unittest.main()
