from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from fastapi import HTTPException
from core.case_fields import field_catalog, native_regions, literal_dictionary


def field(name, kind='volScalarField', dimensions='[0 0 0 1 0 0 0]'):
    return f'FoamFile {{ version 2.0; format ascii; class {kind}; object {name}; }}\ndimensions {dimensions};\ninternalField uniform 300;\nboundaryField {{ interface {{ type zeroGradient; }} }}\n'


class CaseFieldsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.case = Path(self.temp.name)
        for name in ('constant', 'system', '0'):
            (self.case/name).mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, text):
        p=self.case/name; p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)

    def test_laminar_discovery_keeps_custom_fields_without_inactive_turbulence_warnings(self):
        self.write('constant/turbulenceProperties','simulationType laminar;')
        self.write('0/U',field('U','volVectorField','[0 1 -1 0 0 0 0]'))
        self.write('0/tracer',field('tracer'))
        rows=field_catalog(self.case)['fields']
        self.assertEqual({r['field'] for r in rows},{'U','tracer'})
        self.assertEqual(rows[0]['dimensions'],'[ 0 1 -1 0 0 0 0 ]')
        self.assertTrue(all(r['status']=='present' for r in rows))

    def test_sst_requires_only_its_own_declared_turbulence_fields(self):
        self.write('constant/turbulenceProperties','simulationType RAS; RAS { RASModel kOmegaSST; }')
        self.write('0/k',field('k'))
        rows={r['field']:r for r in field_catalog(self.case)['fields']}
        self.assertEqual(set(rows),{'k','omega','nut'})
        self.assertEqual(rows['omega']['source'],'model_requirement')
        self.assertTrue(rows['omega']['required'])

    def test_regions_and_time_keep_equal_field_names_independent(self):
        self.write('constant/regionProperties','regions ( fluid ( air ) solid ( block ) );')
        self.write('system/controlDict','application chtMultiRegionFoam;')
        self.write('0/air/T',field('T'))
        self.write('0/block/T',field('T'))
        self.write('2.5/block/T',field('T'))
        self.assertEqual({r['name']:r['kind'] for r in native_regions(self.case)},{'air':'fluid','block':'solid'})
        solid=field_catalog(self.case,region='block')['fields']
        self.assertEqual([r['field'] for r in solid],['T'])
        self.assertEqual(solid[0]['relative_path'],'0/block/T')
        latest=field_catalog(self.case,region='block',time_name='latest')
        self.assertEqual(latest['time_name'],'2.5')
        self.assertEqual(latest['fields'][0]['relative_path'],'2.5/block/T')

    def test_unresolved_includes_remain_observations_and_paths_are_scoped(self):
        self.write('0/T',field('T')+'\n#include "missingDefinition"\n')
        row=field_catalog(self.case)['fields'][0]
        self.assertTrue(row['unresolved'])
        for kwargs in ({'region':'../outside'},{'time_name':'../outside'},{'time_name':'nan'}):
            with self.assertRaises(HTTPException):field_catalog(self.case,**kwargs)

    def test_orig_initial_directory_and_geometric_region_discovery(self):
        (self.case/'0').rmdir()
        self.write('0.orig/metal/T',field('T'))
        self.assertEqual(native_regions(self.case)[0]['name'],'metal')
        self.assertEqual(field_catalog(self.case,region='metal')['time_name'],'0.orig')

    def test_binary_field_is_not_claimed_missing_and_latest_is_region_specific(self):
        self.write('constant/regionProperties','regions ( fluid ( air ) solid ( block ) );')
        self.write('system/controlDict','application chtMultiRegionSimpleFoam;')
        self.write('0/air/U',field('U','volVectorField').replace('ascii','binary')+'\0')
        self.write('0/air/T',field('T'))
        self.write('5/block/T',field('T'))
        rows={r['field']:r for r in field_catalog(self.case,region='air',time_name='latest')['fields']}
        self.assertEqual(rows['U']['status'],'unsupported')
        self.assertEqual(rows['T']['time_name'],'0')

    def test_declared_binary_without_null_bytes_is_not_lexed_as_dictionary(self):
        header=field('rDeltaT').replace('format ascii','format binary')
        payload=b'\xff$@()'*20000
        self.assertNotIn(b'\0',payload)
        path=self.case/'0/rDeltaT';path.write_bytes(header.encode()+payload)
        before=path.read_bytes()
        with patch('core.case_fields.dictionary_evidence') as lexer:
            values,issues=literal_dictionary(self.case,'0/rDeltaT')
        lexer.assert_not_called()
        self.assertEqual({},values)
        self.assertEqual([{'code':'binary_input','source':'0/rDeltaT'}],issues)
        self.assertEqual(before,path.read_bytes())


if __name__=='__main__':unittest.main()
