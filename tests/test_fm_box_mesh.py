import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core.case_configuration import Configuration, GeometryGroup
from core.fm_box_mesh import plan, plan_interface_trial


def sample(boxes=None):
    return Configuration.model_validate({
        'geometry': {
            'domain_min_m': [-2, -2, 0], 'domain_max_m': [2, 2, 3],
            'boxes': boxes if boxes is not None else [
                {'name': 'Carton_A', 'position_m': [-1, -1, 0.2],
                 'size_m': [1, 1, 1], 'purpose': 'visual'},
                {'name': 'Pallet_A', 'position_m': [-1, -1, 0],
                 'size_m': [1, 1, 0.2], 'purpose': 'visual'},
            ],
        },
    })


class FmBoxMeshTests(unittest.TestCase):
    def test_visual_envelopes_require_explicit_trial_promotion(self):
        with self.assertRaisesRegex(ValueError, 'explicit trial promotion'):
            plan(sample())

    def test_metric_deck_is_deterministic_and_not_solver_preparation(self):
        files, evidence = plan(sample(), promote_visual=True)
        self.assertEqual(files, plan(sample(), promote_visual=True)[0])
        self.assertEqual(set(files), {'system/blockMeshDict', 'system/snappyHexMeshDict',
                                      'system/controlDict', 'system/fvSchemes', 'system/fvSolution',
                                      'system/createPatchDict'})
        self.assertIn('Carton_A { type searchableBox;', files['system/snappyHexMeshDict'])
        self.assertIn('Pallet_A { type searchableBox;', files['system/snappyHexMeshDict'])
        self.assertIn('hex (0 1 3 2 4 5 7 6) (20 20 15)', files['system/blockMeshDict'])
        self.assertFalse(evidence['physics_prepared'])
        self.assertEqual(evidence['box_count'], 2)

    def test_conformal_flue_uses_explicit_y_planes_and_three_cells(self):
        files, evidence = plan(sample(), promote_visual=True, central_flue_y=(-0.075, 0.075),
                               central_flue_cells=3)
        block = files['system/blockMeshDict']
        self.assertIn('(-2 -0.075 0)', block)
        self.assertIn('(-2 0.075 0)', block)
        self.assertIn('(20 3 15) simpleGrading', block)
        self.assertEqual(block.count('    hex ('), 3)
        self.assertEqual(evidence['central_flue_y_m'], (-0.075, 0.075))
        with self.assertRaisesRegex(ValueError, 'strictly inside'):
            plan(sample(), promote_visual=True, central_flue_y=(-3, 0.075))

    def test_group_members_become_explicit_patch_sources(self):
        config = sample().model_copy(update={
            'geometry_groups': [
                GeometryGroup(group_id='CardboardBodies', name='Cardboard', member_ids=['Carton_A']),
            ],
        })
        files, evidence = plan(config, promote_visual=True)
        self.assertIn('name CardboardBodies;', files['system/createPatchDict'])
        self.assertIn('patches\n        (\n            Carton_A\n        );', files['system/createPatchDict'])
        self.assertIn('OpenFOAM: The Open Source CFD Toolbox', files['system/createPatchDict'])
        self.assertEqual(evidence['geometry_group_patches'], ['CardboardBodies'])

    def test_interface_trial_uses_explicit_material_mapping_and_units(self):
        data = sample().model_dump(mode='json')
        data['geometry_groups'] = [
            {'group_id': 'CardboardBodies', 'name': 'Cardboard', 'member_ids': ['Carton_A']},
            {'group_id': 'WoodBodies', 'name': 'Wood', 'member_ids': ['Pallet_A']},
        ]
        data['materials'] = [
            {'name': name, 'parameters': {
                'geometry_group': {'value': group, 'status': 'user'},
                'solid_region': {'value': region, 'status': 'user'},
                'thickness': {'value': thickness, 'unit': 'm', 'status': 'user'},
            }}
            for name, group, region, thickness in (
                ('Cardboard', 'CardboardBodies', 'cardboardRegion', 0.02),
                ('Wood', 'WoodBodies', 'woodRegion', 0.025),
            )
        ]
        config = Configuration.model_validate(data)
        files, evidence = plan_interface_trial(config)
        self.assertIn('source patchToFace;', files['system/topoSetDict.fuelInterfaces'])
        self.assertIn('faceZones (CardboardBodies)', files['system/extrudeToRegionMeshDict.cardboardRegion'])
        self.assertEqual([row['region'] for row in evidence['region_interfaces']],
                         ['cardboardRegion', 'woodRegion'])
        data['materials'][1]['parameters']['thickness']['unit'] = 'mm'
        with self.assertRaisesRegex(ValueError, 'Wrong unit'):
            plan_interface_trial(Configuration.model_validate(data))

    def test_overlapping_envelopes_are_rejected_but_contact_is_allowed(self):
        boxes = [
            {'name': 'A', 'position_m': [-1, -1, 0], 'size_m': [1, 1, 1], 'purpose': 'visual'},
            {'name': 'B', 'position_m': [-0.5, -1, 0], 'size_m': [1, 1, 1], 'purpose': 'visual'},
        ]
        with self.assertRaisesRegex(ValueError, 'Overlapping boxes'):
            plan(sample(boxes), promote_visual=True)
        boxes[1]['position_m'] = [0, -1, 0]
        self.assertEqual(plan(sample(boxes), promote_visual=True)[1]['box_count'], 2)


if __name__ == '__main__':
    unittest.main()
