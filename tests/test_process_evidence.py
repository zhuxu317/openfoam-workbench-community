import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from core import process_evidence as evidence

IDENTITY={'pid':123,'start_ticks':456,'pgid':123,'session_id':123,'boot_id':'fixture','state':'S'}


@unittest.skipUnless(sys.platform=='linux','Linux proc fixtures')
class ProcessEvidenceTests(unittest.TestCase):
    def fixture(self,root):
        (root/'worker').mkdir(exist_ok=True)
        return {'/proc/123/limits':'Max address space 123 456 bytes\nMax cpu time 5 6 seconds\nMax file size 42 84 bytes',
            '/proc/123/cgroup':'0::/worker',
            '/proc/self/mountinfo':f'10 0 0:1 / {root} rw - cgroup2 cgroup rw',
            str(root/'worker/memory.max'):'max',str(root/'memory.max'):'4096'}

    def read(self,values,path,*args):
        if str(path) not in values:raise FileNotFoundError(str(path))
        return values[str(path)]

    def observe(self,root,values,identities=None):
        with patch.object(evidence,'identity',side_effect=identities or [dict(IDENTITY),dict(IDENTITY)]),\
             patch.object(evidence,'read_bounded',side_effect=lambda path,*args:self.read(values,path)),\
             patch.object(os,'readlink',return_value='same-namespace'),\
             patch.object(os,'sched_getaffinity',return_value={3,7}):
            return evidence.observe_limits(IDENTITY)

    def test_raw_per_process_values_and_visible_parent_do_not_become_host_allocation(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);result=self.observe(root,self.fixture(root))
        self.assertEqual(result['rlimits']['address_space']['soft'],'123')
        self.assertEqual(result['rlimits']['address_space']['scope'],'per_process_virtual_bytes')
        self.assertEqual(result['affinity']['cpus'],[3,7])
        self.assertEqual(result['cgroup']['levels'][0]['values']['memory.max']['raw'],'max')
        self.assertEqual(result['cgroup']['levels'][1]['values']['memory.max']['raw'],'4096')
        self.assertEqual(result['cgroup']['levels'][0]['values']['cpu.max']['state'],'unknown')
        self.assertEqual(result['cgroup']['effective_host_limit'],'unknown')
        self.assertEqual(result['state'],'partial')

    def test_identity_reuse_discards_read_values(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);result=self.observe(root,self.fixture(root),[dict(IDENTITY),{**IDENTITY,'start_ticks':999}])
        self.assertEqual(result['state'],'unknown');self.assertNotIn('rlimits',result)

    def test_unbound_identity_never_reads_other_process_limits(self):
        with patch.object(evidence,'identity',return_value={**IDENTITY,'start_ticks':999}),patch.object(evidence,'read_bounded') as reader:
            result=evidence.observe_limits(IDENTITY)
        reader.assert_not_called();self.assertEqual(result['state'],'unknown')

    def test_missing_or_v1_cgroup_remains_unknown(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);values=self.fixture(root);values['/proc/123/cgroup']='5:memory:/legacy'
            result=self.observe(root,values)
        self.assertEqual(result['cgroup']['state'],'unknown')
        self.assertEqual(result['rlimits']['cpu_time']['soft'],'5')

    def test_changed_limit_bytes_are_not_a_stable_snapshot(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);values=self.fixture(root);count=[0]
            def read(path,*args):
                if str(path)=='/proc/123/limits':
                    count[0]+=1
                    if count[0]>1:return values[str(path)].replace('123 456','12 45')
                return self.read(values,path)
            with patch.object(evidence,'identity',return_value=dict(IDENTITY)),patch.object(evidence,'read_bounded',side_effect=read),\
                 patch.object(os,'readlink',return_value='same'),patch.object(os,'sched_getaffinity',return_value={0}):
                result=evidence.observe_limits(IDENTITY)
        self.assertEqual(result['state'],'unknown')

    def test_namespace_or_permission_failure_does_not_invent_memorymax(self):
        with patch.object(evidence,'identity',return_value=dict(IDENTITY)),\
             patch.object(evidence,'read_bounded',side_effect=PermissionError),\
             patch.object(os,'sched_getaffinity',side_effect=PermissionError):
            result=evidence.observe_limits(IDENTITY)
        self.assertEqual(result['rlimits'],{})
        self.assertEqual(result['cgroup']['state'],'unknown')
        self.assertIsNone(result['affinity'])

    def test_escaped_or_nonexistent_mount_mapping_is_unknown(self):
        for mapping in ('/nonexistent-cgroup-fixture',r'/escaped\040mount'):
            with tempfile.TemporaryDirectory() as raw:
                root=Path(raw);values=self.fixture(root)
                values['/proc/self/mountinfo']=f'10 0 0:1 / {mapping} rw - cgroup2 cgroup rw'
                result=self.observe(root,values)
            self.assertEqual(result['cgroup']['state'],'unknown')
            self.assertEqual(result['cgroup']['levels'],[])


if __name__=='__main__':unittest.main()
