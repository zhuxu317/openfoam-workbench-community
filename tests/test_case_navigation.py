import tempfile
import unittest
from pathlib import Path

from core.case_navigation import build_case_navigation


class CaseNavigationTests(unittest.TestCase):
    def test_regions_section_uses_saved_topology_and_solver(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            mesh = case / 'constant/polyMesh'
            mesh.mkdir(parents=True)
            boundary = mesh / 'boundary'
            boundary.write_text('1\n(\ninterface { type patch; }\n)')

            def evidence(application):
                navigation = build_case_navigation(case, {'solver': {'application': application}})
                return next(node['sectionEvidence'] for node in navigation['nodes']
                            if node['id'] == 'regions_interfaces')

            self.assertIsNone(evidence('solids4Foam')['required'])
            self.assertEqual(evidence('chtMultiRegionSimpleFoam')['required'], 'multi_region_solver')
            boundary.write_text('2\n(\nAMI1 { type cyclicAMI; neighbourPatch AMI2; }\n'
                                'AMI2 { type cyclicAMI; neighbourPatch AMI1; }\n)')
            coupled = evidence('pimpleFoam')
            self.assertEqual(coupled['required'], 'coupled_patches')
            self.assertEqual(coupled['patches'][0], {'name': 'AMI1', 'type': 'cyclicAMI', 'peer': 'AMI2'})
            (case / 'constant/regionProperties').write_text('regions (fluid (air) solid (aluminium));')
            self.assertEqual(evidence('chtMultiRegionSimpleFoam')['required'], 'multiple_regions')

    def test_stopping_evidence_includes_time_and_residual_controls(self):
        with tempfile.TemporaryDirectory() as root:
            data = build_case_navigation(Path(root))
        node = next(node for node in data['nodes'] if node['id'] == 'stopping_criteria')
        self.assertEqual([ref['path'] for ref in node['refs']], ['system/controlDict', 'system/fvSolution'])
        self.assertTrue(all(ref['status'] == 'missing' for ref in node['refs']))

    def test_registry_order_and_dynamic_models(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            (case / "system").mkdir()
            (case / "system" / "controlDict").write_text("application simpleFoam;\n")
            data = build_case_navigation(case, {"resolvedPhysicsContext": {"effectiveModels": ["turbulence.kOmegaSST", "radiation.fvDOM"]}})
        self.assertEqual(data["registryVersion"], 2)
        self.assertEqual([node["id"] for node in data["nodes"][:16]], [
            "geometry", "mesh", "physics", "regions_interfaces", "boundary_conditions",
            "initial_conditions", "numerics", "run_execution", "stopping_criteria", "monitors",
            "solution_history", "scenes", "plots_reports", "automation", "validation", "tools_provenance",
        ])
        physics = next(node for node in data["nodes"] if node["id"] == "physics")
        self.assertEqual([child["relatedModelId"] for child in physics["children"]], ["turbulence.kOmegaSST", "radiation.fvDOM"])

    def test_missing_and_present_reference_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            (case / "system").mkdir()
            (case / "system" / "controlDict").write_text("application simpleFoam;\n")
            data = build_case_navigation(case)
        refs = {ref["path"]: ref for ref in data["fileRefs"]}
        self.assertEqual(refs["system/controlDict"]["status"], "present")
        self.assertEqual(refs["system/fvSchemes"]["status"], "missing")
        self.assertIn("role", refs["system/controlDict"])

    def test_physics_model_exposes_complete_file_mapping(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            (case / "0").mkdir()
            (case / "constant").mkdir()
            (case / "system").mkdir()
            for relative in ("0/U", "0/p", "0/k", "constant/transportProperties", "constant/turbulenceProperties", "system/fvSchemes", "system/fvSolution"):
                path = case / relative
                path.write_text("/* test fixture */\n")
            data = build_case_navigation(case, {
                "resolvedPhysicsContext": {
                    "effectiveModels": ["transport.newtonian", "turbulence.kOmegaSST"],
                },
            })
        children = {child["relatedModelId"]: child for child in next(node for node in data["nodes"] if node["id"] == "physics")["children"]}
        flow_paths = {ref["path"] for ref in children["transport.newtonian"]["refs"]}
        turbulence_paths = {ref["path"] for ref in children["turbulence.kOmegaSST"]["refs"]}
        self.assertTrue({"0/U", "0/p", "system/fvSchemes", "system/fvSolution"}.issubset(flow_paths))
        self.assertTrue({"0/k", "constant/turbulenceProperties", "system/fvSolution"}.issubset(turbulence_paths))
        self.assertEqual(children["transport.newtonian"]["status"], "present")

    def test_geometry_and_mesh_children_have_semantic_owners(self):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            (case / "system").mkdir()
            (case / "system" / "blockMeshDict").write_text("/* test fixture */\n")
            data = build_case_navigation(case)
        geometry = next(node for node in data["nodes"] if node["id"] == "geometry")
        mesh = next(node for node in data["nodes"] if node["id"] == "mesh")
        self.assertEqual([child["label"] for child in geometry["children"]], [
            "Geometry source", "Regions / topology", "Geometry-related files",
        ])
        self.assertEqual([child["label"] for child in mesh["children"]], [
            "Mesh method", "Mesh controls", "Boundary topology", "Mesh quality", "Mesh-related validation",
        ])


if __name__ == "__main__":
    unittest.main()
