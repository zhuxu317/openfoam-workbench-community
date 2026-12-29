from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch, Mock

from tests import test_codex_bridge as helpers
from api import study
from core import case_access, cht_verification, jobs
from core.cht_plate import example_configuration
from core.solvers import SolverPreset


class ChtVerificationTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.client.app.include_router(study.router)
        (self.case/'.prepfoam_configuration.json').write_text(json.dumps(example_configuration()))
        root=self.root/'openfoam2306'
        (root/'etc').mkdir(parents=True);(root/'etc/bashrc').write_text('')
        (root/'META-INFO').mkdir();(root/'META-INFO/api-info').write_text('api=2306\n')
        self.preset=SolverPreset(cht_verification.PROFILE,'chtMultiRegionSimpleFoam','teaching','v2306',str(root/'etc/bashrc'))
        mock=patch.object(cht_verification,'get_solver',return_value=self.preset);mock.start();self.addCleanup(mock.stop)

    def test_preview_reads_without_launching_or_mutating_case(self):
        before={str(p):p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch('subprocess.Popen') as spawn:
            response=self.client.get('/case/study/cht/preview',params={'case_path':str(self.case)})
        self.assertEqual(200,response.status_code,response.text)
        self.assertEqual({'ranks':1,'cells':320,'wall_seconds':120,'iterations':1000},response.json()['limits'])
        spawn.assert_not_called()
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.case.rglob('*') if p.is_file()})

    def test_fresh_revision_and_explicit_confirmation_are_required_and_retries_reuse_one_job(self):
        revision=case_access.revision(self.case)
        body={'case_path':str(self.case),'expected_revision':revision,'request_id':'12345678-1234-1234-1234-123456789abc','confirm':True}
        with patch.object(cht_verification.subprocess,'Popen',return_value=Mock(pid=os.getpid())) as spawn,patch.object(jobs,'attach_process'):
            refused=self.client.post('/case/study/cht/start',json={**body,'confirm':False})
            self.assertEqual(422,refused.status_code)
            self.assertEqual(409,self.client.post('/case/study/cht/start',json={**body,'expected_revision':'0'*64}).status_code)
            first=self.client.post('/case/study/cht/start',json=body)
            self.assertEqual(200,first.status_code,first.text)
            second=self.client.post('/case/study/cht/start',json=body)
            self.assertEqual(first.json()['job_id'],second.json()['job_id'])
            self.assertEqual(1,spawn.call_count)
        self.assertEqual(revision,case_access.revision(self.case))

    def test_native_temperature_parser_requires_literal_finite_bounded_values(self):
        values=cht_verification.field_values('boundaryField { pair { value nonuniform List<scalar> 2 (310 311); } }','pair')
        self.assertEqual([310,311],values)
        for raw in ('$unknown','nonuniform List<scalar> 3 (1 2)','nonuniform List<scalar> 1 (nan)',
                    'nonuniform List<scalar> 0 ()', 'uniform 310 311'):
            with self.assertRaises(ValueError):cht_verification.field_values('boundaryField { pair { value '+raw+'; } }','pair')

    def test_flux_must_be_signed_and_match_the_final_temperature_iteration(self):
        from core.case_configuration import read_config
        config = read_config(self.case)
        flux = 50 / .41
        temperature = 350 - flux * .01
        for region, patch, sign in [('plate','plate_to_air',-1), ('air','air_to_plate',1)]:
            path = self.case / f'postProcessing/{region}/flux_{region}/0/wallHeatFlux.dat'
            path.parent.mkdir(parents=True)
            path.write_text(f'1000 {patch} {sign*flux} {sign*flux} {sign*flux*.001}\n')
            field = self.case / '1000' / region / 'T'
            field.parent.mkdir(parents=True)
            field.write_text(f'boundaryField {{ {patch} {{ value uniform {temperature}; }} }}')
        self.assertEqual('passed', cht_verification.audit(self.case, config)['status'])
        air = path.read_text()
        for invalid in [air.replace('1000 ', '999 '), air + air, air.replace('air_to_plate', 'cold')]:
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                cht_verification.audit(self.case, config)
        for region, patch, sign in [('plate','plate_to_air',1), ('air','air_to_plate',-1)]:
            path = self.case / f'postProcessing/{region}/flux_{region}/0/wallHeatFlux.dat'
            path.write_text(f'1000 {patch} {sign*flux} {sign*flux} {sign*flux*.001}\n')
        self.assertEqual('failed', cht_verification.audit(self.case, config)['status'])


if __name__=='__main__':unittest.main()
