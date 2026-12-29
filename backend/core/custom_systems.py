"""Declarative System plugins and independent, Case-owned exchange instances."""
from __future__ import annotations
import hashlib,json,re,time
from pathlib import Path
from typing import Literal
from urllib.request import Request,urlopen
from uuid import uuid4
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,JsonValue,model_validator
from core import case_access
from core.case_documents import document_path,document_revision,read_bytes,write_bytes
from core.config import PROJECT_ROOT
from core.external_tools import Registration

DOCUMENT='.prepfoam/systems.json'
ID=r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$'
REV=r'^[a-f0-9]{64}$'
CATALOG=json.loads((Path(__file__).with_name('system_catalog.json')).read_text())
BUILTIN_IDS={row['id'] for row in CATALOG['systems']}
DATA_TYPES=('geometry','mesh','case','results','parameters','document','surface_loads')
NATIVE_CAD_FORMATS={'.fcstd','.prt','.sldprt','.sldasm'}
FORMATS={'.step','.stp','.brep','.iges','.igs','.stl','.obj','.ply','.3mf','.vtk','.vtu','.json','.csv','.html','.pdf','.txt','.msh'}|NATIVE_CAD_FORMATS
STUDIO_FORMATS={'.step','.stp','.brep','.iges','.igs','.stl','.obj','.ply','.3mf','.vtk','.vtu'}

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,str_strip_whitespace=True)

class Port(Strict):
    id:str=Field(pattern=ID)
    label:str=Field(min_length=1,max_length=80)
    direction:Literal['in','out']
    data_type:Literal['geometry','mesh','case','results','parameters','document','surface_loads']

class Parameter(Strict):
    name:str=Field(pattern=ID)
    label:str=Field(min_length=1,max_length=100)
    kind:Literal['number','string','boolean']='number'
    unit:str=Field(default='',max_length=40)
    minimum:float|None=None
    maximum:float|None=None
    description:str=Field(default='',max_length=500)
    binding:str=Field(default='',max_length=200)
    @model_validator(mode='after')
    def limits(self):
        if self.minimum is not None and self.maximum is not None and self.minimum>self.maximum:raise ValueError('Parameter minimum exceeds maximum')
        return self

class Manifest(Strict):
    schema_version:Literal[1]=1
    id:str=Field(pattern=ID)
    version:str=Field(pattern=r'^\d+\.\d+\.\d+$')
    name:str=Field(min_length=1,max_length=100)
    description:str=Field(default='',max_length=1200)
    category:Literal['planning','geometry','solvers','reports','tools']='geometry'
    icon:Literal['plan','geometry','mesh','setup','solution','results','report','history','parameters','flow','fire','analysis']='geometry'
    adapter:Literal['file_exchange','parameter_study']='file_exchange'
    software:str=Field(default='',max_length=100)
    min_workbench:str=Field(default='0.11.9',pattern=r'^\d+\.\d+\.\d+$')
    ports:list[Port]=Field(default_factory=list,max_length=12)
    parameters:list[Parameter]=Field(default_factory=list,max_length=40)
    agent_notes:str=Field(default='',max_length=3000)
    license:str=Field(default='',max_length=80)
    @model_validator(mode='after')
    def unique(self):
        if len({p.id for p in self.ports})!=len(self.ports) or len({p.name for p in self.parameters})!=len(self.parameters):raise ValueError('Port IDs and parameter names must be unique')
        if self.adapter=='parameter_study' and self.id!='workbench.parameter-study':raise ValueError('The parameter study adapter is reserved for its builtin System')
        current=json.loads((PROJECT_ROOT/'release.json').read_text())['version']
        if tuple(map(int,self.min_workbench.split('.')))>tuple(map(int,current.split('.'))):raise ValueError('Plugin requires a newer Workbench version')
        return self

class Plugin(Strict):
    manifest:Manifest
    origin:str=Field(default='local manifest',max_length=300)
    commit:str=Field(default='',pattern=r'^(|[a-f0-9]{40})$')

class Instance(Strict):
    id:str=Field(pattern=ID)
    type_id:str=Field(pattern=ID)
    title:str=Field(min_length=1,max_length=100)
    host:Literal['manual','desktop','server']='manual'
    host_label:str=Field(default='',max_length=120)
    values:dict[str,JsonValue]=Field(default_factory=dict,max_length=40)
    design_variables:list[str]=Field(default_factory=list,max_length=40)
    notes:str=Field(default='',max_length=2000)
    archived:bool=False

class Link(Strict):
    source:str=Field(min_length=1,max_length=180)
    target:str=Field(min_length=1,max_length=180)

class SolverBinding(Strict):
    case_path:str=Field(min_length=1,max_length=4096)
    case_id:str=Field(min_length=1,max_length=100)
    application:str=Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,79}$')
    runtime_id:str=Field(min_length=1,max_length=100)
    version:str=Field(pattern=r'^v(?:2206|2306|2406|2506|2606)$')
    operation_id:str=Field(default='',max_length=80)

class Artifact(Strict):
    id:str=Field(pattern=ID)
    instance_id:str=Field(pattern=ID)
    port_id:str=Field(pattern=ID)
    filename:str=Field(min_length=1,max_length=160)
    path:str=Field(min_length=1,max_length=300)
    sha256:str=Field(pattern=REV)
    size:int=Field(ge=0,le=250*1024*1024)
    units:Literal['m','mm','cm','unspecified']='unspecified'
    parameter_basis:str=Field(pattern=REV)
    parameters_confirmed:bool=False
    parameters:dict[str,JsonValue]=Field(default_factory=dict,max_length=40)

def basis(instance):
    value=instance.model_dump(mode='json') if isinstance(instance,Instance) else instance
    return hashlib.sha256(json.dumps({k:value[k] for k in ('type_id','values')},sort_keys=True,separators=(',',':')).encode()).hexdigest()

def port_catalog(plugins,instances):
    ports={p['id']:{**p,'owner':s['id'],'direction':p['kind']} for s in CATALOG['systems'] for p in s['ports']}
    types={p.manifest.id:p.manifest for p in plugins}
    for instance in instances:
        if instance.archived:continue
        for p in types[instance.type_id].ports:ports[f'{instance.id}:{p.id}']={**p.model_dump(),'owner':instance.id}
    return ports

class Project(Strict):
    schema_version:Literal[1]=1
    hidden_systems:list[str]=Field(default_factory=list,max_length=7)
    plugins:list[Plugin]=Field(default_factory=list,max_length=40)
    instances:list[Instance]=Field(default_factory=list,max_length=64)
    links:list[Link]=Field(default_factory=list,max_length=128)
    positions:dict[str,tuple[float,float]]=Field(default_factory=dict,max_length=64+len(BUILTIN_IDS))
    artifacts:list[Artifact]=Field(default_factory=list,max_length=200)
    solver_bindings:dict[str,SolverBinding]=Field(default_factory=dict,max_length=64)
    @model_validator(mode='after')
    def valid_graph(self):
        if len(set(self.hidden_systems))!=len(self.hidden_systems) or set(self.hidden_systems)-BUILTIN_IDS:raise ValueError('Hidden Systems must be distinct builtin System IDs')
        types={p.manifest.id:p.manifest for p in self.plugins};nodes={i.id:i for i in self.instances}
        if len(types)!=len(self.plugins) or set(types)&BUILTIN_IDS or len(nodes)!=len(self.instances) or set(nodes)&BUILTIN_IDS:raise ValueError('System type and instance IDs must be unique')
        if len({a.id for a in self.artifacts})!=len(self.artifacts):raise ValueError('Artifact IDs must be unique')
        for key,binding in self.solver_bindings.items():
            if key not in nodes or nodes[key].type_id!='workbench.solver-plan' or nodes[key].values.get('application')!=binding.application:
                raise ValueError('Solver bindings must match their solver System application')
        for item in self.instances:
            if item.type_id not in types:raise ValueError('Instance references an uninstalled System type')
            parameters={p.name:p for p in types[item.type_id].parameters}
            if set(item.values)-parameters.keys() or set(item.design_variables)-parameters.keys():raise ValueError('Unknown System parameter')
            if any(parameters[n].kind!='number' for n in item.design_variables):raise ValueError('Only numeric parameters can be design variables')
            for name,value in item.values.items():
                p=parameters[name]
                valid=isinstance(value,bool) if p.kind=='boolean' else isinstance(value,str) and len(value)<=1000 if p.kind=='string' else isinstance(value,(int,float)) and not isinstance(value,bool)
                if not valid:raise ValueError(f'Invalid value for {name}')
                if p.kind=='number' and ((p.minimum is not None and value<p.minimum) or (p.maximum is not None and value>p.maximum)):raise ValueError(f'{name} is outside its bounds')
        if set(self.positions)-nodes.keys()-BUILTIN_IDS or any(not 0<=n<=100 for point in self.positions.values() for n in point):raise ValueError('Positions must reference known Systems and stay in [0,100]')
        ports={key:value for key,value in port_catalog(self.plugins,self.instances).items() if value['owner'] not in self.hidden_systems};targets=set();edges={}
        for link in self.links:
            a,b=ports.get(link.source),ports.get(link.target)
            if not a or not b or a['direction']!='out' or b['direction']!='in' or a['data_type']!=b['data_type'] or a['owner']==b['owner'] or link.target in targets:raise ValueError('Connect one compatible output to each input')
            targets.add(link.target);edges.setdefault(a['owner'],[]).append(b['owner'])
        done=set();visiting=set()
        def visit(node):
            if node in visiting:raise ValueError('Project connections cannot contain a cycle')
            if node in done:return
            visiting.add(node)
            for next_node in edges.get(node,[]):visit(next_node)
            visiting.remove(node);done.add(node)
        for node in edges:visit(node)
        for a in self.artifacts:
            if a.instance_id not in nodes:raise ValueError('Artifact references a missing instance')
            if not any(p.id==a.port_id and p.direction=='out' for p in types[nodes[a.instance_id].type_id].ports):raise ValueError('Artifact references an unavailable output port')
            expected=f'.prepfoam/system-artifacts/{a.instance_id}/{a.id}/{a.filename}'
            if a.path!=expected or Path(a.filename).name!=a.filename or any(c in a.filename for c in '/\\:'):raise ValueError('Invalid artifact path')
        if len(json.dumps(self.model_dump(mode='json'),allow_nan=False))>400000:raise ValueError('System project exceeds its bounded size')
        return self

def read_project(case):
    raw=read_bytes(case,DOCUMENT)
    try:document=Project.model_validate_json(raw).model_dump(mode='json') if raw else Project().model_dump(mode='json')
    except ValueError:raise HTTPException(409,'Saved Systems are invalid. Inspect the saved document before replacing it.')
    instances={i['id']:i for i in document['instances']};states={}
    for artifact in document['artifacts']:
        path=document_path(case,artifact['path'])
        states[artifact['id']]='missing' if not path.is_file() or path.stat().st_size!=artifact['size'] else 'stale' if artifact['parameter_basis']!=basis(instances[artifact['instance_id']]) else 'recorded' if artifact['parameters_confirmed'] else 'unverified'
    return {'document':document,'revision':document_revision(raw),'input_revision':case_access.revision(case),'artifact_states':states}

def save_project(case,document,expected,input_revision,preview=False):
    value=Project.model_validate(document).model_dump(mode='json')
    with case_access.case_lock(case):
        case_access.check_revision(case,input_revision)
        before=read_project(case)
        if expected!=before['revision']:raise HTTPException(409,'Systems changed elsewhere. Your local draft is retained; export or compare before reloading.')
        # Registered artifact receipts are server-owned; project edits cannot invent, alter or drop them.
        if value['artifacts']!=before['document']['artifacts']:raise HTTPException(422,'Keep registered artifact receipts unchanged. Removing an instance with files requires archiving it instead.')
        if value['solver_bindings']!=before['document']['solver_bindings']:raise HTTPException(422,'Use the solver Case workflow to change a solver binding; preserve its existing receipt.')
        old_types={p['manifest']['id']:p['manifest'] for p in before['document']['plugins']}
        for plugin in value['plugins']:
            type_id=plugin['manifest']['id']
            if type_id in old_types and plugin['manifest']!=old_types[type_id] and any(i['type_id']==type_id for i in before['document']['instances']):
                from core.turbomachinery import is_builtin_upgrade
                if not is_builtin_upgrade(old_types[type_id],plugin['manifest']):
                    raise HTTPException(409,'This plugin definition is pinned by existing instances. Install a distinct type ID for a changed definition.')
        if preview:return {'status':'validated','document':value,'case_inputs_changed':False}
        write_bytes(case,DOCUMENT,(json.dumps(value,indent=2)+'\n').encode(),expected)
        return {**read_project(case),'case_inputs_changed':False}

def catalog(case):
    from core.turbomachinery import template
    project=read_project(case)
    return {'builtins':CATALOG,'templates':[template()],'project':project,'execution':{'adapter':'file_exchange','automatic_cad_control':False,
        'adapters':['file_exchange','parameter_study'],'scope':'Declarative file exchange and parameter studies. External software must be operated by its installed host/tool. No executable plugin code runs on installation or browsing.'}}

def request_packet(case,instance_id):
    project=read_project(case);doc=Project.model_validate(project['document']);instance=next((i for i in doc.instances if i.id==instance_id),None)
    if not instance:raise HTTPException(404,'System instance not found')
    plugin=next(p for p in doc.plugins if p.manifest.id==instance.type_id)
    packet={'schema_version':1,'instance':instance.model_dump(mode='json'),'plugin':plugin.model_dump(mode='json'),
        'plugin_sha256':hashlib.sha256(json.dumps(plugin.manifest.model_dump(mode='json'),sort_keys=True).encode()).hexdigest(),
        'parameter_basis':basis(instance),'input_revision':project['input_revision'],'document_revision':project['revision'],
        'inputs':[l.model_dump() for l in doc.links if l.target.startswith(instance.id+':')],
        'inbox_directory':str(case/'.prepfoam/system-inbox'/instance.id),
        'scope':'External task instructions, not an executed job. Export a neutral file and register it; Workbench geometry adoption remains explicit.'}
    if instance.type_id in ('workbench.freecad', 'workbench.fluent-meshing') and not instance.archived:
        from core.external_tools import profile_by_id
        profile = profile_by_id(instance.values.get('tool_profile', ''))
        product = 'freecad' if instance.type_id == 'workbench.freecad' else 'fluent'
        packet['external_tool'] = profile if profile and profile['product'] == product else None
        packet['scope'] = ('Use only the registered host and the exact native model. '
                           'Keep the original file and register a separate STEP or legacy Fluent ASCII mesh for review.')
    from core.turbomachinery import TYPE_ID,template,mesh_intent,is_builtin_manifest,Parameters
    if instance.type_id==TYPE_ID and is_builtin_manifest(plugin.manifest.model_dump(mode='json')):
        geometry_parameters=set(Parameters.model_fields)-{'speed_rpm'}
        packet['instance']['design_variables']=[name for name in instance.design_variables if name in geometry_parameters]
        packet['builtin_generator']={'recipe':'radial-impeller-v1','entry':'Project System settings → Generate geometry draft',
            'scope':'Trusted radial concept draft; no reference-CAD equivalence, fluid-domain mesh or native execution. Review saved parameters and mesh plan in the GUI.'}
        packet['mesh_intent']=mesh_intent(instance.values,instance.values.get('speed_rpm'))
    return packet

def resolve_artifact(case,artifact_id):
    project=read_project(case);artifact=next((a for a in project['document']['artifacts'] if a['id']==artifact_id),None)
    if not artifact:raise HTTPException(404,'System artifact not found')
    path=document_path(case,artifact['path'])
    if not path.is_file() or path.stat().st_size!=artifact['size']:raise HTTPException(409,'Registered artifact is missing or changed')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    if digest.hexdigest()!=artifact['sha256']:raise HTTPException(409,'Registered artifact content changed')
    return artifact,path

def receive_file(case,instance_id,port_id,filename,stream,units,confirmed,expected,input_revision):
    if not filename or len(filename)>160 or Path(filename).name!=filename or any(c in filename for c in '/\\:') or Path(filename).suffix.lower() not in FORMATS:raise HTTPException(415,'Use a supported geometry, data or report filename')
    with case_access.case_lock(case):
        case_access.check_revision(case,input_revision);current=read_project(case)
        if current['revision']!=expected:raise HTTPException(409,'Systems changed before upload. Refresh without replacing your local draft.')
        doc=Project.model_validate(current['document']);instance=next((i for i in doc.instances if i.id==instance_id),None)
        if not instance or instance.archived:raise HTTPException(404,'Active System instance not found')
        plugin=next(p for p in doc.plugins if p.manifest.id==instance.type_id)
        port=next((p for p in plugin.manifest.ports if p.id==port_id and p.direction=='out'),None)
        if not port:raise HTTPException(422,'Choose a declared output port')
        if Path(filename).suffix.lower() == '.msh' and (instance.type_id != 'workbench.fluent-meshing' or port.data_type != 'mesh'):
            raise HTTPException(415, 'Register Fluent ASCII mesh files on the Fluent Meshing output.')

        if port.data_type=='geometry' and Path(filename).suffix.lower() not in STUDIO_FORMATS|NATIVE_CAD_FORMATS:raise HTTPException(415,'This output port requires a geometry format')
        artifact_id='asset_'+uuid4().hex[:20];relative=f'.prepfoam/system-artifacts/{instance.id}/{artifact_id}/{filename}'
        target=document_path(case,relative);target.parent.mkdir(parents=True,exist_ok=False);size=0;digest=hashlib.sha256()
        try:
            with target.open('xb') as handle:
                while chunk:=stream.read(1024*1024):
                    size+=len(chunk)
                    if size>250*1024*1024:raise HTTPException(413,'Artifact exceeds 250 MiB')
                    digest.update(chunk);handle.write(chunk)
            if size==0:raise HTTPException(422,'The exported file is empty')
            record=Artifact(id=artifact_id,instance_id=instance.id,port_id=port_id,filename=filename,path=relative,sha256=digest.hexdigest(),size=size,
                units=units,parameter_basis=basis(instance),parameters_confirmed=confirmed,parameters=instance.values)
            doc.artifacts.append(record);doc=Project.model_validate(doc.model_dump())
            write_bytes(case,DOCUMENT,(json.dumps(doc.model_dump(mode='json'),indent=2)+'\n').encode(),expected)
        except Exception:target.unlink(missing_ok=True);raise
        return {**read_project(case),'artifact':record.model_dump(mode='json'),'case_inputs_changed':False}

def fetch_git_manifest(repository,commit):
    # A pinned public manifest is data; never clone a working tree or run installation hooks.
    match=re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?',repository)
    if not match or not re.fullmatch(r'[a-f0-9]{40}',commit):raise HTTPException(422,'Use a public GitHub repository and a full 40-character commit SHA')
    url=f'https://raw.githubusercontent.com/{match[1]}/{match[2]}/{commit}/system.json'
    try:
        with urlopen(Request(url,headers={'User-Agent':'OpenFOAM-Workbench-System-Installer'}),timeout=15) as response:
            if response.geturl()!=url:raise ValueError('Unexpected manifest redirect')
            raw=response.read(64001)
        if len(raw)>64000:raise ValueError('Manifest exceeds 64 KB')
        manifest=Manifest.model_validate_json(raw)
    except Exception as error:raise HTTPException(422,'Cannot read a compatible system.json at that pinned commit: '+str(error)[:220])
    return Plugin(manifest=manifest,origin=repository,commit=commit)

class Command(Strict):
    mode:Literal['catalog','save','request','record','tool_catalog','register_tool']='catalog'
    instance_id:str=Field(default='',max_length=80)
    document_revision:str=Field(default='',max_length=64)
    document:Project|None=None
    tool_registration: Registration | None = None
    registry_revision: str = Field(default='', max_length=64)
    filename:str=Field(default='',max_length=160)
    port_id:str=Field(default='',max_length=80)
    units:Literal['m','mm','cm','unspecified']='unspecified'
    parameters_confirmed:bool=False
    @model_validator(mode='after')
    def required(self):
        if self.mode == 'register_tool' and (not self.tool_registration or not re.fullmatch(REV, self.registry_revision)):
            raise ValueError('Tool registration requires a profile and the observed registry revision')
        if self.mode=='save' and (self.document is None or not re.fullmatch(REV,self.document_revision)):raise ValueError('Save requires complete System definitions and their document revision')
        if self.mode=='request' and not re.fullmatch(ID,self.instance_id):raise ValueError('Select a System instance')
        if self.mode=='record' and (not re.fullmatch(ID,self.instance_id) or not re.fullmatch(ID,self.port_id) or not re.fullmatch(REV,self.document_revision) or not self.filename or Path(self.filename).name!=self.filename or any(c in self.filename for c in '/\\:')):raise ValueError('Record requires an instance, output port, inbox filename and document revision')
        return self

def operate(identity,operation):
    from core import plugin_workspace as store
    case=store.resolve_case(operation['case_id']);command=Command.model_validate(operation['action']['command']);key=identity+':'+operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            previous=store.get(connection,'operation',key)
            if store.get(connection,'creation',key):store.fail(409,'request_id_conflict','Request ID belongs to Case creation')
        if previous:
            if previous['request']!=operation:store.fail(409,'request_id_conflict','Use a new request ID for different System content')
            return previous
        case_access.check_revision(case,operation['expected_revision'])
        if command.mode in ('catalog','request'):return {'status':'read','systems':catalog(case) if command.mode=='catalog' else request_packet(case,command.instance_id),'case_inputs_changed':False}
        if command.mode == 'tool_catalog':
            from core.external_tools import inventory
            return {'status': 'read', 'external_tools': inventory(), 'case_inputs_changed': False}
        if command.mode == 'register_tool':
            from core.external_tools import register
            if not operation.get('preview') and not operation.get('confirm'):
                raise HTTPException(422, 'Confirm the proposed external tool profile before registering.')
            result = register(command.tool_registration, command.registry_revision, preview=operation.get('preview', False))
        elif command.mode=='record':
            if command.document_revision!=read_project(case)['revision']:raise HTTPException(409,'System definitions changed before file registration')
            packet=request_packet(case,command.instance_id)
            port=next((p for p in packet['plugin']['manifest']['ports'] if p['id']==command.port_id and p['direction']=='out'),None)
            if not port:raise HTTPException(422,'Select a declared output port')
            source=document_path(case,f'.prepfoam/system-inbox/{command.instance_id}/{command.filename}')
            if not source.is_file():raise HTTPException(404,'Place the exported file in this instance\'s Case inbox first')
            if source.suffix.lower() not in FORMATS or not 0<source.stat().st_size<=250*1024*1024:raise HTTPException(422,'Use a supported non-empty exchange file within 250 MiB')
            if source.suffix.lower() == '.msh' and (packet['instance']['type_id'] != 'workbench.fluent-meshing' or port['data_type'] != 'mesh'):
                raise HTTPException(415, 'Register Fluent ASCII mesh files on the Fluent Meshing output.')
            if port['data_type']=='geometry' and source.suffix.lower() not in STUDIO_FORMATS|NATIVE_CAD_FORMATS:raise HTTPException(415,'This output port requires a geometry format')
            if operation.get('preview'):
                result={'status':'validated','filename':command.filename,'size':source.stat().st_size,'scope':'Preview only; no file registered'}
            else:
                with source.open('rb') as stream:result=receive_file(case,command.instance_id,command.port_id,command.filename,stream,command.units,command.parameters_confirmed,command.document_revision,operation['expected_revision'])
        else:result=save_project(case,command.document,command.document_revision,operation['expected_revision'],operation.get('preview',False))
        receipt={'operation_id':str(uuid4()),'identity_id':identity,'at':time.time(),'request':operation,'case_id':operation['case_id'],
            'revision':operation['expected_revision'],'case_inputs_changed':False,'status':'validated' if operation.get('preview') else 'systems_saved','result':result}
        if not operation.get('preview'):
            with store.db() as connection:store.put(connection,'operation',key,receipt)
        return receipt
