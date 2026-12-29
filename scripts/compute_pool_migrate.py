#!/usr/bin/env python3
"""Explicit offline pool enrollment/rollback. Never stops clients or deploys code."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.compute_pool_policy import HostPolicyUnavailable, load_host_policy


class MigrationRefused(RuntimeError):
    pass


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def pinned(path, expected):
    path=Path(path)
    if not path.is_absolute(): raise MigrationRefused('All transaction paths must be absolute')
    payload=path.read_bytes()
    if digest(payload)!=expected: raise MigrationRefused(f'CAS input changed: {path.name}')
    return payload


@contextmanager
def exclusive(root):
    import fcntl
    if not root.is_dir() or not (root/'state.lock').is_file():
        raise MigrationRefused('Existing canonical root and lock are required; never initialize another pool')
    with (root/'state.lock').open('r+') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(lock.fileno(),fcntl.LOCK_UN)


def sync_directory(path):
    descriptor=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def write_new(path,payload):
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(descriptor,'wb') as output:
        output.write(payload);output.flush();os.fsync(output.fileno())
    sync_directory(path.parent)


def replace_state(path,payload):
    temporary=path.with_name('.migration-'+uuid.uuid4().hex+'.tmp')
    write_new(temporary,payload)
    temporary.replace(path);sync_directory(path.parent)
    if path.read_bytes()!=payload: raise MigrationRefused('Post-write readback failed; inspect transaction evidence')


def process_identity(pid):
    try:
        data=Path(f'/proc/{pid}/stat').read_text();fields=data[data.rfind(')')+2:].split()
        return {'pid':pid,'start_ticks':int(fields[19]),'state':fields[0]}
    except FileNotFoundError: return None


def no_live_clients(receipt, scheduler_path):
    for owner in receipt['old_owner_identities']:
        observed=process_identity(owner['pid'])
        if observed and observed['start_ticks']==owner['start_ticks'] and observed['state']!='Z':
            raise MigrationRefused('An explicitly recorded old owner is still live')
    for path in Path('/proc').iterdir():
        if not path.name.isdigit() or int(path.name)==os.getpid(): continue
        try:
            if path.stat().st_uid!=os.getuid(): continue
            argv=(path/'cmdline').read_bytes().split(b'\0')
            if any(Path(os.fsdecode(arg)).name==Path(scheduler_path).name for arg in argv if arg):
                raise MigrationRefused('A scheduler client is still present; cannot mix old/new owners')
        except (FileNotFoundError,ProcessLookupError): continue


def verify_quiescence(spec,policy,process_check,now):
    receipt=json.loads(pinned(spec['quiescence_path'],spec['quiescence_sha256']))
    if (type(receipt.get('schema_version')) is not int or receipt.get('schema_version')!=1 or receipt.get('host_id')!=policy.host_id
            or receipt.get('canonical_state_root')!=policy.canonical_state_root
            or receipt.get('launch_sources_frozen') is not True
            or receipt.get('all_old_clients_stopped') is not True
            or not isinstance(receipt.get('freeze_id'),str) or not receipt['freeze_id']
            or type(receipt.get('checked_at')) not in (float,int)
            or type(receipt.get('expires_at')) not in (float,int)
            or not (now-300<=receipt['checked_at']<=now<=receipt['expires_at']<=receipt['checked_at']+300)
            or not isinstance(receipt.get('old_owner_identities'),list)):
        raise MigrationRefused('Fresh pinned Main quiescence evidence is required')
    for owner in receipt['old_owner_identities']:
        if not isinstance(owner,dict) or any(type(owner.get(key)) is not int or owner[key]<=0 for key in ('pid','start_ticks')):
            raise MigrationRefused('Invalid old-owner identity evidence')
    process_check(receipt,spec['scheduler_path'])
    return receipt


def quiescent_state(payload):
    state=json.loads(payload)
    if (not isinstance(state,dict) or type(state.get('schema_version')) is not int
            or state.get('schema_version') not in (1,2)
            or not isinstance(state.get('leases'),list) or state.get('leases')
            or not isinstance(state.get('events'),list)
            or (state.get('schema_version')==2 and 'requests' not in state)
            or not isinstance(state.get('requests',[]),list)):
        raise MigrationRefused('Pool must have explicit known schema, empty leases and valid events/requests')
    terminal={'finished','failed','released','rejected','resource_unavailable','queue_timeout','owner_exited','unsupported'}
    if any(not isinstance(row,dict) or row.get('state') not in terminal for row in state.get('requests',[])):
        raise MigrationRefused('Pool has active or unknown requests')
    return state


def transaction(spec,mode='plan',*,lock_factory=exclusive,process_check=no_live_clients,now=None):
    """Test injection is internal-only; CLI has no alternate lock/process/command hooks."""
    clock=time.time if now is None else lambda:now
    checked_at=clock()
    root=Path(spec['state_root']).resolve()
    if str(root)!=spec['state_root']: raise MigrationRefused('State root must be canonical and absolute')
    policy=load_host_policy(spec['policy_path'],expected_sha256=spec['policy_sha256'],
        expected_host_id=spec['host_id'],expected_policy_id=spec['policy_id'],
        expected_revision=spec['revision'],expected_state_root=root,expected_pool_id=spec['pool_id'])
    if spec['scheduler_path']!=policy.canonical_scheduler_path:
        raise MigrationRefused('Scheduler path is not the policy-pinned canonical deployment path')
    pinned(spec['scheduler_path'],spec['scheduler_sha256'])
    pinned(spec['old_scheduler_backup'],spec['old_scheduler_sha256'])
    evidence=Path(spec['evidence_dir'])
    if not evidence.is_absolute() or evidence.resolve().is_relative_to(root):
        raise MigrationRefused('Transaction evidence must be outside the canonical pool')
    if mode not in ('plan','commit','rollback'): raise MigrationRefused('Unknown transaction mode')
    if mode!='plan' and spec.get('confirm_frozen_pool') is not True:
        raise MigrationRefused('Main must explicitly confirm all launch sources remain frozen')
    with lock_factory(root):
        receipt=verify_quiescence(spec,policy,process_check,checked_at)
        before=pinned(root/'state.json',spec['state_sha256'])
        state=quiescent_state(before)
        if mode=='rollback':
            manifest=json.loads(pinned(evidence/'transaction.json',spec['transaction_sha256']))
            if (manifest['canonical_state_root']!=str(root) or manifest['after_state_sha256']!=digest(before)
                    or manifest['pool_id']!=policy.pool_id
                    or manifest['policy_id']!=policy.policy_id or manifest['revision']!=policy.revision
                    or manifest['scheduler_sha256']!=spec['scheduler_sha256']
                    or manifest['old_scheduler_sha256']!=spec['old_scheduler_sha256']):
                raise MigrationRefused('Rollback does not match the exact unchanged committed state')
            restored=pinned(evidence/'before-state.json',manifest['before_state_sha256'])
            quiescent_state(restored)
            verify_quiescence(spec,policy,process_check,clock())
            pinned(root/'state.json',spec['state_sha256'])
            replace_state(root/'state.json',restored)
            rollback={'restored_state_sha256':digest(restored),'freeze_id':receipt['freeze_id'],'at':checked_at}
            write_new(evidence/'rollback.json',(json.dumps(rollback,indent=2)+'\n').encode())
            return rollback
        old_capacity=state.get('rank_limit')
        if old_capacity is not None and (type(old_capacity) is not int or old_capacity!=policy.rank_limit):
            raise MigrationRefused('Existing capacity differs; this tool cannot resize a pool')
        identity={'schema_version':1,'pool_id':policy.pool_id,
            'canonical_state_root':str(root),'rank_limit':policy.rank_limit}
        if state.get('pool_identity') not in (None,identity):
            raise MigrationRefused('Existing pool identity differs; no silent rebinding')
        binding={'policy_id':policy.policy_id,'revision':policy.revision}
        if state.get('host_policy') not in (None,binding):
            raise MigrationRefused('Existing policy revision differs; no silent upgrade')
        state.update(schema_version=2,rank_limit=policy.rank_limit,pool_identity=identity,host_policy=binding)
        state.setdefault('requests',[])
        after=(json.dumps(state,indent=2,sort_keys=True)+'\n').encode()
        result={'canonical_state_root':str(root),'pool_id':policy.pool_id,'policy_id':policy.policy_id,
            'revision':policy.revision,'before_state_sha256':digest(before),'after_state_sha256':digest(after),
            'scheduler_sha256':spec['scheduler_sha256'],'old_scheduler_sha256':spec['old_scheduler_sha256'],
            'policy_sha256':spec['policy_sha256'],'quiescence_sha256':spec['quiescence_sha256'],
            'freeze_id':receipt['freeze_id'],'at':checked_at}
        if mode=='plan': return result
        evidence.mkdir(parents=True,exist_ok=False)
        write_new(evidence/'before-state.json',before)
        write_new(evidence/'transaction.json',(json.dumps(result,indent=2)+'\n').encode())
        # Recheck external freeze evidence/processes immediately before the one state replacement.
        verify_quiescence(spec,policy,process_check,clock())
        pinned(spec['scheduler_path'],spec['scheduler_sha256'])
        pinned(root/'state.json',spec['state_sha256'])
        replace_state(root/'state.json',after)
        write_new(evidence/'committed.json',(json.dumps({'after_state_sha256':digest(after)})+'\n').encode())
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('plan','commit','rollback'))
    for name in ('state-root','state-sha256','pool-id','policy-path','policy-sha256','host-id','policy-id',
                 'scheduler-path','scheduler-sha256','old-scheduler-backup','old-scheduler-sha256',
                 'quiescence-path','quiescence-sha256','evidence-dir'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--revision',type=int,required=True)
    parser.add_argument('--transaction-sha256')
    parser.add_argument('--confirm-frozen-pool',action='store_true')
    args=vars(parser.parse_args());mode=args.pop('mode')
    if os.name!='posix': parser.error('Live migration requires Linux; pure contracts are portable')
    if mode=='rollback' and not args['transaction_sha256']: parser.error('Rollback requires the pinned transaction digest')
    try: print(json.dumps(transaction(args,mode),indent=2))
    except (MigrationRefused,HostPolicyUnavailable,OSError,ValueError,TypeError,KeyError) as error:
        parser.exit(2,f'Migration refused: {error}\n')
    return 0


if __name__=='__main__': raise SystemExit(main())
