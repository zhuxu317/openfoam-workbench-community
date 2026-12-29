"""Private fixed native-unit transport; no public unit/command/ENV selector."""
import hashlib
import importlib.util
import os
from pathlib import Path,PurePosixPath
import re
import stat
import sys
import time


class TransportUnavailable(RuntimeError):pass


def _plain(value, dbus):
    if isinstance(value,(bool,dbus.Boolean)):return bool(value)
    if isinstance(value,str):return str(value)
    if isinstance(value,int):return int(value)
    if isinstance(value,(list,tuple,bytes,bytearray)):return [_plain(item,dbus) for item in value]
    raise TransportUnavailable('Unexpected D-Bus property type')


def _path(value):
    text=str(value)
    if not PurePosixPath(text).is_absolute() or any(ord(ch)<32 for ch in text) or '\\' in text or text!=text.strip():
        raise TransportUnavailable('Fixed unit path cannot be represented safely')
    return text.replace('%','%%')


def _argument(value):
    value=str(value)
    if any(ord(ch)<32 for ch in value):raise TransportUnavailable('Control character in fixed argument')
    return '"'+value.replace('\\','\\\\').replace('"','\\"').replace('%','%%')+'"'


def _equal(actual,expected):
    if type(actual) is not type(expected):return False
    if type(expected) is list:return len(actual)==len(expected) and all(_equal(a,b) for a,b in zip(actual,expected))
    return actual==expected


def capability():
    if os.name!='posix':return {'available':False,'reason':'systemd_user_manager_requires_linux'}
    spec=importlib.util.find_spec('dbus')
    if spec is None or not spec.origin:return {'available':False,'reason':'existing_persistent_dbus_binding_unavailable'}
    origin=Path(spec.origin).resolve()
    if not (origin.is_relative_to(Path('/usr/lib/python3/dist-packages')) or origin.is_relative_to(Path(sys.prefix).resolve())):
        return {'available':False,'reason':'dbus_binding_outside_trusted_interpreter_paths'}
    return {'available':True,'binding_origin':str(origin)}


class FixedNativeTransport:
    def __init__(self,project_root,python,*,uid,affinity,registry_path,mesh_binding=None):
        self.project=Path(project_root).resolve();self.python=str(python);self.uid=uid;self.affinity=tuple(affinity)
        if type(uid) is not int or uid<0 or len(self.affinity)!=1 or type(self.affinity[0]) is not int or self.affinity[0]<0:
            raise TransportUnavailable('Explicit oneCPU/UID transport profile required')
        _path(self.python)
        self.registry_path=Path(registry_path)
        if not self.registry_path.is_absolute() or self.registry_path.resolve()!=self.registry_path:
            raise TransportUnavailable('Native registry must be an explicit resolved absolute path')
        _registry_assignment(self.registry_path)
        self.mesh_binding=mesh_binding
        if mesh_binding is not None:
            from core.managed_blockmesh import MeshBinding
            if type(mesh_binding) is not MeshBinding:raise TransportUnavailable("Explicit typed mesh deployment binding required")

    def prepare(self,guard,budget,job,native_token,*,deadline):
        available=capability()
        if not available['available']:raise TransportUnavailable(available['reason'])
        if (not re.fullmatch(r'[0-9a-f]{32}',native_token) or not re.fullmatch(r'[0-9a-f]{12}',job.id)
            or not re.fullmatch(r'[0-9a-f]{32}',guard['allocation_id']) or not re.fullmatch(r'[0-9a-f]{32}',guard['job_id'])
            or guard.get('stage')!='intent' or guard.get('kind')!='owned_unit' or type(guard.get('ranks')) is not int or guard['ranks']!=1
            or guard['unit_name']!=f"prepfoam-owned-{guard['allocation_id']}.service"
            or guard['description']!=f"prepfoam-owned:{guard['allocation_id']}:{guard['job_id']}"
            or job.extra.get('kind') not in ('native-startup','plugin-blockmesh')):
            raise TransportUnavailable('Fixed native service identity mismatch')
        if job.extra.get('kind')=='plugin-blockmesh':
            if self.mesh_binding is None or job.extra['plan']['preflight']['binding']!=self.mesh_binding.public():
                raise TransportUnavailable('Fixed reviewed mesh deployment mismatch')
        import dbus
        session=_Session.__new__(_Session)
        try:
            session.__init__(self,dbus,guard,budget,job,native_token,deadline)
            return session
        except BaseException:
            session.close()
            raise


class _Session:
    def __init__(self,transport,dbus,guard,budget,job,token,deadline):
        self.transport=transport;self.dbus=dbus;self.guard=guard;self.deadline=deadline
        self.bus=None;self.referenced=False;self.start_attempts=0;self.stop_attempts=0;self.invocation=None;self.main_pid=None
        self.unit=guard['unit_name'];self.file=f'/run/user/{transport.uid}/systemd/user/{self.unit}'
        self.bus=dbus.SessionBus(private=True);self.bus.set_exit_on_disconnect(False)
        self.owner=str(self.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner','s',['org.freedesktop.systemd1']))
        self.manager=self.identity()
        if self.manager['uid']!=transport.uid or os.geteuid()!=transport.uid:raise TransportUnavailable('Manager UID differs from reviewed native host')
        mesh=job.extra.get('kind')=='plugin-blockmesh'
        entry='scripts/plugin_mesh_job.py' if mesh else 'scripts/native_startup_job.py'
        self.argv=[transport.python,str(transport.project/entry),job.id,token]
        self.environment=[_registry_assignment(transport.registry_path)]
        if mesh:self.environment.extend(transport.mesh_binding.environment())
        self.environment_line=' '.join(_argument(value) for value in self.environment)
        self.cwd=str(Path(job.case_path).resolve());self.log=str(Path(job.log_path).resolve())
        expected_log=Path(self.cwd)/('.prepfoam/plugin-jobs' if mesh else '.prepfoam/results/native/logs')
        if not Path(self.log).is_relative_to(expected_log):raise TransportUnavailable('Native log is outside its fixed owned folder')
        if not Path(self.argv[1]).is_file() or not Path(transport.python).is_file():raise TransportUnavailable('Fixed native entry/interpreter unavailable')
        # ':' disables ExecStart environment substitution; %% preserves literal specifiers.
        # WorkingDirectory/append paths are single raw path settings, not ExecStart word parsing.
        self.content=(f'[Unit]\nDescription={guard["description"]}\nJobTimeoutSec={budget.controller_seconds}\n'
            f'JobRunningTimeoutSec={budget.controller_seconds}\nCollectMode=inactive\n'
            '[Service]\nType=exec\nRemainAfterExit=yes\nRestart=no\nKillMode=control-group\n'
            f'RuntimeMaxSec={budget.service_runtime_seconds}\nTimeoutStartSec={budget.controller_seconds}\n'
            f'TimeoutStopSec={budget.unit_stop_seconds}\nMemoryMax={budget.memory_mib}M\nMemorySwapMax=0\n'
            f'CPUAffinity={transport.affinity[0]}\nEnvironment={self.environment_line}\nWorkingDirectory={_path(self.cwd)}\n'
            f'StandardOutput=append:{_path(self.log)}\nStandardError=inherit\n'
            'ExecStart=:'+ ' '.join(_argument(value) for value in self.argv)+'\n').encode()
        self.expected=dict(Id=self.unit,Names=[self.unit],Description=guard['description'],LoadState='loaded',
            FragmentPath=self.file,DropInPaths=[],NeedDaemonReload=False,Transient=False,CanStart=True,
            ActiveState='inactive',SubState='dead',MainPID=0,Type='exec',CollectMode='inactive',
            JobTimeoutUSec=budget.controller_seconds*1000000,JobRunningTimeoutUSec=budget.controller_seconds*1000000,
            RuntimeMaxUSec=budget.service_runtime_seconds*1000000,TimeoutStartUSec=budget.controller_seconds*1000000,
            TimeoutStopUSec=budget.unit_stop_seconds*1000000,KillMode='control-group',RemainAfterExit=True,Restart='no',
            MemoryMax=budget.memory_mib*1024**2,MemorySwapMax=0,CPUAffinity=list(transport.affinity),
            WorkingDirectory=self.cwd,StandardOutput='append',StandardError='inherit',ExecStart=self.argv,
            Environment=self.environment,EnvironmentFiles=[],UnsetEnvironment=[],PAMName='')
        try:
            self.manager_call('GetUnit','s',[self.unit])
        except dbus.DBusException as error:
            if error.get_dbus_name()!='org.freedesktop.systemd1.NoSuchUnit':raise
        else:raise TransportUnavailable('Unique native unit already exists; no adoption/restart')
        paths=_plain(self.get('/org/freedesktop/systemd1','Manager','UnitPath'),dbus)
        self.file_fact=self.write_file(paths)
        self.unchanged();self.manager_call('RefUnit','s',[self.unit]);self.referenced=True
        self.unit_path=str(self.manager_call('LoadUnit','s',[self.unit]));properties=self.properties()
        self.validate_properties(properties)
        self.verify_file();self.unchanged()
        self.properties_before_start=properties

    def call(self,destination,path,interface,member,signature='',arguments=()):
        remaining=self.deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('Native unit control deadline expired')
        return self.bus.call_blocking(destination,path,interface,member,signature,arguments,timeout=min(1.0,remaining))

    def manager_call(self,member,signature='',arguments=()):
        return self.call(self.owner,'/org/freedesktop/systemd1','org.freedesktop.systemd1.Manager',member,signature,arguments)

    def identity(self):
        daemon='org.freedesktop.DBus';path='/org/freedesktop/DBus'
        owner=str(self.call(daemon,path,daemon,'GetNameOwner','s',['org.freedesktop.systemd1']))
        uid=_plain(self.call(daemon,path,daemon,'GetConnectionUnixUser','s',[owner]),self.dbus)
        bus_id=str(self.call(daemon,path,daemon,'GetId'))
        if type(uid) is not int or not re.fullmatch(r':\d+\.\d+',owner) or not re.fullmatch('[0-9a-f]{32}',bus_id):
            raise TransportUnavailable('Untyped manager identity')
        return dict(owner=owner,uid=uid,bus_id=bus_id,
            boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())

    def unchanged(self):
        if self.identity()!=self.manager:raise TransportUnavailable('Original native manager generation changed')

    def get(self,path,interface,name):
        return self.call(self.owner,path,'org.freedesktop.DBus.Properties','Get','ss',['org.freedesktop.systemd1.'+interface,name])

    def properties(self):
        unit=('Id','Names','Description','LoadState','FragmentPath','DropInPaths','NeedDaemonReload','Transient','CanStart',
            'ActiveState','SubState','CollectMode','JobTimeoutUSec','JobRunningTimeoutUSec')
        service=('MainPID','Type','RuntimeMaxUSec','TimeoutStartUSec','TimeoutStopUSec','KillMode','RemainAfterExit',
            'Restart','MemoryMax','MemorySwapMax','CPUAffinity','WorkingDirectory','StandardOutput','StandardError','ExecStart',
            'Environment','EnvironmentFiles','UnsetEnvironment','PAMName')
        data={key:_plain(self.get(self.unit_path,interface,key),self.dbus) for interface,keys in [('Unit',unit),('Service',service)] for key in keys}
        raw=data['CPUAffinity']
        if type(raw) is not list or not raw or any(type(value) is not int or not 0<=value<=255 for value in raw):raise TransportUnavailable('Malformed CPUAffinity')
        data['CPUAffinity']=[index*8+bit for index,value in enumerate(raw) for bit in range(8) if value&(1<<bit)]
        commands=data['ExecStart']
        if (type(commands) is not list or len(commands)!=1 or type(commands[0]) is not list or len(commands[0])!=10
            or type(commands[0][0]) is not str or type(commands[0][1]) is not list
            or any(type(value) is not str for value in commands[0][1]) or commands[0][2] is not False
            or any(type(value) is not int for value in commands[0][3:]) or commands[0][0]!=self.argv[0]):
            raise TransportUnavailable('Malformed/nonfixed native ExecStart')
        data['ExecStart']=commands[0][1]
        return data

    def validate_properties(self,properties):
        wrong=[key for key,value in self.expected.items() if not _equal(properties.get(key),value)]
        if wrong:raise TransportUnavailable('Fixed native unit readback mismatch: '+','.join(wrong))

    def parent_fd(self):
        current=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
        try:
            for index,name in enumerate(('run','user',str(self.transport.uid),'systemd','user')):
                try:child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=current)
                except FileNotFoundError:
                    if index<3:raise TransportUnavailable('Trusted user runtime root missing')
                    os.mkdir(name,0o700,dir_fd=current);os.fsync(current)
                    child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=current)
                os.close(current);current=child;observed=os.fstat(current)
                if observed.st_uid!=(0 if index<2 else self.transport.uid) or observed.st_mode&0o022:raise TransportUnavailable('Untrusted runtime directory')
            return current
        except BaseException:os.close(current);raise

    def write_file(self,paths):
        base=f'/run/user/{self.transport.uid}/systemd/user'
        if type(paths) is not list or base not in paths or any(type(path) is not str or not Path(path).is_absolute() for path in paths):raise TransportUnavailable('Trusted runtime unit path missing')
        for path in paths:
            for suffix in ('','.d','.wants','.requires','.upholds'):
                if os.path.lexists(str(Path(path)/(self.unit+suffix))):raise TransportUnavailable('Existing owned unit/alias/drop-in entry')
        parent=self.parent_fd()
        try:
            fd=os.open(self.unit,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
            try:
                view=memoryview(self.content)
                while view:
                    count=os.write(fd,view)
                    if count<=0:raise OSError('Short fixed unit write')
                    view=view[count:]
                os.fsync(fd);observed=os.fstat(fd)
            finally:os.close(fd)
            os.fsync(parent)
        finally:os.close(parent)
        return dict(path=self.file,device=observed.st_dev,inode=observed.st_ino,uid=observed.st_uid,
            bytes=len(self.content),sha256=hashlib.sha256(self.content).hexdigest())

    def verify_file(self):
        parent=self.parent_fd()
        try:
            fd=os.open(self.unit,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=parent)
            try:
                before=os.fstat(fd);data=os.read(fd,16385);after=os.fstat(fd);entry=os.stat(self.unit,dir_fd=parent,follow_symlinks=False)
                signature=lambda item:(item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns,item.st_ctime_ns)
                if (signature(before)!=signature(after) or signature(after)!=signature(entry) or not stat.S_ISREG(after.st_mode)
                    or after.st_mode&0o022 or (after.st_dev,after.st_ino,after.st_uid,after.st_size)!=(self.file_fact['device'],self.file_fact['inode'],self.transport.uid,len(self.content))
                    or data!=self.content):raise TransportUnavailable('Original native runtime file CAS changed')
            finally:os.close(fd)
        finally:os.close(parent)
        return dict(self.file_fact)

    def start(self):
        if self.start_attempts:raise TransportUnavailable('Native unit Start cannot be retried')
        self.verify_file();self.unchanged();self.validate_properties(self.properties());self.start_attempts=1
        reply=str(self.manager_call('StartUnit','ss',[self.unit,'fail']))
        if not re.fullmatch(r'/org/freedesktop/systemd1/job/[1-9][0-9]*',reply):raise TransportUnavailable('Malformed Start reply; outcome unknown')
        return dict(job_path=reply,ack_monotonic=time.monotonic(),worker_started_proof=False)

    def frame(self):
        self.unchanged()
        path=str(self.manager_call('GetUnit','s',[self.unit]))
        if path!=self.unit_path:raise TransportUnavailable('Original native unit path changed')
        names=[('Unit','Description'),('Unit','InvocationID'),('Unit','ActiveState'),('Unit','SubState'),
            ('Unit','ActiveEnterTimestampMonotonic'),('Service','MainPID'),('Service','ControlGroup'),('Service','Result'),('Service','ExecMainStatus')]
        data={name:_plain(self.get(path,interface,name),self.dbus) for interface,name in names}
        raw=data['InvocationID']
        if type(raw) is not list or len(raw)!=16 or any(type(value) is not int or not 0<=value<=255 for value in raw):raise TransportUnavailable('Malformed Invocation')
        data['InvocationID']=bytes(raw).hex()
        if data['Description']!=self.guard['description']:raise TransportUnavailable('Original native description changed')
        if data['InvocationID']=='0'*32 and self.invocation is not None:raise TransportUnavailable('Original native Invocation disappeared')
        if self.invocation is not None and data['InvocationID']!=self.invocation:raise TransportUnavailable('Original native Invocation changed')
        if type(data['MainPID']) is not int or data['MainPID']<0 or type(data['ActiveEnterTimestampMonotonic']) is not int:raise TransportUnavailable('Untyped actual unit identity/clock')
        if self.main_pid is not None and data['MainPID'] not in (0,self.main_pid):raise TransportUnavailable('Original native MainPID changed')
        if data['MainPID']>0:self.main_pid=data['MainPID']
        if data['MainPID']>0 and data['InvocationID']!='0'*32:self.invocation=data['InvocationID']
        self.unchanged();return data

    def stop(self):
        if self.start_attempts!=1 or self.invocation is None:raise TransportUnavailable('Cannot stop an unbound/undispatched unit')
        frame=self.frame()
        if self.stop_attempts:return {'state':'stop_already_requested'}
        self.stop_attempts=1
        reply=str(self.manager_call('StopUnit','ss',[self.unit,'fail']))
        return dict(job_path=reply,original_invocation=frame['InvocationID'],ack_monotonic=time.monotonic())

    def close(self):
        errors=[]
        if self.referenced:
            try:
                self.deadline=time.monotonic()+1;self.unchanged();self.manager_call('UnrefUnit','s',[self.unit])
            except Exception as error:errors.append(type(error).__name__)
            self.referenced=False
        if self.bus is not None:
            try:self.bus.close()
            except Exception as error:errors.append('bus_close:'+type(error).__name__)
            self.bus=None
        return {'state':'unknown' if errors else 'closed','errors':errors,'runtime_file_retained':True,'unit_stop_not_implied':True}


def _registry_assignment(path):
    # The key is fixed. Only the deployment-bound JobRegistry path is carried to the worker.
    text=str(path);_path(text)
    if str(PurePosixPath(text))!=text or '..' in PurePosixPath(text).parts:
        raise TransportUnavailable('Native registry path is not canonical')
    return 'PREPFOAM_JOB_DB='+text
