"""Case-scoped declarative System installation, graph and file exchange."""
from pathlib import Path
from fastapi import APIRouter,File,Form,HTTPException,UploadFile
from fastapi.responses import FileResponse
from pydantic import Field
from typing import Literal
from core import custom_systems as systems
from core.case_paths import validate_case_path
from core import case_access, external_tools, fluent_mesh_exchange

router=APIRouter(prefix='/systems',tags=['systems'])

@router.get('/solver-options')
def solver_options(case_path:str,instance_id:str,runtime_id:str=''):
    from core import solver_systems
    return solver_systems.options(validate_case_path(case_path),instance_id,runtime_id)

@router.get('/solver-state')
def solver_state(case_path:str):
    from core import solver_systems
    return {**solver_systems.states(validate_case_path(case_path)),'requested_case_path':case_path}

@router.get('/solver-cases')
def solver_cases(case_path:str,application:str):
    from core import solver_systems
    return solver_systems.matching_cases(validate_case_path(case_path),application)

class SolverPreview(systems.Strict):
    case_path:str
    instance_id:str=Field(pattern=systems.ID)
    expected_revision:str=Field(pattern=systems.REV)
    input_revision:str=Field(pattern=systems.REV)
    request_id:str=Field(pattern=r'^[a-f0-9-]{36}$')
    application:str=Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,79}$')
    runtime_id:str=Field(min_length=1,max_length=100)
    name:str=Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
    time_mode:Literal['time','iteration']
    end_time:float=Field(gt=0,le=1e9,strict=True)
    delta_t:float=Field(gt=0,le=1e9,strict=True)
    write_interval:float=Field(gt=0,le=1e9,strict=True)
    accept_prerelease:bool=Field(default=False,strict=True)
    position:tuple[float,float]=(50.,10.)

@router.post('/solver-preview')
def solver_preview(request:SolverPreview):
    from core import solver_systems
    if any(not 0<=value<=100 for value in request.position):raise HTTPException(422,'Position must stay in [0,100]')
    return solver_systems.preview(validate_case_path(request.case_path),request.model_dump(mode='json'))

class SolverApply(systems.Strict):
    case_path:str
    request_id:str=Field(pattern=r'^[a-f0-9-]{36}$')
    preview_hash:str=Field(pattern=systems.REV)
    confirm:bool=Field(strict=True)

@router.post('/solver-apply')
def solver_apply(request:SolverApply):
    from core import solver_systems
    return solver_systems.apply(validate_case_path(request.case_path),request.request_id,request.preview_hash,request.confirm)

@router.get('/solver-operation')
def solver_operation(case_path:str,request_id:str):
    from core import solver_systems
    return solver_systems.operation(validate_case_path(case_path),request_id)

class SolverLink(systems.Strict):
    case_path:str
    instance_id:str=Field(pattern=systems.ID)
    expected_revision:str=Field(pattern=systems.REV)
    input_revision:str=Field(pattern=systems.REV)
    target_case_path:str
    target_revision:str=Field(pattern=systems.REV)
    application:str=Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,79}$')
    runtime_id:str=Field(min_length=1,max_length=100)
    position:tuple[float,float]=(50.,10.)

@router.post('/solver-link')
def solver_link(request:SolverLink):
    from core import solver_systems
    if any(not 0<=value<=100 for value in request.position):raise HTTPException(422,'Position must stay in [0,100]')
    return solver_systems.link(validate_case_path(request.case_path),request.model_dump(mode='json'))

@router.get('/solver-review')
def solver_review_state(case_path:str):
    from core import solver_systems
    from core.case_check import build_case_check
    case=validate_case_path(case_path)
    with case_access.case_lock(case):
        review=solver_systems.review_status(case)
        if not review:return {'review':None}
        audit=build_case_check(case,include_solver_change=False)
        case_access.check_revision(case,review['input_revision'])
        return {'review':review,'audit':audit}

class SolverReview(systems.Strict):
    case_path:str
    input_revision:str=Field(pattern=systems.REV)
    marker_revision:str=Field(pattern=systems.REV)
    confirm:bool=Field(strict=True)

@router.post('/solver-review')
def solver_review(request:SolverReview):
    from core import solver_systems
    return solver_systems.review(validate_case_path(request.case_path),request.input_revision,request.marker_revision,request.confirm)

@router.get('/templates')
def templates():
    from core.turbomachinery import template
    return {'templates':[template()]}

class Generate(systems.Strict):
    case_path:str
    instance_id:str=Field(pattern=systems.ID)
    expected_revision:str=Field(pattern=systems.REV)
    input_revision:str=Field(pattern=systems.REV)
    preview:bool=Field(default=True, strict=True)

@router.post('/generate')
def generate(request:Generate):
    from core import turbomachinery
    from core.geometry_studio import GeometrySession,active,open_session,write_json
    case=validate_case_path(request.case_path)
    with case_access.case_lock(case):
        instance=turbomachinery.saved_instance(case,request.instance_id,request.expected_revision,request.input_revision)
        try: packet=turbomachinery.recipe(instance['values'],require_complete=True)
        except ValueError as error:raise HTTPException(422,str(error)) from error
        if request.preview:return packet
        opened=open_session(case,case.name,'build123d',active(case)['revision'],blank=True)
        studio=GeometrySession(case,opened['session_id'])
        result=studio.apply_source(packet['source_code'],packet['source_parameters'],.0002)
        write_json(studio.directory/'system-recipe.json',{'instance_id':instance['id'],'document_revision':request.expected_revision,
                   'input_revision':request.input_revision,**packet})
        return {'session_id':result['session_id'],'version':result['version'],'parameter_basis':packet['parameter_basis'],
                'scope':packet['scope'],'native_inputs_changed':False,'mesh_started':False,'solver_started':False}

class Save(systems.Strict):
    case_path:str
    document:systems.Project
    expected_revision:str=Field(pattern=systems.REV)
    input_revision:str=Field(pattern=systems.REV)
    preview:bool=False

@router.get('/project')
def project(case_path:str):
    from core import surface_loads

    case = validate_case_path(case_path)
    payload = systems.catalog(case)
    try:
        report = surface_loads.receipt(case, payload["project"]["document"])
    except HTTPException:
        report = None
    if report is not None:
        payload["surface_loads"] = surface_loads.summary(case, report)
    return payload


@router.get('/surface-loads')
def surface_load_evidence(case_path: str, source: str, target: str):
    from core import surface_loads

    case = validate_case_path(case_path)
    report = surface_loads.receipt(case, systems.read_project(case)["document"])
    if report is None or (source, target) != (report.source.port, report.target.port):
        raise HTTPException(404, "No recorded surface loads for this connection.")
    return surface_loads.details(case, report)

@router.put('/project')
def save(request:Save):return systems.save_project(validate_case_path(request.case_path),request.document,request.expected_revision,request.input_revision,request.preview)

class Git(systems.Strict):
    repository:str=Field(max_length=300)
    commit:str=Field(pattern=r'^[a-f0-9]{40}$')

@router.post('/manifest-from-git')
def git_manifest(request:Git):return systems.fetch_git_manifest(request.repository,request.commit).model_dump(mode='json')

@router.get('/request')
def exchange_request(case_path:str,instance_id:str):return systems.request_packet(validate_case_path(case_path),instance_id)

@router.post('/artifacts')
def upload(case_path:str=Form(...),instance_id:str=Form(...),port_id:str=Form(...),expected_revision:str=Form(...),input_revision:str=Form(...),
           units:str=Form('unspecified'),parameters_confirmed:bool=Form(False),file:UploadFile=File(...)):
    if units not in ('m','mm','cm','unspecified'):raise HTTPException(422,'Choose declared source units')
    return systems.receive_file(validate_case_path(case_path),instance_id,port_id,file.filename,file.file,units,parameters_confirmed,expected_revision,input_revision)

@router.get('/artifact')
def artifact(case_path:str,artifact_id:str):
    record,path=systems.resolve_artifact(validate_case_path(case_path),artifact_id)
    return FileResponse(path,filename=record['filename'],media_type='application/octet-stream',headers={'X-Content-Type-Options':'nosniff'})

class Studio(systems.Strict):
    case_path:str
    artifact_id:str=Field(pattern=systems.ID)
    input_revision:str=Field(pattern=systems.REV)

@router.post('/studio')
def open_geometry_draft(request:Studio):
    from api.geometry_studio import import_geometry
    from core.geometry_studio import active,open_session
    case=validate_case_path(request.case_path)
    with case_access.case_lock(case):
        case_access.check_revision(case,request.input_revision)
        record,path=systems.resolve_artifact(case,request.artifact_id)
        if path.suffix.lower() not in systems.STUDIO_FORMATS:raise HTTPException(415,'Export STEP or another supported neutral geometry format before opening a Studio draft')
        if record['units']=='unspecified':raise HTTPException(422,'Declare source units when registering the geometry file')
        opened=open_session(case,case.name,'build123d',active(case)['revision'])
        with path.open('rb') as stream:
            result=import_geometry(case_path=str(case),session_id=opened['session_id'],version=opened['version'],mode='replace',source_units=record['units'],file=UploadFile(file=stream,filename=record['filename']))
        return {'session_id':result['session_id'],'version':result['version'],'scope':'Imported geometry draft only. Original CAD and active Workbench geometry are unchanged; inspect before Commit and Apply.'}


@router.get('/studies')
def parameter_study_catalog(case_path:str):
    from core import parameter_studies
    return parameter_studies.catalog(validate_case_path(case_path))

@router.get('/study')
def parameter_study(case_path:str,instance_id:str):
    from core import parameter_studies
    return {**parameter_studies.observe(validate_case_path(case_path),instance_id),'requested_case_path':case_path}

@router.get('/study-cases')
def parameter_study_cases(case_path:str,instance_id:str):
    from core import parameter_studies,case_paths
    owner=validate_case_path(case_path);parameter_studies.read(owner,instance_id)
    rows=[]
    for path in sorted(case_paths.DEFAULT_CASES_ROOT.iterdir())[:500]:
        if path.is_symlink() or path.name.startswith('.') or not path.is_dir():continue
        try:
            target=validate_case_path(str(path))
            rows.append({'case_path':str(target),'name':target.name,'revision':case_access.revision(target)})
        except HTTPException:continue
    return {'cases':rows}

from core.parameter_studies import Command as StudyCommand

class StudyRequest(systems.Strict):
    case_path:str
    input_revision:str=Field(pattern=systems.REV)
    request_id:str=Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    command:StudyCommand
    preview:bool=False

@router.post('/study')
def parameter_study_write(request:StudyRequest):
    from core import plugin_workspace as store
    case=validate_case_path(request.case_path)
    binding=store.bind_case(case)
    return store.execute('workbench-ui',{'case_id':binding['case_id'],'expected_revision':request.input_revision,
        'request_id':request.request_id,'action':{'kind':'parameter_study','command':request.command.model_dump(mode='json')},
        'preview':request.preview,'confirm':False})


@router.get('/study-state')
def parameter_study_states(case_path:str):
    from core import parameter_studies
    case=validate_case_path(case_path);records={}
    for row in parameter_studies.catalog(case)['studies']:
        try:
            observed=parameter_studies.observe(case,row['instance_id'],include_metrics=False)
            records[row['instance_id']]={'summary':observed['summary'],'name':observed['definition']['name'],'revision':observed['document_revision'],'baseline_current':observed['baseline_current']}
        except HTTPException as error:records[row['instance_id']]={'error':str(error.detail)}
    return {'requested_case_path':case_path,'studies':records}


@router.get('/study-operation')
def parameter_study_operation(case_path:str,request_id:str):
    from core import plugin_workspace as store
    case=validate_case_path(case_path);binding=store.bind_case(case)
    with store.db() as connection:receipt=store.get(connection,'operation','workbench-ui:'+request_id)
    if not receipt or receipt.get('case_id')!=binding['case_id'] or receipt.get('request',{}).get('action',{}).get('kind')!='parameter_study':
        raise HTTPException(404,'No completed study receipt for this original request; inspect saved state before retrying')
    return receipt


@router.get('/external-tools')
def external_tool_profiles():
    return external_tools.inventory()


@router.post('/external-tools')
def register_external_tool(request: external_tools.RegisterRequest):
    registration = external_tools.Registration.model_validate(request.model_dump(exclude={'expected_revision'}))
    return external_tools.register(registration, request.expected_revision)


class FluentMeshRequest(systems.Strict):
    case_path: str
    artifact_id: str = Field(pattern=systems.ID)
    expected_revision: str = Field(pattern=systems.REV)
    input_revision: str = Field(pattern=systems.REV)
    runtime_id: str = Field(min_length=1, max_length=100)
    preview_hash: str = Field(default='', pattern=r'^(|[a-f0-9]{64})$')


@router.get('/fluent-mesh-runtimes')
def fluent_mesh_runtimes():
    return {'runtimes': fluent_mesh_exchange.choices()}


@router.get('/fluent-mesh-review')
def recorded_fluent_review(case_path: str, artifact_id: str):
    return {'receipt': fluent_mesh_exchange.recorded_review(validate_case_path(case_path), artifact_id)}


@router.post('/fluent-mesh')
def review_fluent_mesh(request: FluentMeshRequest):
    case = validate_case_path(request.case_path, require_openfoam_case=True)
    return fluent_mesh_exchange.review(case, request.artifact_id, request.expected_revision,
                                       request.input_revision, request.runtime_id, request.preview_hash)
