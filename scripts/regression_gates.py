#!/usr/bin/env python3
"""Portable fast/core gates; environment integration is deliberately opt-in."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BACKEND_TESTS = [
    'tests.test_import_entrypoints',
    'tests.test_release_contract',
    'tests.test_quickstart',
    'tests.test_freeform_mesh_location',
    'tests.test_layered_solid',
    'tests.test_snappy_default_dictionaries',
    'tests.test_result_runs',
    'tests.test_transactional_vtk',
    'tests.test_transactional_import',
    'tests.test_blockmesh_import.OfflineBlockMeshCharacterizationTests',
    'tests.test_case_configuration.ConfigurationTests.test_declared_multi_region_case_is_listed_and_requires_every_regional_mesh',
    'tests.test_plugin_packaging',
    'tests.test_channel_teaching',
    'tests.test_channel_verification',
    'tests.test_surface_region_authoring',
    'tests.test_surface_partitions',
    'tests.test_project_environment',
    'tests.test_action_contract',
    'tests.test_native_startup',
    'tests.test_managed_native_admission',
    'tests.test_managed_native_owner',
    'tests.test_managed_native_api',
    'tests.test_managed_native_source',
    'tests.test_managed_blockmesh',
    'tests.test_managed_blockmesh_api',
    'tests.test_native_supervision.NativeSupervisionTests.test_concurrent_stop_and_result_updates_do_not_lose_control_state',
    'tests.test_native_supervision.NativeSupervisionTests.test_stale_pre_ack_observation_cannot_finish_fresh_supervisor_claim',
    'tests.test_native_supervision.NativeSupervisionTests.test_legacy_jobs_listing_does_not_expose_native_control_record',
    'tests.test_process_evidence',
    'tests.test_native_cancel',
    'tests.test_openfoam_compatibility',
    'tests.test_custom_systems',
    'tests.test_solver_systems',
    'tests.test_parameter_studies',
    'tests.test_turbomachinery',
    'tests.test_runtime_solver_catalog',
    'tests.test_compute_queue',
    'tests.test_compute_pool_policy',
    'tests.test_compute_pool_migrate',
    'tests.test_owned_unit',
    'tests.test_post_processing',
    'tests.test_engineering_metrics',
    'tests.test_physics_presets',
    'tests.test_ventola_mesh',
    'tests.test_status_assessment',
    'tests.test_cht_verification',
    'tests.test_case_check.CaseCheckTests.test_compact_boundary_uses_explicit_patch_before_shared_selector',
    'tests.test_case_check.CaseCheckTests.test_patch_group_wins_over_wildcard_but_an_unmatched_patch_stays_missing',
    'tests.test_study_documents',
    'tests.test_region_model',
    'tests.test_case_fields',
    'tests.test_simulation_plan',
    'tests.test_solver_review',
    'tests.test_case_schematic',
    'tests.test_project_diagrams',
    'tests.test_case_guide',
    'tests.test_tutorial_initialize',
    'tests.test_tutorial_projects',
    'tests.test_interactive_plan',
    'tests.test_channel_plan',
    'tests.test_verify_project_trial',
    'tests.test_project_guided_plan',
    'tests.test_tutorial_plan_inputs',
    'tests.test_project_trial_series',
    'tests.test_rotor_plan',
    'tests.test_project_ventola_trial',
    'tests.test_rotor_trial_surface',
    'tests.test_ventola_trial_surface',
    'tests.test_project_car_cad',
    'tests.test_project_channel_trial',
    'tests.test_project_brief',
    'tests.test_tutorial_runs',
    'tests.test_tutorial_initialize.TutorialInitializeTests.test_import_detects_compact_control_and_missing_restart_fields',
    'tests.test_geometry_session_versions',
    'tests.test_geometry_operations',
    'tests.test_geometry_source.SourceSyntaxTests',
    'tests.test_geometry_mesh.PlanTests',
    'tests.test_geometry_parameter_units',
    'tests.test_yacv_vendor',
    'tests.test_rans_step',
    'tests.test_settings_suggestions.SettingsSchemaTests',
    'tests.test_settings_suggestions.SelectedAdviceTests',
    'tests.test_persistent_jobs.PersistentJobRegistryTests',
    'tests.test_case_configuration.ConfigurationTests.test_execution_settings_preview_save_readback_and_conflict',
    'tests.test_case_configuration.ConfigurationTests.test_cad_boundary_sets_preview_save_and_geometry_revision_guards',
    'tests.test_case_configuration.ConfigurationTests.test_cad_boundary_sets_reject_ambiguous_and_managed_targets',
    'tests.test_case_configuration.ConfigurationTests.test_execution_settings_strict_schema_and_old_cases',
    'tests.test_case_configuration.ConfigurationTests.test_external_file_observation_and_precommit_conflict',
    'tests.test_case_configuration.ConfigurationTests.test_solver_selection_invalid_and_stale_revision_do_not_write',
    'tests.test_case_configuration.ConfigurationTests.test_paths_code_metadata_and_symlink_rejected',
    'tests.test_case_configuration.ConfigurationTests.test_multifile_failure_compensates_and_does_not_claim_success',
    'tests.test_interaction_sessions',
    'tests.test_native_preview',
    'tests.test_settings_suggestions.ReferenceResolutionTests.test_project_environment_reference_reads_saved_settings_and_detects_an_independent_edit',
    'tests.test_codex_bridge.CodexBridgeTests.test_workspace_and_symlink_scope',
    'tests.test_codex_bridge.CodexBridgeTests.test_native_startup_preview_catalog_and_task_ownership_remain_scoped',
    'tests.test_codex_bridge.CodexBridgeTests.test_input_allowlist_and_symlink',
    'tests.test_codex_bridge.CodexBridgeTests.test_checkpoint_tracks_only_its_own_sidecar_as_workbench',
    'tests.test_codex_bridge.CodexBridgeTests.test_ui_checkpoint_uses_same_revision_guard',
]
FAST = [
    ('i18n-resources', 'frontend', ['node', 'scripts/checkI18n.mjs']),
    ('i18n-audit', 'frontend', ['node', 'scripts/auditI18n.mjs']),
    ('system-catalog', '.', [sys.executable, 'scripts/export_system_catalog.py', '--check']),
    ('frontend-units', 'frontend', ['npm', 'run', 'test:unit']),
    ('frontend-typecheck', 'frontend', ['npm', 'run', 'typecheck']),
    ('frontend-build', 'frontend', ['npm', 'run', 'build']),
    ('backend-portable', '.', [sys.executable, '-m', 'unittest', *BACKEND_TESTS]),
    ('plugin-transport', 'plugins/openfoam-workbench', ['npm', 'test']),
]
CORE = [
    ('core-ui', 'frontend', ['npm', 'run', 'test:ui:core', '--', '--reporter=line']),
    ('offline-demos', 'frontend', ['node', 'tests/demo-gallery.mjs']),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tier', choices=['fast', 'core', 'backend', 'environment'])
    parser.add_argument('--artifacts', type=Path)
    parser.add_argument('--list', action='store_true')
    args = parser.parse_args()
    if args.tier == 'environment':
        print('Opt-in environment/native commands and required disposable fixtures: docs/TESTING.md.\n'
              'Measurement entry: npm --prefix frontend run test:ui:measurement. No environment job is launched by this runner.')
        return 0
    commands = FAST if args.tier == 'fast' else CORE if args.tier == 'core' else [next(row for row in FAST if row[0]=='backend-portable')]
    if args.list:
        print(json.dumps([{'name': name, 'cwd': cwd, 'command': cmd} for name, cwd, cmd in commands], indent=2))
        return 0
    artifacts = (args.artifacts or Path(tempfile.mkdtemp(prefix='prepfoam-gates-'))).resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / 'tmp').mkdir(exist_ok=True)
    environment = os.environ.copy()
    environment.update(PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(artifacts / 'tmp'),
                       PREPFOAM_JOB_DB=str(artifacts / 'jobs.sqlite3'),
                       PREPFOAM_CASE_SAVE_EVIDENCE=str(artifacts / 'ui'))
    records = []
    for name, directory, cmd in commands:
        log = artifacts / (name + '.log')
        started = time.monotonic()
        with log.open('w') as output:
            try:
                exit_code = subprocess.run(cmd, cwd=ROOT / directory, env=environment,
                                           stdout=output, stderr=subprocess.STDOUT).returncode
            except OSError as error:
                output.write(str(error) + '\n')
                exit_code = 127
        elapsed = round(time.monotonic() - started, 3)
        records.append({'name': name, 'cwd': directory, 'command': cmd, 'exit': exit_code,
                        'duration_seconds': elapsed, 'log': str(log)})
        (artifacts / 'results.json').write_text(json.dumps(records, indent=2) + '\n')
        print(f'{name}: exit {exit_code}, {elapsed}s; {log}', flush=True)
        if exit_code:
            print(log.read_text()[-5000:])
            return exit_code
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
