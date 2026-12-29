"""Closed plugin-blockmesh adapter; deployment bindings grant no caller command selector."""
from dataclasses import dataclass,field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import time

KIND='plugin-blockmesh'
LIMITS={'ranks':1,'memory_mb':2560,'wall_seconds':120,'cpu_soft_seconds':100,
        'cpu_hard_seconds':110,'address_space_bytes':3*1024**3}
ROLES=('blockMesh','topoSet','createPatch','checkMesh')
CRITICAL=frozenset({'backend/core/managed_blockmesh.py','scripts/plugin_mesh_job.py',
    'backend/core/blockmesh_import.py','backend/core/case_configuration.py','backend/core/case_preparation.py',
    'backend/core/project_environment.py','backend/core/openfoam_compatibility.py','backend/core/solvers.py',
    'backend/core/case_context.py','harness/common/preparation_profiles.json'})


def fixed_limits(value):
    return type(value) is dict and set(value)==set(LIMITS) and all(type(value[k]) is int and value[k]==v for k,v in LIMITS.items())


def _path(value):
    if (not isinstance(value,Path) or not value.is_absolute() or value.resolve()!=value
        or any(ord(c)<32 or c=='\\' for c in value.as_posix())):raise ValueError('Explicit resolved mesh deployment path required')
    return value


def _fingerprint(path):
    _path(path);before=path.stat()
    if not stat.S_ISREG(before.st_mode) or before.st_size>128*1024**2:raise ValueError('Bounded regular mesh runtime file required')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        while block:=stream.read(1024**2):digest.update(block)
    after=path.stat();signature=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    if signature(before)!=signature(after):raise ValueError('Mesh runtime changed during read')
    return digest.hexdigest()


@dataclass(frozen=True)
class MeshBinding:
    plugin_db_path:Path
    foam_root:Path
    bashrc_sha256:str
    cache_root:Path
    utilities:tuple
    _verified_files:dict=field(default_factory=dict,init=False,repr=False,compare=False)

    def _check_file(self,path,expected):
        _path(path);observed=path.stat()
        signature=(observed.st_dev,observed.st_ino,observed.st_size,observed.st_mtime_ns,observed.st_ctime_ns)
        if not stat.S_ISREG(observed.st_mode):raise ValueError('Regular reviewed mesh runtime file required')
        if self._verified_files.get(path)==(signature,expected):return
        if _fingerprint(path)!=expected:raise ValueError('Reviewed mesh runtime file changed: '+str(path))
        after=path.stat()
        if signature!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise ValueError('Reviewed mesh runtime changed before cache publication')
        # Stable ordinary-host inode/size/mtime/ctime avoids hashing four executables on every queue heartbeat.
        self._verified_files[path]=(signature,expected)

    def public(self):
        return {'plugin_db_path':str(self.plugin_db_path),'foam_root':str(self.foam_root),
            'bashrc':str(self.foam_root/'etc/bashrc'),'bashrc_sha256':self.bashrc_sha256,
            'cache_root':str(self.cache_root),'utilities':{role:{'path':str(path),'sha256':digest} for role,path,digest in self.utilities},
            'runtime_identity':self.runtime_identity()}

    def runtime_identity(self):
        metadata=self.foam_root/'META-INFO/api-info';version=None;metadata_hash=None
        if metadata.exists():
            _path(metadata);before=metadata.stat()
            if not stat.S_ISREG(before.st_mode) or before.st_size>16384:raise ValueError('Oversized mesh runtime metadata')
            raw=metadata.read_bytes();after=metadata.stat()
            signature=lambda item:(item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns,item.st_ctime_ns)
            if signature(before)!=signature(after) or len(raw)!=after.st_size:raise ValueError('Mesh runtime metadata changed during read')
            metadata_hash=hashlib.sha256(raw).hexdigest();text=raw.decode(errors='replace')
            found=re.search(r'(?m)^api=(2206|2306|2406|2506|2606)\s*$',text)
            version='v'+found.group(1) if found else None
        return {'root':str(self.foam_root),'bashrc':str(self.foam_root/'etc/bashrc'),'version':version,'build':None,
            'bashrc_sha256':self.bashrc_sha256,'api_info_sha256':metadata_hash,
            'utilities':{role:{'path':str(path),'sha256':digest} for role,path,digest in self.utilities},
            'version_evidence':'installation_metadata' if version else 'unknown',
            'loaded_runtime_version':'not_probed','build_evidence':'unknown','binding_source':'explicit_reviewed_deployment'}

    def environment(self):
        return [f'PREPFOAM_PLUGIN_DB={self.plugin_db_path}',f'PREPFOAM_OPENFOAM_BASHRC={self.foam_root}/etc/bashrc',
            f'PREPFOAM_BLOCKMESH_CACHE={self.cache_root}']

    def validate(self):
        for path in (self.plugin_db_path,self.foam_root,self.cache_root):_path(path)
        if (type(self.utilities) is not tuple or len(self.utilities)!=4
            or any(type(row) is not tuple or len(row)!=3 for row in self.utilities)
            or {row[0] for row in self.utilities}!=set(ROLES)):
            raise ValueError('Four fixed mesh utility identities required')
        self._check_file(self.foam_root/'etc/bashrc',self.bashrc_sha256)
        for role,path,digest in self.utilities:
            if not _path(path).is_relative_to(self.foam_root):raise ValueError('Reviewed mesh utility escaped its installation: '+str(role))
            self._check_file(path,digest)
        return True


def _configured(binding):
    from core import blockmesh_import as mesh,plugin_workspace as store
    if (type(binding) is not MeshBinding or mesh.FOAM_BASHRC!=binding.foam_root/'etc/bashrc'
        or mesh.CACHE_ROOT.resolve()!=binding.cache_root or store.db_path().resolve()!=binding.plugin_db_path):
        raise ValueError('Actual mesh runtime/cache/plugin lock database differs from reviewed deployment')


def case_runtime(case,binding):
    from core import project_environment,blockmesh_import as mesh
    from core.case_configuration import read_config
    from core.case_paths import safe_case_file
    from core.solvers import get_solver
    runtime=binding.runtime_identity()
    if project_environment.retired_fm(case):raise ValueError('Retired FM Case is not eligible for managed mesh execution')
    project_environment.require_tool_runtime(case,runtime)
    selected=project_environment.stored(case)
    config=read_config(case);required=None;source=None
    if config is not None:
        preset=get_solver(config.solver_profile)
        if not preset:raise ValueError('Prepared mesh profile is unsupported')
        required=preset.openfoam_version;source='prepared_profile'
        if Path(preset.bashrc).resolve()!=binding.foam_root/'etc/bashrc':
            raise ValueError('Prepared profile uses a different runtime from the reviewed mesh deployment')
    else:
        provenance=safe_case_file(case,mesh.TUTORIAL_PROVENANCE.as_posix())
        record=mesh._load_json(provenance) if provenance.is_file() else {}
        required=record.get('openfoam_version');source='tutorial_provenance' if required else None
        if required and not str(required).startswith('v'):required='v'+str(required)
        registration=mesh._curated_registry().get('cases',{}).get(str(case.resolve()),{})
        if registration.get('template_id')==mesh.PITZDAILY_TEMPLATE_ID:required='v2206';source='registered_pitzdaily_recipe'
    if required is not None and runtime['version']!=required:
        raise ValueError('Case mesh runtime version differs from the reviewed installation; no dictionary migration is provided')
    return {'runtime':runtime,'required_version':required,'required_by':source,
        'project_binding_fingerprint':selected['binding']['fingerprint'] if selected else None,
        'compatibility':'matching_declared_version' if required else 'project_binding_verified' if selected else 'unbound_registered_recipe_no_version_claim'}


def _worker_inputs(case):
    from core.case_paths import safe_case_file
    from core.blockmesh_import import sha256_file
    paths=[case/name for name in ('system/blockMeshDict','system/fvSchemes','system/fvSolution','system/topoSetDict','system/createPatchDict')]
    field='0.orig' if (case/'0.orig').is_dir() else '0'
    for name in (field,'constant'):
        directory=case/name
        if directory.is_dir():paths.extend(p for p in directory.rglob('*') if 'polyMesh' not in p.parts)
    rows={}
    for path in sorted(set(paths)):
        if not path.is_file() or path.is_symlink():continue
        relative=path.relative_to(case).as_posix();safe_case_file(case,relative)
        before=path.stat();digest=sha256_file(path);after=path.stat()
        signature=lambda item:(item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns,item.st_ctime_ns)
        if signature(before)!=signature(after):raise ValueError('Mesh input changed during snapshot hashing')
        destination='0/'+path.relative_to(case/field).as_posix() if relative.startswith('0.orig/') else relative
        rows[relative]={'destination':destination,'sha256':digest}
    return {'field_source':field,'files':rows}


def _copy_worker_inputs(case,worker,job,registry):
    from core import case_access,blockmesh_import as mesh
    reviewed=job.extra['plan']['preflight']
    with case_access.case_lock(case):
        case_access.check_revision(case,job.extra['input_revision']);_live(registry,job);mesh.assert_execution_allowed(case)
        source=_worker_inputs(case)
        if source!=reviewed['worker_inputs']:raise ValueError('Reviewed mesh copy inputs changed')
        zero=mesh._prepare_worker_case(case,worker)
        if any(p.is_symlink() for p in worker.rglob('*')):raise ValueError('Mesh input snapshot contains a symlink')
        actual={p.relative_to(worker).as_posix():mesh.sha256_file(p) for p in worker.rglob('*') if p.is_file() and not p.is_symlink()}
        control=worker/'system/controlDict'
        if control.read_text()!=mesh._minimal_control_dict():raise ValueError('Compiler-owned mesh controlDict changed')
        expected={row['destination']:row['sha256'] for row in source['files'].values()}
        copied=dict(actual);copied.pop('system/controlDict',None)
        if copied!=expected or zero!=source['field_source']:
            raise ValueError('Actual copied mesh input hashes differ from the reviewed snapshot')
        case_access.check_revision(case,job.extra['input_revision']);_live(registry,job)
        return zero,{'input_revision':job.extra['input_revision'],'source_files':source,'copied_files':actual,
            'source_fingerprint':source['files']['system/blockMeshDict']['sha256'],
            'mesh_input_fingerprint':reviewed['mesh_input_fingerprint'],
            'copied_snapshot_sha256':hashlib.sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest()}


def preflight(case,binding):
    from core import plugin_workspace as store,blockmesh_import as mesh
    from core.case_configuration import require_managed_blockmesh
    binding.validate();_configured(binding);require_managed_blockmesh(case);store.mesh_preflight(case)
    if store.has_results(case) or any(p.is_dir() and (p.name=='postProcessing' or store.re.fullmatch(r'processors?\d+(?:_\d+-\d+)?',p.name)) for p in case.iterdir()):
        raise ValueError('Results, decomposition or postProcessing block mesh replacement')
    compatibility=case_runtime(case,binding);identity=compatibility['runtime'];recipe=mesh.mesh_recipe_for_source(case)
    if recipe[0:1]!=['blockMesh'] or recipe[-1:]!=['checkMesh -allGeometry -allTopology']:
        raise ValueError('Fixed mesh recipe required')
    summary=mesh.parse_blockmesh_summary(case/'system/blockMeshDict')
    return {'ready':True,'requested_cells':sum(math.prod(row['cell_counts']) for row in summary['blocks']),
        'recipe':recipe,'mesh_input_fingerprint':mesh.source_fingerprint(case,'+'.join(recipe),_runtime_identity=identity),
        'binding':binding.public(),'runtime_compatibility':compatibility,'worker_inputs':_worker_inputs(case)}


def plan(case):
    from core import case_access,managed_native
    limits=dict(LIMITS);admission=managed_native.availability(limits,task_kind=KIND)
    runtime=managed_native._RUNTIME
    with case_access.case_lock(case):
        observed=preflight(case,runtime.transport.mesh_binding) if admission['can_queue'] else None
        value={'input_revision':case_access.revision(case),'preflight':observed,'limits':limits,'admission':admission}
    value['preview_hash']=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
    return value


def recheck(case,job,runtime):
    from core import case_access
    case_access.check_revision(case,job.extra['input_revision'])
    if preflight(case,runtime.transport.mesh_binding)!=job.extra['plan']['preflight']:
        raise ValueError('Mesh inputs/runtime changed while queued; preview again')


def apply_limits(limits):
    import resource
    if not fixed_limits(limits):raise ValueError('Fixed plugin mesh profile changed')
    result={}
    for name,kind,soft,hard in [('address_space',resource.RLIMIT_AS,3*1024**3,3*1024**3),
        ('cpu_time',resource.RLIMIT_CPU,100,110)]:
        prior=resource.getrlimit(kind)
        cap=lambda value,current:value if current==resource.RLIM_INFINITY else min(value,current)
        hard=cap(hard,prior[1]);soft=min(cap(soft,prior[0]),hard)
        resource.setrlimit(kind,(soft,hard));result[name]=list(resource.getrlimit(kind))
    result['file_size']='not_set_by_mesh_profile'
    return result


def _live(registry,job):
    from core import managed_native,native_supervision
    row=managed_native.read(registry,job.id);native=native_supervision.read(registry,job.id)
    if not row or row.get('stop_reason') or not native or native.get('stop_reason'):
        raise ValueError('Mesh cancellation or ownership state prevents further work')
    if native.get('deadline') is None or time.monotonic()>=native['deadline']:
        raise TimeoutError('Original mesh execution deadline expired')
    return native


def _check_runtime_snapshot(binding):
    if _fingerprint(Path(binding['bashrc']))!=binding['bashrc_sha256']:
        raise ValueError('Mesh bashrc changed after review')
    metadata=Path(binding['foam_root'])/'META-INFO/api-info'
    expected=binding['runtime_identity']['api_info_sha256']
    if ((expected is None and metadata.exists()) or
        (expected is not None and _fingerprint(metadata)!=expected)):
        raise ValueError('Mesh runtime metadata changed after review')


def stage_log_tail(job,limit=16000):
    from core.case_paths import safe_case_file
    from fastapi import HTTPException
    receipts=job.extra.get('mesh_stage_receipts') or []
    role=receipts[-1].get('stage') if receipts and type(receipts[-1]) is dict else None
    if role not in ROLES or not re.fullmatch('[0-9a-f]{12}',job.id):return None
    try:
        path=safe_case_file(Path(job.case_path),f'.prepfoam/plugin-jobs/runs/{job.id}/mesh/worker/log.{role}')
        with path.open('rb') as stream:
            stream.seek(max(0,os.fstat(stream.fileno()).st_size-limit));return stream.read(limit).decode(errors='replace')
    except (OSError,ValueError,HTTPException):return None


def run(job_id):
    from core import jobs,case_access,blockmesh_import as mesh
    from core.case_paths import safe_case_file
    registry=jobs._REGISTRY;job=registry.get(job_id);reviewed=job.extra['plan'];case=Path(job.case_path)
    if job.extra.get('kind')!=KIND or job.extra.get('managed_admission') is not True:raise ValueError('Approved managed mesh job required')
    binding=reviewed['preflight']['binding']
    environment={'PREPFOAM_PLUGIN_DB':binding['plugin_db_path'],'PREPFOAM_OPENFOAM_BASHRC':binding['bashrc'],
        'PREPFOAM_BLOCKMESH_CACHE':binding['cache_root']}
    if any(os.environ.get(k)!=v for k,v in environment.items()):raise ValueError('Fixed mesh service environment mismatch')
    if str(mesh.FOAM_BASHRC)!=binding['bashrc'] or str(mesh.CACHE_ROOT.resolve())!=binding['cache_root']:
        raise ValueError('Mesh module was imported with a different deployment')
    _check_runtime_snapshot(binding)
    with case_access.case_lock(case):
        case_access.check_revision(case,job.extra['input_revision']);_live(registry,job)
        mesh.assert_execution_allowed(case)
    run_root=safe_case_file(case,f'.prepfoam/plugin-jobs/runs/{job.id}');run_root.mkdir(parents=True,exist_ok=False)
    private_cache=run_root/'mesh';receipts=[]
    os.environ['PREPFOAM_MESH_JOB_ID']=job.id  # This fixed worker only; never the API process.
    def stage(worker,command,log_name,timeout):
        value=_live(registry,job);_check_runtime_snapshot(binding);parts=shlex.split(command)
        allowed={'blockMesh':[], 'topoSet':[], 'createPatch':['-overwrite'], 'checkMesh':['-allGeometry','-allTopology']}
        if parts[0] not in allowed or parts[1:]!=allowed[parts[0]]:raise ValueError('Nonfixed mesh command refused')
        utility=binding['utilities'][parts[0]];path=Path(utility['path'])
        if not path.is_relative_to(Path(binding['foam_root'])):raise ValueError('Fixed mesh utility escaped its installation')
        observed_file=_fingerprint(path)
        if observed_file!=utility['sha256']:
            raise ValueError('Actual fixed mesh utility changed')
        log=worker/log_name;started=time.monotonic();code=None
        arguments=['bash','-c','source "$1" "" >/dev/null 2>&1 && cd "$2" && shift 2 && exec "$@"',
            'managed-plugin-blockmesh',binding['bashrc'],str(worker),str(path),*parts[1:]]
        receipt={'stage':parts[0],'state':'running','exit_code':None,'os_exit_code_known':False,'timeout':False,
            'executable_file':str(path),'executable_file_sha256':observed_file,'loaded_image_attestation':False,'log_path':str(log)}
        receipts.append(receipt);registry.update_extra(job_id,stage=parts[0],mesh_stage_receipts=list(receipts))
        print('[stage] '+parts[0]+'; log '+str(log),flush=True)
        with log.open('wb') as stream:
            try:
                result=subprocess.run(arguments,stdout=stream,stderr=subprocess.STDOUT,
                    timeout=max(.001,min(timeout,value['deadline']-started)),env={'HOME':os.environ.get('HOME','/tmp'),
                        'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8','OMP_NUM_THREADS':'1'})
                code=result.returncode
            except subprocess.TimeoutExpired as failure:
                stream.flush();receipt.update(state='timeout',timeout=True)
                registry.update_extra(job_id,mesh_stage_receipts=list(receipts))
                print('[stage-timeout] '+parts[0]+'; retained log '+str(log),flush=True)
                raise TimeoutError(parts[0]+' timed out; retained log '+str(log)) from failure
        output=log.read_text(errors='replace');receipt.update(state='exited',exit_code=code,os_exit_code_known=True)
        registry.update_extra(job_id,mesh_stage_receipts=list(receipts))
        print('[stage-exit] '+parts[0]+': '+str(code)+'\n'+output[-10000:],flush=True)
        if code:raise ValueError(f'{parts[0]} failed with actual stage exit {code}')
        return output,time.monotonic()-started
    registry.update_extra(job_id,stage='meshing')
    identity=reviewed['preflight']['runtime_compatibility']['runtime']
    staged=mesh.build_staged_mesh(case,_private_cache=private_cache,_run_stage=stage,_runtime_identity=identity,
        _prepare_worker=lambda source,target:_copy_worker_inputs(source,target,job,registry))
    if staged['manifest'].get('openfoam')!=identity or staged['manifest'].get('managed_runtime_identity')!=identity:
        raise ValueError('Managed mesh receipt lost its reviewed runtime identity')
    snapshot=staged['manifest'].get('managed_input_snapshot') or {}
    if snapshot.get('input_revision')!=job.extra['input_revision'] or snapshot.get('source_files')!=reviewed['preflight']['worker_inputs']:
        raise ValueError('Managed mesh receipt lost its actual copied input snapshot')
    check=staged['manifest'].get('check_mesh') or {}
    if check.get('mesh_ok') is not True or any(type(check.get(k)) is not int or check[k]<=0 for k in ('points','cells')):
        raise ValueError('Strict positive checkMesh receipt required')
    def before_publish():
        case_access.check_revision(case,job.extra['input_revision']);_live(registry,job);_check_runtime_snapshot(binding)
        registry.update_extra(job_id,stage='publishing',mesh_publication={'state':'intent','input_revision':job.extra['input_revision'],
            'staging':str(private_cache),'started_at':time.time(),'partial_install_possible_if_interrupted':True})
    try:installed=mesh.install_staged_mesh(case,staged,_before_publish=before_publish)
    except BaseException:
        current=registry.get(job_id).extra.get('mesh_publication')
        if current:registry.update_extra(job_id,mesh_publication={**current,'state':'interrupted_or_failed','partial_install_possible':True})
        raise
    receipt_name=installed['state'].get('last_mesh_manifest')
    receipt_path=safe_case_file(case,receipt_name) if type(receipt_name) is str else None
    if receipt_path is None or not receipt_path.is_file() or receipt_path.stat().st_size>1024**2:
        raise ValueError('Installed mesh has no bounded saved validation receipt')
    receipt=json.loads(receipt_path.read_bytes())
    if receipt.get('check_mesh')!=check or receipt.get('source_fingerprint')!=staged['manifest']['source_fingerprint'] or not mesh._poly_mesh_exists(case):
        raise ValueError('Installed mesh validation receipt does not match the staged result')
    artifact_fingerprint=mesh._mesh_fingerprint(case)
    registry.update_extra(job_id,result={**installed,'generated':True,'check_mesh':check},stage='mesh_published',
        mesh_publication={'state':'committed','committed_at':time.time(),'manifest':installed['state'].get('last_mesh_manifest'),
            'check_mesh':check,'input_revision':job.extra['input_revision'],'mesh_fingerprint':artifact_fingerprint})
    _live(registry,job)
    print('[ready] Mesh published with strict checkMesh; task terminal still requires outside whole-unit completion.',flush=True)
