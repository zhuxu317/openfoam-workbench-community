import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core import case_access
from core import fm_mesh_publish as mesh


class FMMeshPublishTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.case = root / 'case'
        self.trial = root / 'trial'
        for location in (self.case, self.trial):
            location.mkdir()
            for name in mesh.INPUTS:
                path = location / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name + '\n')
        for region in mesh.REGIONS:
            for name in mesh.MESH_FILES:
                path = self.trial / 'constant' / region / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(region + ':' + name)

    def test_publish_is_complete_and_input_edit_makes_it_stale(self):
        revision = case_access.revision(self.case)
        with patch.object(mesh.case_access, 'check_idle'):
            result = mesh.publish_mesh(self.case, self.trial,
                                       expected_revision=revision, evidence={'gas_strict_check': 'passed'})
        self.assertEqual(result['status'], 'published')
        self.assertEqual(mesh.publication_status(self.case)['status'], 'current')
        self.assertEqual(result['mesh_files'], len(mesh.REGIONS) * len(mesh.MESH_FILES))
        (self.case / mesh.INPUTS[0]).write_text('external edit\n')
        self.assertEqual(mesh.publication_status(self.case)['status'], 'stale')

    def test_existing_constant_is_never_overwritten(self):
        (self.case / 'constant').mkdir()
        revision = case_access.revision(self.case)
        with patch.object(mesh.case_access, 'check_idle'):
            result = mesh.publish_mesh(self.case, self.trial,
                                       expected_revision=revision, evidence={})
        self.assertEqual(result, {'status': 'conflict', 'reason': 'constant_directory_exists'})
        self.assertFalse((self.case / 'constant/polyMesh').exists())

    def test_changed_input_rejected_before_copy(self):
        (self.case / mesh.INPUTS[0]).write_text('different')
        with self.assertRaisesRegex(ValueError, 'differs from audited trial'):
            mesh.publish_mesh(self.case, self.trial,
                              expected_revision=case_access.revision(self.case), evidence={})
        self.assertFalse((self.case / 'constant').exists())

    def test_point_count_reads_native_list_length(self):
        from api.case import _mesh_point_count
        points = self.case / 'constant/polyMesh/points'
        points.parent.mkdir(parents=True)
        points.write_text('FoamFile\n{\n format ascii;\n}\n\n42\n(\n')
        self.assertEqual(_mesh_point_count(self.case), 42)
        points.write_text('FoamFile\n{\n format ascii;\n}\n')
        self.assertIsNone(_mesh_point_count(self.case))

    def test_format_only_rebind_preserves_mesh_evidence(self):
        with patch.object(mesh.case_access, 'check_idle'):
            mesh.publish_mesh(self.case, self.trial,
                              expected_revision=case_access.revision(self.case), evidence={})
        target = self.case / 'system/createPatchDict'
        backup = self.case / '.prepfoam/fm-native-backups/op/system/createPatchDict'
        backup.parent.mkdir(parents=True)
        backup.write_bytes(target.read_bytes())
        target.write_text('formatted patches\n')
        self.assertEqual(mesh.publication_status(self.case)['status'], 'stale')
        with patch.object(mesh.subprocess, 'run', side_effect=[
            SimpleNamespace(stdout=b'old'), SimpleNamespace(stdout=b'new')
        ]):
            with self.assertRaisesRegex(ValueError, 'definitions changed'):
                mesh.rebind_formatted_create_patch(self.case, backup, Path('/usr/bin/foamDictionary'))
        with patch.object(mesh.subprocess, 'run', return_value=SimpleNamespace(stdout=b'same')):
            result = mesh.rebind_formatted_create_patch(self.case, backup, Path('/usr/bin/foamDictionary'))
        self.assertEqual(result['status'], 'current')
        self.assertEqual(mesh.publication_status(self.case)['status'], 'current')

    def test_smoke_receipt_marks_cell_overlap_and_stales_independently(self):
        (self.case / '.prepfoam_configuration.json').write_text('{"schema_version": 2}\n')
        with patch.object(mesh.case_access, 'check_idle'):
            mesh.publish_mesh(self.case, self.trial,
                              expected_revision=case_access.revision(self.case), evidence={})
        log = self.case / 'log.fireFoam.pilot-smoke'
        log.write_text('Selecting injection model RTIModel\n' * 15 +
                       '- selected 1 cell(s)\n' * 4 +
                       'Evolving pyrolysis in region: cardboardRegion\n'
                       'Evolving pyrolysis in region: woodRegion\n' +
                       ''.join(f'Time = {i * 0.00001:g}\n' for i in range(1, 11)) + 'End\n')
        qdot = self.case / '0.0001/Qdot'
        qdot.parent.mkdir()
        qdot.write_text('object      Qdot;\n')
        source = self.case / 'system/fvOptions'
        source.write_text('duration 1;\n' * 4)
        audit = self.case / '.prepfoam/fm-native-evidence/pilot-cell-audit.log'
        audit.parent.mkdir(parents=True)
        audit.write_text(''.join(f'probes : found point {i} in cell {cell}\n'
                                 for i, cell in enumerate((1, 2, 3, 1))))
        receipt = mesh.record_trial_smoke(self.case)
        self.assertEqual(receipt['pilot_unique_cell_count'], 3)
        self.assertEqual(mesh.publication_status(self.case)['smoke_status'], 'current')
        (self.case / '.prepfoam_configuration.json').write_text('{"schema_version": 2, "notes": []}\n')
        self.assertEqual(mesh.publication_status(self.case)['smoke_status'], 'stale')
        (self.case / '.prepfoam_configuration.json').write_text('{"schema_version": 2}\n')
        qdot.write_text('changed')
        self.assertEqual(mesh.publication_status(self.case)['status'], 'current')
        self.assertEqual(mesh.publication_status(self.case)['smoke_status'], 'stale')


if __name__ == '__main__':
    unittest.main()
