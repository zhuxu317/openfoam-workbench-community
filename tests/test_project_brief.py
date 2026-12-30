import unittest
from unittest.mock import patch
from uuid import uuid4

from tests import test_codex_bridge as helpers
from core import project_brief as brief


class ProjectBrief(unittest.TestCase):
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        swap = patch.object(brief, 'exchange', brief.Exchanges())
        swap.start()
        self.addCleanup(swap.stop)
        self.address = dict(workspace_id=self.call('GET', 'info').json()['workspace_id'], page_id=str(uuid4()))
        self.version = dict(self.address, revision=str(uuid4()))
        self.draft = dict(self.version, brief='A 2D section')
        self.plan = dict(title='Section', dimension='2D',
                         parameters=[dict(id='length', label='Length', value=1, unit='m', group='geometry')],
                         section=dict(label='Rectangle', length='length', points=[[0, 0], [0, 1], [2, 1], [2, 0]]),
                         boundaries=[], targets=[], questions=['Material?'], next_step='Confirm dimensions.')

    def request(self, action, body, ui=False, code=200):
        r = self.call('POST', 'project-drafts/'+action, body, self.ui if ui else None)
        self.assertEqual(code, r.status_code, r.text[:350])
        return r.json()

    def test_owner_only_browser_and_one_response_per_version(self):
        self.request('share', self.draft, code=403)
        self.request('share', self.draft, True)
        self.request('poll', self.version, code=403)
        self.assertFalse(self.request('poll', self.version, True)['connected'])
        self.assertEqual('A 2D section', self.request('read', self.address)['brief'])
        self.assertTrue(self.request('poll', self.version, True)['connected'])
        old = {**self.version, 'plan': self.plan}
        self.request('stage', old)
        self.request('stage', old, code=409)
        self.assertEqual('2D', self.request('poll', self.version, True)['plan']['dimension'])
        new = dict(self.draft, revision=str(uuid4()), plan=self.plan)
        self.request('share', new, True, 409)
        self.request('share', dict(new, previous=self.version['revision']), True)
        self.request('stage', old, code=409)
        self.request('close', self.version, True, 409)
        self.assertIsNone(self.request('poll', dict(self.address,revision=new['revision']),True)['plan'])

    def test_reject_unknown_page_wrong_workspace_and_expired_draft(self):
        self.request('share', self.draft, True)
        self.request('read',dict(self.address,workspace_id=str(uuid4())),code=403)
        self.request('read',dict(self.address,page_id=str(uuid4())),code=410)
        with patch.object(brief.time, 'monotonic', return_value=brief.time.monotonic()+2000):
            self.request('read',self.address,code=410)

    def test_manual_import_and_stage_use_the_same_checks(self):
        self.request('share', self.draft, True)
        for plan in (dict(self.plan, command='unexpected'),
                     dict(self.plan, parameters=self.plan['parameters']*2),
                     dict(self.plan, section=dict(self.plan['section'],length='other')),
                     dict(self.plan, parameters=[dict(self.plan['parameters'][0],value=-1)])):
            self.request('validate',plan,True,422)
            self.request('stage',dict(self.version,plan=plan),code=422)
        self.assertIsNone(self.request('poll',self.version,True)['plan'])
        self.request('close',self.version,True)
        self.request('read',self.address,code=410)

    def test_report_belongs_to_one_read_revision_and_stops_at_review(self):
        self.request('share', self.draft, True)
        msg = dict(self.version, message='Checking the two periodic faces')
        self.request('progress', msg, code=409)
        self.request('read', self.address)
        self.request('read', self.address)
        self.request('progress', dict(msg, revision=str(uuid4())), code=409)
        self.request('progress', dict(msg, workspace_id=str(uuid4())), code=403)
        self.request('progress', dict(msg, message=' '), code=422)
        for _ in range(2):
            self.request('progress', msg)
        self.request('progress', dict(msg, state='needs_input', message='Where is the inlet?'))
        events = self.request('poll', self.version, True)['events']
        self.assertEqual(['shared', 'read', 'working', 'needs_input'], [e['kind'] for e in events])
        self.request('stage', dict(self.version, plan=self.plan))
        self.request('progress', msg, code=409)
        self.assertEqual('received', self.request('poll', self.version, True)['events'][-1]['kind'])
        self.request('share', dict(self.draft, previous=self.version['revision'], revision=str(uuid4())), True)
        self.request('progress', msg, code=409)

    def test_confirm_is_explicit_idempotent_and_versioned(self):
        workspace = dict(workspace_id=self.address['workspace_id'])
        doc = dict(workspace, plan_id=str(uuid4()))
        req = dict(doc, brief='Rotor 37', plan=self.plan, expected_version=0, request_id=str(uuid4()))
        self.request('confirm', req, code=403)
        self.request('history', doc, code=403)
        self.request('library', workspace, code=403)
        self.request('confirm', dict(req, workspace_id=str(uuid4())), True, 403)
        self.assertEqual([], self.request('history', doc, True)['versions'])
        self.assertEqual(1, self.request('confirm', req, True)['version'])
        self.assertEqual(1, self.request('confirm', req, True)['version'])
        self.request('confirm', dict(req, brief='Another use'), True, 409)
        other = dict(req, request_id=str(uuid4()), brief='Updated request')
        self.request('confirm', other, True, 409)
        self.assertEqual(2, self.request('confirm', dict(other, expected_version=1), True)['version'])
        self.assertEqual({'version':1, 'latest':2}, self.request('confirm', req, True))
        self.assertEqual(['Updated request','Rotor 37'], [v['brief'] for v in self.request('history', doc, True)['versions']])
        self.assertEqual([2], [p['version'] for p in self.request('library', workspace, True)['plans']])
        self.assertEqual([], self.request('history', dict(doc,plan_id=str(uuid4())), True)['versions'])
