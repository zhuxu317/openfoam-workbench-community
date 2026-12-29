"""Private deployment-bound admission and outside-cgroup owner for existing native startup."""
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import uuid

from core import process_evidence as evidence
from core.managed_native_transport import FixedNativeTransport,capability

TERMINAL={'done','failed','cancelled','resource_unavailable','unsupported','queue_timeout'}
_RUNTIME=None
_OWNERS={}
_LOCK=threading.RLock()
CRITICAL_SOURCE_PATHS=frozenset({
    'scripts/native_startup_job.py','scripts/benchmark_rank_scheduler.py','scripts/owned_unit.py',
    'scripts/compute_pool_policy.py','scripts/managed_service_protocol.py',
    'backend/core/__init__.py','backend/core/config.py','backend/core/native_case.py',
    'backend/core/native_startup.py','backend/core/native_supervision.py','backend/core/process_evidence.py',
    'backend/core/managed_native.py','backend/core/managed_native_transport.py','backend/core/jobs.py',
    'backend/core/case_access.py','backend/core/case_paths.py','backend/core/case_fields.py',
    'backend/core/case_check.py','backend/core/solver_sources.py','backend/core/plugin_workspace.py',
    'backend/core/compute_queue.py','backend/core/solver_job_views.py','backend/api/codex_bridge.py'})


@dataclass(frozen=True)
class NativeBudget:
    queue_seconds:int
    controller_seconds:int
    bootstrap_seconds:int
    compute_seconds:int
    cleanup_seconds:int
    unit_stop_seconds:int
    outer_overhead_seconds:int
    memory_mib:int

    @property
    def service_runtime_seconds(self):return self.controller_seconds+self.bootstrap_seconds+self.compute_seconds+self.cleanup_seconds
    @property
    def unit_runtime_seconds(self):return self.service_runtime_seconds
    @property
    def total_seconds(self):return self.queue_seconds+self.service_runtime_seconds+self.unit_stop_seconds+self.outer_overhead_seconds
    @property
    def os_envelope_seconds(self):return self.total_seconds+self.controller_seconds
    def canonical(self):
        return {key:getattr(self,key) for key in ('queue_seconds','controller_seconds','bootstrap_seconds','compute_seconds','cleanup_seconds')}
    def public(self):return {**self.__dict__,'service_runtime_seconds':self.service_runtime_seconds,
        'total_seconds':self.total_seconds,'os_envelope_seconds':self.os_envelope_seconds}


@dataclass(frozen=True)
class HostRuntime:
    scheduler:object
    policy:object
    semantics:object
    transport:FixedNativeTransport
    canonical_source_sha256:str
    host_id:str
    implementation_sha256:tuple
    registry_path:Path

    def validate(self,*,pool=True):
        scheduler=self.scheduler;policy=self.policy
        if (not isinstance(self.registry_path,Path) or not self.registry_path.is_absolute()
            or self.registry_path.resolve()!=self.registry_path or self.transport.registry_path!=self.registry_path):
            raise ValueError('Reviewed native JobRegistry binding changed')
        if (self.host_id!='pserver' or policy.host_id!=self.host_id or type(policy) is not scheduler.HostPolicy
            or type(self.transport) is not FixedNativeTransport or type(self.semantics) is not scheduler.owned_unit.ReviewedKernelSemantics):
            raise ValueError('reviewed_per_host_native_runtime_unavailable')
        path=Path(scheduler.__file__).resolve()
        if (type(scheduler).__name__!='module' or getattr(getattr(scheduler,'__spec__',None),'origin',None) is None
            or Path(scheduler.__spec__.origin).resolve()!=path
            or Path(scheduler.RankLease.submit_owned.__code__.co_filename).resolve()!=path
            or Path(scheduler.owned_unit.__file__).resolve()!=path.parent/'owned_unit.py'
            or Path(sys.modules[policy.__class__.__module__].__file__).resolve()!=path.parent/'compute_pool_policy.py'
            or Path(__file__).resolve()!=path.parent.parent/'backend/core/managed_native.py'
            or Path(evidence.__file__).resolve()!=path.parent.parent/'backend/core/process_evidence.py'):
            raise ValueError('Imported native/canonical implementation identity differs from reviewed source')
        fields={'schema_version':3,'rank_limit':4,'memory_per_rank_mib':2560,'swap_max_bytes':0,
            'headroom_bytes':3*1024**3,'max_total_seconds':600,'max_unit_runtime_seconds':590,
            'unit_stop_seconds':5,'outer_overhead_seconds':5}
        if any(type(getattr(policy,key)) is not int or getattr(policy,key)!=value for key,value in fields.items()):
            raise ValueError('reviewed_native_host_resource_policy_changed')
        if (str(path)!=policy.canonical_scheduler_path or hashlib.sha256(path.read_bytes()).hexdigest()!=self.canonical_source_sha256
            or str(scheduler.state_root())!=policy.canonical_state_root or scheduler.rank_limit()!=4
            or policy.rank_limit!=4 or policy.memory_per_rank_mib!=2560 or policy.swap_max_bytes!=0
            or policy.headroom_bytes!=3*1024**3 or policy.max_total_seconds!=600):
            raise ValueError('canonical_source_state_or_policy_binding_changed')
        required=CRITICAL_SOURCE_PATHS
        if self.transport.mesh_binding is not None:
            from core.managed_blockmesh import MeshBinding,CRITICAL
            if type(self.transport.mesh_binding) is not MeshBinding:raise ValueError("Explicit typed mesh binding required")
            self.transport.mesh_binding.validate()
            required=required|CRITICAL
        if (type(self.implementation_sha256) is not tuple or any(type(row) is not tuple or len(row)!=2
            or any(type(value) is not str for value in row) for row in self.implementation_sha256)
            or len(self.implementation_sha256)!=len(required) or {row[0] for row in self.implementation_sha256}!=required
            or self.transport.project!=path.parent.parent):raise ValueError('explicit_native_implementation_review_missing')
        for name,expected in self.implementation_sha256:
            if len(expected)!=64 or hashlib.sha256((self.transport.project/name).read_bytes()).hexdigest()!=expected:
                raise ValueError('native_implementation_source_changed')
        if not self.semantics.matches(scheduler.owned_unit._DescriptorIO().kernel()):raise ValueError('reviewed_host_boot_or_kernel_changed')
        if pool:
            module=sys.modules[policy.__class__.__module__]
            module.bind_existing_pool(policy)
        available=capability()
        if not available['available']:raise ValueError(available['reason'])
        return True

    @property
    def implementation_revision(self):return hashlib.sha256(json.dumps(self.implementation_sha256).encode()).hexdigest()

    def budget(self,limits):
        wall=limits['wall_seconds'];memory=limits['memory_mb']
        if type(wall) is not int or not 10<=wall<=300 or type(memory) is not int or not 512<=memory<=8192:
            raise ValueError('native_typed_limits_invalid')
        self.policy.check_request(ranks=1,memory_mib=memory,queue_seconds=120,controller_seconds=8,
            bootstrap_seconds=10,compute_seconds=wall,cleanup_seconds=10)
        value=NativeBudget(120,8,10,wall,10,5,5,memory)
        if value.service_runtime_seconds>self.policy.max_unit_runtime_seconds or value.os_envelope_seconds>600:
            raise ValueError('native_unit_or_overall_envelope_exceeds_policy')
        return value


    def mesh_budget(self,limits):
        from core.managed_blockmesh import LIMITS,MeshBinding,fixed_limits
        if type(self.transport.mesh_binding) is not MeshBinding:raise ValueError('reviewed_mesh_binding_missing')
        if not fixed_limits(limits):raise ValueError('fixed_mesh_resource_profile_changed')
        self.policy.check_request(ranks=1,memory_mib=2560,queue_seconds=120,controller_seconds=8,
            bootstrap_seconds=10,compute_seconds=120,cleanup_seconds=10)
        value=NativeBudget(120,8,10,120,10,5,5,2560)
        if value.os_envelope_seconds>600:raise ValueError('Mesh overall envelope exceeds policy')
        return value


def _budget(runtime,limits,kind):
    if kind=='native-startup':return runtime.budget(limits)
    if kind=='plugin-blockmesh':return runtime.mesh_budget(limits)
    raise ValueError('No managed adapter for this task kind')


def install_runtime(runtime):
    """Trusted deployment wiring only. Not called by Case/API/ENV or a serialized-policy loader."""
    global _RUNTIME
    if type(runtime) is not HostRuntime:raise ValueError('Explicit typed HostRuntime required')
    runtime.validate()
    with _LOCK:
        if any(owner.thread.is_alive() or (owner.handle is not None and not owner.handle._closed) for owner in _OWNERS.values()):
            raise ValueError('Cannot change a runtime while managed ownership/handles exist')
        _RUNTIME=runtime


def availability(limits,*,task_kind='native-startup'):
    result={'state':'unsupported','reason':'reviewed_host_policy_missing','can_queue':False,
        'profile':None,
        'scope':'Existing eligible serial native startup only; queue admission does not qualify CFD.'}
    if task_kind=='plugin-blockmesh':result['scope']='Existing typed bounded mesh recipe only; no solver authorization.'
    runtime=_RUNTIME
    if runtime is None:return result
    try:
        runtime.validate()
        result['profile']={'ranks':1,'memory_min_mib':512,'memory_max_mib':runtime.policy.memory_per_rank_mib,'swap_max_bytes':runtime.policy.swap_max_bytes}
        budget=_budget(runtime,limits,task_kind)
        return {**result,'state':'available','reason':'reviewed_managed_native_runtime','can_queue':True,
            'host_id':runtime.host_id,'policy_id':runtime.policy.policy_id,'policy_revision':runtime.policy.revision,
            'pool_id':runtime.policy.pool_id,'implementation_revision':runtime.implementation_revision,'budget':budget.public()}
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError) as error:
        return {**result,'state':'resource_unavailable','reason':str(error)}


def initialise(connection):
    connection.execute('CREATE TABLE IF NOT EXISTS managed_native_admissions(job_id TEXT PRIMARY KEY,payload_json TEXT NOT NULL)')


def read(registry,job_id):
    with registry._connect() as connection:
        connection.execute('PRAGMA busy_timeout=100')
        try:row=connection.execute('SELECT payload_json FROM managed_native_admissions WHERE job_id=?',(job_id,)).fetchone()
        except sqlite3.OperationalError as error:
            if 'no such table: managed_native_admissions' in str(error):return None
            raise
    return json.loads(row[0]) if row else None


def _update(registry,job_id,token,mutation):
    with registry._connect() as connection:
        connection.execute('PRAGMA busy_timeout=100');connection.execute('BEGIN IMMEDIATE')
        row=connection.execute('SELECT payload_json FROM managed_native_admissions WHERE job_id=?',(job_id,)).fetchone()
        if not row:raise ValueError('Unknown managed native admission')
        value=json.loads(row[0])
        if value['token']!=token:raise ValueError('Managed native token mismatch')
        if value['phase'] in TERMINAL:return value
        mutation(value)
        if value.get('stop_reason') and value['phase'] not in TERMINAL|{'observation_unknown'}:value['phase']='terminating'
        value['version']+=1;value['updated_at']=time.time()
        connection.execute('UPDATE managed_native_admissions SET payload_json=? WHERE job_id=?',(json.dumps(value),job_id))
        return value


def _diagnostic(registry,job_id,token,**values):
    if set(values)-{'fd_cleanup','transport_cleanup','publication_error','canonical_committed'}:
        raise ValueError('Terminal diagnostics cannot replace lifecycle facts')
    with registry._connect() as connection:
        connection.execute('PRAGMA busy_timeout=100');connection.execute('BEGIN IMMEDIATE')
        row=connection.execute('SELECT payload_json FROM managed_native_admissions WHERE job_id=?',(job_id,)).fetchone()
        if not row:raise ValueError('Unknown managed native admission')
        value=json.loads(row[0])
        if value['token']!=token:raise ValueError('Managed native token mismatch')
        value.update(values)
        connection.execute('UPDATE managed_native_admissions SET payload_json=? WHERE job_id=?',(json.dumps(value),job_id))
        return value


def create(registry,job):
    runtime=_RUNTIME
    if runtime is None:raise ValueError('reviewed_host_policy_missing')
    runtime.validate();_require_registry(runtime,registry);budget=_budget(runtime,job.extra['plan']['limits'],job.extra.get('kind'))
    reviewed=job.extra['plan'].get('admission') or {}
    expected={'host_id':runtime.host_id,'policy_id':runtime.policy.policy_id,'policy_revision':runtime.policy.revision,
        'pool_id':runtime.policy.pool_id,'implementation_revision':runtime.implementation_revision,'budget':budget.public()}
    if (reviewed.get('can_queue') is not True or json.dumps({key:reviewed.get(key) for key in expected},sort_keys=True,allow_nan=False)
        !=json.dumps(expected,sort_keys=True,allow_nan=False)):
        raise ValueError('Reviewed native host profile/source/budget changed; preview again')
    accepted=time.monotonic();token=uuid.uuid4().hex
    value=dict(protocol=1,job_id=job.id,token=token,admission_id=uuid.uuid4().hex,allocation_id=uuid.uuid4().hex,
        phase='confirmed',version=0,updated_at=time.time(),accepted_monotonic=accepted,boot_id=runtime.semantics.boot_id,
        case_path=job.case_path,input_revision=job.extra['input_revision'],preview_hash=job.extra['plan']['preview_hash'],
        budget=budget.public(),requested_limits=job.extra['plan']['limits'],policy_id=runtime.policy.policy_id,
        policy_revision=runtime.policy.revision,pool_id=runtime.policy.pool_id,host_id=runtime.host_id,
        canonical_source_sha256=runtime.canonical_source_sha256,actual_handle_captured=False,terminal_receipt=None,
        implementation_revision=runtime.implementation_revision,
        log_path=job.log_path,owner=None)
    with registry._connect() as connection:
        initialise(connection)
        connection.execute('INSERT INTO managed_native_admissions(job_id,payload_json) VALUES(?,?)',(job.id,json.dumps(value)))
    owner=_Owner(registry,job,runtime,budget,value,accepted)
    with _LOCK:
        if job.id in _OWNERS:raise ValueError('Managed native owner already exists')
        _OWNERS[job.id]=owner
    try:owner.thread.start()
    except Exception as error:
        if owner.thread.is_alive():raise
        owner.finish_without_unit('failed','Outside owner thread was not started: '+str(error))
        raise
    return value


def reject_unsubmitted(registry,job,reason):
    """API construction error only, never a shortcut around an existing owner/allocation."""
    with _LOCK:
        if job.id in _OWNERS:
            current=read(registry,job.id)
            if current and current['phase'] in TERMINAL:return current
            raise ValueError('Existing outside owner requires its own lifecycle evidence')
        with registry._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if connection.execute('SELECT 1 FROM managed_native_admissions WHERE job_id=?',(job.id,)).fetchone():
                raise ValueError('Existing admission cannot be rejected as unsubmitted')
            admission=job.extra['plan']['admission']
            value={'protocol':1,'job_id':job.id,'token':uuid.uuid4().hex,'version':0,'phase':'failed',
                'reason':reason,'updated_at':time.time(),'owner':None,'requested_limits':job.extra['plan']['limits'],
                'budget':admission.get('budget'),'policy_id':admission.get('policy_id'),'policy_revision':admission.get('policy_revision'),
                'host_id':admission.get('host_id'),'pool_id':admission.get('pool_id'),'log_path':job.log_path,
                'terminal_receipt':{'kind':'managed_native_not_submitted','unit_dispatched':False,'worker_started':False},
                'rank_reservation':{'state':'not_acquired','slots':0}}
            connection.execute('INSERT INTO managed_native_admissions VALUES(?,?)',(job.id,json.dumps(value)))
            connection.execute("UPDATE jobs SET status='failed',error=?,finished_at=?,updated_at=? WHERE id=?",
                (reason,time.time(),time.time(),job.id))
            return value


def projection(job):
    value=getattr(job,'managed_admission',None)
    if not value:return {'state':'observation_unknown','blocking':True,'reason':'managed_admission_record_missing','queue_management':'managed'}
    state=value['phase'];reason=value.get('reason')
    if state not in TERMINAL:
        with _LOCK:owner=_OWNERS.get(job.id)
        live=bool(owner and owner.token==value['token'] and owner.thread.is_alive())
        heartbeat=value.get('heartbeat_monotonic');age=time.monotonic()-heartbeat if type(heartbeat) in (int,float) and math.isfinite(heartbeat) else None
        stale=(age is None or not 0<=age<=3) and not (state=='confirmed' and time.time()-value.get('updated_at',0)<=3)
        runtime=getattr(owner,'runtime',None) or _RUNTIME
        same_boot=bool(runtime and value.get('boot_id')==runtime.semantics.boot_id)
        overdue=bool(owner and time.monotonic()>owner.accepted+owner.budget.total_seconds)
        if not same_boot or stale or overdue or (not live and (value.get('owner') or {}).get('pid')==os.getpid()):
            state='observation_unknown';reason='outside_owner_thread_or_handle_unavailable'
    return {'state':state,'blocking':state not in TERMINAL,'reason':reason,'queue_management':'managed',
        'profile':job.extra['plan'].get('admission',{}).get('profile'),
        'requested_limits':value['requested_limits'],'budget':value['budget'],'policy_id':value['policy_id'],
        'policy_revision':value['policy_revision'],'host_id':value['host_id'],'pool_id':value['pool_id'],
        'lease_id':value.get('lease_id'),'rank_reservation':value.get('rank_reservation'),
        'actual_handle_captured':value.get('actual_handle_captured',False),'resources':value.get('resources'),
        'terminal_receipt':value.get('terminal_receipt'),'native_receipt':value.get('native_receipt'),
        'fd_cleanup':value.get('fd_cleanup'),'transport_cleanup':value.get('transport_cleanup'),
        'cancel_requested':bool(value.get('stop_reason')),'log_path':value['log_path'],
        'phase_events':value.get('events',{})}


def cancel(registry,job):
    value=read(registry,job.id)
    if value is None:raise ValueError('Unknown managed native task')
    if value['phase'] in TERMINAL:return value
    runtime=_RUNTIME
    if runtime is None:raise ValueError('Reviewed native owner runtime is unavailable; no signal sent')
    with _LOCK:owner=_OWNERS.get(job.id)
    # The canonical flock is the cross-API-worker cancel/acquire/dispatch linearization point.
    if value.get('lease_id'):
        lease=runtime.scheduler.RankLease(1,value['canonical_label'],Path(job.case_path),wait_seconds=value['budget']['queue_seconds'])
        lease.lease_id=value['lease_id'];canonical=lease.cancel_owned_request(runtime.policy,value['token'])
        if canonical.get('terminal_receipt') is not None and canonical.get('state')!='cancelled':
            return {**value,'cancel_not_applied':True,'reason':'canonical_terminal_already_committed'}
    result=_update(registry,job.id,value['token'],lambda record:record.setdefault('stop_reason','cancelled'))
    if owner and owner.token==value['token']:owner.wake.set()
    return result


class _Owner:
    def __init__(self,registry,job,runtime,budget,record,accepted):
        self.registry=registry;self.job=job;self.runtime=runtime;self.budget=budget;self.token=record['token']
        self.record=record;self.accepted=accepted;self.admitted=None;self.bound=None;self.ready=None
        self.lock=threading.RLock();self.wake=threading.Event();self.handle=None;self.session=None;self.lease=None;self.guard=None
        self.dispatch_started=False;self.committed=None;self.parent_recorded=False;self.native_handoff=None;self.observed_terminal=None
        self.stop_started=None
        self.thread=threading.Thread(target=self.run,name='native-owner-'+job.id,daemon=True)

    def publish(self,**values):
        return _update(self.registry,self.job.id,self.token,lambda row:row.update(**values,heartbeat_monotonic=time.monotonic()))

    def run(self):
        with self.lock:self._run()

    def _run(self):
        from core import native_supervision as supervision
        unit=self.runtime.scheduler.owned_unit;native_token=None;committed=None
        try:
            self.runtime.validate();_require_registry(self.runtime,self.registry);me=evidence.identity(os.getpid())
            if not me or me.get('state') in ('unknown','Z'):raise ValueError('Actual outside owner epoch unavailable')
            self.publish(owner=me,owner_token=uuid.uuid4().hex,phase='queued')
            label=self.job.extra['kind']+':'+self.job.id
            self.lease=self.runtime.scheduler.RankLease(1,label,Path(self.job.case_path),wait_seconds=self.budget.queue_seconds)
            self.lease.submit_owned(self.runtime.policy,self.token,self.record['allocation_id'],self.record['admission_id'],
                memory_mib=self.budget.memory_mib,budget=self.budget.canonical(),log=self.job.log_path)
            self.publish(lease_id=self.lease.lease_id,canonical_label=label)
            while True:
                self.runtime.validate(pool=False)
                value=read(self.registry,self.job.id)
                if value.get('stop_reason'):self.lease.cancel_owned_request(self.runtime.policy,self.token)
                if time.monotonic()>self.accepted+self.budget.queue_seconds:
                    cancelled=self.lease.cancel_owned_request(self.runtime.policy,self.token,'wall_timeout')
                    if cancelled['state']=='cancelled':
                        self.finish_without_unit('queue_timeout','Original outside-owner queue deadline expired');return
                result=self.lease.try_acquire_owned(self.runtime.policy,self.token)
                if result['state']!='queued':break
                if time.monotonic()>self.accepted+self.budget.queue_seconds:
                    self.lease.cancel_owned_request(self.runtime.policy,self.token,'wall_timeout')
                    self.finish_without_unit('queue_timeout','Original outside-owner queue deadline expired');return
                self.publish(phase='queued',reason=result['request']['reason'])
                self.wake.wait(.1);self.wake.clear()
            if result['state']!='leased':
                self.finish_without_unit(result['state'],result['request'].get('reason'));return
            self.admitted=time.monotonic();self.guard=result['guard']
            if self.admitted>self.accepted+self.budget.queue_seconds:
                self.lease.abandon_owned_before_dispatch(self.runtime.policy,self.token,'queue_timeout')
                self.finish_without_unit('queue_timeout','Real admission arrived after original owner queue deadline');return
            self.publish(phase='leased_intent',guard=self.guard,rank_reservation={'state':'held','slots':1,'lease_id':self.lease.lease_id},
                events={'accepted':self.accepted,'admitted':self.admitted})
            from core import native_case,case_access
            with case_access.case_lock(Path(self.job.case_path)):
                case_access.check_revision(Path(self.job.case_path),self.job.extra['input_revision'])
                if self.job.extra.get('kind')=='plugin-blockmesh':
                    from core.managed_blockmesh import recheck
                    recheck(Path(self.job.case_path),self.job,self.runtime)
                elif self.job.extra.get('kind')=='native-startup':
                    if native_case.preflight(Path(self.job.case_path))!=self.job.extra['plan']['preflight']:
                        raise ValueError('Native dependencies/runtime changed while queued; preview again')
                else:raise ValueError('No fixed managed task adapter')
            if read(self.registry,self.job.id).get('stop_reason'):
                self.lease.abandon_owned_before_dispatch(self.runtime.policy,self.token)
                self.finish_without_unit('cancelled','Cancelled before unit dispatch');return
            lifecycle=supervision.create_managed(self.registry,self.job,self.record['admission_id'],
                bootstrap_deadline=self.admitted+self.budget.controller_seconds+self.budget.bootstrap_seconds,
                controller_deadline=self.admitted+self.budget.controller_seconds,overall_deadline=self.accepted+self.budget.total_seconds)
            native_token=lifecycle['token'];self.publish(native_token=native_token)
            self.session=self.runtime.transport.prepare(self.guard,self.budget,self.job,native_token,
                deadline=self.admitted+self.budget.controller_seconds)
            self.lease.begin_owned_dispatch(self.runtime.policy,self.token)
            self.dispatch_started=True
            self.publish(phase='unit_dispatching',unit_file=self.session.file_fact)
            start_ack=self.session.start();self.publish(unit_start_ack=start_ack)
            while time.monotonic()<self.admitted+self.budget.controller_seconds:
                frame=self.session.frame()
                if frame['MainPID']>0 and frame['ActiveEnterTimestampMonotonic']>0 and frame['InvocationID']!='0'*32:break
                self.wake.wait(.03);self.wake.clear()
            else:raise TimeoutError('No native MainPID within original controller budget')
            active=frame['ActiveEnterTimestampMonotonic']/1_000_000
            if not self.admitted<=active<=time.monotonic():raise ValueError('Actual unit activation clock outside admission')
            controller=unit.ReadOnlySystemd()._process(frame['MainPID'])
            if controller is None:raise ValueError('Native MainPID identity unavailable')
            self.guard=self.lease.bind_owned_unit_identity(self.guard,{key:controller[key] for key in ('pid','start_ticks','uid')})
            if (self.guard['identity']['manager']!=self.session.manager or self.guard['identity']['invocation_id']!=frame['InvocationID']
                or self.guard['identity']['control_group']!=frame['ControlGroup']):
                raise ValueError('Original transport and captured unit generation differ')
            self.handle=unit.capture_owned_cgroup(self.guard,self.runtime.semantics)
            self.publish(actual_handle_captured=True)
            self.bound=time.monotonic()
            if self.bound>self.admitted+self.budget.controller_seconds:raise TimeoutError('Actual FD capture exceeded controller budget')
            supervision.bind_managed_unit(self.registry,self.job.id,native_token,evidence.identity(controller['pid']),
                bound_at=self.bound,bootstrap_deadline=self.bound+self.budget.bootstrap_seconds,guard=self.guard,affinity=list(self.runtime.transport.affinity))
            self.session.deadline=self.accepted+self.budget.total_seconds
            self.publish(phase='worker_bootstrap',guard=self.guard,events={'accepted':self.accepted,'admitted':self.admitted,'unit_bound':self.bound})
            bound_worker=False;parent_recorded=False
            while time.monotonic()<self.accepted+self.budget.total_seconds:
                self.runtime.validate(pool=False);value=read(self.registry,self.job.id);native=supervision.read(self.registry,self.job.id)
                if value.get('stop_reason'):
                    self.lease.cancel_owned_request(self.runtime.policy,self.token,value['stop_reason'])
                    supervision.request_stop(self.registry,self.job.id,native_token,value['stop_reason'])
                worker=native.get('worker')
                if worker and not bound_worker:
                    actual=unit.ReadOnlySystemd()._process(worker['pid'])
                    if actual is None:raise ValueError('Actual native worker disappeared before allocation binding')
                    self.lease.bind_owned_worker(actual)
                    self.guard=self.lease.try_acquire_owned(self.runtime.policy,self.token)['guard'];bound_worker=True
                    supervision.ack_managed_worker(self.registry,self.job.id,native_token,supervision._managed_identity(worker['pid']))
                if native.get('execution_ready') and self.ready is None:
                    self.ready=native['execution_ready_monotonic']
                    if not self.bound<=self.ready<=self.bound+self.budget.bootstrap_seconds:raise ValueError('Native ready event outside actual bootstrap')
                    self.publish(phase='terminating' if native.get('stop_reason') or value.get('stop_reason') else 'running',resources=native.get('resources'),events={'accepted':self.accepted,'admitted':self.admitted,'unit_bound':self.bound,'execution_ready':self.ready})
                if native.get('worker_handoff') and not parent_recorded:
                    wait=native['worker_handoff'];parent=wait['observer_identity'];child=wait['worker_identity']
                    receipt=dict(kind='supervisor_parent_wait',observer={key:parent[key] for key in ('pid','start_ticks','uid')},
                        worker={key:child[key] for key in ('pid','start_ticks','uid')},os_exit_code_known=True,exit_code=wait['os_exit_code'])
                    self.lease.record_owned_parent_wait(receipt);parent_recorded=True;self.parent_recorded=True;self.native_handoff=native
                    self.publish(phase='terminating' if native.get('stop_reason') or value.get('stop_reason') else 'handoff',native_receipt=wait)
                if self.ready is not None and time.monotonic()>=self.ready+self.budget.compute_seconds and not native.get('worker_handoff'):
                    self.lease.cancel_owned_request(self.runtime.policy,self.token,'wall_timeout')
                    supervision.request_stop(self.registry,self.job.id,native_token,'wall_timeout')
                    self.publish(phase='terminating',stop_reason='wall_timeout')
                if self.ready is None and time.monotonic()>self.bound+self.budget.bootstrap_seconds:
                    self.lease.cancel_owned_request(self.runtime.policy,self.token,'bootstrap_timeout')
                    supervision.request_stop(self.registry,self.job.id,native_token,'bootstrap_timeout')
                    self.publish(phase='terminating',stop_reason='bootstrap_timeout')
                if parent_recorded:
                    observed=self.handle.observe(self.guard)
                    if observed['state']=='gone':
                        self.observed_terminal=observed
                        committed=self.lease.finalize_owned_with_handle(self.guard,self.handle);self.committed=committed
                        self.publish(canonical_committed=committed['terminal_committed'],fd_cleanup=committed['fd_cleanup'])
                        if committed['terminal_committed']:
                            self.finish_after_release(native,observed);return
                stop=read(self.registry,self.job.id).get('stop_reason') or native.get('stop_reason')
                cleanup_due=self.cleanup_deadline(native,stop)
                if self.session.stop_attempts==0 and cleanup_due is not None and time.monotonic()>=cleanup_due:
                    if not stop:
                        self.lease.cancel_owned_request(self.runtime.policy,self.token,'supervision_lost')
                        self.publish(phase='terminating',stop_reason='supervision_lost',reason='Whole unit did not close during bounded cleanup')
                    self.publish(unit_stop_ack=self.session.stop())
                self.publish()
                self.wake.wait(.5);self.wake.clear()
            raise TimeoutError('Outside owner original whole-job budget exhausted; reservation remains guarded')
        except BaseException as error:
            if self.lease is not None and self.guard is not None and not self.dispatch_started:
                try:
                    self.lease.abandon_owned_before_dispatch(self.runtime.policy,self.token,str(error))
                    phase='cancelled' if read(self.registry,self.job.id).get('stop_reason')=='cancelled' else 'failed'
                    self.finish_without_unit(phase,str(error));return
                except Exception:pass
            if self.lease is not None and self.guard is None:
                try:
                    cancelled=self.lease.cancel_owned_request(self.runtime.policy,self.token,'supervision_lost')
                    if cancelled['state']=='cancelled':
                        self.finish_without_unit('failed',str(error));return
                except Exception:pass
            self.publish(phase='observation_unknown',reason=str(error),canonical_committed=bool(committed and committed.get('terminal_committed')),
                original_handles_retained=self.handle is not None)
        finally:
            if self.session is not None:
                cleanup=self.session.close()
                try:_diagnostic(self.registry,self.job.id,self.token,transport_cleanup=cleanup)
                except Exception:pass  # Preserve original handle/commit object for explicit same-process recovery.

    def cleanup_deadline(self,native,stop):
        now=time.monotonic()
        if stop and self.stop_started is None:self.stop_started=now
        starts=[]
        if self.stop_started is not None:starts.append(self.stop_started)
        handoff=(native.get('worker_handoff') or {}).get('observed_monotonic')
        if handoff is not None:
            if type(handoff) not in (int,float) or not self.bound<=handoff<=now:
                raise ValueError('Actual parent wait clock outside bound unit lifetime')
            starts.append(handoff)
        return min(starts)+self.budget.cleanup_seconds if starts else None

    def finish_without_unit(self,phase,reason):
        allowed=phase if phase in TERMINAL else 'failed'
        value=self.publish(phase=allowed,reason=reason,terminal_receipt={'kind':'managed_native_no_unit','reason':reason,
            'worker_started':False,'unit_dispatched':False},rank_reservation={'state':'released' if self.guard is not None else 'not_acquired','slots':0})
        self._publish_job(value,0 if allowed=='done' else None)

    def finish_after_release(self,native,observed):
        if (not self.committed or self.committed.get('terminal_committed') is not True or self.committed.get('lease_released') is not True
            or self.observed_terminal!=observed or observed.get('state')!='gone'):
            raise ValueError('Canonical held-FD commit must precede native terminal publication')
        terminal=self.committed['terminal'];wait=native['worker_handoff']
        stop=terminal['reason'] if terminal['reason'] in {'cancelled','wall_timeout','bootstrap_timeout','supervision_lost'} else read(self.registry,self.job.id).get('stop_reason') or native.get('stop_reason')
        mesh=self.job.extra.get('kind')=='plugin-blockmesh'
        publication=(self.registry.get(self.job.id).extra.get('mesh_publication') or {}) if mesh else {}
        done=terminal['state']=='finished' and wait['os_exit_code']==0 and native.get('worker_result',{}).get('complete') and not stop and (not mesh or publication.get('state')=='committed')
        phase='cancelled' if stop=='cancelled' else 'done' if done else 'failed'
        failure_detail=(native.get('worker_result',{}).get('error') or ('Mesh publication is not confirmed; inspect its receipt and backups.' if publication.get('state')!='committed' else None)) if mesh else None
        value=self.publish(phase=phase,reason=stop or (None if done else failure_detail or wait.get('reason') or terminal['reason'] or 'Native worker failed'),
            terminal_receipt={**terminal['terminal_receipt'],'actual_worker_exit_code':wait['os_exit_code']},
            rank_reservation={'state':'released','slots':0,'lease_id':self.lease.lease_id})
        self._publish_job(value,wait['os_exit_code'])
        if mesh:self.registry.update_extra(self.job.id,stage='completed' if done else phase,
            mesh_publication={**publication,'task_terminal':phase,'actual_worker_exit_code':wait['os_exit_code']})
        if mesh and done:
            from core.native_preview_jobs import request_native_preview
            request_native_preview(Path(self.job.case_path))

    def _publish_job(self,value,code):
        with self.registry._connect() as connection:
            connection.execute('UPDATE jobs SET status=?,return_code=?,error=?,finished_at=?,process_pid=NULL,process_start_ticks=NULL,updated_at=? WHERE id=?',
                ('done' if value['phase']=='done' else 'failed',code,value.get('reason'),time.time(),time.time(),self.job.id))


def resume_held_observation(registry,job_id):
    """Private explicit same-process handoff. Never reconstruct FD authority or start a worker."""
    with _LOCK:owner=_OWNERS.get(job_id)
    if owner is None or owner.registry is not registry:raise ValueError('Original outside owner object unavailable')
    with owner.lock:
        if owner.thread.is_alive():raise ValueError('Original owner is still active')
        value=read(registry,job_id)
        if value['token']!=owner.token or not evidence.same(evidence.identity(os.getpid()),value.get('owner')):
            raise ValueError('Outside owner epoch changed; opaque authority unavailable')
        if owner.committed and owner.committed.get('terminal_committed'):
            owner.publish(canonical_committed=True,fd_cleanup=owner.committed['fd_cleanup'])
            owner.finish_after_release(owner.native_handoff,owner.observed_terminal)
            return {'state':'terminal_publication_completed','canonical_retry':False}
        if owner.handle is None or not owner.parent_recorded:return {'state':'unknown','reason':'original_handle_or_actual_parent_wait_unavailable'}
        owner.runtime.validate(pool=False)
        observed=owner.handle.observe(owner.guard)
        if observed['state']!='gone':return observed
        owner.observed_terminal=observed
        owner.committed=owner.lease.finalize_owned_with_handle(owner.guard,owner.handle)
        if owner.committed.get('terminal_committed'):
            owner.publish(canonical_committed=True,fd_cleanup=owner.committed['fd_cleanup'])
            owner.finish_after_release(owner.native_handoff,observed)
        return owner.committed


def _require_registry(runtime,registry):
    expected=Path(runtime.registry_path)
    actual=Path(registry.db_path)
    if (any(ord(char)<32 or char=='\\' for char in expected.as_posix()+actual.as_posix())
        or not expected.is_absolute() or expected.resolve()!=expected or not actual.is_absolute() or actual.resolve()!=actual
        or actual!=expected or Path(runtime.transport.registry_path)!=expected):
        raise ValueError('Actual outside-owner JobRegistry differs from reviewed service binding')
