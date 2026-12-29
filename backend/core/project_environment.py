"""Case-owned stock runtime binding and pinned, declarative package selections."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from core import case_access
from core.case_documents import read_bytes, write_bytes, document_revision
from core.case_fields import literal_dictionary, native_regions
from core.openfoam_compatibility import probe_runtime, runtime_inventory, version_name

FILE = '.prepfoam/environment.json'
VERSIONS = ('v2206','v2306','v2406','v2506','v2606')
CAPABILITIES = [
 {'id':'native-flow','version':'1.0.0','label':'Native flow','applications':['simpleFoam','pimpleFoam','buoyantPimpleFoam'], 'scope':'Inspect prepared native flow inputs and use the existing bounded serial startup. No template conversion.', 'qualification':'Existing preflight and scientific review remain required.'},
 {'id':'rans','version':'1.0.0','label':'RANS turbulence','applications':['simpleFoam'], 'scope':'Inspect literal RAS models, regional fields and fvSolution. Managed SST generation remains limited to its existing teaching adapter.', 'qualification':'Model-specific convergence and native validation required.'},
 {'id':'vof','version':'1.0.0','label':'VOF multiphase','applications':['interFoam'], 'scope':'Inspect and start prepared native VOF Cases within existing limits.', 'qualification':'No phase dictionary migration or VOF generation is provided.'},
 {'id':'cht','version':'1.0.0','label':'Multi-region heat transfer','applications':['chtMultiRegionSimpleFoam'], 'scope':'Regional source mapping and prepared native CHT startup.', 'qualification':'Interface mapping and heat conservation require separate validation.'},
 {'id':'stock-fire','version':'1.0.0','label':'Stock fireFoam inspection','applications':['fireFoam'], 'scope':'Inspect stock fireFoam inputs. FM libraries and models are retired.', 'qualification':'No generic native fire startup. Existing stock v2206 controlled adapter only.'},
]

def digest(value): return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def catalog(version=''):
    capabilities=[{**p,'distribution':'openfoam-com','versions':list(VERSIONS),'sha256':digest(p)} for p in CAPABILITIES]
    knowledge=[{'id':'opencfd-reference-'+v[1:],'version':'1.0.0','label':'OpenCFD '+v+' reference index','versions':[v],
                'distribution':'openfoam-com','scope':'Reference only; loading does not grant execution capability.',
                'entries':[{'title':v+' release overview','url':'https://www.openfoam.com/news/main-news/openfoam-'+v,
                            'source_version':v,'summary':'Official release notes. Verify solver/model-specific dictionaries against this installed version before applying settings.'},
                           {'title':'Native dictionary roles','url':'https://doc.openfoam.com/2306/fundamentals/case-structure/',
                            'source_version':'v2306','summary':'controlDict controls the run, fvSchemes selects discretisation and fvSolution configures solution algorithms. Check version-specific keywords.'},
                           {'title':'Residual control semantics','url':'https://doc.openfoam.com/2306/tools/processing/numerics/solvers/case-termination/',
                            'source_version':'v2306','summary':'SIMPLE residual control can terminate steady calculations; PIMPLE residual control governs outer iterations. Review applicability to the selected version.'}]} for v in VERSIONS]
    knowledge=[{**p,'sha256':digest(p)} for p in knowledge]
    return {'capabilities':capabilities,'knowledge':knowledge,'versions':list(VERSIONS)}

def required_capabilities(case, application):
    required=set()
    if application=='interFoam':required.add('vof')
    if application.startswith('cht'):required.add('cht')
    if application=='fireFoam':required.add('stock-fire')
    for name in ['',*(r['name'] for r in native_regions(case) if r['kind']!='solid')]:
        values,_=literal_dictionary(case,'constant/'+(name+'/' if name else '')+'turbulenceProperties')
        if values.get(('simulationType',))=='RAS':required.add('rans')
    return required

class Selection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    runtime_id:str=Field(min_length=1,max_length=100)
    capabilities:list[str]=Field(default_factory=list,max_length=10)
    knowledge:list[str]=Field(default_factory=list,max_length=10)
    accept_prerelease:bool=False

def stored(case):
    raw=read_bytes(case,FILE)
    if not raw:return None
    try:
        record=json.loads(raw)
        if record['schema_version']!=1 or not isinstance(record['binding'],dict):raise ValueError()
        selection=Selection.model_validate(record['selection'])
        binding=record['binding']
        if binding['id']!=selection.runtime_id or binding['version'] not in VERSIONS or binding['distribution']!='openfoam-com' or not re.fullmatch(r'[a-f0-9]{64}',binding['fingerprint']) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}',binding['application']):raise ValueError()
        if set(record['packages'])!={'capabilities','knowledge'} or any(not isinstance(rows,list) or len(rows)>10 or any(not isinstance(p,dict) or not isinstance(p['id'],str) or not re.fullmatch(r'[a-f0-9]{64}',p['sha256']) for p in rows) for rows in record['packages'].values()):raise ValueError()
        return record
    except (ValueError,KeyError,TypeError):raise HTTPException(422,'Saved environment is invalid; preserve/export it before repair.')

def _unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Ambiguous JSON metadata")
    return value


def recorded_case_version(case: Path) -> tuple[str | None, str | None]:
    if case.is_symlink():
        return None, None
    try:
        record = stored(case)
    except (HTTPException, OSError, RecursionError):
        record = None
    if record:
        return record["binding"]["version"], "environment_binding"

    try:
        raw = read_bytes(case, ".prepfoam/import-provenance.json")
        source = json.loads(raw, object_pairs_hook=_unique_json_object) if raw else None
    except (HTTPException, OSError, ValueError, RecursionError):
        return None, None
    value = source.get("openfoam_version") if isinstance(source, dict) else None
    if not isinstance(value, str):
        return None, None
    version = version_name(value)
    if version != "unknown":
        return version, "import_provenance"
    foundation = re.fullmatch(
        r"(?:OpenFOAM-|(?:OpenFOAM )?Foundation )?v?([1-9][0-9]?(?:\.[0-9]{1,2}){0,2}(?:\.x)?)",
        value.strip(),
    )
    return (foundation[1], "import_provenance") if foundation else (None, None)


def retired_fm(case):
    from core.case_paths import safe_case_file
    configuration=safe_case_file(case,'.prepfoam_configuration.json')
    if configuration.is_file() and configuration.stat().st_size<=2_000_000:
        try: value=json.loads(configuration.read_text())
        except (ValueError,UnicodeError): value={}
        if isinstance(value,dict) and str(value.get('solver_profile','')).startswith('fm-'):return True
    from core.solver_context import case_solver_context
    identity=case_solver_context(case)['solver']
    if str(identity.get('profile','')).startswith('fm-') or identity.get('distribution')=='fm-firefoam':return True
    for file in ('constant/pyrolysisZones','constant/surfaceFilmProperties'):
        values,_=literal_dictionary(case,file)
        if any(re.search(r'\b(?:reactingOneDimFF|pyrolysisVelocityCoupled|filmPyrolysisTemperatureCoupledFF)\b',str(v)) for v in values.values()):return True
    return False

def teaching_profile(case):
    from core.case_configuration import read_config
    from core.case_preparation import ADAPTERS, profile_data
    from core.case_paths import safe_case_file

    path = safe_case_file(case, '.prepfoam_configuration.json')
    if not path.is_file():
        return None
    if path.stat().st_size > 2_000_000:
        raise HTTPException(422, 'Saved configuration is too large to identify safely.')
    try:
        config = read_config(case)
    except ValueError:
        raise HTTPException(422, 'Review the saved configuration before selecting a runtime.')
    if not config:
        return None
    if config.editor_origin == 'manual_box_v1' and config.geometry and not config.geometry.boxes:
        supported = {'pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'}
    elif config.editor_origin == 'backward_step_v1' and config.backward_step:
        supported = {'simpleFoam-v2206'}
    else:
        return None
    return next((p for p in profile_data().profiles if p.profile_id == config.solver_profile
                 and p.profile_id in supported and p.adapter in ADAPTERS), None)


def runtime_target(case):
    from core.case_deployment import read_deployment

    deployment = read_deployment(case)
    doc, observed = deployment['document'], deployment['observed']
    compute, files = doc['compute'], doc['files']
    # A saved SSH or scheduler destination is intent. Only the connected service can inspect its runtime.
    same_host = compute['mode'] == 'workbench'
    same_files = (files['mode'] == 'workbench' and
                  files['case_directory'] in ('', observed['case_directory']))
    return {**observed, 'compute_mode': compute['mode'],
            'compute_host': observed['host'] if same_host else compute['host'],
            'files_mode': files['mode'], 'files_host': observed['host'] if same_files else files['host'],
            'files_path': files['case_directory'] or observed['case_directory'],
            'blocker': 'remote_workbench_required' if not same_host else
                       'case_location_unverified' if not same_files else ''}


def requirements(case):
    from core.case_paths import safe_case_file
    from core.solver_context import case_solver_context

    profile = teaching_profile(case)
    values, unresolved = literal_dictionary(case, 'system/controlDict')
    application = values.get(('application',), '')
    present = any(safe_case_file(case, name).exists() for name in ('system/controlDict', 'system/controlDict.gz'))
    source = 'controlDict' if present else 'template' if profile else 'unknown'
    if not present and profile:
        application = profile.application
    solver = case_solver_context(case)['solver']
    declared = version_name(solver['version']) if solver.get('versionSource') == 'declared' else 'unknown'
    issue = ''
    duplicate = any(row.get('code') == 'duplicate_entry' and row.get('path') == ['application']
                    for row in unresolved)
    if duplicate or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}', application) or application == 'unknown':
        application = 'unknown'
        issue = 'application_unresolved' if present else 'application_required'
    elif profile and application != profile.application:
        issue = 'application_conflict'
    elif profile and declared not in ('unknown', profile.version):
        issue = 'version_conflict'
    required = required_capabilities(case, application)
    if profile:
        required.add('rans' if profile.application == 'simpleFoam' else 'native-flow')
    return {'application': application, 'source': source,
            'profile': profile.profile_id if profile else None,
            'version': profile.version if profile else declared,
            'capabilities': sorted(required), 'issue': issue, 'unresolved_control': bool(unresolved)}


def check_target(target):
    if target['blocker'] == 'remote_workbench_required':
        raise HTTPException(409, 'Connect to the target Workbench and verify the Case there. Direct SSH and Slurm targets cannot be probed by this service.')
    if target['blocker']:
        raise HTTPException(409, 'Case files are not verified at the selected location. Open the matching Case on the target Workbench first.')


def check_requirements(expected):
    issue = expected['issue']
    if issue == 'application_required':
        raise HTTPException(422, 'Inspect the host first. Choose a supported template or specify the native solver before binding.')
    if issue:
        raise HTTPException(409, 'Review system/controlDict and the saved solver profile before binding or running (' + issue + ').')


def check_tools(runtime, expected):
    from core.solvers import get_solver
    version = expected['version']
    if runtime.get('application') != expected['application'] and runtime.get('status') == 'identity_verified':
        raise HTTPException(409, 'The probed application does not match this Case.')
    if runtime['status'] != 'identity_verified' or runtime['version'] not in VERSIONS:
        raise HTTPException(422, 'Installation identity unavailable on this Workbench. Check its configured OpenCFD root and version.')
    if version not in ('unknown', runtime['version']):
        raise HTTPException(422, f'Case declares {version}. Choose that installation or review a migrated copy before binding {runtime["version"]}.')
    checks = [('solver_available', expected['application']), ('checkmesh_available', 'checkMesh')]
    if expected['profile']:
        checks.extend([('blockmesh_available', 'blockMesh'), ('dictionary_available', 'foamDictionary')])
    missing = [name for key, name in checks if not runtime.get(key)]
    if missing:
        raise HTTPException(422, 'Missing on the selected Workbench installation: ' + ', '.join(missing))
    if expected['profile']:
        preset = get_solver(expected['profile'])
        if not preset or Path(preset.bashrc).resolve() != Path(runtime['bashrc']).resolve():
            raise HTTPException(409, 'The teaching adapter uses another installation. Verify the stock-2206 root on this Workbench.')


def readiness(case, record, expected, target):
    if target['blocker'] or expected['issue']:
        return {'status': target['blocker'] or expected['issue']}
    if not record:
        return {'status': 'unbound'}
    try:
        bound_runtime(case, expected['application'])
    except HTTPException as exc:
        return {'status': 'needs_review', 'reason': str(exc.detail)}
    return {'status': 'ready'}


def get(case, include_inventory=True):
    raw = read_bytes(case, FILE)
    record = stored(case)
    migration = retired_fm(case)
    expected = requirements(case) if not migration else None
    result = {'revision': document_revision(raw), 'case_revision': case_access.revision(case), 'record': record,
              'status': 'migration_required' if migration else 'bound' if record else 'unbound',
              'application': expected['application'] if expected else 'unknown',
              'requirements': expected, 'catalog': catalog()}
    if include_inventory:
        target = runtime_target(case)
        result['target'] = target
        result['inventory'] = {'runtimes': []} if target['blocker'] else runtime_inventory()
        result['setup'] = {'status': 'migration_required'} if migration else readiness(case, record, expected, target)
        if record and result['setup']['status'] != 'ready' and not migration:
            result['status'] = 'needs_review'
    return result


def inspect_installation(case, runtime_id, application=''):
    if case:
        if retired_fm(case):
            raise HTTPException(422, 'Archived FM Cases are inspection only. Review a separate stock migration.')
        target = runtime_target(case)
        check_target(target)
        expected = requirements(case)
        if expected['application'] != 'unknown':
            application = expected['application']
    else:
        import socket
        target = {'host': socket.gethostname()}
    if application and not any(application in p['applications'] for p in CAPABILITIES):
        raise HTTPException(422, 'Choose a supported solver for inspection.')
    observations = probe_runtime(runtime_id, application or 'checkMesh')
    return {'target': target, 'application': application or None, 'runtime': observations,
            'scope': 'Inspection only. No files, jobs or bindings changed.'}


def preparation_gate(case, config):
    if config.editor_origin not in ('manual_box_v1', 'backward_step_v1'):
        return None
    expected = requirements(case)
    if not expected['profile']:
        return None
    target = runtime_target(case)
    return {**readiness(case, stored(case), expected, target), 'requirements': expected, 'target': target}


def preview(case, selection):
    if retired_fm(case):raise HTTPException(422,'FM FireFOAM is retired. Preserve this Case and migrate an independent copy explicitly; it cannot be relabelled as stock.')
    target = runtime_target(case)
    check_target(target)
    expected = requirements(case)
    check_requirements(expected)
    application = expected['application']
    runtime = probe_runtime(selection.runtime_id, application)
    check_tools(runtime, expected)
    if runtime.get('release_channel')=='prerelease' and not selection.accept_prerelease:
        raise HTTPException(422,'This installation has an RC package label. Explicitly accept that label before binding.')
    packages=catalog();pinned={}
    for kind,ids in [('capabilities',selection.capabilities),('knowledge',selection.knowledge)]:
        if len(ids)!=len(set(ids)):raise HTTPException(422,'Package selections must be unique.')
        byid={p['id']:p for p in packages[kind]};pinned[kind]=[]
        for key in ids:
            package=byid.get(key)
            if not package or runtime['version'] not in package['versions']:raise HTTPException(422,'Package is unavailable for the selected runtime: '+key)
            pinned[kind].append(package)
    if not any(application in p['applications'] for p in pinned['capabilities']):raise HTTPException(422,'Load a capability package covering the saved Case application.')
    missing=set(expected['capabilities'])-set(selection.capabilities)
    if missing:raise HTTPException(422,'Load the capability packages required by the native inputs: '+', '.join(sorted(missing)))
    binding={key:runtime.get(key) for key in ('id','version','patch','distribution','package_version','release_channel','fingerprint','application')}
    value={'selection':selection.model_dump(),'binding':binding,'packages':pinned,'case_revision':case_access.revision(case),
           'scope':'Case metadata binding only; no native dictionary conversion, system-default change or task launch.',
           'target':target,'requirements':expected,'unresolved_control':expected['unresolved_control'],
           'tools':{k:runtime.get(k, False) for k in ('solver_available','blockmesh_available','checkmesh_available','dictionary_available')}}
    return {**value,'preview_hash':digest(value)}

def save(case,selection,expected,case_revision,preview_hash):
    with case_access.case_lock(case):
        case_access.check_idle(case);case_access.check_revision(case,case_revision)
        if document_revision(read_bytes(case,FILE))!=expected:raise HTTPException(409,'Environment changed elsewhere; retain the draft and refresh.')
        value=preview(case,selection)
        if value['preview_hash']!=preview_hash:raise HTTPException(409,'Runtime, packages or saved inputs changed; preview again.')
        record={'schema_version':1,**value}
        write_bytes(case,FILE,(json.dumps(record,indent=2)+'\n').encode(),expected)
        return get(case)

def bound_runtime(case, application):
    if retired_fm(case):raise HTTPException(422,'FM FireFOAM support is retired; use an independently migrated stock Case.')
    record=stored(case)
    if not record:
        if teaching_profile(case):
            raise HTTPException(409, 'Review and bind the teaching Case environment first.')
        return None
    target = runtime_target(case)
    check_target(target)
    expected = requirements(case)
    check_requirements(expected)
    if record.get('target') and record['target'] != target:
        raise HTTPException(409, 'Workspace, host or Case location changed. Review the environment again.')
    if expected['application'] != application or record['binding']['application']!=application:raise HTTPException(409,'Saved application changed; review the Project environment again.')
    selected=Selection.model_validate(record['selection'])
    if set(expected['capabilities'])-set(selected.capabilities):raise HTTPException(409,'Native models changed; review the required capability packages.')
    current=probe_runtime(selected.runtime_id,application)
    check_tools(current, expected)
    if current.get('fingerprint') != record['binding']['fingerprint'] or current['version'] != record['binding']['version']:
        raise HTTPException(409,'Bound installation changed or is unavailable; refresh and bind its current identity.')
    pinned={p['id']:p['sha256'] for group in record['packages'].values() for p in group}
    actual={p['id']:p['sha256'] for group in catalog().values() if isinstance(group,list) for p in group if isinstance(p,dict)}
    current_packages={p['id']:p for group in catalog().values() if isinstance(group,list) for p in group if isinstance(p,dict)}
    if set(pinned)!=set(selected.capabilities+selected.knowledge) or not any(application in p.get('applications',[]) for p in record['packages']['capabilities']):raise HTTPException(409,'Loaded capability selection is incomplete; review the Project environment.')
    if any(actual.get(key)!=value for key,value in pinned.items()):raise HTTPException(409,'A loaded package changed; review its new version before running.')
    if any(current_packages.get(p['id'])!=p for rows in record['packages'].values() for p in rows):raise HTTPException(409,'Pinned package contents changed; review the package before running.')
    return {**current,'identity':current['fingerprint'],'environment':record}

def require_tool_runtime(case, runtime):
    record=stored(case)
    if not record and teaching_profile(case):
        raise HTTPException(409, 'Review and bind the teaching Case environment first.')
    if record:
        selected=bound_runtime(case,record['binding']['application'])
        if version_name(runtime.get('version'))!=selected['version'] or Path(runtime.get('bashrc','')).resolve()!=Path(selected['bashrc']).resolve():
            raise HTTPException(422,'This tool adapter uses a different runtime from the Project binding. Use a matching reviewed adapter.')

def knowledge_context(case):
    record=stored(case)
    if not record:return {'packages':[],'scope':'Reference only; no execution authority.'}
    if retired_fm(case):return {'packages':[],'status':'migration_required','scope':'FM FireFOAM is retired; review an independent stock migration.'}
    current={p['id']:p for p in catalog()['knowledge']}
    if any(current.get(p['id'])!=p for p in record['packages']['knowledge']):
        return {'packages':[],'status':'stale','scope':'Reference package changed; review and bind its current version before using it.'}
    return {'packages':record['packages']['knowledge'],'runtime_version':record['binding']['version'],
            'scope':'Pinned reference indexes, not reviewed Case conclusions or execution permission.'}
