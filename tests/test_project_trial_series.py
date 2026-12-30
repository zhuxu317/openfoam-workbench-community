import tempfile
from pathlib import Path
import unittest

from core.project_trial_series import series


class TrialSeriesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        self.u = self.logs / 'postProcessing/velocity_samples/0/U'
        self.u.parent.mkdir(parents=True)
        self.thermal = self.logs / 'log.chtMultiRegionSimpleFoam'

    def test_two_fixed_probe_coordinates_and_signed_y_velocity_only(self):
        headers = '# Probe 0 (0.03 0 0)\n# Probe 1 (0.042 0 0)\n# Time\n'
        rows = [f' {n * .002:.3f} (1 -{n}e-3 0) (0 {n}e-4 0)' for n in range(1, 26)]
        data = headers + '\n'.join(rows)
        self.u.write_text(data)
        curve = series(self.logs, 'rotor')
        self.assertEqual([.002, -.001, .0001], curve['samples'][0])
        self.assertEqual([.05, -.025, .0025], curve['samples'][-1])
        self.assertEqual(len(curve['samples']), 25)
        for invalid in [data.rsplit('\n', 1)[0], data.replace('0.042 0', '0.043 0'),
                        data.replace(' 0.010 ', ' 0.006 '), data.replace('1 -9e-3', '1 nan')]:
            self.u.write_text(invalid)
            self.assertIsNone(series(self.logs, 'rotor'))

    def test_solid_log_temperature_range_excludes_air_and_separate_monitor(self):
        rows = [f'Time = {n}\nSolving for fluid region air\nMin/max T:290 298\n'
                f'Solving for solid region aluminium\nMin/max T:{310 + n} {330 + n}'
                for n in range(1, 11)]
        text = '\n'.join(rows) + '\nvolFieldValue ofw_plan_max_T write:\n max(aluminium) of T = 337\nEnd\n'
        self.thermal.write_text(text)
        curve = series(self.logs, 'ventola')
        self.assertEqual(10, len(curve['samples']))
        self.assertEqual([1, 311., 331.], curve['samples'][0])
        self.assertEqual([10, 320., 340.], curve['samples'][-1])
        for invalid in [text[:-5], text.replace('Time = 7', 'Time = 4'), text.replace('aluminium', 'other'),
                        text.replace('312 332', '312 inf'), text.replace('312 332', '332 312'),
                        text.replace('Min/max T:313 333', ''), text.replace('Time = 9', 'Min/max T:318 338\nTime = 9')]:
            self.thermal.write_text(invalid)
            self.assertIsNone(series(self.logs, 'ventola'))

    def test_missing_unknown_or_unreadable_evidence(self):
        for kind in ('other', 'ventola', 'rotor'):
            self.assertIsNone(series(self.logs, kind))
        self.thermal.write_bytes(b'\xff')
        self.assertIsNone(series(self.logs, 'ventola'))
