"""Native-only lifecycle CAS, process supervision and terminal evidence."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

from core import process_evidence as evidence

TERMINAL = {'done', 'failed'}


def read(registry, job_id):
    with registry._connect() as connection:
        row = connection.execute('SELECT payload_json FROM native_executions WHERE job_id=?', (job_id,)).fetchone()
    return json.loads(row[0]) if row else None


def update(registry, job_id, token, mutation, busy_timeout=None, expected_version=None):
    with registry._connect() as connection:
        if busy_timeout is not None: connection.execute(f'PRAGMA busy_timeout={int(busy_timeout)}')
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT payload_json FROM native_executions WHERE job_id=?', (job_id,)).fetchone()
        if not row: raise ValueError('Unknown native execution')
        value = json.loads(row[0])
        if value['token'] != token: raise ValueError('Native execution token mismatch')
        if value['phase'] in TERMINAL: return value
        if expected_version is not None and value['version'] != expected_version: return value
        mutation(value)
        value['version'] += 1
        value['updated_at'] = time.time()
        connection.execute('UPDATE native_executions SET payload_json=? WHERE job_id=?', (json.dumps(value), job_id))
        return value


def create(registry, job):
    limits = job.extra['plan']['limits']
    value = {'protocol': 1, 'token': uuid.uuid4().hex, 'version': 0, 'phase': 'dispatching',
        'updated_at': time.time(), 'boot_id': evidence.boot_id(), 'deadline': time.monotonic()+limits['wall_seconds'],
        'bootstrap_deadline': time.monotonic()+min(3, limits['wall_seconds']),
        'input_revision': job.extra['input_revision'], 'limits': limits, 'api_ack': False,
        'supervisor_claimed': False, 'worker_spawn_intent': False, 'worker_ready': False, 'execution_ready': False}
    with registry._connect() as connection:
        connection.execute('INSERT INTO native_executions(job_id,payload_json) VALUES(?,?)', (job.id, json.dumps(value)))
    return value


def ack_supervisor(registry, job_id, token, identity):
    if not identity or identity.get('state') in ('unknown', 'Z'): raise ValueError('Supervisor identity unknown')
    def mutate(value):
        if value['api_ack']: raise ValueError('Supervisor already acknowledged')
        value.update(api_ack=True, supervisor=identity, phase='preparing')
    return update(registry, job_id, token, mutate)


def request_stop(registry, job_id, token, reason):
    def mutate(value):
        value.setdefault('stop_reason', reason)
        value.update(phase='terminating', stop_requested_at=time.time())
    return update(registry, job_id, token, mutate)


def finish(registry, job_id, token, receipt, expected_version=None):
    with registry._connect() as connection:
        connection.execute('BEGIN IMMEDIATE')
        value = json.loads(connection.execute('SELECT payload_json FROM native_executions WHERE job_id=?', (job_id,)).fetchone()[0])
        if value['token'] != token: raise ValueError('Native execution token mismatch')
        if value['phase'] in TERMINAL: return value
        if value.get('managed_admission_id'): raise ValueError('Managed admission requires outside held-FD finalization')
        if expected_version is not None and value['version'] != expected_version: return value
        no_worker = not value['worker_spawn_intent'] and not value.get('worker')
        if not no_worker and evidence.group(value.get('worker'))['state'] != 'gone':
            raise ValueError('Native group exit is not confirmed')
        if receipt.get('outcome') == 'done' and not (value.get('worker') and value['worker_spawn_intent'] and receipt.get('worker_reaped') and receipt.get('os_exit_code') == 0
                and value.get('worker_result', {}).get('complete')):
            raise ValueError('Native completion proof is incomplete')
        observer=evidence.identity(os.getpid())
        if receipt.get('worker_reaped') and (not evidence.same(observer,value.get('supervisor')) or type(receipt.get('os_exit_code')) is not int):
            raise ValueError('Parent wait receipt requires the original supervisor identity and actual exit code')
        if value.get('stop_reason'):
            receipt={**receipt,'outcome':'failed','reason':value['stop_reason']}
        provenance='native_parent_wait' if receipt.get('worker_reaped') else 'native_no_worker' if no_worker else 'native_group_exit_observation'
        value.update(phase=receipt['outcome'], terminal_receipt={**receipt, 'kind':provenance,
            'observer_identity':observer, 'os_exit_code_known':bool(receipt.get('worker_reaped')),
            'resource_observation_id':(value.get('resources') or {}).get('observation_id'), 'execution_token': token,
            'input_revision': value['input_revision'], 'observed_at': time.time(), 'group_gone': True,
            'worker_identity': value.get('worker')}, version=value['version']+1, updated_at=time.time())
        connection.execute('UPDATE native_executions SET payload_json=? WHERE job_id=?', (json.dumps(value), job_id))
        connection.execute('UPDATE jobs SET status=?,return_code=?,error=?,finished_at=?,process_pid=NULL,process_start_ticks=NULL,updated_at=? WHERE id=?',
            (value['phase'], receipt.get('os_exit_code'), None if value['phase']=='done' else receipt.get('reason','Native execution failed'),
             time.time(), time.time(), job_id))
        return value


def observe(registry, row):
    value = read(registry, row['id'])
    if value and value.get('managed_admission_id'): return
    if not value or value['phase'] in TERMINAL: return
    if not value['api_ack'] and time.monotonic() < value['bootstrap_deadline']: return
    actual = evidence.identity((value.get('supervisor') or {}).get('pid')) if value.get('supervisor') else None
    if evidence.same(actual, value.get('supervisor')) and actual['state'] != 'Z':
        if time.monotonic() >= value['deadline']:
            try:
                update(registry,row['id'],value['token'],lambda state:state.update(phase='observation_unknown',
                    observation_reason='Deadline exceeded before supervisor terminal receipt'),busy_timeout=100,expected_version=value['version'])
            except sqlite3.OperationalError: pass
        return
    worker = value.get('worker')
    observed = evidence.group(worker) if worker else {'state': 'unknown'}
    if (worker and observed['state'] == 'gone') or (not value['worker_spawn_intent'] and actual is None):
        finish(registry, row['id'], value['token'], {'outcome':'failed', 'worker_reaped':False, 'os_exit_code':None,
            'reason':'Supervisor lost; actual worker exit code unknown'},expected_version=value['version'])
    else:
        update(registry, row['id'], value['token'], lambda state: state.update(phase='observation_unknown',
            observation_reason='Supervisor identity lost or inaccessible', process_observation=observed),expected_version=value['version'])


def projection(job):
    if (getattr(job,'extra',{}) or {}).get('managed_admission') is True:
        from core.managed_native import projection as managed_projection
        return managed_projection(job)
    value = getattr(job, 'native_execution', None)
    if not value:
        return {'state': job.status if job.status in TERMINAL else 'observation_unknown',
                'blocking': job.status == 'running', 'proof': 'legacy_unknown'}
    overdue=value['phase'] not in TERMINAL and time.monotonic() >= value['deadline']
    return {'state':'observation_unknown' if overdue else value['phase'], 'blocking':value['phase'] not in TERMINAL,
            'proof':'observed' if value.get('terminal_receipt') else 'pending',
            'terminal_receipt':value.get('terminal_receipt'), 'resources':value.get('resources'),
            'worker_rlimits':value.get('worker_rlimits'), 'supervisor_resources':value.get('supervisor_resources'),
            'supervisor_rlimits':value.get('supervisor_rlimits'), 'stop_reason':value.get('stop_reason'),
            'cancel_requested':bool(value.get('stop_reason'))}


def apply_limits(limits):
    import resource
    pairs = {'address_space':(resource.RLIMIT_AS, limits['memory_mb']*1024**2, limits['memory_mb']*1024**2),
             'cpu_time':(resource.RLIMIT_CPU, limits['wall_seconds'], limits['wall_seconds']+1),
             'file_size':(resource.RLIMIT_FSIZE, 1024**3, 1024**3)}
    result = {}
    for name,(kind,soft,hard) in pairs.items():
        current_soft,current_hard = resource.getrlimit(kind)
        finite = lambda proposed,current: proposed if current == resource.RLIM_INFINITY else min(proposed,current)
        hard = finite(hard,current_hard); soft = min(finite(soft,current_soft),hard)
        resource.setrlimit(kind,(soft,hard)); result[name]=list(resource.getrlimit(kind))
    return result


def supervisor(registry, job_id, token, worker_factory=None):
    if (read(registry,job_id) or {}).get('managed_admission_id'):
        return managed_supervisor(registry,job_id,token,worker_factory)
    me = evidence.identity(os.getpid())
    while True:
        value = read(registry, job_id)
        if not value or value['token'] != token or value['phase'] in TERMINAL: return 1
        if value['api_ack']: break
        if time.monotonic() >= value['bootstrap_deadline']: return 1
        time.sleep(.03)
    def claim(value):
        if value['supervisor_claimed'] or not evidence.same(value['supervisor'],me): raise ValueError('Supervisor already claimed or identity differs')
        value['supervisor_claimed']=True
    update(registry,job_id,token,claim)
    pending = [False]
    previous = signal.signal(signal.SIGTERM, lambda *_: pending.__setitem__(0,True))
    process = None
    try:
        actual_limits = apply_limits(value['limits'])
        own_resources = evidence.observe_limits(me)
        update(registry,job_id,token,lambda state:state.update(supervisor_rlimits=actual_limits,supervisor_resources=own_resources))
        value = read(registry,job_id)
        if value.get('stop_reason') or pending[0] or time.monotonic() >= value['deadline']:
            finish(registry,job_id,token,{'outcome':'failed','os_exit_code':None,'worker_reaped':False,'reason':value.get('stop_reason') or ('Deadline exceeded before worker spawn' if time.monotonic() >= value['deadline'] else 'Cancelled before worker spawn')})
            return 1
        def intend(state):
            if state['phase']=='preparing' and not state.get('stop_reason') and time.monotonic()<state['deadline']:
                state['worker_spawn_intent']=True
        intended=update(registry,job_id,token,intend)
        if intended['phase'] in TERMINAL:return 1
        if not intended['worker_spawn_intent']:
            finish(registry,job_id,token,{'outcome':'failed','worker_reaped':False,'os_exit_code':None,
                'reason':intended.get('stop_reason') or 'Worker launch no longer eligible'})
            return 1
        if worker_factory is None:
            from core.config import PROJECT_ROOT
            process = subprocess.Popen([sys.executable,str(PROJECT_ROOT/'scripts/native_startup_job.py'),job_id,token,'--worker'],
                start_new_session=True)
        else:
            process = worker_factory()
        guard = evidence.identity(process.pid)
        if not guard or guard.get('state')=='unknown' or guard['pgid'] != process.pid or guard['session_id'] != process.pid or guard['pgid']==os.getpgrp():
            update(registry,job_id,token,lambda state:state.update(phase='observation_unknown',worker={'pid':process.pid}))
            return 1
        guard['anchors']=[{k:v for k,v in guard.items() if k!='anchors'}]
        update(registry,job_id,token,lambda state:state.update(worker=guard))
        sent = False
        # Do not poll/reap the leader before its whole group is gone; this anchors the PGID.
        while True:
            value=read(registry,job_id)
            observed=evidence.group(guard)
            if observed['state']=='gone': break
            if observed['state']=='live':
                anchors=observed['members']
                if {(m['pid'],m['start_ticks']) for m in anchors} != {(m['pid'],m['start_ticks']) for m in guard['anchors']}:
                    guard['anchors']=anchors
                    update(registry,job_id,token,lambda state:state.update(worker=guard))
            if observed['state']=='unknown':
                update(registry,job_id,token,lambda state:state.update(phase='observation_unknown'))
            if not value.get('execution_ready') and value.get('worker_ready') and not value.get('stop_reason'):
                resources=evidence.observe_limits(guard)
                def ready(state):
                    if state['phase'] in ('preparing','dispatching') and time.monotonic() < state['deadline'] and evidence.same(evidence.identity(guard['pid']),guard) and not state.get('stop_reason'):
                        state.update(resources=resources,execution_ready=True,phase='running')
                update(registry,job_id,token,ready)
            reason='cancelled' if pending[0] else 'timeout' if time.monotonic()>=value['deadline'] else value.get('stop_reason')
            if reason and not sent:
                request_stop(registry,job_id,token,reason)
                if observed['safe_to_signal']:
                    try: os.killpg(guard['pgid'],signal.SIGKILL)
                    except ProcessLookupError: pass
                    sent=True
            time.sleep(.03)
        code=process.wait()
        value=read(registry,job_id)
        if code != 0 and not value.get('stop_reason') and time.monotonic() >= value['deadline']:
            request_stop(registry,job_id,token,'deadline_reached')
            value=read(registry,job_id)
        complete=code==0 and value.get('worker_result',{}).get('complete') and not value.get('stop_reason')
        finished=finish(registry,job_id,token,{'outcome':'done' if complete else 'failed','worker_reaped':True,'os_exit_code':code,
            'reason':value.get('stop_reason') or value.get('worker_result',{}).get('error') or 'Worker result missing or failed'})
        return 0 if finished['phase']=='done' else 1
    except Exception as exc:
        value=read(registry,job_id)
        if process is None:
            update(registry,job_id,token,lambda state:state.update(worker_spawn_intent=False))
            finish(registry,job_id,token,{'outcome':'failed','worker_reaped':False,'os_exit_code':None,'reason':str(exc)})
        else:
            request_stop(registry,job_id,token,'Supervisor error: '+str(exc))
        raise
    finally:
        signal.signal(signal.SIGTERM,previous)


def worker(registry, job_id, token, run_callable=None):
    if (read(registry,job_id) or {}).get('managed_admission_id'):
        return managed_worker(registry,job_id,token,run_callable)
    me=evidence.identity(os.getpid())
    value=read(registry,job_id)
    if not value or value['token']!=token: return 1
    while not evidence.same(value.get('worker'),me):
        if time.monotonic()>=value['bootstrap_deadline'] or value['phase'] in TERMINAL: return 1
        time.sleep(.03);value=read(registry,job_id)
    def report(state):
        if not evidence.same(state.get('worker'),me): raise ValueError('Worker identity changed')
        state.update(worker_ready=True,worker_rlimits=apply_limits(state['limits']))
    update(registry,job_id,token,report)
    stopped=threading.Event()
    def hard_stop(*_):
        os.killpg(os.getpgrp(),signal.SIGKILL)
    old_alarm = signal.signal(signal.SIGALRM,hard_stop)
    signal.setitimer(signal.ITIMER_REAL,max(.001,value['deadline']-time.monotonic()))
    def guard():
        last_disk_check=0
        while not stopped.wait(.05):
            current=read(registry,job_id)
            parent=evidence.identity(current['supervisor']['pid'])
            reason=current.get('stop_reason') or ('timeout' if time.monotonic()>=current['deadline'] else None)
            if not evidence.same(parent,current['supervisor']) or parent['state']=='Z': reason='supervision_lost'
            if time.monotonic()-last_disk_check >= 1:
                last_disk_check=time.monotonic()
                try:
                    from core.native_startup import check_run_size,RELATIVE
                    row=registry._fetch(job_id)
                    check_run_size(Path(row['case_path'])/RELATIVE/job_id,current['limits']['run_bytes'])
                except ValueError: reason='run_folder_limit'
            if reason:
                update(registry,job_id,token,lambda state:state.setdefault('stop_reason',reason))
                os.killpg(os.getpgrp(),signal.SIGKILL)
    threading.Thread(target=guard,daemon=True).start()
    try:
        while not read(registry,job_id).get('execution_ready'):
            if time.monotonic()>=value['deadline']: return 1
            time.sleep(.03)
        if read(registry,job_id).get('stop_reason') or time.monotonic() >= value['deadline']: return 1
        if run_callable is None:
            from core.native_startup import run
            run(job_id)
        else: run_callable()
        update(registry,job_id,token,lambda state:state.update(worker_result={'complete':True}))
        return 0
    except Exception as exc:
        update(registry,job_id,token,lambda state:state.update(worker_result={'complete':False,'error':str(exc)[-4000:]}))
        return 1
    finally:
        stopped.set()
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old_alarm)


def create_managed(registry, job, admission_id, *, bootstrap_deadline, controller_deadline, overall_deadline):
    """Created only after canonical admission. Compute time has not started."""
    value={'protocol':1,'token':uuid.uuid4().hex,'version':0,'phase':'dispatching','managed_admission_id':admission_id,
        'updated_at':time.time(),'boot_id':evidence.boot_id(),'deadline':None,'bootstrap_deadline':bootstrap_deadline,
        'controller_deadline':controller_deadline,'overall_deadline':overall_deadline,
        'input_revision':job.extra['input_revision'],'limits':job.extra['plan']['limits'],'api_ack':False,
        'supervisor_claimed':False,'worker_spawn_intent':False,'worker_ready':False,'execution_ready':False,
        'allocation_worker_ack':False}
    with registry._connect() as connection:
        connection.execute('INSERT INTO native_executions(job_id,payload_json) VALUES(?,?)',(job.id,json.dumps(value)))
    return value


def bind_managed_unit(registry,job_id,token,identity,*,bound_at,bootstrap_deadline,guard,affinity):
    if not evidence.same(evidence.identity(identity['pid']),identity):raise ValueError('Managed supervisor epoch changed')
    if not 0<bound_at<bootstrap_deadline or type(affinity) is not list or len(affinity)!=1:
        raise ValueError('Managed bootstrap clock/profile invalid')
    def mutate(value):
        if (not value.get('managed_admission_id') or value['api_ack'] or bound_at>value['controller_deadline']
            or time.monotonic()>value['controller_deadline']):raise ValueError('Managed unit already bound, late or missing admission')
        value.update(api_ack=True,supervisor=identity,unit_bound_monotonic=bound_at,bootstrap_deadline=bootstrap_deadline,
            allocation_guard=guard,allocation_affinity=affinity,phase='terminating' if value.get('stop_reason') else 'preparing')
    return update(registry,job_id,token,mutate)


def _managed_identity(pid):
    actual=evidence.identity(pid)
    if not actual or actual.get('state') in ('unknown','Z'):raise ValueError('Managed process epoch unavailable')
    uid=Path(f'/proc/{pid}').stat().st_uid
    if not evidence.same(evidence.identity(pid),actual):raise ValueError('Managed process epoch changed')
    return {**actual,'uid':uid}


def managed_resources(identity,value):
    """Stable actual aggregate CG bounds, distinct from requested per-process limits."""
    guard=value['allocation_guard'];expected=guard['identity'];group=guard['identity']['control_group']
    # The already reviewed guard binds the unified mount, path, device/inode and namespace.
    leaf=Path('/sys/fs/cgroup'+group)
    before=leaf.stat();resolved=leaf.resolve(strict=True)
    actual=_managed_identity(identity['pid'])
    mountinfo=evidence.read_bounded('/proc/self/mountinfo')
    mount=expected['mount']
    mapped=[]
    for row in mountinfo.splitlines():
        left,right=row.split(' - ',1);fields=left.split();tail=right.split()
        if fields[0]==str(mount['mount_id']):mapped.append((fields[2],fields[3],fields[4],tail[0]))
    if mapped!=[(mount['device'],'/','/sys/fs/cgroup','cgroup2')]:raise ValueError('Managed cgroup mount mapping changed')
    if (actual['uid']!=guard['identity']['manager']['uid'] or not evidence.same(actual,identity) or str(resolved)!=str(leaf)
        or (before.st_dev,before.st_ino)!=(expected['device'],expected['inode'])
        or Path('/proc/self/ns/mnt').stat().st_ino!=expected['mount_namespace']):
        raise ValueError('Managed resource/cgroup identity changed')
    membership=evidence.read_bounded(f'/proc/{identity["pid"]}/cgroup')
    if next((row[3:] for row in membership.splitlines() if row.startswith('0::')),None)!=group:
        raise ValueError('Managed process is outside owned cgroup')
    memory=int(evidence.read_bounded(leaf/'memory.max'));swap=int(evidence.read_bounded(leaf/'memory.swap.max'))
    cpus=sorted(os.sched_getaffinity(identity['pid']))
    try:quota=evidence.read_bounded(leaf/'cpu.max')
    except FileNotFoundError:quota=None
    after=leaf.stat()
    if (memory!=value['limits']['memory_mb']*1024**2 or swap!=0 or cpus!=value['allocation_affinity']
        or (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino)
        or not evidence.same(evidence.identity(identity['pid']),identity)
        or evidence.read_bounded(f'/proc/{identity["pid"]}/cgroup')!=membership
        or int(evidence.read_bounded(leaf/'memory.max'))!=memory or int(evidence.read_bounded(leaf/'memory.swap.max'))!=swap
        or sorted(os.sched_getaffinity(identity['pid']))!=cpus or evidence.read_bounded('/proc/self/mountinfo')!=mountinfo
        or leaf.resolve(strict=True)!=resolved or Path('/proc/self/ns/mnt').stat().st_ino!=expected['mount_namespace']):
        raise ValueError('Managed enforced resource profile not confirmed')
    return {'scope':'owned_service_aggregate','identity':actual,'cgroup':group,'device':before.st_dev,'inode':before.st_ino,
        'memory_max_bytes':memory,'memory_swap_max_bytes':swap,'affinity':cpus,'cpu_max':quota,
        'cpu_quota_state':'observed' if quota is not None else 'unknown_request_only',
        'worker_process':evidence.observe_limits(identity),'observed_monotonic':time.monotonic()}


def ack_managed_worker(registry,job_id,token,actual):
    value=read(registry,job_id)
    if not evidence.same(value.get('worker'),actual):raise ValueError('Managed worker epoch differs')
    resources=managed_resources(value['worker'],value)
    def mutate(state):
        if not evidence.same(state.get('worker'),actual) or state.get('allocation_worker_ack'):
            raise ValueError('Managed worker binding already acknowledged or changed')
        state.update(allocation_worker_ack=True,resources=resources)
    return update(registry,job_id,token,mutate)


def _managed_deadline(value):
    return min(value['overall_deadline'],value['deadline'] if value.get('execution_ready') else value['bootstrap_deadline'])


def _managed_handoff(registry,job_id,token,code):
    """Direct-parent wait is not a job terminal or proof that the whole unit is empty."""
    observer=_managed_identity(os.getpid())
    def mutate(value):
        if (not value.get('managed_admission_id') or not evidence.same(observer,value.get('supervisor'))
            or not value.get('worker') or type(code) is not int or value.get('worker_handoff') is not None):
            raise ValueError('Managed direct-parent wait identity/result invalid')
        value.update(phase='worker_handoff',worker_handoff={'kind':'native_parent_wait','observer_identity':observer,
            'worker_identity':value['worker'],'worker_reaped':True,'os_exit_code_known':True,'os_exit_code':code,
            'reason':value.get('stop_reason') or value.get('worker_result',{}).get('error'),
            'observed_monotonic':time.monotonic(),'unit_empty_proof':False})
    return update(registry,job_id,token,mutate)


def _managed_cgroup_members(value):
    """Bounded nofollow whole-unit census; any missing child/read is UNKNOWN."""
    import stat
    expected=value['allocation_guard']['identity']
    root=Path('/sys/fs/cgroup'+value['allocation_guard']['identity']['control_group'])
    if root.resolve(strict=True)!=root:raise ValueError('Managed cgroup resolved path changed')
    before=root.stat()
    if (before.st_dev,before.st_ino)!=(expected['device'],expected['inode']):raise ValueError('Managed cgroup inode changed')
    todo=[root];count=0;members=set()
    while todo:
        path=todo.pop();count+=1
        if count>128:raise ValueError('Managed cgroup census directory bound exceeded')
        descriptor=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fd=os.open('cgroup.procs',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=descriptor)
            try:raw=os.read(fd,65537)
            finally:os.close(fd)
            if len(raw)>65536:raise ValueError('Managed cgroup member read bound exceeded')
            for line in raw.splitlines():
                if not line.isdigit() or int(line)<=0:raise ValueError('Malformed cgroup PID')
                members.add(int(line))
            for name in os.listdir(descriptor):
                item=os.stat(name,dir_fd=descriptor,follow_symlinks=False)
                if stat.S_ISLNK(item.st_mode):raise ValueError('Unexpected cgroup symlink')
                if stat.S_ISDIR(item.st_mode):todo.append(path/name)
        finally:os.close(descriptor)
    after=root.stat()
    if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino):raise ValueError('Managed cgroup census changed identity')
    return members


def _managed_kind(registry,job_id):
    row=registry._fetch(job_id)
    if not row:raise ValueError('Unknown managed task')
    extra=json.loads(row['extra_json']);kind=extra.get('kind')
    if extra.get('managed_admission') is not True or kind not in ('native-startup','plugin-blockmesh'):
        raise ValueError('No fixed managed task adapter')
    return kind


def _managed_entry(registry,job_id):
    return 'scripts/plugin_mesh_job.py' if _managed_kind(registry,job_id)=='plugin-blockmesh' else 'scripts/native_startup_job.py'


def _managed_limits(registry,job_id,limits):
    if _managed_kind(registry,job_id)=='plugin-blockmesh':
        from core.managed_blockmesh import apply_limits as apply_mesh_limits
        return apply_mesh_limits(limits)
    return apply_limits(limits)


def managed_supervisor(registry,job_id,token,worker_factory=None):
    """Fixed service controller. The outside API owner alone may release its rank."""
    me=_managed_identity(os.getpid());process=None;pending=[False]
    while True:
        value=read(registry,job_id)
        if not value or value['token']!=token or value['phase'] in TERMINAL:return 1
        if time.monotonic()>=value['controller_deadline']:return 1
        if value['api_ack']:
            if not _managed_owner_current(registry,job_id,value):return 1
            break
        if time.monotonic()>=value['bootstrap_deadline']:return 1
        time.sleep(.03)
    def claim(state):
        if state['supervisor_claimed'] or not evidence.same(state['supervisor'],me):raise ValueError('Managed supervisor claim changed')
        state['supervisor_claimed']=True
    update(registry,job_id,token,claim)
    old=signal.signal(signal.SIGTERM,lambda *_:pending.__setitem__(0,True))
    try:
        limits=_managed_limits(registry,job_id,value['limits']);resources=managed_resources(me,value)
        update(registry,job_id,token,lambda state:state.update(supervisor_rlimits=limits,supervisor_resources=resources,worker_spawn_intent=True))
        # Even a post-dispatch cancel spawns only this fixed bootstrap worker, which cannot enter CFD without a fresh ready ack.
        if worker_factory is None:
            from core.config import PROJECT_ROOT
            process=subprocess.Popen([sys.executable,str(PROJECT_ROOT/_managed_entry(registry,job_id)),job_id,token,'--worker'],start_new_session=True)
        else:process=worker_factory()
        child=_managed_identity(process.pid)
        if child['pgid']!=process.pid or child['session_id']!=process.pid or child['pgid']==os.getpgrp():
            raise ValueError('Managed worker requires its own process group')
        child['anchors']=[dict(child)]
        update(registry,job_id,token,lambda state:state.update(worker=child))
        sent=False
        while process.poll() is None:
            value=read(registry,job_id);now=time.monotonic()
            if value.get('worker_ready') and value.get('allocation_worker_ack') and not value.get('execution_ready'):
                def ready(state):
                    if (not state.get('stop_reason') and now<state['bootstrap_deadline'] and _managed_owner_current(registry,job_id,state)
                        and evidence.same(evidence.identity(child['pid']),child)):
                        state.update(execution_ready=True,execution_ready_monotonic=now,deadline=now+state['limits']['wall_seconds'],phase='running')
                update(registry,job_id,token,ready)
            value=read(registry,job_id)
            reason=value.get('stop_reason') or ('supervision_lost' if not _managed_owner_current(registry,job_id,value) else 'cancelled' if pending[0] else 'wall_timeout' if now>=_managed_deadline(value) else None)
            if reason and not sent:
                request_stop(registry,job_id,token,reason)
                if (value.get('allocation_worker_ack') or now>=value['bootstrap_deadline']) and evidence.same(evidence.identity(child['pid']),child):
                    try:os.killpg(child['pgid'],signal.SIGKILL)
                    except ProcessLookupError:pass
                    sent=True
            time.sleep(.03)
        code=process.wait()
        _managed_handoff(registry,job_id,token,code)
        # A setsid descendant stays in this cgroup. Do not let RemainAfterExit disarm RuntimeMax while it survives.
        while True:
            try:
                if _managed_cgroup_members(read(registry,job_id))=={os.getpid()}:break
            except (OSError,ValueError):pass
            time.sleep(.1)
        return 0
    except Exception as error:
        update(registry,job_id,token,lambda state:state.update(phase='observation_unknown',observation_reason=str(error)))
        # A spawn/identity ambiguity must remain under the service timer, never publish a fabricated parent wait.
        if process is not None:
            while True:time.sleep(.2)
        return 1
    finally:signal.signal(signal.SIGTERM,old)


def managed_worker(registry,job_id,token,run_callable=None):
    me=_managed_identity(os.getpid());value=read(registry,job_id)
    while value and not evidence.same(value.get('worker'),me):
        if value['token']!=token or time.monotonic()>=value['bootstrap_deadline']:return 1
        time.sleep(.03);value=read(registry,job_id)
    if not value or value['token']!=token:return 1
    def report(state):
        if not evidence.same(state.get('worker'),me):raise ValueError('Managed worker epoch changed')
        state.update(worker_ready=True,worker_rlimits=_managed_limits(registry,job_id,state['limits']))
    update(registry,job_id,token,report)
    # A stop request may not erase the worker before the outside owner can bind its exact epoch.
    # This bounded wait grants no CFD authority and never extends the original bootstrap clock.
    while True:
        value=read(registry,job_id)
        if value.get('allocation_worker_ack'):break
        if time.monotonic()>=value['bootstrap_deadline']:return 1
        time.sleep(.03)
    stopped=threading.Event()
    def hard_stop(*_):os.killpg(os.getpgrp(),signal.SIGKILL)
    previous=signal.signal(signal.SIGALRM,hard_stop)
    signal.setitimer(signal.ITIMER_REAL,max(.001,_managed_deadline(value)-time.monotonic()))
    def guard():
        last_disk=0
        while not stopped.wait(.05):
            current=read(registry,job_id);parent=evidence.identity(current['supervisor']['pid'])
            reason=current.get('stop_reason') or ('wall_timeout' if time.monotonic()>=_managed_deadline(current) else None)
            if (not evidence.same(parent,current['supervisor']) or parent['state']=='Z'
                or not _managed_owner_current(registry,job_id,current)):reason='supervision_lost'
            if time.monotonic()-last_disk>=1:
                last_disk=time.monotonic()
                try:
                    if _managed_kind(registry,job_id)=='native-startup':
                        from core.native_startup import check_run_size,RELATIVE
                        check_run_size(Path(registry._fetch(job_id)['case_path'])/RELATIVE/job_id,current['limits']['run_bytes'])
                except ValueError:reason='run_folder_limit'
            if reason:
                request_stop(registry,job_id,token,reason);hard_stop();return
    threading.Thread(target=guard,daemon=True).start()
    try:
        while True:
            value=read(registry,job_id)
            if value.get('stop_reason') or time.monotonic()>=_managed_deadline(value) or not _managed_owner_current(registry,job_id,value):return 1
            if value.get('execution_ready'):break
            time.sleep(.03)
        signal.setitimer(signal.ITIMER_REAL,max(.001,value['deadline']-time.monotonic()))
        if run_callable is None:
            if _managed_kind(registry,job_id)=='plugin-blockmesh':
                from core.managed_blockmesh import run
            else:
                from core.native_startup import run
            run(job_id)
        else:run_callable()
        update(registry,job_id,token,lambda state:state.update(worker_result={'complete':True}))
        return 0
    except Exception as error:
        update(registry,job_id,token,lambda state:state.update(worker_result={'complete':False,'error':str(error)[-4000:]}))
        return 1
    finally:
        stopped.set();signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,previous)


def _managed_owner_current(registry,job_id,value):
    from core.managed_native import read as admission_read
    admission=admission_read(registry,job_id)
    if not admission or admission.get('admission_id')!=value['managed_admission_id']:return False
    owner=admission.get('owner');now=time.monotonic();heartbeat=admission.get('heartbeat_monotonic')
    return bool(owner and type(heartbeat) in (int,float) and 0<=now-heartbeat<=3
        and evidence.same(evidence.identity(owner.get('pid')),owner))
