from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import tests.test_codex_bridge as bridge_fixture
from core import case_inspection, plugin_workspace as service
from core import case_access
from core.case_check import saved_case_status
from core.case_validation import record_validation
from tests.test_case_check import _field


def files(case):
    return {p.relative_to(case).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in case.rglob('*') if p.is_file()}


def rack_regression(case):
    """Independent synthetic inputs reproducing the reported rack inconsistencies."""
    poly = case / 'constant/polyMesh'
    poly.mkdir(parents=True, exist_ok=True)
    (poly / 'points').write_text('FoamFile { format ascii; }\n8\n(\n(0 0 0)\n(1 0 0)\n(1 1 0)\n(0 1 0)\n(0 0 1)\n(1 0 1)\n(1 1 1)\n(0 1 1)\n)\n')
    (poly / 'boundary').write_text('FoamFile { format ascii; }\n1\n(\nsolidFuel\n{\ntype mappedWall;\nnFaces 6;\nstartFace 0;\n}\n)\n')
    (case / 'system/controlDict').write_text('application blockMesh;\nendTime 1;\ndeltaT .01;\nwriteInterval .1;\n')
    (case / 'system/fvSolution').write_text('solvers {}\n')
    metadata = {'workflow': {'geometry': {'params': {'source': 'openscad', 'mesh_pending': True,
        'domain_bounds': {'min': [0, 0, 0], 'max': [2, 2, 2]}}},
        'suppression': {'enabled': True, 'surface_film': False, 'sprinklers': [
            {'name': 'head', 'position': [0.5, 0.5, 3], 'parameter_status': 'illustrative_default',
             'defaulted_fields': ['activation_time'], 'source_fields': ['position']}]},
        'sources': [{'name': 'pilot', 'delivery_mode': 'surface_patch', 'patch_name': 'ignitor_1_Inlet',
                     'patch_creation': {'parent_patch': 'Fuel_Cardboard_BoxArray'}}]}}
    (case / '.viscfd_metadata.json').write_text(json.dumps(metadata))
    folder = case / '.prepfoam'; folder.mkdir(exist_ok=True)
    (folder / 'harness-context.json').write_text(json.dumps({'schema_version': 1, 'harness_id': 'rack-test',
        'solver_profile': 'fm-firefoam-v2306', 'mesh_defaults': {'region_topology': {
            'merged_carrier_patch': 'solidFuel', 'solid_region': 'solidFuelRegion', 'film_region': 'filmRegion'}}}))
    (case / 'log.checkMesh').write_text('Mesh OK.\n')
    os.utime(case / 'log.checkMesh', (1, 1))


class CaseInspectionTests(unittest.TestCase):
    setUp = bridge_fixture.CodexBridgeTests.setUp
    pair = bridge_fixture.CodexBridgeTests.pair
    call = bridge_fixture.CodexBridgeTests.call

    def inspect(self):
        return self.call('GET', 'cases/' + self.record['case_id'] + '/check')

    def test_static_snapshot_accepts_alias_but_rejects_escape(self):
        from fastapi import HTTPException
        from core.case_paths import safe_case_file
        before = files(self.case)
        with tempfile.TemporaryDirectory() as root:
            real = Path(root).resolve() / 'tmp'
            real.mkdir()
            alias = real.with_name('alias')
            alias.symlink_to(real, target_is_directory=True)
            for temp in (real, alias):
                with patch.object(tempfile, 'tempdir', str(temp)):
                    response = self.inspect()
                    self.assertEqual(response.status_code, 200, response.text)
            (real / 'outside').symlink_to(real.parent)
            with self.assertRaises(HTTPException) as exc:
                safe_case_file(real, 'outside/file')
            self.assertEqual(exc.exception.status_code, 400)
        self.assertEqual(before, files(self.case))

    def test_rack_findings_are_readonly_and_not_a_mesh_pass(self):
        rack_regression(self.case)
        before = files(self.case)
        with patch('core.llm_providers.CodexProvider.complete', side_effect=AssertionError('No AI')), patch('subprocess.Popen', side_effect=AssertionError('No process')):
            response = self.inspect()
        self.assertEqual(200, response.status_code, response.text)
        data = response.json()
        self.assertEqual(before, files(self.case))
        self.assertEqual('solver', data['preparation_stage'])
        self.assertEqual(0, data['overall']['errors'])
        found = {f['id'] for f in data['findings']}
        self.assertTrue(all(f['impact'] and f['basis'] and f['suggested_action'] for f in data['findings']))
        for expected in ('scene-background-bounds-mismatch', 'mesh-pending-with-existing-mesh',
                         'sprinkler-outside-background:0', 'ignitor-patch-missing:0', 'parent-patch-unresolved:0',
                         'application-is-mesher', 'fvsolution-solvers-empty', 'parameter-provenance-review',
                         'harness-region-not-prepared:solid_region', 'harness-region-not-prepared:film_region'):
            self.assertIn(expected, found)
        self.assertEqual([1, 1, 1], data['mesh']['final_mesh_bounds']['max'])
        self.assertEqual('stale', data['mesh']['log_applicability'])
        self.assertEqual('not_checked', data['mesh']['quality_status'])
        self.assertFalse(data['overall']['qualified_to_run'])
        self.assertNotIn(str(self.root), response.text)
        self.assertEqual([], service.operation_rows())

    def test_geometry_draft_is_preparation_not_solver_failure(self):
        for p in (self.case / 'system').iterdir():
            p.unlink()
        (self.case / 'freeform.scad').write_text('cube([1,1,1]);')
        (self.case / '.viscfd_metadata.json').write_text(json.dumps({'workflow': {'geometry': {'params': {'source': 'openscad'}}}}))
        data = self.inspect().json()
        self.assertEqual('mesh', data['preparation_stage'])
        self.assertEqual('needs_preparation', data['overall']['status'])
        self.assertEqual(0, data['overall']['errors'])

    def test_no_log_and_disk_physics_not_inferred_from_ui(self):
        rack_regression(self.case)
        (self.case / 'log.checkMesh').unlink()
        (self.case / 'constant/reactingCloud1Properties').write_text('active true;')
        data = self.inspect().json()
        self.assertEqual('missing', data['mesh']['log_applicability'])
        finding = next(f for f in data['findings'] if f['id'] == 'suppression-disk-inventory')
        self.assertEqual(['constant/reactingCloud1Properties'], finding['observed']['cloud_dictionaries'])

    def test_missing_patch_field_points_to_exact_saved_input(self):
        rack_regression(self.case)
        field = self.case / '0/U'
        field.parent.mkdir(exist_ok=True)
        field.write_text(_field('U', {'unrelated': 'fixedValue'}))
        before = files(self.case)
        response = self.inspect()
        self.assertEqual(200, response.status_code, response.text)
        issue = next(f for f in response.json()['findings']
                     if f['id'].startswith('field-patch-missing:') and 'solidFuel' in f['observed'])
        self.assertEqual({'section': 'boundary_conditions', 'entity': 'solidFuel',
                          'field': 'U', 'file': '0/U', 'line': field.read_text().splitlines().index('boundaryField') + 1},
                         issue['location'])
        self.assertEqual(before, files(self.case))

    def test_pimple_inlet_missing_u_points_to_field_and_patch(self):
        self.prepare_simple_case()
        (self.case / 'system/controlDict').write_text('application pimpleFoam;\nendTime 1;\ndeltaT .01;\nwriteInterval .1;\n')
        (self.case / 'constant/polyMesh/boundary').write_text(
            'FoamFile { format ascii; }\n1\n(\ninlet\n{\ntype patch;\nnFaces 6;\nstartFace 0;\n}\n)\n')
        field = self.case / '0/U'
        field.write_text(_field('U', {'other': 'fixedValue'}))
        (self.case / '0/p').write_text(_field('p', {'inlet': 'zeroGradient'}))
        before = files(self.case)
        report = self.inspect()
        self.assertEqual(200, report.status_code, report.text)
        issue = next(row for row in report.json()['findings']
                     if row['id'].startswith('field-patch-missing:') and row.get('location', {}).get('entity') == 'inlet')
        self.assertEqual('error', issue['severity'])
        self.assertEqual({'section': 'boundary_conditions', 'entity': 'inlet', 'field': 'U',
                          'file': '0/U', 'line': field.read_text().splitlines().index('boundaryField') + 1},
                         issue['location'])
        self.assertEqual(before, files(self.case))

    def test_opening_workspace_and_rebuilding_context_does_not_invalidate_check(self):
        original = case_inspection.build_case_check
        def refreshing(*args, **kw):
            value = original(*args, **kw)
            agent = self.case / '.prepfoam/agent'
            agent.mkdir(exist_ok=True, parents=True)
            (agent / 'context.json').write_text('{}')
            (agent / 'context.md').write_text('refreshed')
            return value
        with patch.object(case_inspection, 'build_case_check', side_effect=refreshing):
            response = self.inspect()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(case_inspection.evidence_signature(case_inspection.inventory(self.case)),
                         response.json()['evidence_revision'])

    def test_revision_race_is_consistency_failure_without_report(self):
        with patch.object(case_access, 'revision', side_effect=['a' * 64, 'b' * 64]):
            response = self.inspect()
        self.assertEqual(409, response.status_code)
        self.assertEqual('inspection_inputs_changed', response.json()['detail']['code'])
        with service.db() as c:
            self.assertIsNone(service.get(c, 'inspection', self.record['case_id']))

    def test_file_change_during_check_rejected_even_with_same_revision(self):
        original = case_inspection.build_case_check
        def changing(*args, **kw):
            value = original(*args, **kw)
            (self.case / 'log.checkMesh').write_text('new log')
            return value
        with patch.object(case_inspection, 'build_case_check', side_effect=changing):
            self.assertEqual(409, self.inspect().status_code)

    def test_authorization_ids_symlinks_and_limits(self):
        url = '/codex-bridge/cases/' + self.record['case_id'] + '/check'
        self.assertEqual(403, self.client.get(url).status_code)
        self.assertEqual(404, self.call('GET', 'cases/not-a-case/check').status_code)
        outside = self.root / 'private'; outside.write_text('DO NOT LEAK')
        (self.case / '.viscfd_metadata.json').symlink_to(outside)
        r = self.inspect()
        self.assertEqual(403, r.status_code)
        self.assertNotIn('DO NOT LEAK', r.text)
        (self.case / '.viscfd_metadata.json').unlink()
        with patch.object(case_inspection, 'MAX_FILES', 1):
            self.assertEqual(413, self.inspect().status_code)
        self.call('POST', 'revoke/' + self.credentials['identity_id'], {})
        self.assertEqual(403, self.inspect().status_code)

    def test_report_stales_and_same_names_do_not_alias(self):
        rack_regression(self.case)
        report = self.inspect().json()
        before = service.state(self.record['case_id'])
        self.assertEqual('current', before['case_status']['inspection_status'])
        (self.case / 'system/controlDict').write_text('application fireFoam;')
        after = service.state(self.record['case_id'])
        self.assertEqual('stale', after['case_status']['inspection_status'])
        self.assertEqual(self.record['case_id'], report['case_id'])
        self.assertNotEqual(after['revision'], report['input_revision'])

    def test_binary_points_are_not_claimed_as_observed(self):
        rack_regression(self.case)
        (self.case / 'constant/polyMesh/points').write_text('FoamFile { format binary; }')
        self.assertEqual('unsupported', self.inspect().json()['mesh']['final_mesh_bounds']['status'])

    def test_unbound_fresh_log_is_not_pass(self):
        rack_regression(self.case)
        (self.case / 'log.checkMesh').write_text('Mesh OK.\n')
        result = self.inspect().json()
        self.assertEqual('unverified', result['mesh']['log_applicability'])
        self.assertFalse(result['overall']['qualified_to_run'])

    def prepare_simple_case(self):
        rack_regression(self.case)
        (self.case / '.viscfd_metadata.json').write_text('{"workflow": {}}')
        (self.case / '.prepfoam/harness-context.json').unlink()
        (self.case / 'system/controlDict').write_text('application simpleFoam;\nendTime 1;\ndeltaT .01;\nwriteInterval .1;\n')
        (self.case / 'system/fvSolution').write_text('solvers { p { solver PCG; } U { solver smoothSolver; } }')
        (self.case / 'constant/transportProperties').write_text('nu 1e-5;')
        (self.case / 'constant/turbulenceProperties').write_text('simulationType laminar;')
        (self.case / '0').mkdir(exist_ok=True)
        for field in ('U', 'p'):
            (self.case / '0' / field).write_text(_field(field, {'solidFuel': 'zeroGradient'}))

    def test_prepared_inputs_clear_static_rules_without_claiming_run_readiness(self):
        self.prepare_simple_case()
        record_validation(self.case, 'simpleFoam', 'synthetic-test-record', 'fixture-only')
        before = files(self.case)
        data = self.inspect().json()
        self.assertEqual('validation', data['preparation_stage'])
        self.assertEqual('static_checks_clear', data['overall']['status'], data['findings'])
        self.assertEqual('current', data['recorded_validation']['status'])
        self.assertEqual('recorded_inputs_current', data['mesh']['synchronization'])
        self.assertFalse(data['overall']['qualified_to_run'])
        self.assertEqual(before, files(self.case))
        (self.case / '0/p').write_text(_field('p', {'solidFuel': 'fixedValue'}))
        self.assertEqual('stale', self.inspect().json()['recorded_validation']['status'])

    def test_current_validation_cannot_override_scene_conflict(self):
        rack_regression(self.case)
        record_validation(self.case, 'blockMesh', 'synthetic-test-record', 'fixture-only')
        data = self.inspect().json()
        self.assertEqual('current', data['recorded_validation']['status'])
        self.assertEqual('configuration_conflict', data['mesh']['synchronization'])

    def test_published_mesh_hashes_override_stale_scene_pending_flag(self):
        rack_regression(self.case)
        published = {'status': 'current', 'evidence': {
            'gas_strict_check': 'passed', 'solid_mapping': 'passed',
            'solid_strict_3d_determinant': 'not_applicable_to_1d_columns',
        }}
        with patch.object(case_inspection, 'publication_status', return_value=published):
            data = self.inspect().json()
        self.assertEqual('recorded_inputs_current', data['mesh']['synchronization'])
        self.assertEqual('gas_strict_passed_1d_mapping_passed', data['mesh']['quality_status'])
        self.assertEqual('current', data['mesh']['publication_status'])
        self.assertNotIn('mesh-pending-with-existing-mesh', {f['id'] for f in data['findings']})
        self.assertFalse(data['overall']['qualified_to_run'])

    def test_missing_field_boundary_is_blocker_and_meanings_stay_separate(self):
        self.prepare_simple_case()
        (self.case / '0/U').write_text(_field('U', {}))
        data = self.inspect().json()
        self.assertEqual('blocked', data['overall']['status'])
        boundary = data['boundaries'][0]
        self.assertEqual('mappedWall', boundary['mesh_patch_type'])
        self.assertIsNone(boundary['semantic_role'])
        self.assertEqual('missing_references', boundary['field_status'])
        self.assertIsNone(boundary['field_conditions']['U'])
        self.assertIsNotNone(service.state(self.record['case_id'])['case_status']['primary_blocker'])

    def test_replacing_log_stales_report_even_without_changing_solver_inputs(self):
        rack_regression(self.case)
        self.inspect()
        revision = case_access.revision(self.case)
        (self.case / 'log.checkMesh').write_text('Failed 1 mesh checks.\n')
        self.assertEqual(revision, case_access.revision(self.case))
        self.assertEqual('stale', service.state(self.record['case_id'])['case_status']['inspection_status'])

    def test_bad_saved_metadata_cannot_silently_become_empty_workflow(self):
        for content in ('{', '[]', '{"workflow": []}', '{"workflow": {"suppression": []}}',
                        '{"workflow": {"sources": [4]}}', '{"workflow": {"labels": "wall"}}',
                        '{"workflow": {"geometry": {"params": {"cell_size": NaN}}}}'):
            with self.subTest(content=content):
                (self.case / '.viscfd_metadata.json').write_text(content)
                before = files(self.case)
                response = self.inspect()
                self.assertEqual(422, response.status_code, response.text)
                self.assertEqual('invalid_saved_metadata', response.json()['detail']['code'])
                self.assertEqual(before, files(self.case))

    def test_oversized_points_are_not_read_and_do_not_hide_existing_mesh(self):
        rack_regression(self.case)
        with patch.object(case_inspection, 'MAX_POINTS', 8):
            data = self.inspect().json()
        self.assertTrue(data['mesh']['exists'])
        self.assertEqual('solver', data['preparation_stage'])
        self.assertEqual('not_checked', data['mesh']['final_mesh_bounds']['status'])
        self.assertIn('constant/polyMesh/points', [f.get('source') for f in data['not_checked']])

    def test_oversized_initial_field_is_explicitly_not_checked(self):
        self.prepare_simple_case()
        (self.case / '0/ph_rgh').write_text('x' * (case_inspection.MAX_TEXT + 1))
        data = self.inspect().json()
        self.assertIn('0/ph_rgh', [f.get('source') for f in data['not_checked']])
        self.assertFalse(data['overall']['qualified_to_run'])

    def test_legacy_blockmesh_stack_dimensions_are_valid_metadata(self):
        (self.case / '.viscfd_metadata.json').write_text(json.dumps({'workflow': {'geometry': {'stack': [0, 0, 0]}}}))
        self.assertEqual(200, self.inspect().status_code)


if __name__ == '__main__':
    unittest.main()
