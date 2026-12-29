"""Observed native results and Case-owned post-processing definitions; no execution."""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from core import case_access, jobs
from core import engineering_metrics as metrics
from core.case_documents import document_path, document_revision, read_bytes, write_bytes
from openfoam_dict import dictionary_evidence

DOCUMENT = '.prepfoam/post-processing.json'
LOCATION_REVIEW = '.prepfoam/sampling-location-review.json'
METRIC_REVIEW = '.prepfoam/metric-review.json'
REVISION_PATTERN = r'^[a-f0-9]{64}$'
NUMBER = re.compile(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?\Z')
SCOPE = 'Observed output and saved post-processing intent. No solver, sampling, conversion or validation is started.'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)


class Location(Strict):
    id: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
    name: str = Field(min_length=1, max_length=160)
    kind: Literal['patch', 'point', 'plane']
    source_id: str = Field(default='case', max_length=80)
    region: str = Field(default='', max_length=128)
    patches: list[str] = Field(default_factory=list, max_length=64)
    origin: tuple[float, float, float] = (0, 0, 0)
    normal: tuple[float, float, float] = (1, 0, 0)
    mesh_basis: str = Field(default='', max_length=64)

    @model_validator(mode='after')
    def spatial_shape(self):
        if any(not p.strip() or len(p)>160 or any(c in p for c in '\n\r/\\;{}') for p in self.patches):
            raise ValueError('Use literal native patch names')
        if self.kind=='patch' and not self.patches:raise ValueError('Select at least one native patch')
        if self.kind=='plane' and sum(n*n for n in self.normal)<1e-24:raise ValueError('Plane normal cannot be zero')
        return self


class Quantity(Strict):
    expression: metrics.Expression | None = None
    residual: metrics.Residual | None = None
    id: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
    name: str = Field(min_length=1, max_length=160)
    location_id: str = Field(default='', max_length=64)
    field: str = Field(default='', max_length=128)
    operation: str = Field(default='', max_length=128)
    unit: str = Field(default='', max_length=80)
    table_id: str = Field(default='', max_length=64)
    series: str = Field(default='', max_length=512)
    native_object: str = Field(default='', max_length=160)
    notes: str = Field(default='', max_length=2000)


class SceneCamera(Strict):
    position: tuple[float,float,float]
    focalPoint: tuple[float,float,float]
    viewUp: tuple[float,float,float]
    parallelProjection: bool = False
    parallelScale: float = Field(default=1,gt=0)
    viewAngle: float = Field(default=30,gt=0,lt=180)

    @model_validator(mode='after')
    def valid_axes(self):
        direction=[a-b for a,b in zip(self.position,self.focalPoint)]
        if sum(v*v for v in direction)<1e-20 or sum(v*v for v in self.viewUp)<1e-20:
            raise ValueError('Camera direction and up vector must be non-zero')
        return self


class SceneView(Strict):
    mode: Literal['geometry','mesh','results']
    camera: SceneCamera | None = None
    settings: dict[str,JsonValue] = Field(default_factory=dict,max_length=40)
    input_revision: str = Field(default='',pattern=r'^(|[a-f0-9]{64})$')

    @model_validator(mode='after')
    def bounded_settings(self):
        if len(json.dumps(self.settings,allow_nan=False))>24000:
            raise ValueError('Scene settings exceed the bounded view definition')
        return self


class Scene(Strict):
    id: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
    name: str = Field(min_length=1, max_length=160)
    location_id: str = Field(default='', max_length=64)
    quantity_id: str = Field(default='', max_length=64)
    field: str = Field(default='', max_length=128)
    notes: str = Field(default='', max_length=2000)
    view: SceneView | None = None


class Plan(Strict):
    criteria: list[metrics.Criterion] = Field(default_factory=list, max_length=100)
    schema_version: Literal[1] = 1
    locations: list[Location] = Field(default_factory=list, max_length=100)
    quantities: list[Quantity] = Field(default_factory=list, max_length=100)
    scenes: list[Scene] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def references(self):
        for rows in (self.locations,self.quantities,self.scenes,self.criteria):
            if len({r.id for r in rows})!=len(rows):raise ValueError('Names may differ; object IDs must be unique')
        locations={r.id for r in self.locations};quantities={r.id for r in self.quantities}
        if any(r.location_id and r.location_id not in locations for r in [*self.quantities,*self.scenes]):
            raise ValueError('A referenced sampling location is missing')
        if any(r.quantity_id and r.quantity_id not in quantities for r in self.scenes):
            raise ValueError('A referenced engineering quantity is missing')
        metrics.validate_definitions(self)
        return self


class ReviewLocation(Location):
    kind: Literal['point', 'plane']
    source_id: str = Field(min_length=1, max_length=80)
    region: str = Field(max_length=128, pattern=r'^[^/\\\x00-\x1f\x7f]*$')
    origin: tuple[float, float, float]
    mesh_basis: str = Field(pattern=r'^(|[a-f0-9]{24})$')

    @model_validator(mode='after')
    def explicit_geometry(self):
        if self.region in ('.', '..') or self.patches:
            raise ValueError('Choose a native region and use coordinates for a point or plane')
        if self.kind == 'plane' and 'normal' not in self.model_fields_set:
            raise ValueError('Provide the plane normal explicitly')
        return self


class LocationReview(Strict):
    input_revision: str = Field(pattern=REVISION_PATTERN)
    document_revision: str = Field(pattern=REVISION_PATTERN)
    location: ReviewLocation


class MetricProposal(Strict):
    draft_id: str = Field(pattern=r'^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$')
    item: Quantity | metrics.Criterion


class Command(Strict):
    mode: Literal['catalog', 'table', 'section', 'save', 'stage-location-review', 'stage-metric-review'] = 'catalog'
    metric: MetricProposal | None = None
    location_id: str | None = Field(default=None, pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
    source_id: str = Field(default='case',max_length=80)
    table_id: str = Field(default='',max_length=64)
    document_revision: str = Field(default='',max_length=64)
    document: Plan | None = None
    location: ReviewLocation | None = None
    review_revision: str | None = Field(default=None, pattern=r'^(|[a-f0-9]{64})$')

    @model_validator(mode='after')
    def required_arguments(self):
        if self.mode == 'section':
            if not self.location_id or not re.fullmatch(REVISION_PATTERN, self.document_revision) or self.document is not None:
                raise ValueError('Read a saved plane by location ID and exact document revision')
        elif self.location_id is not None:
            raise ValueError('location_id is only valid for a section read')
        if self.mode=='save' and (self.document is None or not re.fullmatch(r'[a-f0-9]{64}',self.document_revision)):
            raise ValueError('Save requires complete definitions and their exact document revision')
        if self.mode=='table' and not self.table_id:raise ValueError('Select an observed table ID')
        if self.mode == 'stage-metric-review':
            if not self.metric or self.document is not None or self.location is not None or self.review_revision is None or not re.fullmatch(REVISION_PATTERN, self.document_revision):
                raise ValueError('Provide one metric proposal and exact definition and review revisions')
        elif self.metric is not None:
            raise ValueError('A metric proposal requires stage-metric-review')
        elif self.mode == 'stage-location-review':
            if self.location is None or self.document is not None or self.review_revision is None or not re.fullmatch(REVISION_PATTERN, self.document_revision):
                raise ValueError('Stage requires an exact location, definition revision and review revision')
        elif self.location is not None or (self.mode != 'save' and self.review_revision is not None):
            raise ValueError('Location review parameters require staging or saving the review')
        return self


def identifier(path):return hashlib.sha256(str(path).encode()).hexdigest()[:24]


def read_plan(case):
    raw=read_bytes(case,DOCUMENT)
    try:document=Plan.model_validate_json(raw).model_dump(mode='json') if raw else Plan().model_dump(mode='json')
    except ValueError:raise HTTPException(409,'Post-processing definitions are invalid. Inspect the saved file before replacing it.')
    return {'document':document,'revision':document_revision(raw),'input_revision':case_access.revision(case)}


def save_plan(case,document,expected,input_revision,preview=False,*,review_revision=None,confirm=False):
    value=Plan.model_validate(document).model_dump(mode='json')
    with case_access.case_lock(case):
        case_access.check_revision(case,input_revision)
        plan = read_plan(case)
        if plan['revision']!=expected:raise HTTPException(409,'Definitions changed elsewhere. Local edits are retained; compare before reloading.')
        check_reviewed_save(case, plan, value, review_revision, preview, confirm)
        if preview:
            observations = evaluate_definitions(case, value)
            return {'status':'validated','document':value,'native_files_changed':False, 'observations': observations}
        observations = evaluate_definitions(case, value)
        write_bytes(case,DOCUMENT,(json.dumps(value,indent=2)+'\n').encode(),expected)
        return {**read_plan(case),'observations':observations,'native_files_changed':False,'scope':'Saved intent only. Native function objects still require explicit reviewed preparation.'}


def save_scene(case,scene,remove_id,expected,input_revision):
    with case_access.case_lock(case):
        current=read_plan(case)
        if current['revision']!=expected:
            raise HTTPException(409,'Saved definitions changed. Your scene draft is retained; refresh before replacing anything.')
        document=current['document']
        identity=scene.id if scene else remove_id
        rows=document['scenes']
        index=next((i for i,row in enumerate(rows) if row['id']==identity),None)
        if scene:
            if index is None:rows.append(scene.model_dump(mode='json'))
            else:rows[index]=scene.model_dump(mode='json')
        elif index is not None:rows.pop(index)
        return save_plan(case,document,expected,input_revision)


def children(case,relative='',limit=512):
    path=case if not relative else document_path(case,relative)
    if not path.is_dir():return [],False
    rows=[]
    for item in path.iterdir():
        if item.is_symlink():continue
        rows.append(item)
        if len(rows)>limit:return sorted(rows[:limit]),True
    return sorted(rows),False


def prefix(case,path,size=32768):
    target=document_path(case,path)
    if not target.is_file():return ''
    try:
        opener=gzip.open if target.suffix=='.gz' else open
        with opener(target,'rb') as stream:return stream.read(size).decode('utf-8',errors='replace')
    except (OSError,EOFError):return ''


def mesh_basis(root,region):
    signature=[]
    folder='constant/'+(region+'/' if region else '')+'polyMesh'
    for name in ('boundary','points','faces','owner','neighbour'):
        path=document_path(root,folder+'/'+name)
        if path.is_file():
            s=path.stat();signature.append([name,s.st_size,s.st_mtime_ns])
    return identifier(json.dumps(signature)) if signature else ''


def functions_lines(text):
    depth = 0
    start = None
    waiting = False
    pattern = r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|[{}]|\bfunctions\b'
    for match in re.finditer(pattern, text, re.S):
        token = match[0]
        if token.startswith(('/*', '//', '"')):
            continue
        if token == 'functions' and depth == 0:
            waiting = True
        elif token == '{':
            if waiting and depth == 0:
                start = text.count('\n', 0, match.start()) + 1
            depth += 1
            waiting = False
        elif token == '}':
            depth -= 1
            if start is not None and depth == 0:
                return start, text.count('\n', 0, match.end()) + 1
    return None


def observed_functions(root):
    objects=[];unresolved=[];seen=set()
    def visit(relative,inside=False,depth=0):
        if relative in seen or depth>3 or len(seen)>=32:return
        seen.add(relative);text=prefix(root,relative,128000)
        if not text:return
        data=dictionary_evidence(text)
        rows=data['entries'];base=[] if inside else ['functions']
        for block in data['blocks']:
            path=block['path']
            if len(path)!=len(base)+1 or path[:len(base)]!=base:continue
            entries={r['path'][-1]:r['value'] for r in rows if r['path'][:-1]==path and r['literal']}
            if 'type' not in entries:continue
            objects.append({'id':identifier(relative+':'+path[-1]),'name':path[-1],'type':entries['type'],
                            'region':entries.get('region',''),'operation':entries.get('operation',''),
                            'fields':entries.get('fields',entries.get('field','')),'source':relative,
                            'enabled':entries.get('enabled','true') not in ('false','no','off','0')})
        for issue in data['unresolved']:
            expression=issue.get('expression','')
            include=re.fullmatch(r'#include\s+"([^"$]+)"\s*',expression)
            # Literal local includes are observations, never executable dictionary expansion.
            line = issue.get('line', 0)
            span = functions_lines(text)
            in_functions = span and span[0] <= line <= span[1]
            if include and (inside or in_functions):
                target=(Path(relative).parent/include[1]).as_posix()
                if '..' not in Path(target).parts and not Path(target).is_absolute():
                    if document_path(root,target).is_file():visit(target,True,depth+1);continue
            unresolved.append({'file':relative,'expression':expression,'code':issue['code']})
    visit('system/controlDict')
    return objects[:128],unresolved[:32]


def source_roots(case, *, records=None):
    rows=[{'id':'case','label':'Saved Case','relative':'','current':None,'status':'saved','provenance':'Input-to-output provenance unverified'}]
    case_path = str(case.resolve())
    owned=[j for j in (jobs.all_jobs() if records is None else records) if j.case_path==case_path and j.extra.get('kind') in ('cht-verification','native-startup','channel-study-import','channel-verification')]
    revision=case_access.revision(case)
    for job in sorted(owned,key=lambda j:j.started_at,reverse=True)[:12]:
        native = job.extra.get('kind') != 'cht-verification'
        label = {'channel-verification': 'Channel verification · ', 'channel-study-import': 'Channel study · ', 'native-startup': 'Native startup · ', 'cht-verification': 'CHT run · '}[job.extra['kind']]
        relative=f'.prepfoam/results/{"native" if native else "cht"}/{job.id}'
        if job.extra['kind'] == 'channel-study-import':
            relative = ''
        if not relative or document_path(case,relative).is_dir():
            rows.append({'id':('native:' if native else 'cht:')+job.id,'label':label+job.id,'relative':relative,
                         'current':job.extra.get('input_revision')==revision,'status':job.status,
                         'input_revision':job.extra.get('input_revision')})
    return rows


def convergence_summary(root, regions, logs, application):
    """Bounded literal controls and the first linear solve per field at the last observed log step."""
    from core.case_inspection import bounded_read
    from core.solver_log import parse_residuals

    files, controls, samples = [], [], []
    for region in ['', *sorted(regions - {''})[:16]]:
        path = f'system/{region}/fvSolution' if region else 'system/fvSolution'
        try:
            text = prefix(root, path, 128000)
        except HTTPException:
            continue
        if not text:
            continue
        files.append(path)
        for entry in dictionary_evidence(text)['entries']:
            keys = entry['path']
            if not entry['literal'] or len(keys) < 3 or not NUMBER.fullmatch(entry['value']):
                continue
            if 'residualControl' in keys[:-1]:
                kind = 'residualControl'
            elif keys[0] == 'solvers' and keys[-1] in ('tolerance', 'relTol'):
                kind = 'linear'
            else:
                continue
            controls.append({'source': path, 'kind': kind, 'path': keys, 'value': entry['value']})
            if len(controls) >= 128:
                break
        if len(controls) >= 128:
            break

    ordered = sorted(logs, key=lambda path: path != 'log.' + application)
    for path in ordered[:8]:
        try:
            tail = bounded_read(root, path, 64000, tail=True).decode('utf-8', errors='replace')
            steps = parse_residuals(tail)
        except (OSError, ValueError, OverflowError):
            continue
        last = next((s for s in reversed(steps) if s['residuals'] and math.isfinite(s['time'])), None)
        if last:
            residuals = {name: pair for name, pair in list(last['residuals'].items())[:32]
                         if math.isfinite(pair['initial']) and math.isfinite(pair['final'])}
            if residuals:
                samples.append({'source': path, 'time': last['time'], 'residuals': residuals})
    return {'files': files, 'controls': controls, 'samples': samples}


def inspect_source(case,row):
    root=case if not row['relative'] else document_path(case,row['relative'])
    top,truncated=children(root)
    time_dirs=sorted([p for p in top if p.is_dir() and NUMBER.fullmatch(p.name) and math.isfinite(float(p.name))],key=lambda p:float(p.name))
    times=[p.name for p in time_dirs];fields=[];regions=set();patches=[]
    field_times=list(dict.fromkeys(times[:1]+times[-8:]))
    for time in field_times:
        entries,limited=children(root,time,128);truncated|=limited
        folders=[('',root/time)]+[(p.name,p) for p in entries if p.is_dir() and p.name!='uniform']
        for region,folder in folders[:32]:
            candidates,limited=children(root,folder.relative_to(root).as_posix(),128);truncated|=limited
            for file in candidates:
                if not file.is_file():continue
                relative=file.relative_to(root).as_posix();text=prefix(root,relative,8192)
                header=re.search(r'\bFoamFile\s*\{([^{}]*)\}',text)
                if not header:continue
                cls=re.search(r'\bclass\s+([^;\s]+)',header[1])
                if not cls or not cls[1].endswith('Field'):continue
                dimension=re.search(r'\bdimensions\s+(\[[^\]]+\])',text)
                fields.append({'name':file.name.removesuffix('.gz'),'region':region,'time':time,'class':cls[1],
                               'dimensions':dimension[1] if dimension else '', 'path':relative,'initial':float(time)==0})
                regions.add(region)
    constant,_=children(root,'constant',128)
    regions.update(p.name for p in constant if p.is_dir() and (p/'polyMesh').is_dir())
    for region in sorted(regions|{''}):
        path='constant/'+(region+'/' if region else '')+'polyMesh/boundary'
        text=prefix(root,path,128000)
        text=re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*',lambda m:m[0] if m[0].startswith('"') else '',text,flags=re.S)
        # polyBoundaryMesh wraps its dictionaries in a counted list, unlike controlDict.
        body=re.search(r'\}\s*\d+\s*\((.*)\)\s*$',text,re.S)
        evidence=dictionary_evidence(body[1] if body else text)
        for block in evidence['blocks']:
            if len(block['path'])==1 and any(r['path']==block['path']+['nFaces'] for r in evidence['entries']):
                patches.append({'name':block['path'][0],'region':region,'source':path,'mesh_basis':mesh_basis(root,region)})
    objects,unresolved=observed_functions(root)
    tables=[];artifacts=[];queue=[('postProcessing',0)];visited=0
    while queue and visited<1024:
        relative,depth=queue.pop(0);items,limited=children(root,relative,256);truncated|=limited
        for path in items:
            visited+=1;rel=path.relative_to(root).as_posix()
            if path.is_dir() and depth<5:queue.append((rel,depth+1))
            elif path.is_file():
                if path.suffix.lower() in ('.vtk','.vtp','.vtu','.vtm','.stl','.obj'):
                    if len(artifacts)<100:artifacts.append({'path':rel,'name':path.name})
                elif len(tables)<150:
                    header=prefix(root,rel,8192)
                    if '\x00' not in header and any(NUMBER.fullmatch(line.split()[0]) for line in header.splitlines() if line.strip() and not line.lstrip().startswith('#')):
                        parts=Path(rel).parts
                        obj=next((o for o in objects if o['name'] in parts),None)
                        tables.append({'id':identifier(row['id']+':'+rel),'path':rel,'name':obj['name'] if obj else '/'.join(parts[1:-1]),
                                       'file':path.name,'object_type':obj['type'] if obj else 'unclassified',
                                       'native_object':obj['name'] if obj else '', 'bytes':path.stat().st_size})
    logs=[p.relative_to(root).as_posix() for p in top if p.is_file() and (p.name.startswith('log.') or p.suffix=='.log')][:32]
    application=re.search(r'\bapplication\s+([A-Za-z0-9_-]+)\s*;',prefix(root,'system/controlDict'))
    app=application[1] if application else ''
    from core.native_case import time_axis
    axis = time_axis(root)
    return {**row,'application':app,'axis':axis['label'], 'time_axis':axis,
            'times':times,'fields':fields,'regions':sorted(regions),'patches':patches,'objects':objects,
            'tables':tables,'artifacts':artifacts,'logs':logs,'unresolved':unresolved,
            'convergence':convergence_summary(root, regions, logs, app),
            'truncated':truncated or bool(queue) or len(field_times)<len(times),'field_inventory_times':field_times,
            'mesh_bases':{r:mesh_basis(root,r) for r in regions|{''}}}


def evaluate_definitions(case, document, sources=None):
    plan = Plan.model_validate(document)
    if not plan.quantities:
        return {'quantities': {}, 'criteria': {}}
    if sources is None:
        sources = [inspect_source(case,row) for row in source_roots(case)]
    return metrics.evaluate(case, plan, sources)


def catalog(case):
    sources=[inspect_source(case,row) for row in source_roots(case)]
    plan = read_plan(case)
    return {'schema_version':1,'case_path':str(case),'input_revision':plan['input_revision'],
            'plan':plan,'location_review':read_location_review(case, plan),'sources':sources,'scope':SCOPE,
            'metric_review':read_metric_review(case, plan),
            'observations':evaluate_definitions(case,plan['document'],sources)}


def select_source(case,source_id):
    row=next((r for r in source_roots(case) if r['id']==source_id),None)
    if not row:raise HTTPException(404,'The selected native run is not owned by this Case')
    return row,case if not row['relative'] else document_path(case,row['relative'])


def read_section(case, location_id, document_revision, input_revision):
    from core import section_sampling
    plan = read_plan(case)
    if plan['revision'] != document_revision or plan['input_revision'] != input_revision:
        raise HTTPException(409, 'Definitions or inputs changed. Refresh before inspecting this section.')
    row = next((r for r in plan['document']['locations'] if r['id'] == location_id), None)
    if not row or row['kind'] != 'plane':
        raise HTTPException(404, 'Select a saved plane')
    location = Location.model_validate(row)
    result = {'location': row, 'document_revision': document_revision, 'input_revision': input_revision,
              'dictionary': section_sampling.velocity_dictionary(location), 'native_files_changed': False}
    source, root = select_source(case, location.source_id)
    if source['current'] is False or source['status'] not in ('saved', 'done', 'finished'):
        return {**result, 'reason': 'sourceChanged'}
    if location.mesh_basis and mesh_basis(root, location.region) != location.mesh_basis:
        return {**result, 'reason': 'meshChanged'}
    return {**result, **section_sampling.observe(root, location)}


def location_review_source(case, location):
    source, root = select_source(case, location.source_id)
    if source['current'] is False or mesh_basis(root, location.region) != location.mesh_basis:
        raise HTTPException(409, 'The sampling source or mesh changed. Read the current catalog before proposing the location.')
    return source, root


def read_location_review(case, plan):
    try:
        raw = read_bytes(case, LOCATION_REVIEW)
        if not raw:
            return None
        review = LocationReview.model_validate_json(raw)
    except (ValueError, HTTPException):
        return None

    status = 'stale'
    if review.input_revision == plan['input_revision'] and review.document_revision == plan['revision']:
        try:
            location_review_source(case, review.location)
        except HTTPException:
            pass
        else:
            status = 'pending'
    return {**review.model_dump(mode='json'), 'revision': document_revision(raw), 'status': status}


def with_review_location(plan, location):
    document = {**plan['document'], 'locations': [*plan['document']['locations'], location]}
    try:
        return Plan.model_validate(document).model_dump(mode='json')
    except ValueError as error:
        raise HTTPException(422, 'Choose a unique sampling location ID and stay within the definition limit.') from error


def stage_location_review(case, command, expected_revision, preview):
    plan = read_plan(case)
    if plan['input_revision'] != expected_revision or plan['revision'] != command.document_revision:
        raise HTTPException(409, 'Case inputs or definitions changed. Read the current catalog before proposing the location.')

    location = command.location
    source, root = location_review_source(case, location)
    if location.region and not location.mesh_basis and location.region not in inspect_source(case, source)['regions']:
        raise HTTPException(422, 'The region is absent from the selected sampling source.')
    with_review_location(plan, location)
    review = LocationReview(input_revision=expected_revision, document_revision=plan['revision'], location=location)
    content = (review.model_dump_json() + '\n').encode()
    current = read_bytes(case, LOCATION_REVIEW)
    current_revision = document_revision(current) if current else ''
    if current != content and current_revision != command.review_revision:
        raise HTTPException(409, 'Another sampling proposal was staged. Read the current review before replacing it.')
    if not preview and current != content:
        write_bytes(case, LOCATION_REVIEW, content, document_revision(current))
    return {
        **review.model_dump(mode='json'),
        'revision': document_revision(content),
        'status': 'validated' if preview else 'pending',
    }


def read_metric_review(case, plan):
    raw = read_bytes(case, METRIC_REVIEW)
    if not raw:
        return None
    revision = document_revision(raw)
    try:
        value = json.loads(raw)
        proposal = MetricProposal.model_validate(value['metric'])
        if value['input_revision'] == plan['input_revision'] and value['document_revision'] == plan['revision']:
            return {'status': 'pending', 'revision': revision, **proposal.model_dump(mode='json')}
    except (KeyError, TypeError, ValueError):
        return {'status': 'invalid', 'revision': revision}
    return {'status': 'stale', 'revision': revision}


def stage_metric_review(case, command, expected_revision, preview):
    plan = read_plan(case)
    if plan['input_revision'] != expected_revision or plan['revision'] != command.document_revision:
        raise HTTPException(409, 'Inputs or definitions changed. Request a new draft.')
    # An operand can still be a browser draft. Check the complete graph after merging in that tab.
    proposal = command.metric.model_dump(mode='json')
    content = (json.dumps({'input_revision': expected_revision, 'document_revision': plan['revision'],
                           'metric': proposal}, sort_keys=True) + '\n').encode()
    current = read_bytes(case, METRIC_REVIEW)
    if current != content and (document_revision(current) if current else '') != command.review_revision:
        raise HTTPException(409, 'Another proposal was staged. Read the latest metric review.')
    if not preview and current != content:
        write_bytes(case, METRIC_REVIEW, content, document_revision(current))
    return {**proposal, 'status': 'validated' if preview else 'pending', 'revision': document_revision(content)}


def check_reviewed_save(case, plan, document, review_revision, preview, confirm):
    if review_revision is None and not document['locations']:
        return
    review = read_location_review(case, plan)
    if review_revision is None:
        if review and review['status'] == 'pending' and any(
            location['id'] == review['location']['id'] for location in document['locations']
        ):
            raise HTTPException(409, 'Use the pending sampling review revision to save this location.')
        return
    if not review or review['status'] != 'pending' or review['revision'] != review_revision:
        raise HTTPException(409, 'The sampling proposal changed or expired. Read the current catalog before saving it.')
    expected = with_review_location(plan, review['location'])
    if document != expected:
        raise HTTPException(409, 'Apply the exact reviewed location and preserve all existing definitions.')
    if not preview and not confirm:
        raise HTTPException(409, 'Confirm this sampling location before saving it.')


def table(case,source_id,table_id,point_limit=600,series_limit=64,preferred_series=()):
    row,root=select_source(case,source_id)
    return read_observed_table(root, inspect_source(case,row), table_id, point_limit, series_limit, preferred_series)


def read_observed_table(root, metadata, table_id, point_limit=600, series_limit=64, preferred_series=()):
    # Internal callers supply only metadata just inspected under an owned result root.
    source_id = metadata['id']
    item=next((t for t in metadata['tables'] if t['id']==table_id),None)
    if not item:raise HTTPException(404,'Table is no longer present in the selected run')
    path=document_path(root,item['path']);size=path.stat().st_size
    head_only=False
    compressed=path.suffix=='.gz'
    if compressed:
        with gzip.open(path,'rb') as stream:raw=stream.read(2_000_001)
        head_only=len(raw)>2_000_000
        raw=raw[:2_000_000]
        if head_only:raw=raw.rsplit(b'\n',1)[0]
        header=raw[:32768]
    else:
        with path.open('rb') as stream:
            header=stream.read(32768)
            if size>2_000_000:stream.seek(max(0,size-2_000_000));raw=stream.read(2_000_000).split(b'\n',1)[-1]
            else:stream.seek(0);raw=stream.read(2_000_000)
    labels=[]
    axis='First native column · review coordinate/time'
    axis_kind='unknown'
    incomplete_rows = bool(raw and not raw.endswith(b'\n'))
    for line in header.decode(errors='replace').splitlines():
        columns=re.match(r'^\s*#\s*(Time|time|Iteration|distance|Distance|x)\b(.*)',line)
        if columns:
            labels=columns[2].split()
            kind = columns[1].lower()
            axis_kind = metadata.get('time_axis',{}).get('kind','unknown') if kind=='time' else kind
            axis = ('Iteration' if kind=='iteration' else metadata['axis']) if kind in ('time','iteration') else columns[1]+' · native coordinate'
    series={};counts={};unsupported=0
    row_width = None
    header_count = 0
    for line in raw.decode(errors='replace').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            if re.match(r'^\s*#\s*(Time|time|Iteration|distance|Distance|x)\b',line):
                header_count += 1
            continue
        tokens=line.replace('(',' ').replace(')',' ').split()
        if not tokens or not NUMBER.fullmatch(tokens[0]):
            incomplete_rows=True
            continue
        x=float(tokens[0]);numbers=[float(t) for t in tokens[1:] if NUMBER.fullmatch(t)]
        group=' '.join(t for t in tokens[1:] if not NUMBER.fullmatch(t))
        if row_width is None:
            row_width = len(numbers)
        if len(labels) != len(tokens)-1 or header_count != 1:
            incomplete_rows = True
        if row_width != len(numbers) or len(numbers)>64 or '\ufffd' in line or (group and not {'patch','region'}.intersection(s.lower() for s in labels)):
            incomplete_rows = True
        if not math.isfinite(x) or not numbers or any(not math.isfinite(v) for v in numbers) or any(t.lower() in ('nan','inf','-inf') for t in tokens):
            unsupported+=1;continue
        for i,y in enumerate(numbers[:64]):
            # Original labels are used only when they unambiguously match numeric columns.
            names=[s for s in labels if s.lower() not in ('patch','region')]
            name=names[i] if len(names)==len(numbers) else 'Column '+str(i+1)
            name=(group+' · ' if group else '')+name
            if name not in series and len(series)>=128:unsupported+=1;continue
            series.setdefault(name,[]).append([x,y]);counts[name]=counts.get(name,0)+1
        if sum(counts.values())>320_000:unsupported+=1;break
    sampled=[]
    ordered=list(dict.fromkeys([name for name in preferred_series if name in series]+list(series)))
    for name in ordered[:series_limit]:
        points=series[name]
        n=len(points);indices=sorted({round(i*(n-1)/min(point_limit-1,n-1)) for i in range(min(point_limit,n))}) if n>1 else [0]
        sampled.append({'name':name,'points':[points[i] for i in indices],'samples':n})
    return {'source_id':source_id,'table':item,'series':sampled,'axis':axis,'unit':'Unspecified in native table; review dimensions',
            'axis_kind':axis_kind,'incomplete_rows':incomplete_rows or header_count != 1,
            'tail_only':not compressed and size>2_000_000,'head_only':head_only,'omitted_or_invalid_rows':unsupported,'omitted_series':max(0,len(series)-series_limit),'data_fingerprint':hashlib.sha256(raw).hexdigest(),
            'scope':'Saved numeric samples only. No interpolation across missing time steps or convergence claim.'}


def evidence(case,source_id,relative):
    row,root=select_source(case,source_id);data=inspect_source(case,row)
    allowed={r['path'] for r in [*data['fields'],*data['tables'],*data['artifacts']]}
    allowed.update(data['convergence']['files'])
    allowed.update(data['logs']);allowed.update(o['source'] for o in data['objects'])
    if relative not in allowed:raise HTTPException(404,'Choose a source observed in this result catalog')
    return {'path':relative,'source_id':source_id,'text':prefix(root,relative,24000),'bounded':True,'read_only':True}


def frozen(case):
    observed = catalog(case)
    plan = observed['plan']
    references = list(dict.fromkeys(q['table_id'] for q in plan['document']['quantities'] if q['table_id']))
    outputs = {}
    artifacts = {}
    for table_id in references[:8]:
        source = next((s for s in observed['sources'] if any(t['id'] == table_id for t in s['tables'])), None)
        if not source:
            outputs[table_id] = {'status': 'unavailable', 'scope': 'Linked output was not observed'}
            continue
        item = next(t for t in source['tables'] if t['id'] == table_id)
        relative = '/'.join(p for p in (source['relative'], item['path']) if p)
        target = document_path(case, relative)
        before = target.stat()
        preferred=[q['series'] for q in plan['document']['quantities'] if q['table_id']==table_id and q['series']]
        samples = table(case, source['id'], table_id,point_limit=60,series_limit=4,preferred_series=preferred)
        if metrics.observation_stamp(target.stat()) != metrics.observation_stamp(before):
            raise HTTPException(409, 'Native output changed during report capture; retry after the active write')
        outputs[table_id] = {'status': 'observed', 'source_id': source['id'], 'current': source['current'],
                             'path': relative, 'data': samples}
        artifacts[relative] = {'sample_sha256': samples['data_fingerprint'], 'size': before.st_size,
                               'scope': 'Frozen numeric text; bounded prefix' if samples['head_only'] else 'Frozen numeric text; bounded tail' if samples['tail_only'] else 'Frozen numeric text'}
    if read_plan(case)['revision'] != plan['revision']:
        raise HTTPException(409, 'Post-processing definitions changed during report capture; retry')
    return {'plan': plan, 'outputs': outputs, 'omitted_links': max(0, len(references)-8),
            'scope': 'Named intent and observed samples frozen together; no computation or convergence claim'}, artifacts


def operate(identity,operation):
    from core import plugin_workspace as store
    from uuid import uuid4
    import time
    case=store.resolve_case(operation['case_id']);command=Command.model_validate(operation['action']['command'])
    if command.mode != 'section':
        # Retain exact receipt shapes for older saves and reviewed proposals.
        omitted = {'location_id'}
        if command.metric is None:
            omitted.add('metric')
        if command.location is None and command.review_revision is None:
            omitted.update(('location', 'review_revision'))
        command_payload = command.model_dump(mode='json', exclude=omitted)
        operation = {**operation, 'action': {**operation['action'], 'command': command_payload}}
    key=identity+':'+operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            previous=store.get(connection,'operation',key)
            if store.get(connection,'creation',key):store.fail(409,'request_id_conflict','Request ID belongs to Case creation')
        if previous:
            if previous['request']!=operation:store.fail(409,'request_id_conflict','Use a new ID for different definitions')
            return previous
        case_access.check_revision(case,operation['expected_revision'])
        if command.mode in ('section', 'catalog', 'table'):
            if command.mode == 'section':
                data = read_section(case, command.location_id, command.document_revision, operation['expected_revision'])
            elif command.mode == 'catalog':
                data = catalog(case)
            else:
                data = table(case, command.source_id, command.table_id)
            # The bridge compares the displayed Case with the input revision
            # checked under this lock, independently of the definitions revision.
            return {'status': 'read', 'case_id': operation['case_id'], 'revision': operation['expected_revision'],
                    'post_processing': data, 'case_inputs_changed': False}
        preview = operation.get('preview', False)
        if command.mode == 'stage-metric-review':
            result = {'metric_review': stage_metric_review(case, command, operation['expected_revision'], preview)}
            status = 'metric_review_staged'
        elif command.mode == 'stage-location-review':
            review = stage_location_review(case, command, operation['expected_revision'], preview)
            result = {'location_review': review}
            status = 'location_review_staged'
        else:
            result = save_plan(case, command.document, command.document_revision, operation['expected_revision'], preview,
                               review_revision=command.review_revision, confirm=operation.get('confirm', False))
            status = 'definitions_saved'
        receipt={'operation_id':str(uuid4()),'identity_id':identity,'at':time.time(),'request':operation,
                 'case_id':operation['case_id'],'revision':operation['expected_revision'],'case_inputs_changed':False,
                 'status':'validated' if preview else status,'result':result}
        if not preview:
            with store.db() as connection:store.put(connection,'operation',key,receipt)
        return receipt
