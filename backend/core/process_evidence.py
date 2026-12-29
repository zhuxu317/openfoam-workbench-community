"""Read-only Linux evidence for an already bound process, never resource admission."""
import os
from pathlib import Path
import time
import uuid


def boot_id():
    try: return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError: return None


def identity(pid):
    try:
        fields = Path(f'/proc/{int(pid)}/stat').read_text().rsplit(') ', 1)[1].split()
        return {'pid': int(pid), 'start_ticks': int(fields[19]), 'pgid': int(fields[2]),
                'session_id': int(fields[3]), 'state': fields[0], 'boot_id': boot_id()}
    except (FileNotFoundError, ProcessLookupError):
        return None
    except (OSError, ValueError, IndexError, TypeError):
        return {'state': 'unknown'}


def same(actual, expected):
    return bool(actual and expected and all(actual.get(k) == expected.get(k) and expected.get(k) is not None
                for k in ('pid', 'start_ticks', 'pgid', 'session_id', 'boot_id')))


def group(expected):
    unknown = {'state': 'unknown', 'safe_to_signal': False}
    try:
        if not expected or not expected.get('boot_id') or expected.get('boot_id') != boot_id(): return unknown
    except OSError: return unknown
    leader = identity(expected.get('pid'))
    if leader is not None and not same(leader, expected): return unknown
    members = []
    try:
        for path in Path('/proc').iterdir():
            if not path.name.isdigit(): continue
            member = identity(int(path.name))
            if member and member['state'] == 'unknown': return unknown
            if member and member['pgid'] == expected['pgid'] and member['session_id'] == expected['session_id'] and member['state'] != 'Z':
                members.append(member)
        anchored = same(leader, expected) or any(same(m, a) for m in members for a in expected.get('anchors', []))
        if members and not anchored: return unknown
        return {'state': 'live' if members else 'gone', 'members': members, 'safe_to_signal': anchored}
    except (OSError, KeyError):
        return unknown


def read_bounded(path, limit=65536):
    with Path(path).open('r') as stream:
        value = stream.read(limit + 1)
    if len(value) > limit: raise ValueError('OS evidence exceeds read bound')
    return value.strip()


def observe_limits(expected):
    result = {'observation_id':uuid.uuid4().hex, 'observed_from': time.time(), 'identity': expected, 'scope': 'bound_process_snapshot',
              'state': 'unknown', 'rlimits': {}, 'affinity': None,
              'cgroup': {'state': 'unknown', 'levels': [], 'effective_host_limit': 'unknown'}}
    before = identity(expected.get('pid')) if expected else None
    if not same(before, expected): return {**result, 'reason': 'process_identity_unconfirmed'}
    pid = expected['pid']
    originals = {}
    def read(path):
        value = read_bounded(path)
        originals[str(path)] = value
        return value
    try:
        raw = read(f'/proc/{pid}/limits')
        for name, key, scope in [('Max address space', 'address_space', 'per_process_virtual_bytes'),
                                 ('Max cpu time', 'cpu_time', 'per_process_cpu_seconds'),
                                 ('Max file size', 'file_size', 'per_file_bytes')]:
            line = next((line for line in raw.splitlines() if line.startswith(name)), None)
            if line:
                fields = line[len(name):].split()
                result['rlimits'][key] = {'soft': fields[0], 'hard': fields[1], 'scope': scope,
                                          'source': f'/proc/{pid}/limits'}
    except (OSError, ValueError, IndexError): pass
    try: result['affinity'] = {'cpus': sorted(os.sched_getaffinity(pid)), 'scope': 'worker_thread_at_observation'}
    except (OSError, AttributeError): pass
    try:
        namespaces = [(f'/proc/{pid}/ns/{name}', os.readlink(f'/proc/{pid}/ns/{name}')) for name in ('mnt','cgroup')]
        if any(link != os.readlink('/proc/self/ns/'+path.rsplit('/',1)[1]) for path,link in namespaces):
            raise ValueError('Process namespace differs from observer')
        membership = read(f'/proc/{pid}/cgroup')
        unified = next(line.split(':', 2)[2] for line in membership.splitlines() if line.startswith('0::'))
        mountinfo = read('/proc/self/mountinfo')
        mount = next(line for line in mountinfo.splitlines() if ' - cgroup2 ' in line).split(' - ', 1)[0].split()
        if chr(92) in mount[3] or chr(92) in mount[4]: raise ValueError('Escaped cgroup mount mapping unsupported')
        mount_root, mountpoint = Path(mount[3]), Path(mount[4]).resolve()
        relative = Path(unified).relative_to(mount_root)
        leaf = (mountpoint / relative).resolve()
        if not mountpoint.is_dir() or not leaf.is_dir() or not leaf.is_relative_to(mountpoint): raise ValueError('cgroup path outside mount')
        levels = []
        current = leaf
        for _ in range(64):
            values = {}
            for name in ('memory.max', 'cpu.max', 'cpuset.cpus.effective'):
                try: values[name] = {'state': 'observed', 'raw': read(current / name)}
                except (OSError, ValueError): values[name] = {'state': 'unknown'}
            levels.append({'path': str(current), 'values': values})
            if current == mountpoint: break
            current = current.parent
        any_control=any(value['state']=='observed' for level in levels for value in level['values'].values())
        result['cgroup'] = {'state': 'partial' if any_control else 'unknown', 'levels': levels, 'visible_root_reached': current == mountpoint,
                            'host_ancestors_complete': 'unknown', 'effective_host_limit': 'unknown',
                            'namespaces': namespaces, 'scope': 'shared_or_inherited_cgroup_not_a_job_allocation'}
    except (OSError, ValueError, IndexError, StopIteration) as error:
        result['cgroup']['reason']=str(error)[:200]
    try:
        stable = same(identity(pid), expected) and all(read_bounded(path) == value for path, value in originals.items())
        if result['cgroup'].get('namespaces') and any(os.readlink(path) != link for path,link in namespaces): stable = False
        if result['affinity'] and sorted(os.sched_getaffinity(pid)) != result['affinity']['cpus']: stable = False
    except (OSError, ValueError, AttributeError): stable = False
    if not stable:
        return {'state': 'unknown', 'reason': 'identity_or_limits_changed_during_observation', 'identity': expected, 'observation_id':result['observation_id'],
                'observed_from': result['observed_from'], 'observed_to': time.time()}
    import json
    if len(json.dumps(result)) > 256*1024:
        return {'state':'unknown','reason':'resource_evidence_bound','identity':expected,'observation_id':result['observation_id']}
    observed = bool(result['rlimits'] or result['affinity'] or result['cgroup']['state'] == 'partial')
    result.update(state='partial' if observed else 'unknown', observed_to=time.time())
    return result
