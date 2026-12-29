from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import case as case_api
from core import blockmesh_import, case_access, case_validation, tutorial_evidence


class TutorialInitializeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="prepfoam-tutorial-init-")
        self.root = Path(self.temp.name)
        self.tutorial_root = self.root / "OpenFOAM-v9999/tutorials"
        self.source = self.tutorial_root / "incompressible/example"
        (self.source / "0").mkdir(parents=True)
        (self.source / "constant").mkdir()
        (self.source / "system").mkdir()
        (self.source / "0/U").write_text("internalField uniform (1 0 0);\n")
        (self.source / "constant/transportProperties").write_text("nu 1e-5;\n")
        (self.source / "system/controlDict").write_text("application simpleFoam;\n")
        (self.source / "system/blockMeshDict").write_text("vertices ();\n")
        (self.source / "log.simpleFoam").write_text("historical result\n")
        (self.source / "10").mkdir()
        (self.source / "10/U").write_text("result\n")
        self.cases = self.root / "cases"
        self.cases.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def chemkin_fixture(self):
        directory = self.source / "chemkin"
        directory.mkdir()
        (directory / "chem.inp").write_bytes(b"ELEMENTS\nH O\nEND\n")
        (directory / "therm.dat").write_bytes(b"THERMO ALL\nC#C\nEND\n")
        (directory / "transportProperties").write_bytes(
            b"FoamFile { format ascii; class dictionary; object transportProperties; }\n")
        (directory / "Allrun").write_text("do not copy")
        (directory / "extra.inp").write_text("do not copy")
        declaration = self.source / "constant/thermophysicalProperties"
        declaration.write_text('CHEMKINFile "<case>/chemkin/chem.inp";\n'
                               'CHEMKINThermoFile "<case>/chemkin/therm.dat";\n'
                               'CHEMKINTransportFile "<case>/chemkin/transportProperties";\n')
        return directory, declaration

    def init_chemkin(self):
        with (patch.object(case_api, "CASES_ROOT", self.cases),
              patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]),
              patch.object(case_api, "case_path_from_name", return_value=self.cases / "copy")):
            return case_api.initialize_from_tutorial(case_api.TutorialInitializeRequest(
                source_case_path=str(self.source), case_name="copy"))

    def test_explicit_chemkin_import_fingerprints_and_reimport(self):
        directory, _ = self.chemkin_fixture()
        expected = {f"chemkin/{name}": hashlib.sha256((directory / name).read_bytes()).hexdigest()
                    for name in ("chem.inp", "therm.dat", "transportProperties")}
        first = self.init_chemkin()
        target = self.cases / "copy"
        self.assertEqual(first["source"]["input_files"], 8)
        self.assertEqual(first["provenance"]["chemkin_sha256"], expected)
        self.assertEqual({p.name for p in (target / "chemkin").iterdir()},
                         {"chem.inp", "therm.dat", "transportProperties"})
        revision, files = case_access.revision_manifest(target)
        portable = case_access.portable_manifest(target)
        setup = case_validation.setup_fingerprint(target)
        for rel, digest in expected.items():
            self.assertEqual(digest, files[rel])
            self.assertEqual(digest, portable["files"][rel])
            self.assertFalse((target / rel).stat().st_mode & 0o111)
        self.assertEqual(first["source"]["source_fingerprint"], blockmesh_import.tutorial_source_fingerprint(target))
        with self.assertRaises(HTTPException) as conflict:
            self.init_chemkin()
        self.assertEqual(conflict.exception.status_code, 409)
        (target / "chemkin/chem.inp").write_bytes(b"ELEMENTS\nO H\nEND\n")
        self.assertNotEqual(first["source"]["source_fingerprint"], blockmesh_import.tutorial_source_fingerprint(target))
        self.assertNotEqual(revision, case_access.revision(target))
        self.assertNotEqual(portable["native_sha256"], case_access.portable_manifest(target)["native_sha256"])
        self.assertNotEqual(setup, case_validation.setup_fingerprint(target))

    def test_undeclared_and_nested_chemkin_inputs_are_not_copied(self):
        _, declaration = self.chemkin_fixture()
        declaration.write_text('// CHEMKINFile "<case>/chemkin/chem.inp";\n'
                               'sub { CHEMKINThermoFile "<case>/chemkin/therm.dat"; }\n')
        self.init_chemkin()
        self.assertFalse((self.cases / "copy/chemkin").exists())

    def test_partial_declaration_copies_only_its_single_named_file(self):
        directory, declaration = self.chemkin_fixture()
        declaration.write_text('CHEMKINFile "<case>/chemkin/chem.inp";\n')
        (directory / "therm.dat").write_text("#include invalid")
        result = self.init_chemkin()
        self.assertEqual(list(result["provenance"]["chemkin_sha256"]), ["chemkin/chem.inp"])
        self.assertEqual([p.name for p in (self.cases / "copy/chemkin").iterdir()], ["chem.inp"])

    def test_changed_or_duplicate_chemkin_declaration_never_publishes_partial_case(self):
        directory, declaration = self.chemkin_fixture()
        initial = declaration.read_text()
        declaration.write_text(initial + initial)
        with self.assertRaises(HTTPException) as raised:
            self.init_chemkin()
        self.assertEqual(raised.exception.status_code, 422)
        declaration.write_text(initial)
        def change_after_inspection(*_args):
            (directory / "chem.inp").write_text("ELEMENTS\nO H\nEND\n")
        with (patch.object(case_api, "_register_installed_source", side_effect=change_after_inspection),
              self.assertRaises(HTTPException) as changed):
            self.init_chemkin()
        self.assertEqual(changed.exception.status_code, 409)
        self.assertEqual(list(self.cases.iterdir()), [])

    def test_chemkin_rejects_untrusted_declarations_and_data_before_publication(self):
        directory, declaration = self.chemkin_fixture()
        text = declaration.read_text()
        for value in ('"../chem.inp"', '"/chemkin/chem.inp"', '"$FOAM_CASE/chemkin/chem.inp"',
                      '"<case>/chemkin/extra.inp"', '"<case>/chemkin/Allrun"', '#include "file"'):
            with self.subTest(value=value), self.assertRaises(HTTPException) as e:
                declaration.write_text(text.replace('"<case>/chemkin/chem.inp"', value))
                self.init_chemkin()
            self.assertEqual(e.exception.status_code, 422)
        declaration.write_text(text)
        path = directory / "chem.inp"
        for content in (b"#!/bin/sh\n", b"ELEMENTS\n\0", b"ELEMENTS\n#codeStream", b"",
                        b"ELEMENTS\n" + b" " * tutorial_evidence.MAX_TEXT_BYTES):
            path.write_bytes(content)
            with self.subTest(data=content[:10]), self.assertRaises(HTTPException) as e:
                self.init_chemkin()
            self.assertEqual(e.exception.status_code, 422)
        path.write_bytes(b"ELEMENTS\nH O\nEND\n")
        path.chmod(0o755)
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        path.chmod(0o644)
        transport = directory / "transportProperties"
        transport.write_text(transport.read_text() + '\n#include "../secret"\n')
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        self.assertFalse((self.cases / "copy").exists())

    def test_linked_or_missing_chemkin_data_cannot_be_imported(self):
        directory, _ = self.chemkin_fixture()
        outside = self.root / "outside"
        outside.write_text("ELEMENTS\nH O\nEND\n")
        path = directory / "chem.inp"
        path.unlink()
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        path.symlink_to(outside)
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        path.unlink()
        os.link(outside, path)
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        path.unlink()
        directory.rename(self.root / "linked")
        directory.symlink_to(self.root / "linked", target_is_directory=True)
        with self.assertRaises(HTTPException):
            self.init_chemkin()
        self.assertFalse((self.cases / "copy").exists())

    def test_import_detects_compact_control_and_missing_restart_fields(self) -> None:
        control = self.source / 'system/controlDict'
        control.write_text('startFrom startTime;startTime 10;application simpleFoam;')
        runtime = {'version': 'v2306', 'bashrc': str(self.root / 'absent')}
        with patch.object(case_api, 'openfoam_identity', return_value=runtime):
            descriptor = case_api._tutorial_descriptor(self.source.resolve())
            self.assertEqual('simpleFoam', descriptor['application'])
            self.assertFalse(descriptor['runtime_available'])
            self.assertEqual('10', descriptor['restart_time'])
            control.write_text('startFrom startTime;startTime 0.0;application simpleFoam;')
            self.assertIsNone(case_api._tutorial_descriptor(self.source.resolve())['restart_time'])

    def test_inspect_reports_source_version_solver_and_mesh_strategy(self) -> None:
        with patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]):
            result = case_api.inspect_tutorial_source(
                case_api.TutorialSourceRequest(source_case_path=str(self.source)),
            )
        self.assertEqual("OpenFOAM-v9999", result["openfoam_version"])
        self.assertEqual("OpenFOAM-v2206", result["runtime_version"])
        self.assertFalse(result["version_match"])
        self.assertEqual("simpleFoam", result["application"])
        self.assertTrue(result["has_blockmesh"])
        self.assertFalse(result["has_polymesh"])
        self.assertEqual(4, result["input_files"])

    def test_generated_polymesh_does_not_change_tutorial_input_identity(self) -> None:
        baseline_files = case_api._tutorial_input_files(self.source)
        baseline_fingerprint = blockmesh_import.tutorial_source_fingerprint(self.source)

        generated = self.source / "constant/solidFuelRegion/polyMesh"
        (generated / "sets").mkdir(parents=True)
        (generated / "points").write_text("generated points\n")
        (generated / "boundary").write_text("generated boundary\n")
        (generated / "sets/region0001").write_text("generated set\n")

        self.assertEqual(baseline_files, case_api._tutorial_input_files(self.source))
        self.assertEqual(
            baseline_fingerprint,
            blockmesh_import.tutorial_source_fingerprint(self.source),
        )

    def test_initialize_copies_only_case_inputs_and_records_provenance(self) -> None:
        target = self.cases / "copy"
        with (
            patch.object(case_api, "CASES_ROOT", self.cases),
            patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]),
            patch.object(case_api, "case_path_from_name", return_value=target),
        ):
            result = case_api.initialize_from_tutorial(
                case_api.TutorialInitializeRequest(
                    source_case_path=str(self.source),
                    case_name="copy",
                ),
            )
        self.assertTrue((target / "system/controlDict").is_file())
        self.assertTrue((target / "constant/transportProperties").is_file())
        self.assertFalse((target / "log.simpleFoam").exists())
        self.assertFalse((target / "10").exists())
        guide = (target / '.prepfoam/reports/case-guide.html').read_text(encoding='utf-8')
        self.assertIn('<h1>copy</h1>', guide)
        self.assertIn('OpenFOAM-v9999', guide)
        provenance = json.loads((target / ".prepfoam/tutorial-source.json").read_text())
        self.assertEqual("server-tutorial-copy", provenance["source"])
        self.assertEqual("OpenFOAM-v9999", provenance["openfoam_version"])
        self.assertEqual(result["source"]["source_fingerprint"], provenance["source_fingerprint"])

    def test_source_outside_configured_roots_is_rejected(self) -> None:
        other = self.root / "outside"
        (other / "constant").mkdir(parents=True)
        (other / "system").mkdir()
        (other / "system/controlDict").write_text("application simpleFoam;\n")
        with (
            patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]),
            self.assertRaises(HTTPException) as raised,
        ):
            case_api.inspect_tutorial_source(
                case_api.TutorialSourceRequest(source_case_path=str(other)),
            )
        self.assertEqual(400, raised.exception.status_code)

    def test_existing_target_is_never_overwritten(self) -> None:
        target = self.cases / "copy"
        target.mkdir()
        marker = target / "keep.txt"
        marker.write_text("owned by user\n")
        with (
            patch.object(case_api, "CASES_ROOT", self.cases),
            patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]),
            patch.object(case_api, "case_path_from_name", return_value=target),
            self.assertRaises(HTTPException) as raised,
        ):
            case_api.initialize_from_tutorial(
                case_api.TutorialInitializeRequest(
                    source_case_path=str(self.source),
                    case_name="copy",
                ),
            )
        self.assertEqual(409, raised.exception.status_code)
        self.assertEqual("owned by user\n", marker.read_text())

    def test_configured_absolute_destination_is_supported_but_other_paths_are_rejected(self) -> None:
        alternate = self.root / "team-cases"
        alternate.mkdir()
        with (
            patch.object(case_api, "CASES_ROOT", self.cases),
            patch.object(case_api, "_tutorial_source_roots", return_value=[self.tutorial_root]),
            patch.object(case_api, "_case_destination_roots", return_value=[self.cases, alternate]),
            patch.object(case_api, "case_path_from_name", return_value=self.cases / "copy"),
        ):
            result = case_api.initialize_from_tutorial(
                case_api.TutorialInitializeRequest(
                    source_case_path=str(self.source),
                    case_name="copy",
                    destination_parent=str(alternate),
                ),
            )
            self.assertEqual(str(alternate / "copy"), result["case_path"])
            with self.assertRaises(HTTPException) as raised:
                case_api.initialize_from_tutorial(
                    case_api.TutorialInitializeRequest(
                        source_case_path=str(self.source),
                        case_name="outside",
                        destination_parent=str(self.root / "outside-destination"),
                    ),
                )
        self.assertEqual(400, raised.exception.status_code)


if __name__ == "__main__":
    unittest.main()
