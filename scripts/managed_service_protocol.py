"""Fixed service handshake/state contracts. No launcher, command, ENV or signal transport."""
from __future__ import annotations
import copy
import math
from scripts.owned_unit import UnitProtocolError, validate_parent_wait, _intent_valid, _full_valid


def service_properties(guard,budget,memory_mib):
    if not _intent_valid(guard) or guard.get('stage')!='intent':raise UnitProtocolError('Durable intent required')
    if type(memory_mib) is not int or not 0<memory_mib<=guard['ranks']*2560:
        raise UnitProtocolError('Invalid bounded service memory')
    return {'Description':guard['description'],'Type':'exec','RemainAfterExit':True,'CollectMode':'inactive',
        'Restart':'no','KillMode':'control-group','MemoryMax':memory_mib*1024**2,'MemorySwapMax':0,
        'RuntimeMaxUSec':budget.unit_runtime_seconds*1000000,'TimeoutStopUSec':budget.unit_stop_seconds*1000000,
        'JobTimeoutUSec':budget.controller_seconds*1000000,'TimeoutStartUSec':budget.bootstrap_seconds*1000000}


class ControllerProtocol:
    """Internal event reducer; executing an existing eligible worker is a later adapter stage."""
    def __init__(self,guard,budget,*,accepted_at,admitted_at,memory_mib,ranks):
        if not _intent_valid(guard) or guard.get('stage')!='intent' or not 0<=admitted_at-accepted_at<=budget.queue_seconds:
            raise UnitProtocolError('Admission event is not within queue budget')
        if type(ranks) is not int or ranks!=guard['ranks'] or not 1<=ranks<=4 or type(memory_mib) is not int or not 0<memory_mib<=ranks*2560:
            raise UnitProtocolError('Resource policy mismatch')
        self.guard=copy.deepcopy(guard);self.budget=budget;self.phase='controller_setup'
        self.events={'accepted':accepted_at,'admitted':admitted_at};self.stop_reason=None
        self.worker=None;self.parent=None;self.memory_mib=memory_mib;self.ranks=ranks

    def deadline(self):
        if self.phase=='controller_setup':return self.events['admitted']+self.budget.controller_seconds
        if self.phase=='worker_bootstrap':return self.events['unit_active']+self.budget.bootstrap_seconds
        if self.phase=='running':return self.events['execution_ready']+self.budget.compute_seconds
        if self.phase=='terminating':return self.events['termination_started']+self.budget.cleanup_seconds
        return None

    def bound(self,guard,*,unit_active_at,observed_at):
        if self.phase!='controller_setup' or self.stop_reason or not _full_valid(guard):
            raise UnitProtocolError('Late or invalid unit binding')
        if (guard['allocation_id']!=self.guard['allocation_id'] or guard['job_id']!=self.guard['job_id']
                or guard['binding']!=self.guard['binding'] or not self.events['admitted']<=unit_active_at<=observed_at
                or unit_active_at>self.deadline() or observed_at>unit_active_at+self.budget.bootstrap_seconds):
            raise UnitProtocolError('Unit setup/bootstrap deadline or identity mismatch')
        self.guard=copy.deepcopy(guard);self.events['unit_active']=unit_active_at;self.phase='worker_bootstrap'

    def ready(self,worker,evidence,*,observed_at):
        if self.phase!='worker_bootstrap' or self.stop_reason:raise UnitProtocolError('Stopped/late ready cannot execute')
        if (not self.events['unit_active']<=observed_at<=self.deadline()
                or evidence.get('identity_validated') is not True
                or evidence.get('memory_max_bytes')!=self.memory_mib*1024**2 or evidence.get('swap_max_bytes')!=0
                or not isinstance(evidence.get('affinity'),list)
                or any(type(value) is not int or value<0 for value in evidence['affinity'])
                or len(set(evidence['affinity']))!=self.ranks
                or worker.get('uid')!=self.guard['identity']['manager']['uid']
                or worker.get('control_group')!=self.guard['identity']['control_group']
                or worker.get('pid')==self.guard['identity']['controller']['pid']
                or any(type(worker.get(key)) is not int or worker[key]<=0 for key in ('pid','start_ticks'))):
            raise UnitProtocolError('Actual worker/resource readiness proof is unavailable')
        self.worker={key:worker[key] for key in ('pid','start_ticks','uid')}
        self.guard['owned_worker']=copy.deepcopy(self.worker)
        self.events['execution_ready']=observed_at;self.phase='running'

    def stop(self,reason,*,observed_at):
        if reason not in ('cancelled','wall_timeout','bootstrap_timeout','supervision_lost'):
            raise UnitProtocolError('Unknown fixed stop reason')
        if type(observed_at) not in (int,float) or not math.isfinite(observed_at) or observed_at<max(self.events.values()):
            raise UnitProtocolError('Stop event must be finite and no earlier than known facts')
        if not self.stop_reason:
            self.stop_reason=reason;self.events['termination_started']=observed_at
        self.phase='terminating'

    def parent_wait(self,receipt):
        if self.phase not in ('running','terminating','handoff') or self.worker is None:
            raise UnitProtocolError('Worker was never execution-ready')
        validated=validate_parent_wait(self.guard,receipt)
        if validated['worker']!=self.worker or (self.parent is not None and validated!=self.parent):
            raise UnitProtocolError('Worker identity/result cannot change')
        self.parent=validated;self.phase='handoff'

    def handoff(self):
        if self.parent is None:raise UnitProtocolError('No actual parent-wait receipt')
        return {'kind':'external_unit_observer_handoff','guard':copy.deepcopy(self.guard),
            'parent_wait_receipt':copy.deepcopy(self.parent),'stop_reason':self.stop_reason,
            'unit_empty_proven':False,'controller_may_exit':True}
