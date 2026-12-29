"""Test helpers in isolation, plus a full evidence check if ROTOR37_RUN points to a run."""

import hashlib
import json
import os
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from native import NAMES, WALL
from pilot import ReviewStopped, confirm_step, gate, main, verify_ends
from post import addressing, boundary, measure, relative_mach, residuals, section, station
from profiles import RPM, PITCH, SECTIONS, profile


class PilotTests(unittest.TestCase):
    def test_cad_only_stops_after_import_before_any_mesh_command(self):
        args = SimpleNamespace(guided=True, visible=True, solve=False, cad_only=True, iterations=500)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def imported(folder):
                (folder / 'exchange.json').write_text(json.dumps(dict(faces=9, revision='sample')))
            with patch('pilot.visible_cad') as visible, patch('pilot.ingest', side_effect=imported), \
                    patch('pilot.subprocess') as commands, patch('builtins.input', return_value='next') as decision:
                main(args, root)
            visible.assert_called_once_with(root, guided=True)
            decision.assert_called_once()
            commands.run.assert_not_called()
            commands.Popen.assert_not_called()
            self.assertEqual('imported', json.loads((root / 'status.json').read_text())['stage'])

    def test_review_requires_positive_confirmation(self):
        for value in ('', 'no', 'stop', 'y'):
            with patch('builtins.input', return_value=value), self.assertRaises(ReviewStopped):
                confirm_step('Continue?')
        with patch('builtins.input', side_effect=EOFError), self.assertRaises(ReviewStopped):
            confirm_step('Continue?')
        with patch('builtins.input', return_value='next'):
            confirm_step('Continue?')

    def test_stop_or_edit_during_review_blocks_import_and_execution(self):
        args = SimpleNamespace(guided=True, visible=True, solve=True, cad_only=False, iterations=10)
        for edit in (False, True):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                def decide(prompt):
                    self.assertEqual(json.loads((root / 'status.json').read_text())['next_stage'], 'import')
                    if edit:
                        (root / 'cad/Fluid.step').write_text('changed')
                        return 'next'
                    return 'stop'
                with patch('pilot.visible_cad'), patch('pilot.ingest') as ingest, patch('pilot.subprocess') as commands, \
                        patch('builtins.input', side_effect=decide), self.assertRaises(ValueError if edit else ReviewStopped):
                    main(args, root)
                ingest.assert_not_called()
                commands.run.assert_not_called()
                commands.Popen.assert_not_called()

    def test_rotor_normals_and_swapped_ends(self):
        points = np.array([[x, y, z] for x in (-30., 85.) for y, z in [(0,0), (1,0), (0,1)]])
        m = dict(points=points, inlet=np.array([[0, 2, 1]]), outlet=np.array([[3, 4, 5]]))
        self.assertEqual(verify_ends(m), dict(inlet=1, outlet=1))
        with self.assertRaisesRegex(ValueError, "inlet: expected X"):
            verify_ends({**m, 'inlet': m['outlet']})
        with self.assertRaisesRegex(ValueError, "outlet: inspect"):
            verify_ends({**m, 'outlet': m['outlet'][:, ::-1]})

    def test_geometry(self):
        self.assertEqual(PITCH, 10)
        for item in SECTIONS:
            hp, hs = profile(item)
            self.assertEqual(hp[0], hs[0])
            self.assertEqual(hp[-1], hs[-1])
            for x, y, z in hp + hs:
                self.assertAlmostEqual(np.hypot(y, z), item[0][0] * 25.4)

    def test_independent_mesh_gate(self):
        log = (
            "version=v2606\ncells: 42\nCoupled point location match OK.\n"
            "non-orthogonality Max: 50\nMax skewness = 0.85\n"
            "Min volume = 2e-12. Total volume = 0.123.\nMesh OK.\n"
        )
        self.assertEqual(gate(log, 42)["volume"], 0.123)
        for bad in (
            "Failed 1 mesh checks.\n" + log,
            log.replace("Mesh OK.", ""),
            log.replace("Coupled point", "Other"),
            log.replace("42", "40"),
        ):
            with self.assertRaises(ValueError):
                gate(bad, 42)

    def test_use_first_residual_and_finished_steps_only(self):
        log = (
            "Time = 1\nSolving for p, Initial residual = 1e-3, Final residual = 5e-5\n"
            "Solving for p, Initial residual = 3e-6, Final residual = 0\n"
            "ExecutionTime = 1 s\nTime = 2\nSolving for p, Initial residual = 1"
        )
        self.assertEqual(residuals(log), {1: {"p": 0.001}})

    def test_net_flow_and_positive_flux_weighting(self):
        def patch(spec):
            return "outlet\n{\nvalue " + spec + ";\n}"

        fields = dict(
            U=patch("uniform (0 0 0)"),
            T=patch("uniform 288"),
            p=patch("nonuniform List<scalar>\n3\n(\n100\n200\n500\n)"),
            phi=patch("nonuniform List<scalar>\n3\n(\n1\n3\n-1\n)"),
        )
        self.assertEqual(station(fields, "outlet", np.arange(3)), dict(pt=175, mass=3, reverse=1))

    def test_absolute_to_relative(self):
        self.assertAlmostEqual(
            relative_mach(np.array([[0, 0, 300]]), np.array([280]), np.array([[0, 200, 0]]), 1500)[0], 0
        )

    def test_missing_data_is_not_zero(self):
        with self.assertRaises(ValueError):
            boundary("outlet\n{\ntype calculated;\n}", "outlet", np.array([0]))


@unittest.skipUnless(os.environ.get("ROTOR37_RUN"), "optional real-run evidence")
class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["ROTOR37_RUN"])
        cls.case = cls.root / "cases/Rotor37"
        cls.pilot = json.loads((cls.case / "pilot.json").read_text())
        cls.last = cls.case / str(cls.pilot["iterations"])
        cls.m = np.load(cls.root / "mesh.npz")
        cls.addClassCleanup(cls.m.close)

    def read(self, name):
        return json.loads((self.root / (name + ".json")).read_text())

    def test_exchange(self):
        sha = self.read("cad/cad")["sha256"]
        for path in (self.root / "cad/Fluid.step", self.case / ".prepfoam/freecad/source/Fluid.step"):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sha)
        self.assertEqual(self.read("exchange")["step_sha256"], sha)
        self.assertEqual(self.read("mesh")["step_sha256"], sha)
        faces = self.read("mesh")["workbench_faces"]
        self.assertEqual(set(faces), set(NAMES))
        self.assertEqual(len(set(sum(faces.values(), []))), self.read("exchange")["faces"])

    def test_polymesh(self):
        self.assertEqual(verify_ends(self.m), {key: len(self.m[key]) for key in ('inlet', 'outlet')})
        quality = gate((self.case / "log.checkMesh").read_text(), len(self.m["cells"]))
        self.assertEqual(quality, self.read("quality"))
        self.assertLess(abs(quality["volume"] * 1e9 / self.read("exchange")["mm3"] - 1), 0.001)
        self.assertEqual(len(self.m["periodicLow"]), len(self.m["periodicHigh"]))
        self.assertLess(self.read("mesh")["pair_error_mm"], 1e-5)
        self.assertTrue((self.case / "meshVTK/Rotor37_0/internal.vtu").is_file())

    def test_wall_motion(self):
        self.assertEqual(self.pilot["rpm"], RPM)
        field = (self.last / "U").read_text()
        for key, owner in addressing(self.case, WALL).items():
            xyz = self.m["points"][self.m[key]].mean(1) * 0.001
            expected = np.cross([0 if key == "casing" else RPM * np.pi / 30, 0, 0], xyz)
            np.testing.assert_allclose(boundary(field, key, owner), expected, atol=1e-6)

    def test_pilot_data(self):
        self.assertEqual(self.read("status")["stage"], "complete")
        self.assertEqual(measure(self.last, addressing(self.case)), self.read("history")[-1])
        data = section(self.last, self.m, self.pilot["omega"])
        self.assertEqual(data, self.read("section"))
        log = (self.case / "log.rhoPimpleFoam").read_text()
        self.assertTrue(log.strip().endswith("End"))
        self.assertEqual(len(residuals(log)), self.pilot["iterations"])
        self.assertTrue((self.case / "VTK" / ("Rotor37_" + self.last.name) / "internal.vtu").is_file())


if __name__ == "__main__":
    unittest.main()
