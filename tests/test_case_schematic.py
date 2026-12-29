import copy
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from core.case_schematic import observe, render
from core.simulation_plan import PlanDocument, read_plan, save_plan


class CaseSchematicTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.case=Path(self.temp.name)/'cooling';self.case.mkdir()
        self.put('.viscfd_metadata.json',{'workflow':{}})
        self.put('.prepfoam_configuration.json',{'parameters':{'domain_min_m':{'value':[0,0,0]},'domain_max_m':{'value':[12,8,3.5]}},
            'boundaries':[{'name':'supply','target':'cooler','parameters':{'temperature':{'value':291.15,'unit':'K'}}},{'name':'return','parameters':{'pressure':{'value':0,'unit':'Pa'}}}]})
        self.put('geometry/active.json',{'revision':'r000001','geometry_hash':'original-shape'})
        self.put('geometry/revisions/r000001/manifest.json',{'export_units':'m','bounds':{'min':[0,0,0],'max':[12,8,2]}})
        self.put('geometry/revisions/r000001/entity-map.json',{'bodies':[
            {'id':'cooler','label':'Cooling unit','bounds':{'min':[.2,3,0],'max':[1.2,5,2]}},
            {'id':'rack-a','label':'Rack A','bounds':{'min':[3,2,0],'max':[4,3,2]}}]})

    def put(self,path,value):
        target=self.case/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(value))

    def inventory(self):
        return {p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()}

    def test_saved_geometry_and_unlocated_outlet_are_explicit_without_writes(self):
        before=self.inventory();data=observe(self.case);html=render(data)
        self.assertEqual([12,8,3.5],data['domain_m']['max'])
        self.assertEqual([.7,4,1],data['markers'][0]['anchor_m'])
        self.assertIsNone(data['markers'][1]['anchor_m'])
        self.assertEqual('unverified_or_not_generated',data['markers'][0]['native_patch_status'])
        for label in ('Plan · XY','Side · XZ','Cooling unit','Rack A','291.15','Location not defined','patch not mapped'):
            self.assertIn(label,html)
        self.assertNotIn('<line ',html)
        self.assertEqual(before,self.inventory())

    def test_authored_arrows_keep_source_and_never_become_native_boundary_validation(self):
        doc=PlanDocument(schematic={'caption':'Review inlet placement','markers':[{'id':'inlet','label':'Supply port','role':'inlet',
            'position_m':[0,4,1],'direction':[1,0,0],'patch':'inlet','condition':'2 m/s','note':'Study assumption; confirm the face.'}]})
        save_plan(self.case,doc,read_plan(self.case)['revision'])
        data=observe(self.case);html=render(data)
        self.assertIn('<line ',html)
        self.assertEqual('Authored coordinates',data['markers'][0]['anchor_basis'])
        self.assertEqual('unverified_or_not_generated',data['markers'][0]['native_patch_status'])
        self.assertIn('not solved flow',data['scope'])
        self.assertIn('.prepfoam/simulation-plan.json',data['source_files'])

    def test_fingerprint_tracks_source_geometry_and_plan_without_guessed_markers(self):
        before=observe(self.case)
        self.put('geometry/active.json',{'revision':'r000001','geometry_hash':'new-shape'})
        after=observe(self.case)
        self.assertNotEqual(before['fingerprint'],after['fingerprint'])
        self.assertEqual('new-shape',after['geometry_hash'])
        self.assertIsNone(after['markers'][0]['direction'])

    def test_setup_assumptions_keep_status_and_do_not_invent_heat_source_mapping(self):
        config=json.loads((self.case/'.prepfoam_configuration.json').read_text())
        config['parameters']['rack_heat_load']={'value':5000,'unit':'W','status':'example','note':'Review zone mapping.'}
        self.put('.prepfoam_configuration.json',config)
        data=observe(self.case);html=render(data)
        self.assertIn('5000 W',html);self.assertIn('example',html);self.assertIn('Review zone mapping.',html)
        self.assertFalse(any(marker['role']=='heat_source' for marker in data['markers']))

    def test_html_escapes_labels_and_unknown_geometry_stays_unknown(self):
        doc=PlanDocument(schematic={'markers':[{'id':'note','label':'<script>alert(1)</script>','condition':'<img src=x onerror=alert(1)>'}]})
        save_plan(self.case,doc,read_plan(self.case)['revision'])
        html=render(observe(self.case));self.assertNotIn('<script',html);self.assertNotIn('<img',html)
        self.assertIn('&lt;script&gt;',html)
        self.put('geometry/active.json',{'revision':'../../outside'})
        self.put('.prepfoam_configuration.json',{})
        data=observe(self.case)
        self.assertEqual([],data['bodies']);self.assertIsNone(data['domain_m'])
        self.assertIn('No bounded geometry/domain',render(data))

    def test_bounds_and_markers_reject_nonfinite_or_duplicate_values(self):
        for marker in ({'id':'x','label':'bad','position_m':[float('nan'),0,0]}, {'id':'x','label':'bad','position_m':[1e20,0,0]}):
            with self.assertRaises(ValueError):PlanDocument(schematic={'markers':[marker]})
        with self.assertRaises(ValueError):
            PlanDocument(schematic={'markers':[{'id':'x','label':'one'},{'id':'x','label':'two'}]})
        (self.case/'.prepfoam_configuration.json').write_text('{"parameters":{"broken":{"value":NaN}}}')
        data=observe(self.case)
        self.assertTrue(any('invalid JSON' in notice for notice in data['notices']))
        self.assertIn('Configuration schematic',render(data))

    def test_symbolic_geometry_is_not_followed(self):
        path=self.case/'geometry/revisions/r000001/entity-map.json'
        path.unlink();outside=Path(self.temp.name)/'private.json';outside.write_text('{}')
        try:path.symlink_to(outside)
        except (OSError,NotImplementedError):self.skipTest('Symlinks unavailable')
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):observe(self.case)

    def test_large_surface_manifest_retains_bounded_geometry_and_oversize_is_explicit(self):
        (self.case / '.prepfoam_configuration.json').unlink()
        manifest={'export_units':'m','bounds':{'min':[0,0,0],'max':[12,8,2]},
                  'patches':[{'triangle_indices':list(range(250000))}]}
        self.put('geometry/revisions/r000001/manifest.json',manifest)
        before=self.inventory();data=observe(self.case)
        self.assertEqual(data['domain_m']['max'],[12,8,2])
        self.assertEqual(len(data['bodies']),2)
        self.assertEqual(before,self.inventory())
        manifest['oversize']='x'*8_000_000
        self.put('geometry/revisions/r000001/manifest.json',manifest)
        data=observe(self.case)
        self.assertIsNone(data['domain_m'])
        self.assertTrue(any('inspection size limit' in notice for notice in data['notices']))

    def test_native_background_domain_encloses_imported_body_but_authored_domain_wins(self):
        dictionary=self.case/'system/blockMeshDict';dictionary.parent.mkdir()
        dictionary.write_text('vertices ((-5 -4 0) (15 -4 0) (15 4 0) (-5 4 0) (-5 -4 8) (15 -4 8) (15 4 8) (-5 4 8)); blocks (); boundary ();')
        self.assertEqual(observe(self.case)['domain_m']['max'],[12,8,3.5])
        (self.case / '.prepfoam_configuration.json').unlink()
        data=observe(self.case)
        self.assertEqual(data['domain_m'],{'min':[-5,-4,0],'max':[15,4,8]})
        self.assertEqual(len(data['bodies']),2)
