"""Owned-service identity/proof observations. All OS transport is bounded and read-only."""
from __future__ import annotations
import copy
import base64
from dataclasses import dataclass
import errno
import hashlib
import json
import stat
import threading
from datetime import datetime, timezone
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import time


class UnitProtocolError(RuntimeError): pass


def unknown(reason):
    return {'state':'unknown','reason':reason,'safe_to_signal':False}


def binding_for(policy):
    return {key:getattr(policy,key) for key in ('canonical_state_root','canonical_scheduler_path',
        'pool_id','policy_id','revision','host_id','rank_limit')}


def binding_matches(binding,state,root,scheduler):
    return (_binding_valid(binding) and binding.get('canonical_state_root')==str(Path(root).resolve())
        and binding.get('canonical_scheduler_path')==str(Path(scheduler).resolve())
        and binding.get('rank_limit')==4 and state.get('rank_limit')==4
        and state.get('pool_identity')=={'schema_version':1,'pool_id':binding.get('pool_id'),
            'canonical_state_root':binding.get('canonical_state_root'),'rank_limit':4}
        and state.get('host_policy')=={'policy_id':binding.get('policy_id'),'revision':binding.get('revision')})


def _binding_valid(value):
    return (isinstance(value,dict) and type(value.get('rank_limit')) is int and value['rank_limit']==4
        and type(value.get('revision')) is int and value['revision']>0
        and all(isinstance(value.get(key),str) and value[key] for key in
            ('canonical_state_root','canonical_scheduler_path','pool_id','policy_id','host_id'))
        and re.fullmatch('[0-9a-f]{32}',value['pool_id'])
        and all(Path(value[key]).is_absolute() and str(Path(value[key]).resolve())==value[key]
            for key in ('canonical_state_root','canonical_scheduler_path')))


def intent(policy,allocation_id,job_id,ranks):
    if any(not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value) for value in (allocation_id,job_id)):
        raise UnitProtocolError('Allocation/job identities must be fixed UUID hex values')
    if type(ranks) is not int or not 1<=ranks<=policy.rank_limit:raise UnitProtocolError('Invalid reservation size')
    return {'kind':'owned_unit','schema_version':1,'stage':'intent','version':0,'ranks':ranks,
        'allocation_id':allocation_id,'job_id':job_id,'unit_name':f'prepfoam-owned-{allocation_id}.service',
        'description':f'prepfoam-owned:{allocation_id}:{job_id}','binding':binding_for(policy)}


def _manager_valid(value):
    return (isinstance(value,dict) and type(value.get('uid')) is int and value['uid']>=0
        and isinstance(value.get('boot_id'),str) and re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',value['boot_id'])
        and isinstance(value.get('bus_id'),str) and re.fullmatch('[0-9a-f]{32}',value['bus_id'])
        and isinstance(value.get('owner'),str) and re.fullmatch(r':\d+\.\d+',value['owner']))


def _process_valid(value,uid):
    return (isinstance(value,dict) and value.get('uid')==uid and type(value.get('uid')) is int
        and all(type(value.get(key)) is int and value[key]>0 for key in ('pid','start_ticks')))


def _path_valid(value,uid):
    return (isinstance(value,str) and value.startswith(f'/user.slice/user-{uid}.slice/user@{uid}.service/')
        and str(PurePosixPath(value))==value and '..' not in PurePosixPath(value).parts)


def _mount_valid(value):
    return (isinstance(value,dict) and value.get('root')=='/' and value.get('mount_point')=='/sys/fs/cgroup'
        and value.get('fs_type')=='cgroup2' and type(value.get('mount_id')) is int and value['mount_id']>0
        and isinstance(value.get('device'),str) and re.fullmatch(r'\d+:\d+',value['device']))


def _cgroup_mapping(text,target):
    def decode(value):return re.sub(r'\\([0-7]{3})',lambda match:chr(int(match[1],8)),value)
    candidates=[];target=PurePosixPath(target)
    for line in text.splitlines():
        left,right=line.split(' - ',1);fields=left.split();tail=right.split()
        point=PurePosixPath(decode(fields[4]))
        if target==point or point in target.parents:
            candidates.append(dict(mount_id=int(fields[0]),device=fields[2],root=decode(fields[3]),
                mount_point=str(point),fs_type=tail[0]))
    if not candidates:raise ValueError('No cgroup mount mapping')
    depth=max(len(PurePosixPath(row['mount_point']).parts) for row in candidates)
    deepest=[row for row in candidates if len(PurePosixPath(row['mount_point']).parts)==depth]
    if len(deepest)!=1 or not _mount_valid(deepest[0]):raise ValueError('Unsupported cgroup namespace/overmount')
    return deepest[0]


def _intent_valid(guard):
    return (isinstance(guard,dict) and guard.get('kind')=='owned_unit'
        and type(guard.get('schema_version')) is int and guard['schema_version']==1
        and guard.get('stage') in ('intent','bound') and type(guard.get('version')) is int
        and guard['version']==(0 if guard['stage']=='intent' else 1)
        and isinstance(guard.get('allocation_id'),str) and re.fullmatch('[0-9a-f]{32}',guard['allocation_id'])
        and isinstance(guard.get('job_id'),str) and re.fullmatch('[0-9a-f]{32}',guard['job_id'])
        and guard.get('unit_name')==f"prepfoam-owned-{guard['allocation_id']}.service"
        and guard.get('description')==f"prepfoam-owned:{guard['allocation_id']}:{guard['job_id']}"
        and type(guard.get('ranks')) is int and 1<=guard['ranks']<=4 and _binding_valid(guard.get('binding')))


def _full_valid(guard):
    if not _intent_valid(guard) or guard.get('stage')!='bound' or type(guard.get('version')) is not int or guard['version']!=1:return False
    identity=guard.get('identity',{})
    if not isinstance(identity,dict):return False
    manager=identity.get('manager')
    return (_manager_valid(manager) and isinstance(identity.get('invocation_id'),str)
        and re.fullmatch('[0-9a-f]{32}',identity['invocation_id'])
        and _path_valid(identity.get('control_group'),manager['uid'])
        and all(type(identity.get(key)) is int and identity[key]>0 for key in ('device','inode'))
        and identity.get('resolved_cgroup')=='/sys/fs/cgroup'+identity['control_group']
        and _mount_valid(identity.get('mount'))
        and type(identity.get('mount_namespace')) is int and identity['mount_namespace']>0
        and _process_valid(identity.get('controller'),manager['uid'])
        and (guard.get('owned_worker') is None or _process_valid(guard['owned_worker'],manager['uid'])))


def _stable_facts(guard,facts):
    before,after=facts['manager_before'],facts['manager_after']
    first,last=facts['unit_before'],facts['unit_after']
    cg1,cg2=facts['cgroup_before'],facts['cgroup_after']
    if not _manager_valid(before) or before!=after:raise UnitProtocolError('manager_identity_changed')
    observer=facts['observer_before']
    if (observer!=facts['observer_after'] or not _process_valid(observer,before['uid'])
            or not isinstance(observer.get('control_group'),str)
            or observer['control_group']==first.get('control_group')
            or observer['control_group'].startswith(first.get('control_group','')+'/')):
        raise UnitProtocolError('outside_observer_identity_unconfirmed')
    if first!=last:raise UnitProtocolError('unit_snapshot_changed')
    if (first['name']!=guard['unit_name'] or first['description']!=guard['description']
            or first['remain_after_exit'] is not True or first['collect_mode']!='inactive'
            or first['restart']!='no' or not re.fullmatch('[0-9a-f]{32}',first['invocation_id'])
            or not _path_valid(first['control_group'],before['uid'])):
        raise UnitProtocolError('unit_retention_or_identity_invalid')
    if (any(type(cg1.get(key)) is not int or cg1[key]<=0 or cg1[key]!=cg2.get(key) for key in ('device','inode'))
            or any(type(cg.get('populated')) is not int or cg['populated'] not in (0,1) for cg in (cg1,cg2))
            or cg1.get('resolved_cgroup')!='/sys/fs/cgroup'+first['control_group']
            or cg1.get('resolved_cgroup')!=cg2.get('resolved_cgroup')
            or not _mount_valid(cg1.get('mount')) or cg1['mount']!=cg2.get('mount')
            or type(cg1.get('mount_namespace')) is not int or cg1['mount_namespace']<=0
            or cg1['mount_namespace']!=cg2.get('mount_namespace')):
        raise UnitProtocolError('cgroup_identity_unconfirmed')
    return before,first,cg1,cg2


def bind_identity(guard,facts):
    if not _intent_valid(guard) or guard.get('stage')!='intent' or guard.get('version')!=0:
        raise UnitProtocolError('Only an unchanged owned-unit intent may be bound')
    manager,unit,cg1,cg2=_stable_facts(guard,facts)
    controller=facts['controller']
    if (not _process_valid(controller,manager['uid']) or unit['main_pid']!=controller['pid']
            or controller.get('control_group')!=unit['control_group'] or cg1['populated']!=1 or cg2['populated']!=1):
        raise UnitProtocolError('Controller/MainPID/cgroup identity is not ready')
    value=copy.deepcopy(guard)
    value.update(stage='bound',version=1,identity={'manager':manager,'invocation_id':unit['invocation_id'],
        'control_group':unit['control_group'],'device':cg1['device'],'inode':cg1['inode'],
        'resolved_cgroup':cg1['resolved_cgroup'],'mount':cg1['mount'],'mount_namespace':cg1['mount_namespace'],
        'controller':{key:controller[key] for key in ('pid','start_ticks','uid')}})
    return value


def observe(guard,reader=None):
    if not _full_valid(guard):return unknown('owned_unit_full_identity_unavailable')
    try:
        facts=(reader or ReadOnlySystemd()).capture(guard)
        manager,unit,cg1,cg2=_stable_facts(guard,facts);identity=guard['identity']
        if (manager!=identity['manager'] or unit['invocation_id']!=identity['invocation_id']
                or unit['control_group']!=identity['control_group']
                or any(cg1[key]!=identity[key] for key in ('device','inode','resolved_cgroup','mount','mount_namespace'))):
            return unknown('owned_unit_identity_changed')
        controller=facts['controller']
        if controller is not None:
            if (not _process_valid(controller,manager['uid'])
                    or any(controller[key]!=identity['controller'][key] for key in ('pid','start_ticks','uid'))
                    or controller.get('control_group')!=unit['control_group']):
                return unknown('controller_identity_changed_or_escaped')
        if unit['main_pid'] not in (0,identity['controller']['pid']):return unknown('main_pid_replaced')
        if guard.get('owned_worker') is not None:
            worker=facts['worker'];expected=guard['owned_worker']
            if worker is not None and (any(worker.get(key)!=expected.get(key) for key in ('pid','start_ticks','uid'))
                    or worker.get('control_group')!=identity['control_group']):
                return unknown('worker_identity_changed_or_escaped')
        result={'unit_result':unit['result'],'controller_exit_status':unit['exec_main_status'],
            'observed_at':time.time(),'safe_to_signal':True,
            'worker_alive':None if not guard.get('owned_worker') else
                facts['worker'] is not None and facts['worker'].get('state')!='Z'}
        if cg1['populated']==1 or cg2['populated']==1:
            return {**result,'state':'live','reason':'owned_cgroup_populated'}
        controller_exited=controller is None or controller.get('state')=='Z'
        if guard.get('owned_worker') and facts['worker'] is not None and facts['worker'].get('state')!='Z':
            return unknown('empty_cgroup_has_a_live_worker_anchor')
        if (not controller_exited or unit['main_pid']!=0
                or (unit['active_state'],unit['sub_state']) not in
                    {('active','exited'),('failed','failed'),('inactive','dead')}):
            return unknown('empty_cgroup_not_a_terminal_unit')
        return {**result,'state':'gone','reason':'owned_unit_empty_observed','safe_to_signal':False,
            'empty_proof':{'kind':'stable_owned_unit_empty','identity':copy.deepcopy(identity),
                'unit_name':guard['unit_name'],'controller_gone':True,
                'controller_exit_observation':'pid_absent' if controller is None else 'same_identity_zombie',
                'observed_by':copy.deepcopy(facts['observer_before']),
                'actual_resolved_cgroup':cg1['resolved_cgroup'],'mount':copy.deepcopy(cg1['mount']),
                'populated':0,'observed_at':time.time()}}
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,UnitProtocolError,subprocess.SubprocessError) as error:
        return unknown(f'owned_unit_observation_unavailable:{type(error).__name__}')


def validate_parent_wait(guard,receipt):
    if (not _full_valid(guard) or not isinstance(receipt,dict)
            or receipt.get('kind')!='supervisor_parent_wait' or receipt.get('os_exit_code_known') is not True
            or receipt.get('observer')!=guard['identity']['controller']
            or not _process_valid(receipt.get('worker'),guard['identity']['manager']['uid'])
            or receipt['worker']['pid']==receipt['observer']['pid']
            or guard.get('owned_worker') is None or receipt['worker']!=guard['owned_worker']
            or type(receipt.get('exit_code')) is not int or not -64<=receipt['exit_code']<=255):
        raise UnitProtocolError('Parent-wait provenance is not bound to this controller')
    return copy.deepcopy(receipt)


def terminal(guard,request,observed):
    proof=observed.get('empty_proof')
    if (not _full_valid(guard) or observed.get('state')!='gone' or not isinstance(proof,dict)
            or proof.get('kind')!='stable_owned_unit_empty' or proof.get('identity')!=guard['identity']
            or proof.get('unit_name')!=guard['unit_name'] or proof.get('populated')!=0
            or proof.get('controller_gone') is not True
            or not _process_valid(proof.get('observed_by'),guard['identity']['manager']['uid'])
            or not isinstance(proof['observed_by'].get('control_group'),str)
            or proof['observed_by']['control_group']==guard['identity']['control_group']
            or proof['observed_by']['control_group'].startswith(guard['identity']['control_group']+'/')):
        raise UnitProtocolError('No matching outside-observer unit-empty proof')
    return _terminal_result(guard,request,observed,'owned_unit_empty','unit_empty_proof')


def _terminal_result(guard,request,observed,kind,proof_key):
    parent=request.get('parent_wait_receipt');known=False;code=None
    if parent is not None:
        try:parent=validate_parent_wait(guard,parent);known=True;code=parent['exit_code']
        except UnitProtocolError:parent=None
    reason=request.get('stop_reason') or ('parent_wait_unavailable' if not known else
        'worker_nonzero' if code else 'unit_failure' if observed.get('unit_result')!='success' else 'worker_completed')
    return {'state':'finished' if reason=='worker_completed' else 'failed','finished_at':datetime.now(timezone.utc).isoformat(),
        'exit_code':code,'reason':reason,'process_state':'gone','terminal_receipt':{
            'kind':kind,'os_exit_code_known':known,'exit_code':code,'parent_wait':parent,
            'unit_result':observed.get('unit_result'),'controller_exit_status':observed.get('controller_exit_status'),
            proof_key:observed['empty_proof']}}


class ReadOnlySystemd:
    def __init__(self):self.deadline=time.monotonic()+1.5

    def _call(self,destination,path,interface,method,*args):
        dbus=('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus')
        permitted=(destination,path,interface)==dbus and (
            (method=='GetNameOwner' and args==('s','org.freedesktop.systemd1')) or
            (method=='GetId' and not args) or
            (method=='GetConnectionUnixUser' and len(args)==2 and args[0]=='s' and re.fullmatch(r':\d+\.\d+',args[1])))
        unique=bool(re.fullmatch(r':\d+\.\d+',destination))
        permitted=permitted or (unique and path=='/org/freedesktop/systemd1'
            and interface=='org.freedesktop.systemd1.Manager' and method=='GetUnit' and len(args)==2
            and args[0]=='s' and re.fullmatch('prepfoam-owned-[0-9a-f]{32}\\.service',args[1]))
        properties={'Description','InvocationID','ControlGroup','ActiveState','SubState','CollectMode',
            'MainPID','RemainAfterExit','Restart','Result','ExecMainStatus'}
        permitted=permitted or (unique and path.startswith('/org/freedesktop/systemd1/unit/')
            and interface=='org.freedesktop.DBus.Properties' and method=='Get' and len(args)==3
            and args[0]=='ss' and args[1] in ('org.freedesktop.systemd1.Unit','org.freedesktop.systemd1.Service')
            and args[2] in properties)
        if not permitted:raise UnitProtocolError('Transport accepts only fixed read-only unit observations')
        remaining=self.deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('Observation budget exhausted')
        result=subprocess.run(['busctl','--user','--timeout=250ms','call',destination,path,interface,method,*args],
            text=True,capture_output=True,check=True,timeout=min(.35,remaining))
        if len(result.stdout)>4096:raise ValueError('Oversized bus response')
        return shlex.split(result.stdout)

    def _scalar(self,values,signature):
        if len(values)!=2 or values[0]!=signature:raise ValueError('Unexpected D-Bus scalar')
        return values[1]

    def _manager(self):
        args=('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus')
        owner=self._scalar(self._call(*args,'GetNameOwner','s','org.freedesktop.systemd1'),'s')
        bus=self._scalar(self._call(*args,'GetId'),'s')
        uid=int(self._scalar(self._call(*args,'GetConnectionUnixUser','s',owner),'u'))
        if uid!=os.geteuid():raise ValueError('Manager uid mismatch')
        return {'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'uid':uid,'bus_id':bus,'owner':owner}

    def _property(self,owner,path,interface,name):
        values=self._call(owner,path,'org.freedesktop.DBus.Properties','Get','ss',interface,name)
        if values and values[0]=='v':values=values[1:]
        if values[0]=='ay':
            if values[1]!='16' or len(values)!=18:raise ValueError('Invalid InvocationID')
            return bytes(int(item,0) for item in values[2:]).hex()
        signature=values[0];value=self._scalar(values,signature)
        if signature in ('u','i','t'):return int(value)
        if signature=='b':
            if value not in ('true','false'):raise ValueError('Invalid bool')
            return value=='true'
        if signature=='s':return value
        raise ValueError('Unexpected property type')

    def _unit(self,manager,guard):
        owner=manager['owner'];path=self._scalar(self._call(owner,'/org/freedesktop/systemd1',
            'org.freedesktop.systemd1.Manager','GetUnit','s',guard['unit_name']),'o')
        unit={'name':guard['unit_name']}
        for key,interface,name in [('description','Unit','Description'),('invocation_id','Unit','InvocationID'),
            ('control_group','Service','ControlGroup'),('active_state','Unit','ActiveState'),('sub_state','Unit','SubState'),
            ('collect_mode','Unit','CollectMode'),('main_pid','Service','MainPID'),('remain_after_exit','Service','RemainAfterExit'),
            ('restart','Service','Restart'),('result','Service','Result'),('exec_main_status','Service','ExecMainStatus')]:
            unit[key]=self._property(owner,path,'org.freedesktop.systemd1.'+interface,name)
        return unit

    def _cgroup(self,unit):
        path=Path('/sys/fs/cgroup')/unit['control_group'].lstrip('/')
        namespace=Path('/proc/self/ns/mnt').stat().st_ino
        resolved=path.resolve(strict=True)
        if str(resolved)!='/sys/fs/cgroup'+unit['control_group'] or not path.is_dir():
            raise ValueError('Cgroup parent symlink/realpath mismatch')
        mountinfo=Path('/proc/self/mountinfo').read_text()
        if len(mountinfo)>1024*1024:raise ValueError('Oversized mount mapping')
        mapping=_cgroup_mapping(mountinfo,str(resolved))
        stat=path.stat();events=dict(line.split() for line in (path/'cgroup.events').read_text().splitlines())
        after=path.stat()
        if ((stat.st_dev,stat.st_ino)!=(after.st_dev,after.st_ino)
                or f'{os.major(stat.st_dev)}:{os.minor(stat.st_dev)}'!=mapping['device']
                or Path('/proc/self/ns/mnt').stat().st_ino!=namespace
                or path.resolve(strict=True)!=resolved):raise ValueError('Cgroup/mount identity changed')
        return {'device':stat.st_dev,'inode':stat.st_ino,'populated':int(events['populated']),
            'resolved_cgroup':str(resolved),'mount':mapping,'mount_namespace':namespace}

    def _process(self,pid):
        path=Path(f'/proc/{pid}')
        try:
            raw=(path/'stat').read_text();fields=raw[raw.rfind(')')+2:].split()
            uid=int(next(line.split()[1] for line in (path/'status').read_text().splitlines() if line.startswith('Uid:')))
            group=next(line.split(':',2)[2] for line in (path/'cgroup').read_text().splitlines() if line.startswith('0::'))
            later=(path/'stat').read_text();after=later[later.rfind(')')+2:].split()
            if fields[19]!=after[19]:raise ValueError('Process identity changed')
            return {'pid':pid,'start_ticks':int(fields[19]),'uid':uid,'control_group':group,'state':after[0]}
        except FileNotFoundError:return None

    def capture_unit_anchors(self,guard):
        first=self._manager();unit=self._unit(first,guard);observer=self._process(os.getpid())
        identity=guard['identity']
        controller=self._process(identity['controller']['pid'])
        worker=self._process(guard['owned_worker']['pid']) if guard.get('owned_worker') else None
        return {'manager_before':first,'unit_before':unit,'observer_before':observer,
            'controller':controller,'worker':worker,'unit_after':self._unit(first,guard),
            'manager_after':self._manager(),'observer_after':self._process(os.getpid())}

    def capture(self,guard):
        first=self._manager();unit=self._unit(first,guard);observer=self._process(os.getpid())
        if not _path_valid(unit['control_group'],first['uid']):raise ValueError('Unexpected cgroup path')
        controller_pid=(guard.get('identity') or {}).get('controller',{}).get('pid',unit['main_pid'])
        cg=self._cgroup(unit);controller=self._process(controller_pid) if controller_pid else None;cg_after=self._cgroup(unit)
        worker=self._process(guard['owned_worker']['pid']) if guard.get('owned_worker') else None
        unit_after=self._unit(first,guard);last=self._manager()
        return {'manager_before':first,'manager_after':last,'unit_before':unit,'unit_after':unit_after,
            'cgroup_before':cg,'cgroup_after':cg_after,'controller':controller,
            'observer_before':observer,'observer_after':self._process(os.getpid()),'worker':worker}


_KERNEL_REVIEW = 'fa21d2c8d334f41c9a063ad57d61d92bdb7dae5e6b205ede888e538f36d62297'
_KERNEL_COMMIT = '8022807371d83411e3e5e8444754b4198e2471f2'
_HANDLE_KEY = object()
_SEMANTICS_KEY = object()
_KERNEL_RELEASE = '5.15.0-133-generic'
_KERNEL_SIGNATURE = 'Ubuntu 5.15.0-133.144-generic 5.15.173'
_EPOCH_REVIEW_STATUS = 'ROOT_ACCEPTED_SCOPED_KERNEL_SEMANTICS_UNDER_NORMAL_TRUSTED_HOST_MODEL_FOR_PROTOCOL_DEVELOPMENT'


def _review_json(raw):
    if type(raw) is not bytes or not 0<len(raw)<=65536:
        raise UnitProtocolError('Reviewed evidence must be bounded immutable bytes')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise UnitProtocolError('Duplicate reviewed evidence field')
            result[key]=value
        return result
    def invalid(_):raise UnitProtocolError('Non-finite reviewed evidence')
    value=json.loads(raw.decode('utf-8'),object_pairs_hook=unique,parse_constant=invalid)
    if type(value) is not dict:raise UnitProtocolError('Reviewed evidence must be an object')
    return value


def _review_file(files,path):
    row=files[path]
    if type(row) is not dict or row.get('state')!='read' or type(row.get('content_base64')) is not str:
        raise UnitProtocolError('Required fixed metadata file unavailable')
    data=base64.b64decode(row['content_base64'],validate=True)
    if (not 0<len(data)<=32768 or type(row.get('bytes')) is not int or row['bytes']!=len(data)
            or row.get('sha256')!=hashlib.sha256(data).hexdigest()):
        raise UnitProtocolError('Fixed metadata bytes/hash mismatch')
    return data.decode('ascii').strip()


def _review_os_release(text):
    fields={};wanted={'ID','VERSION_ID','VERSION_CODENAME','UBUNTU_CODENAME'}
    for line in text.splitlines():
        key,separator,value=line.partition('=')
        if separator and key in wanted:
            words=shlex.split(value)
            if key in fields or len(words)!=1:raise UnitProtocolError('Ambiguous OS release metadata')
            fields[key]=words[0]
    return (fields.get('ID')=='ubuntu' and fields.get('VERSION_ID')=='22.04'
        and fields.get('VERSION_CODENAME')=='jammy' and fields.get('UBUNTU_CODENAME')=='jammy')


def _reviewed_epoch(metadata,provenance):
    data=_review_json(metadata);review=_review_json(provenance)
    if data.get('state')!='metadata_collected' or data.get('release_stable') is not True:
        raise UnitProtocolError('Running metadata was not stably collected')
    first=data['uname_before'];last=data['uname_after']
    if (type(first) is not dict or first!=last or first.get('sysname')!='Linux'
            or first.get('release')!=_KERNEL_RELEASE or first.get('machine')!='x86_64'
            or any(type(first.get(key)) is not str or not first[key] for key in ('version','release','machine','sysname'))):
        raise UnitProtocolError('Reviewed implementation uname mismatch')
    files=data['files']
    if type(files) is not dict:raise UnitProtocolError('Required fixed-file metadata missing')
    boot=_review_file(files,'/proc/sys/kernel/random/boot_id')
    signature=_review_file(files,'/proc/version_signature')
    if not re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',boot) or signature!=_KERNEL_SIGNATURE:
        raise UnitProtocolError('Reviewed epoch/signature invalid')
    releases=[_review_file(files,path) for path in ('/etc/os-release','/usr/lib/os-release')
        if type(files.get(path)) is dict and files[path].get('state')=='read']
    if not releases or not all(_review_os_release(text) for text in releases):
        raise UnitProtocolError('Reviewed Jammy metadata unavailable')
    packages=data['packages'];keys=('binary_package','version','architecture','status_abbrev','status','source_package','source_version')
    if (type(packages) is not dict or packages.get('state')!='metadata_returned'
            or type(packages.get('exit_code')) is not int or packages['exit_code'] not in (0,1)
            or type(packages.get('rows')) is not list or type(packages.get('stdout')) is not str
            or len(packages['stdout'])>16384):raise UnitProtocolError('Typed package receipt unavailable')
    names=[prefix+_KERNEL_RELEASE for prefix in ('linux-image-','linux-image-unsigned-','linux-modules-')]
    rows=packages['rows'];indexed={}
    for row in rows:
        if (type(row) is not dict or any(type(row.get(key)) is not str or len(row[key])>256 for key in keys)
                or row['binary_package'] not in names or row['binary_package'] in indexed):
            raise UnitProtocolError('Ambiguous package receipt')
        indexed[row['binary_package']]=row
    printed=[]
    for line in packages['stdout'].splitlines():
        fields=line.split('\t')
        if len(fields)!=7:raise UnitProtocolError('Malformed package stdout')
        printed.append(dict(zip(keys,fields)))
    if printed!=rows:raise UnitProtocolError('Package rows disagree with actual query stdout')
    image=indexed[names[0]];modules=indexed[names[2]]
    for row,source in ((image,'linux-signed'),(modules,'linux')):
        if (row['architecture']!='amd64' or row['version']!='5.15.0-133.144'
                or row['source_package']!=source or row['source_version']!='5.15.0-133.144'
                or row['status']!='install ok installed' or row['status_abbrev']!='ii '):
            raise UnitProtocolError('Installed package/source family mismatch')
    digest=hashlib.sha256(metadata).hexdigest()
    if (review.get('status')!=_EPOCH_REVIEW_STATUS or review.get('source_review_id')!=_KERNEL_REVIEW
            or review.get('ubuntu_commit')!=_KERNEL_COMMIT or review.get('ubuntu_tag')!='Ubuntu-5.15.0-133.144'
            or review.get('source_package')!='linux' or review.get('source_version')!='5.15.0-133.144'
            or review.get('metadata_stdout_sha256')!=digest or review.get('boot_id')!=boot
            or review.get('kernel_release')!=first['release'] or review.get('kernel_machine')!=first['machine']
            or review.get('version_signature')!=signature or review.get('image_package')!=image
            or review.get('modules_package')!=modules):raise UnitProtocolError('Explicit epoch provenance does not bind this metadata')
    return boot,signature,digest,hashlib.sha256(provenance).hexdigest()


@dataclass(frozen=True,slots=True,init=False,repr=False)
class ReviewedKernelSemantics:
    source_review_sha256: str
    source_commit: str
    source_package: str
    source_version: str
    architecture: str
    boot_id: str
    version_signature: str
    reviewed_metadata_sha256: str
    root_review_sha256: str
    _metadata_bytes: bytes
    _provenance_bytes: bytes
    _key: object

    def __init__(self,*,implementation_review_sha256,reviewed_metadata_bytes,reviewed_provenance_bytes):
        # Construction is an explicit trusted deployment decision, never an automatic JSON loader.
        if implementation_review_sha256!=_KERNEL_REVIEW:raise UnitProtocolError('Unreviewed source implementation')
        try:boot,signature,metadata_digest,provenance_digest=_reviewed_epoch(reviewed_metadata_bytes,reviewed_provenance_bytes)
        except (ValueError,TypeError,KeyError,UnicodeError) as error:
            raise UnitProtocolError('Invalid reviewed metadata/provenance') from error
        values={'source_review_sha256':_KERNEL_REVIEW,'source_commit':_KERNEL_COMMIT,'source_package':'linux',
            'source_version':'5.15.0-133.144','architecture':'amd64','boot_id':boot,'version_signature':signature,
            'reviewed_metadata_sha256':metadata_digest,'root_review_sha256':provenance_digest,
            '_metadata_bytes':reviewed_metadata_bytes,'_provenance_bytes':reviewed_provenance_bytes,'_key':_SEMANTICS_KEY}
        for key,value in values.items():object.__setattr__(self,key,value)

    def valid(self):
        return (getattr(self,'_key',None) is _SEMANTICS_KEY and self.source_review_sha256==_KERNEL_REVIEW
            and self.source_commit==_KERNEL_COMMIT)

    def matches(self,value):
        return (self.valid() and value=={'boot_id':self.boot_id,'release':_KERNEL_RELEASE,
            'machine':'x86_64','version_signature':self.version_signature})



def _handle_binding(guard):
    if not _full_valid(guard):raise UnitProtocolError('Full owned-unit identity required')
    return {key:copy.deepcopy(guard[key]) for key in ('kind','schema_version','version','allocation_id',
        'job_id','unit_name','description','binding','ranks','identity')}


class _DescriptorIO:
    def kernel(self):
        return {'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'release':os.uname().release,'machine':os.uname().machine,
            'version_signature':Path('/proc/version_signature').read_text().strip()}

    def mount(self,path):
        text=Path('/proc/self/mountinfo').read_text()
        if len(text)>1024*1024:raise ValueError('Oversized mountinfo')
        return {'namespace':Path('/proc/self/ns/mnt').stat().st_ino,
            'mapping':_cgroup_mapping(text,path),'mountinfo_sha256':hashlib.sha256(text.encode()).hexdigest()}

    def open(self,path):
        parts=PurePosixPath(path).relative_to('/sys/fs/cgroup').parts
        if not parts or len(parts)>32 or any(part in ('.','..') for part in parts):raise ValueError('Invalid cgroup traversal')
        descriptor=os.open('/sys/fs/cgroup',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        opened={}
        try:
            for part in parts:
                following=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=descriptor)
                os.close(descriptor);descriptor=following
            opened['directory']=descriptor;descriptor=None
            for name in ('events','procs'):
                opened[name]=os.open('cgroup.'+name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=opened['directory'])
            return opened
        except BaseException:
            for value in opened.values():os.close(value)
            raise
        finally:
            if descriptor is not None:os.close(descriptor)

    def fd(self,descriptor):
        value=os.fstat(descriptor)
        info=Path(f'/proc/self/fdinfo/{descriptor}').read_text()
        mount_ids=[line.split(':',1)[1].strip() for line in info.splitlines() if line.startswith('mnt_id:')]
        if len(mount_ids)!=1:raise ValueError('Missing stable FD mount identity')
        return {'device':value.st_dev,'inode':value.st_ino,'mode':value.st_mode,'uid':value.st_uid,
            'mount_id':int(mount_ids[0]),'nlink':value.st_nlink,
            'path':os.readlink(f'/proc/self/fd/{descriptor}')}

    def read_zero(self,descriptor,limit):
        try:reset=os.lseek(descriptor,0,os.SEEK_SET)
        except OSError as error:return {'operation':'seek','errno':error.errno}
        if reset!=0:raise ValueError('FD offset reset failed')
        try:
            raw=os.read(descriptor,limit+1)
            if len(raw)>limit:raise ValueError('Oversized fixed cgroup file')
            return {'operation':'read','reset':0,'text':raw.decode('ascii')}
        except OSError as error:return {'operation':'read','reset':0,'errno':error.errno}

    def missing_child(self,descriptor,name):
        try:
            opened=os.open(name,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW,dir_fd=descriptor)
        except FileNotFoundError:return True
        os.close(opened);return False

    def missing_root(self,path):
        try:os.stat(path,follow_symlinks=False)
        except FileNotFoundError:return True
        return False

    def close(self,descriptor):os.close(descriptor)


def _fd_identity(value):
    return {key:value[key] for key in ('device','inode','mode','uid','mount_id')}


class _RemovedWitness:
    def __init__(self,key,handle,guard,observed):
        if key is not _HANDLE_KEY:raise UnitProtocolError('Private runtime witness required')
        self.handle=handle;self.binding=_handle_binding(guard);self.observed=copy.deepcopy(observed)
    def __reduce__(self):raise TypeError('Runtime witness is not serializable')
    def __deepcopy__(self,_):raise TypeError('Runtime witness cannot be copied')


class _OwnedCgroupHandle:
    def __init__(self,key,guard,semantics,io,descriptors,initial,mount,observer):
        if key is not _HANDLE_KEY:raise UnitProtocolError('Capture factory required')
        self._binding=_handle_binding(guard);self._semantics=semantics;self._io=io
        self._fds=descriptors;self._initial=initial;self._mount=mount;self._observer=observer
        self._lock=threading.RLock();self._closed=False;self._witness=None;self._close_result=None

    def __reduce__(self):raise TypeError('Held descriptors are not serializable')
    def __deepcopy__(self,_):raise TypeError('Held descriptors cannot be copied')

    def close(self):
        with self._lock:
            if self._closed:return copy.deepcopy(self._close_result)
            self._closed=True;self._witness=None;errors=[];closed=0
            for name,descriptor in self._fds.items():
                try:
                    if _fd_identity(self._io.fd(descriptor))!=_fd_identity(self._initial[name]):
                        raise UnitProtocolError('FD number no longer belongs to this capture')
                    self._io.close(descriptor);closed+=1
                except Exception as error:
                    errors.append({'name':name,'error':type(error).__name__,'errno':getattr(error,'errno',None),'detail':str(error)})
            self._close_result={'state':'unknown' if errors else 'closed','closed_count':closed,'errors':errors,'retry':False}
            return copy.deepcopy(self._close_result)

    def observe(self,guard,_reader=None):
        with self._lock:
            self._witness=None
            if self._closed:return unknown('original_owned_handles_lost')
            try:
                if _handle_binding(guard)!=self._binding:raise UnitProtocolError('Held allocation identity changed')
                if not guard.get('owned_worker'):raise UnitProtocolError('Exact worker must be prebound')
                io=self._io;path=self._binding['identity']['resolved_cgroup']
                first=(_reader or ReadOnlySystemd()).capture_unit_anchors(guard)
                kernel=io.kernel();mount=io.mount(path)
                before={name:io.fd(value) for name,value in self._fds.items()}
                reads={name:io.read_zero(self._fds[name],4096 if name=='events' else 65536) for name in ('events','procs')}
                children=[io.missing_child(self._fds['directory'],name) for name in ('cgroup.events','cgroup.procs')]
                root_missing=io.missing_root(path)
                after={name:io.fd(value) for name,value in self._fds.items()}
                last=(_reader or ReadOnlySystemd()).capture_unit_anchors(guard)
                if (not self._semantics.matches(kernel) or kernel!=io.kernel()
                        or mount!=self._mount or mount!=io.mount(path)):
                    raise UnitProtocolError('Reviewed kernel/mount continuity unavailable')
                manager=guard['identity']['manager'];unit=first['unit_before']
                if any(record['manager_before']!=manager or record['manager_after']!=manager for record in (first,last)):
                    raise UnitProtocolError('Original manager identity changed')
                for record in (first,last):
                    if record['unit_before']!=unit or record['unit_after']!=unit:raise UnitProtocolError('Unit frame changed')
                    observer=record['observer_before']
                    if observer!=record['observer_after'] or observer!=self._observer:raise UnitProtocolError('Outside observer changed')
                    for name,expected in (('controller',guard['identity']['controller']),('worker',guard['owned_worker'])):
                        process=record[name]
                        if process is not None and (not _process_valid(process,manager['uid'])
                                or any(process.get(key)!=expected[key] for key in ('pid','start_ticks','uid'))
                                or process.get('state')!='Z' or process.get('control_group')!=guard['identity']['control_group']):
                            raise UnitProtocolError('Owned anchor alive/reused/escaped')
                if (unit['name']!=guard['unit_name'] or unit['description']!=guard['description']
                        or unit['invocation_id']!=guard['identity']['invocation_id']
                        or unit['control_group'] not in ('',guard['identity']['control_group'])
                        or unit['main_pid']!=0 or unit['remain_after_exit'] is not True
                        or unit['collect_mode']!='inactive' or unit['restart']!='no'
                        or (unit['active_state'],unit['sub_state']) not in
                            {('active','exited'),('inactive','dead'),('failed','failed')}):
                    raise UnitProtocolError('Original retained terminal unit unavailable')
                for name in self._fds:
                    expected=path+('' if name=='directory' else '/cgroup.'+name)+' (deleted)'
                    if (_fd_identity(before[name])!=_fd_identity(self._initial[name])
                            or _fd_identity(after[name])!=_fd_identity(self._initial[name])
                            or before[name]['path']!=expected or after[name]['path']!=expected):
                        raise UnitProtocolError('Exact original deleted FD identity unavailable')
                if (not root_missing or not all(children)
                        or any(read.get('operation')!='read' or read.get('reset')!=0
                            or read.get('errno')!=errno.ENODEV for read in reads.values())):
                    raise UnitProtocolError('Original core removal conjunction unavailable')
                proof={'kind':'original_owned_cgroup_removed','identity':copy.deepcopy(guard['identity']),
                    'unit_name':guard['unit_name'],'observed_by':copy.deepcopy(self._observer),
                    'source_review_sha256':self._semantics.source_review_sha256,
                    'reviewed_metadata_sha256':self._semantics.reviewed_metadata_sha256,
                    'root_review_sha256':self._semantics.root_review_sha256,
                    'original_fd_identity':{name:_fd_identity(value) for name,value in self._initial.items()},
                    'mount':copy.deepcopy(mount),'fresh_core_reads':reads,'original_root_ENOENT':True,
                    'original_children_ENOENT':True,'controller_gone':True,'worker_gone':True,'observed_at':time.time()}
                result={'state':'gone','reason':'original_owned_cgroup_removed','safe_to_signal':False,
                    'unit_result':unit['result'],'controller_exit_status':unit['exec_main_status'],'empty_proof':proof}
                witness=_RemovedWitness(_HANDLE_KEY,self,guard,result);self._witness=witness
                return {**result,'_runtime_witness':witness}
            except (OSError,ValueError,TypeError,KeyError,AttributeError,UnitProtocolError,subprocess.SubprocessError) as error:
                return unknown('held_owned_unit_unavailable:'+type(error).__name__)


def capture_owned_cgroup(guard,semantics=None,*,_io=None,_reader=None):
    if type(semantics) is not ReviewedKernelSemantics or not semantics.valid():
        raise UnitProtocolError('Explicit reviewed host semantic object is required; uname grants no capability')
    identity=_handle_binding(guard)['identity'];io=_io or _DescriptorIO();descriptors={}
    if semantics.boot_id!=identity['manager']['boot_id'] or not semantics.matches(io.kernel()):
        raise UnitProtocolError('Reviewed runtime metadata mismatch')
    try:
        first=(_reader or ReadOnlySystemd()).capture(guard);manager,unit,cg,_=_stable_facts(guard,first)
        if (manager!=identity['manager'] or unit['invocation_id']!=identity['invocation_id']
                or unit['control_group']!=identity['control_group'] or cg['populated']!=1
                or any(cg[key]!=identity[key] for key in ('device','inode','resolved_cgroup','mount','mount_namespace'))
                or first['controller'] is None or any(first['controller'].get(key)!=identity['controller'][key] for key in ('pid','start_ticks','uid'))
                or unit['main_pid']!=identity['controller']['pid']):raise UnitProtocolError('Live original capture not confirmed')
        path=identity['resolved_cgroup'];mount=io.mount(path);descriptors=io.open(path)
        initial={name:io.fd(value) for name,value in descriptors.items()}
        if set(initial)!=set(('directory','events','procs')) or len(set(descriptors.values()))!=3:raise UnitProtocolError('Incomplete original handles')
        if (mount['namespace']!=identity['mount_namespace'] or mount['mapping']!=identity['mount']
                or initial['directory']['device']!=identity['device'] or initial['directory']['inode']!=identity['inode']
                or not stat.S_ISDIR(initial['directory']['mode'])):raise UnitProtocolError('Original directory/mount mismatch')
        for name,value in initial.items():
            expected=path+('' if name=='directory' else '/cgroup.'+name)
            if (value['path']!=expected or value['uid']!=manager['uid'] or value['device']!=identity['device']
                    or value['mount_id']!=identity['mount']['mount_id']
                    or (name!='directory' and not stat.S_ISREG(value['mode']))):raise UnitProtocolError('Original fixed FD mismatch')
        events=io.read_zero(descriptors['events'],4096);procs=io.read_zero(descriptors['procs'],65536)
        fields=dict(line.split() for line in events.get('text','').splitlines())
        if events.get('reset')!=0 or fields.get('populated')!='1' or 'text' not in procs or procs.get('reset')!=0:
            raise UnitProtocolError('Initial live core reads unavailable')
        last=(_reader or ReadOnlySystemd()).capture(guard)
        if first!=last or not semantics.matches(io.kernel()) or mount!=io.mount(path):raise UnitProtocolError('Capture continuity changed')
        for name,value in descriptors.items():
            if io.fd(value)!=initial[name]:raise UnitProtocolError('Initial FD changed while binding')
        observer=first['observer_before']
        return _OwnedCgroupHandle(_HANDLE_KEY,guard,semantics,io,descriptors,initial,mount,copy.deepcopy(observer))
    except BaseException:
        for value in descriptors.values():io.close(value)
        raise


def _require_held(handle,guard):
    if type(handle) is not _OwnedCgroupHandle or handle._closed or handle._binding!=_handle_binding(guard):
        raise UnitProtocolError('Original opaque capture for this exact allocation required')


def terminal_from_held(guard,request,observed):
    witness=observed.get('_runtime_witness') if isinstance(observed,dict) else None
    if type(witness) is not _RemovedWitness:raise UnitProtocolError('JSON facts do not authorize removed-object completion')
    handle=witness.handle;_require_held(handle,guard)
    if (handle._witness is not witness or witness.binding!=_handle_binding(guard)
            or {key:value for key,value in observed.items() if key!='_runtime_witness'}!=witness.observed):
        raise UnitProtocolError('Stale or changed runtime completion witness')
    return _terminal_result(guard,request,observed,'owned_unit_original_cgroup_removed','original_cgroup_removed_proof')
