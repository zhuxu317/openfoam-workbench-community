from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import case as case_api  # noqa: E402
from core import example_cases  # noqa: E402
from core.case_access import revision  # noqa: E402
from fastapi import HTTPException  # noqa: E402


class ExampleCaseRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="prepfoam-gallery-")
        self.root = Path(self.temp.name)
        self.registry = self.root / "example-cases.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_user_entry_favorite_and_removal_never_delete_source(self) -> None:
        source = self.root / "internal_case"
        source.mkdir()
        entry = example_cases.upsert_example_case({
            "source_type": "case",
            "case_path": str(source),
            "name": "Internal Case",
        }, self.registry)
        example_cases.set_example_case_favorite(entry["key"], True, self.registry)

        merged, hidden = example_cases.merge_example_case_cards([], self.registry)
        self.assertEqual([], hidden)
        self.assertTrue(merged[0]["favorite"])

        result = example_cases.remove_example_case(entry["key"], self.registry)
        self.assertTrue(result["removed_user_entry"])
        self.assertFalse(result["deleted_from_disk"])
        self.assertTrue(source.is_dir())

    def test_builtin_remove_is_reversible_visibility_preference(self) -> None:
        cards = [{"key": "tutorial_one", "name": "Tutorial One"}]
        result = example_cases.remove_example_case("tutorial_one", self.registry, builtin=True)
        self.assertTrue(result["hidden_builtin"])
        self.assertEqual(([], ["tutorial_one"]), example_cases.merge_example_case_cards(cards, self.registry))

        example_cases.restore_builtin_example_case("tutorial_one", self.registry)
        visible, hidden = example_cases.merge_example_case_cards(cards, self.registry)
        self.assertEqual([], hidden)
        self.assertEqual("tutorial_one", visible[0]["key"])

    def test_unknown_user_reference_does_not_create_orphan_preferences(self) -> None:
        favorite = example_cases.set_example_case_favorite("missing", True, self.registry)
        removed = example_cases.remove_example_case("missing", self.registry)
        self.assertFalse(favorite["found"])
        self.assertFalse(removed["found"])
        self.assertFalse(self.registry.exists())

    def test_registry_is_stable_json_without_runtime_metadata(self) -> None:
        entry = {
            "source_type": "case",
            "case_path": str(self.root / "case"),
            "name": "Case",
        }
        example_cases.upsert_example_case(entry, self.registry)
        first = self.registry.read_bytes()
        example_cases.upsert_example_case(entry, self.registry)
        second = self.registry.read_bytes()
        document = json.loads(self.registry.read_text())
        self.assertEqual(1, document["schema_version"])
        self.assertNotIn("timestamp", self.registry.read_text().lower())
        self.assertEqual(first, second)


class ExampleCaseApiTests(unittest.TestCase):
    def test_gallery_uses_import_source_version_before_workflow_and_binding_for_unversioned_case(self) -> None:
        with tempfile.TemporaryDirectory(prefix='prepfoam-gallery-version-') as directory:
            case = Path(directory).resolve()
            (case / 'system').mkdir()
            (case / 'system/controlDict').write_text('application simpleFoam;\n')
            (case / '.prepfoam').mkdir()
            provenance = case / '.prepfoam/import-provenance.json'
            provenance.write_text(json.dumps({'openfoam_version': 'OpenFOAM Foundation 8'}))
            metadata = {'workflow': {'solverConfig': {'application': 'simpleFoam', 'openfoam_version': 'v2306'}}}
            with patch.object(case_api, '_case_metadata', return_value=metadata):
                self.assertEqual('8', case_api._case_gallery_entry(case)['openfoam_version'])
                provenance.unlink()
                metadata['workflow']['solverConfig'].pop('openfoam_version')
                with patch('core.project_environment.stored', return_value={'binding': {'version': 'v2306'}}):
                    self.assertEqual('v2306', case_api._case_gallery_entry(case)['openfoam_version'])

    def test_native_expression_mesh_can_be_listed_without_legacy_geometry_metadata(self) -> None:
        with tempfile.TemporaryDirectory(prefix='prepfoam-native-gallery-') as directory:
            case = Path(directory) / 'native'
            (case / 'system').mkdir(parents=True)
            (case / 'system/controlDict').write_text('application icoFoam;\n')
            (case / '.prepfoam').mkdir()
            (case / '.prepfoam/tutorial-source.json').write_text(json.dumps({
                'openfoam_version': 'OpenFOAM-v2206', 'source': 'OpenFOAM tutorial',
            }))
            with patch.object(case_api, '_case_metadata', side_effect=ValueError('symbolic vertices')):
                entry = case_api._case_gallery_entry(case)
            self.assertEqual('icoFoam', entry['solver'])
            self.assertEqual('OpenFOAM-v2206', entry['openfoam_version'])
            self.assertTrue(entry['tutorial_derived'])

    def test_registered_cover_is_served_only_for_the_matching_source_revision(self) -> None:
        with tempfile.TemporaryDirectory(prefix='prepfoam-gallery-cover-') as directory:
            root = Path(directory)
            case = root / 'source'
            (case / 'system').mkdir(parents=True)
            (case / 'system/controlDict').write_text('application pimpleFoam;\n')
            registry = root / 'example-cases.json'
            covers = root / 'covers'
            covers.mkdir()
            key = example_cases.example_case_key('case', str(case))
            (covers / f'{key}.png').write_bytes(b'png-cover')
            (covers / f'{key}.json').write_text(json.dumps({
                'case_name': case.name, 'source_revision': revision(case),
                'render_kind': 'inlet_definition',
            }))
            with (patch.object(case_api, 'CASES_ROOT', root),
                  patch.object(case_api, 'COVERS_ROOT', covers),
                  patch.object(case_api, 'validate_case_path', return_value=case),
                  patch.object(example_cases, 'REGISTRY_PATH', registry)):
                request = case_api.GalleryAddRequest(source_type='case', source_path=str(case))
                first = case_api.add_gallery_entry(request)['entry']
                self.assertEqual(f'/case/gallery/cover/{key}?v={revision(case)[:12]}', first['thumbnail_url'])
                self.assertEqual(first['thumbnail_url'], case_api.gallery_state()['user_entries'][0]['thumbnail_url'])
                self.assertEqual(covers / f'{key}.png', Path(case_api.gallery_cover(key).path))
                self.assertEqual(1, len(example_cases.load_example_case_state(registry)['entries']))
                (case / 'system/controlDict').write_text('application buoyantPimpleFoam;\n')
                self.assertEqual('', case_api.gallery_state()['user_entries'][0]['thumbnail_url'])
                with self.assertRaises(HTTPException) as stale:
                    case_api.gallery_cover(key)
                self.assertEqual(404, stale.exception.status_code)
                with self.assertRaises(HTTPException) as escaped:
                    case_api.gallery_cover('../private')
                self.assertEqual(404, escaped.exception.status_code)
                second = case_api.add_gallery_entry(request)['entry']
                self.assertEqual('', second['thumbnail_url'])
                self.assertEqual(1, len(example_cases.load_example_case_state(registry)['entries']))

    def test_null_solver_config_uses_saved_profile_without_duplicate_registration(self) -> None:
        with tempfile.TemporaryDirectory(prefix='prepfoam-gallery-fm-') as directory:
            root = Path(directory)
            case = root / 'fm_draft'
            (case / 'system').mkdir(parents=True)
            (case / 'system/controlDict').write_text('application fireFoam;\n')
            (case / '.viscfd_metadata.json').write_text(json.dumps({'workflow': {'solverConfig': None}}))
            (case / '.prepfoam_configuration.json').write_text(json.dumps({
                'schema_version': 2, 'solver_profile': 'fm-firefoam-v2306',
            }))
            (case / 'log.fireFoam.pilot-smoke').write_text('Time = 1e-05\nTime = 2e-05\nEnd\n')
            registry = root / 'registry.json'
            with (patch.object(case_api, 'validate_case_path', return_value=case),
                  patch.object(example_cases, 'REGISTRY_PATH', registry)):
                request = case_api.GalleryAddRequest(source_type='case', source_path=str(case), title='FM setup')
                first = case_api.add_gallery_entry(request)['entry']
                second = case_api.add_gallery_entry(request)['entry']
            self.assertEqual(first['key'], second['key'])
            self.assertEqual(1, len(example_cases.load_example_case_state(registry)['entries']))
            self.assertEqual('FM FireFOAM', first['foam_distribution'])
            self.assertEqual('v2306', first['openfoam_version'])
            self.assertEqual('fireFoam', first['solver'])
            self.assertIn('2-step startup', first['source_validation_scope'])

    def test_existing_case_is_registered_with_solver_and_tutorial_identity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-gallery-api-") as directory:
            root = Path(directory)
            case = root / "copied_tutorial"
            (case / "system").mkdir(parents=True)
            (case / "constant").mkdir()
            (case / "system/controlDict").write_text("application fireFoam;\n")
            (case / ".prepfoam").mkdir()
            (case / ".prepfoam/tutorial-source.json").write_text(json.dumps({
                "openfoam_version": "OpenFOAM-v2306",
                "source": "server-tutorial-copy",
            }))
            metadata = {
                "workflow": {
                    "solverConfig": {
                        "application": "fireFoam",
                        "profile": "fm-firefoam-v2306",
                    },
                },
            }
            (case / ".viscfd_metadata.json").write_text(json.dumps(metadata))
            registry = root / "registry.json"
            with (
                patch.object(case_api, "validate_case_path", return_value=case),
                patch.object(example_cases, "REGISTRY_PATH", registry),
            ):
                result = case_api.add_gallery_entry(case_api.GalleryAddRequest(
                    source_type="case",
                    source_path=str(case),
                ))
            entry = result["entry"]
            self.assertEqual("user_case", entry["kind"])
            self.assertEqual("Tutorial", entry["badge_label"])
            self.assertTrue(entry["tutorial_derived"])
            self.assertEqual("FM FireFOAM", entry["foam_distribution"])
            self.assertEqual("fireFoam", entry["solver"])
            self.assertEqual("OpenFOAM-v2306", entry["openfoam_version"])


if __name__ == "__main__":
    unittest.main()
