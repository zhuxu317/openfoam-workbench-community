"""Pure pool identity and pinned host-policy contracts; no dispatch or configuration writes."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re


class PoolIdentityError(RuntimeError):
    pass


class HostPolicyUnavailable(RuntimeError):
    pass


def _positive_int(value):
    return type(value) is int and value > 0


def pool_identity(state, root, capacity, new_pool_id, *, existing):
    """Validate before callers mutate/clean state, including legacy capacity-only pools."""
    if not isinstance(state, dict) or not _positive_int(capacity):
        raise PoolIdentityError('Invalid pool state or requested capacity')
    stored_limit = state.get('rank_limit')
    if stored_limit is not None and (not _positive_int(stored_limit) or stored_limit != capacity):
        raise PoolIdentityError(f'Pool capacity mismatch: stored={stored_limit!r}, caller={capacity}; state unchanged')
    if stored_limit is None and existing:
        raise PoolIdentityError('Existing state has no recorded pool capacity; explicit migration required; state unchanged')
    identity = state.get('pool_identity')
    if identity is None:
        return {'schema_version': 1, 'pool_id': new_pool_id,
                'canonical_state_root': str(Path(root).resolve()), 'rank_limit': capacity}
    if (not isinstance(identity, dict) or identity.get('schema_version') != 1
            or not isinstance(identity.get('pool_id'), str)
            or not re.fullmatch(r'[0-9a-f]{32}', identity['pool_id'])
            or identity.get('canonical_state_root') != str(Path(root).resolve())
            or type(identity.get('rank_limit')) is not int or identity['rank_limit'] != capacity):
        raise PoolIdentityError('Pool identity/path/capacity mismatch; state unchanged')
    return dict(identity)


@dataclass(frozen=True)
class ExecutionBudget:
    queue_seconds: int
    controller_seconds: int
    bootstrap_seconds: int
    compute_seconds: int
    cleanup_seconds: int
    unit_stop_seconds: int
    outer_overhead_seconds: int

    @property
    def unit_runtime_seconds(self):
        return self.bootstrap_seconds + self.compute_seconds + self.cleanup_seconds

    @property
    def total_seconds(self):
        return (self.queue_seconds + self.controller_seconds + self.unit_runtime_seconds
                + self.unit_stop_seconds + self.outer_overhead_seconds)

    def deadlines(self, *, accepted_at, admitted_at, unit_active_at, execution_ready_at, termination_started_at):
        anchors=(accepted_at,admitted_at,unit_active_at,execution_ready_at,termination_started_at)
        if any(type(value) not in (int,float) or not math.isfinite(value) for value in anchors):
            raise HostPolicyUnavailable('invalid_clock_anchor')
        durations=(self.queue_seconds,self.controller_seconds,self.bootstrap_seconds,self.compute_seconds)
        if any(later<earlier or later-earlier>duration for earlier,later,duration in zip(anchors,anchors[1:],durations)):
            raise HostPolicyUnavailable('phase_deadline_exceeded')
        return {'queue':accepted_at+self.queue_seconds,
            'controller':admitted_at+self.controller_seconds,
            'bootstrap':unit_active_at+self.bootstrap_seconds,
            'compute':execution_ready_at+self.compute_seconds,
            'cleanup':termination_started_at+self.cleanup_seconds,
            'unit_runtime':unit_active_at+self.unit_runtime_seconds,
            'unit_stop':termination_started_at+self.cleanup_seconds+self.unit_stop_seconds,
            'overall':accepted_at+self.total_seconds}


@dataclass(frozen=True)
class HostPolicy:
    schema_version: int
    policy_id: str
    revision: int
    host_id: str
    canonical_state_root: str
    canonical_scheduler_path: str
    pool_id: str
    rank_limit: int
    memory_per_rank_mib: int
    swap_max_bytes: int
    headroom_bytes: int
    max_total_seconds: int
    max_unit_runtime_seconds: int
    unit_stop_seconds: int
    outer_overhead_seconds: int

    def check_request(self, *, ranks, memory_mib, queue_seconds, controller_seconds,
                      bootstrap_seconds, compute_seconds, cleanup_seconds):
        if not _positive_int(ranks) or ranks > self.rank_limit:
            raise HostPolicyUnavailable('request_exceeds_rank_capacity')
        if not _positive_int(memory_mib) or memory_mib > ranks * self.memory_per_rank_mib:
            raise HostPolicyUnavailable('request_exceeds_memory_policy')
        if (type(queue_seconds) is not int or queue_seconds<0
                or any(not _positive_int(value) for value in
                    (controller_seconds,bootstrap_seconds,compute_seconds,cleanup_seconds))):
            raise HostPolicyUnavailable('request_exceeds_total_time_policy')
        budget=ExecutionBudget(queue_seconds,controller_seconds,bootstrap_seconds,compute_seconds,
            cleanup_seconds,self.unit_stop_seconds,self.outer_overhead_seconds)
        if (budget.total_seconds>self.max_total_seconds
                or budget.unit_runtime_seconds>self.max_unit_runtime_seconds):
            raise HostPolicyUnavailable('request_exceeds_total_time_policy')
        return budget


def load_host_policy(path, *, expected_sha256, expected_host_id, expected_policy_id,
                     expected_revision, expected_state_root, expected_pool_id):
    """Arguments must come from trusted server wiring, never request/ENV-selected paths."""
    try:
        if not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError('missing policy digest')
        policy_path = Path(path)
        if not policy_path.is_absolute() or not Path(expected_state_root).is_absolute():
            raise ValueError('policy/state paths must be absolute')
        payload = policy_path.read_bytes()
        if len(payload) > 16384 or hashlib.sha256(payload).hexdigest() != expected_sha256:
            raise ValueError('policy digest mismatch')
        policy = HostPolicy(**json.loads(payload))
        if (type(policy.schema_version) is not int or policy.schema_version != 3
                or not _positive_int(policy.revision) or policy.revision != expected_revision
                or not policy.policy_id or policy.policy_id != expected_policy_id
                or not policy.host_id or policy.host_id != expected_host_id
                or policy.pool_id != expected_pool_id
                or not re.fullmatch(r'[0-9a-f]{32}', policy.pool_id)
                or policy.canonical_state_root != str(Path(expected_state_root).resolve())
                or not Path(policy.canonical_state_root).is_absolute()
                or not isinstance(policy.canonical_scheduler_path,str)
                or not Path(policy.canonical_scheduler_path).is_absolute()
                or policy.canonical_scheduler_path!=str(Path(policy.canonical_scheduler_path).resolve())):
            raise ValueError('policy identity mismatch')
        required = {'rank_limit': 4, 'memory_per_rank_mib': 2560, 'swap_max_bytes': 0,
                    'headroom_bytes': 3 * 1024**3, 'max_total_seconds': 600,
                    'max_unit_runtime_seconds':590,'unit_stop_seconds':5,'outer_overhead_seconds':5}
        if any(type(getattr(policy, key)) is not int or getattr(policy, key) != value
               for key, value in required.items()):
            raise ValueError('host resource policy mismatch')
        return policy
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise HostPolicyUnavailable(f'host_policy_unavailable: {error}') from error


def bind_existing_pool(policy):
    """Read-only preflight. The allocator must recheck this binding under its own lock."""
    path = Path(policy.canonical_state_root) / 'state.json'
    try:
        before = path.stat()
        state = json.loads(path.read_bytes())
        after = path.stat()
        signature = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if signature(before) != signature(after):
            raise ValueError('pool snapshot changed')
        identity = pool_identity(state, path.parent, policy.rank_limit, '', existing=True)
        if not state.get('pool_identity') or identity['pool_id'] != policy.pool_id:
            raise ValueError('canonical pool identity is missing or mismatched')
        binding = state.get('host_policy')
        if binding != {'policy_id': policy.policy_id, 'revision': policy.revision}:
            raise ValueError('canonical pool policy revision is missing or mismatched')
        return identity
    except (OSError, ValueError, TypeError, PoolIdentityError) as error:
        raise HostPolicyUnavailable(f'canonical_pool_unavailable: {error}') from error
