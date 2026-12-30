"""Offline trial readback with synthetic logs. No OpenFOAM installation is needed."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.verification import verify_project_trial as reader
from tests import test_project_ventola_trial as ventola


class TrialReadback(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'run #1'
        (self.root / 'mesh').mkdir(parents=True)
        (self.root / 'solve').mkdir()
        (self.root / 'mesh/log.blockMesh').write_text('Build : OPENFOAM=2306\nExec : blockMesh\nEnd\n')

    def channel(self):
        times = [n / 200 for n in range(1, 9)]
        (self.root / 'mesh/log.checkMesh').write_text(
            'Build : OPENFOAM=2306\nExec : checkMesh -allTopology -allGeometry\n'
            'Mesh stats\n points: 975\n cells: 576\nMesh OK.\nEnd\n')
        solver = self.root / 'solve/log.pimpleFoam'
        solver.write_text('Build : OPENFOAM=2306\nExec : pimpleFoam\n' +
                          ''.join(f'Courant Number mean: 0.003 max: 0.008033517328\nTime = {t}\n' for t in times) +
                          'End\n')
        for name, patch_name, heading, value in (
            ('inletQ', 'xmin', 'sum(phi)', -8e-6), ('outletQ', 'xmax', 'sum(phi)', 8.000000005702e-6),
            ('inletP', 'xmin', 'areaAverage(p)', .001528294955444), ('outletP', 'xmax', 'areaAverage(p)', 0),
        ):
            path = self.root / 'solve/postProcessing' / name / '0/surfaceFieldValue.dat'
            path.parent.mkdir(parents=True)
            path.write_text(f'# Region type : patch boundary_{patch_name}\n# Faces : 24\n# Time {heading}\n' +
                            ''.join(f'{t} {value}\n' for t in times))

    def test_metrics_and_hash_identity_are_separate(self):
        self.channel()
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch('subprocess.Popen', side_effect=AssertionError('No subprocess')), redirect_stdout(StringIO()) as out:
            self.assertEqual(0, reader.main([str(self.root), '--kind', 'channel', '--compare', 'DP2']))
            data = json.loads(out.getvalue())
            self.assertTrue(data['comparison']['readings_match'])
            self.assertFalse(data['comparison']['identical_evidence'])
            self.assertEqual(8, data['solve']['steps'])
            self.assertNotIn(str(self.root), out.getvalue())
            self.assertEqual(1, reader.main([str(self.root), '--kind', 'channel', '--compare', 'DP1']))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_invalid_command_and_missing_file_rejected(self):
        self.channel()
        log = self.root / 'mesh/log.blockMesh'
        log.write_text('Build : OPENFOAM=2306\nExec : checkMesh\nEnd\n')
        with self.assertRaises(ValueError):
            reader.verify(self.root, 'channel')
        log.unlink()
        with self.assertRaises(ValueError):
            reader.verify(self.root, 'channel')

    def test_linked_directory_is_rejected(self):
        self.channel()
        outside = self.root.parent / 'another solve'
        (self.root / 'solve').rename(outside)
        (self.root / 'solve').symlink_to(outside, target_is_directory=True)
        with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit) as exc:
            reader.main([str(self.root), '--kind', 'channel'])
        self.assertEqual(2, exc.exception.code)
        self.assertNotIn(str(outside), err.getvalue())

    def test_ventola_uses_internal_monitor_and_both_regions(self):
        (self.root / 'mesh/log.splitMeshRegions').write_text(
            'Build : OPENFOAM=2306\nExec : splitMeshRegions -cellZones -overwrite\nEnd\n')
        (self.root / 'mesh/log.checkMesh').write_text(
            'Build : OPENFOAM=2306\nExec : checkMesh -allRegions -allTopology -allGeometry\n'
            'Mesh stats air\n points: 1459920\n cells: 1407580\nMesh OK.\n'
            'Mesh stats aluminium\n points: 43920\n cells: 33234\nMesh OK.\nEnd\n')
        fixture = ventola.VentolaTrialEvidence()
        fixture.root = self.root / 'solve'
        fixture.mock_logs()
        result = reader.verify(self.root, 'ventola', 'ventola')
        self.assertEqual('aluminium', result['solve']['monitor_scope'])
        self.assertEqual(343.05, result['solve']['max_T_K'])
        self.assertEqual(1440814, result['mesh']['cells'])
        self.assertIn('max_T_K', result['comparison']['different_readings'])
