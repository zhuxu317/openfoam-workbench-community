from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from pydantic import ValidationError
from core.case_configuration import Configuration
from core.region_model import RegionModel, region_context
from core.cht_plate import example_configuration, files, inputs


class RegionModelTests(unittest.TestCase):
    def test_old_configuration_does_not_add_empty_region_metadata(self):
        self.assertNotIn('region_model', Configuration().model_dump())

    def test_pair_identity_rejects_same_region_or_reused_patch(self):
        model=example_configuration()['region_model']
        RegionModel.model_validate(model)
        model['interfaces'][0]['side_b']['region']='air'
        with self.assertRaises(ValidationError): RegionModel.model_validate(model)
        model=example_configuration()['region_model']
        model['interfaces'].append({**model['interfaces'][0], 'name':'duplicate'})
        with self.assertRaises(ValidationError): RegionModel.model_validate(model)

    def test_custom_physics_and_unknown_material_values_are_retained(self):
        model=RegionModel(regions=[{'name':'reactor','kind':'fluid','physics':['myCustomTransport-v2606'],
                                  'properties':{'custom':{'value':None,'unit':'m2/s','source':'Ask material supplier'}}}])
        self.assertIsNone(model.regions[0].properties['custom'].value)
        self.assertEqual(model.regions[0].physics,['myCustomTransport-v2606'])

    def test_native_region_inspection_is_read_only_and_reports_concrete_missing_fields(self):
        with tempfile.TemporaryDirectory() as d:
            case=Path(d)
            for path, content in files(Configuration.model_validate(example_configuration())).items():
                p=case/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content)
            (case/'.prepfoam_configuration.json').write_text(json.dumps(example_configuration()))
            (case/'0/air/U').unlink()
            before={str(p.relative_to(case)):p.read_bytes() for p in case.rglob('*') if p.is_file()}
            result=region_context(case)
            self.assertEqual({r['name'] for r in result['regions']},{'air','plate'})
            self.assertTrue(any(i['field']=='0/air/U' for i in result['issues']))
            self.assertEqual(result['interfaces'][0]['status'],'needs_mapping')
            self.assertEqual(before,{str(p.relative_to(case)):p.read_bytes() for p in case.rglob('*') if p.is_file()})

    def test_unassigned_native_interfaces_show_each_temperature_condition(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            for path, content in files(Configuration.model_validate(example_configuration())).items():
                file = case / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content)
            for region, peer in (('air', 'plate'), ('plate', 'air')):
                boundary = case / f'constant/{region}/polyMesh/boundary'
                boundary.parent.mkdir(parents=True, exist_ok=True)
                boundary.write_text(f'1 ({region}_to_{peer} {{ type mappedWall; nFaces 4; startFace 12; '
                                    f'sampleRegion {peer}; samplePatch {peer}_to_{region}; }})')
            context = region_context(case, time_name='0')
            self.assertEqual(context['interfaces'], [])
            self.assertEqual(len(context['native_interfaces']), 1)
            interface = context['native_interfaces'][0]
            self.assertTrue(interface['reciprocal'])
            sides = {side['region']: side for side in interface['sides']}
            for region, method in (('air', 'fluidThermo'), ('plate', 'solidThermo')):
                self.assertEqual(sides[region]['temperature']['path'], f'0/{region}/T')
                self.assertEqual(sides[region]['temperature']['kappaMethod'], method)
            boundary.write_text(boundary.read_text().replace('air_to_plate;', 'unmatched;'))
            evidence = region_context(case, time_name='0')['native_interfaces']
            self.assertTrue(evidence)
            self.assertTrue(all(not pair['reciprocal'] for pair in evidence))

    def test_qualified_adapter_requires_review_when_material_or_interface_law_changes(self):
        config=Configuration.model_validate(example_configuration())
        self.assertEqual(inputs(config)[1],[])
        config.region_model.regions[0].properties['Pr'].value=1
        self.assertTrue(inputs(config)[1])
        with self.assertRaises(ValueError):files(config)

    def test_only_owned_literal_files_generated_and_regions_have_distinct_temperature_fields(self):
        native=files(Configuration.model_validate(example_configuration()))
        self.assertIn('0/air/T',native);self.assertIn('0/plate/T',native)
        self.assertIn('sampleRegion plate',native['system/air/blockMeshDict'])
        self.assertTrue(all(not key.startswith('/') and '..' not in key.split('/') for key in native))
        self.assertTrue(all('#codeStream' not in text for text in native.values()))

    def test_region_properties_source_links_resolve_to_scoped_native_files(self):
        from api.solver import _related_source_catalog
        with tempfile.TemporaryDirectory() as d:
            case=Path(d)
            for name,text in files(Configuration.model_validate(example_configuration())).items():
                path=case/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
            path=case/'constant/air/polyMesh/boundary';path.parent.mkdir();path.write_text('0 ()')
            rows={row.relative_path:row for row in _related_source_catalog(case,'regions_interfaces')}
            self.assertTrue(rows['0/air/T'].editable)
            self.assertTrue(rows['constant/plate/thermophysicalProperties'].editable)
            self.assertFalse(rows['constant/air/polyMesh/boundary'].editable)


if __name__=='__main__':unittest.main()
