"""Deterministic STL labels; original triangles and legacy export checks remain authoritative."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import time
from typing import Literal
from uuid import uuid4
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from core import case_access
from core.surface_partitions import STORE, NAME, inside, source, state, sha256

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

class Selector(Strict):
    mode: Literal['plane', 'box', 'connected', 'triangles']
    triangle: int = Field(0, ge=0)
    indices: list[int] = Field(default_factory=list, max_length=100000)
    lower: tuple[float,float,float] | None = None
    upper: tuple[float,float,float] | None = None
    normal: tuple[float,float,float] | None = None
    point: tuple[float,float,float] | None = None
    angle_degrees: float = Field(5, ge=0, le=90)
    distance: float | None = Field(None, gt=0)
    @model_validator(mode='after')
    def bounded(self):
        if self.mode == 'box' or self.lower is not None or self.upper is not None:
            if self.lower is None or self.upper is None or any(a>b for a,b in zip(self.lower,self.upper)):
                raise ValueError('A spatial range needs ordered lower/upper coordinates')
        if self.normal is not None and (not math.isfinite(math.hypot(*self.normal)) or math.hypot(*self.normal) == 0):
            raise ValueError('Normal must have a finite, nonzero length')
        return self

class Region(Strict):
    name: str = Field(pattern=NAME)
    role: Literal['wall','inlet','outlet','symmetry'] = 'wall'
    intent: str = Field('',max_length=1000)
    selector: Selector

class Remainder(Strict):
    name: str = Field(pattern=NAME)
    role: Literal['wall','symmetry'] = 'wall'

class RegionCommand(Strict):
    mode: Literal['inspect','preview','apply'] = 'inspect'
    body_name: str = Field(min_length=1,max_length=100)
    source_hash: str | None = Field(None,pattern=r'^[a-f0-9]{64}$')
    regions: list[Region] = Field(default_factory=list,max_length=32)
    remainder: Remainder | None = None
    domain_kind: Literal['unknown','fluid_boundary','solid_surface'] = 'unknown'
    preview_id: str | None = Field(None,pattern=r'^[a-f0-9]{32}$')
    include_triangles: bool = False


def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def norm(a): return math.hypot(*a)

def mesh(case, body):
    _,path=source(case,body)
    data=path.read_bytes()
    triangles=[]
    if len(data)>=84 and 84+50*struct.unpack_from('<I',data,80)[0] == len(data):
        count=struct.unpack_from('<I',data,80)[0]
        if count>100000: raise ValueError('Interactive boundary regions support at most 100,000 source triangles')
        for n in range(count):
            values=struct.unpack_from('<12fH',data,84+n*50)
            triangles.append([tuple(values[i:i+3]) for i in (3,6,9)])
    else:
        vertices=[]
        for line in data.decode('ascii').splitlines():
            words=line.split()
            if words and words[0].lower()=='vertex':
                if len(words)!=4:raise ValueError('Invalid STL vertex')
                vertices.append(tuple(map(float,words[1:])))
                if len(vertices)>300000:raise ValueError('Interactive boundary regions support at most 100,000 source triangles')
        if len(vertices)%3:raise ValueError('Incomplete STL triangles')
        triangles=[vertices[i:i+3] for i in range(0,len(vertices),3)]
    if not triangles or any(not math.isfinite(v) for t in triangles for p in t for v in p):raise ValueError('STL must contain finite, nonempty triangles')
    normals=[];areas=[];centers=[]
    for t in triangles:
        v=cross(sub(t[1],t[0]),sub(t[2],t[0]));length=norm(v)
        if length==0 or not math.isfinite(length):raise ValueError('Degenerate or unbounded source triangle; repair the source before partitioning')
        normals.append(tuple(x/length for x in v));areas.append(length/2);centers.append(tuple(sum(p[d] for p in t)/3 for d in range(3)))
    bounds={'min':[min(p[d] for t in triangles for p in t) for d in range(3)],'max':[max(p[d] for t in triangles for p in t) for d in range(3)]}
    return {'triangles':triangles,'normals':normals,'areas':areas,'centers':centers,'bounds':bounds,'source_hash':hashlib.sha256(data).hexdigest()}


def summary(m,indices):
    return {'triangle_count':len(indices),'area':sum(m['areas'][i] for i in indices),
            'bounds':{'min':[min(p[d] for i in indices for p in m['triangles'][i]) for d in range(3)],'max':[max(p[d] for i in indices for p in m['triangles'][i]) for d in range(3)]} if indices else None}


def select(m,s):
    total=len(m['triangles'])
    if s.triangle>=total or any(i<0 or i>=total for i in s.indices):raise ValueError('Selection references a missing source triangle')
    if s.mode=='triangles':return set(s.indices)
    ids=set(range(total))
    if s.mode in {'plane','connected'}:
        normal=s.normal or m['normals'][s.triangle];normal=tuple(v/norm(normal) for v in normal)
        point=s.point or m['centers'][s.triangle]
        tolerance=s.distance or max(norm(sub(m['bounds']['max'],m['bounds']['min']))*1e-6,1e-10)
        cosine=math.cos(math.radians(s.angle_degrees))
        ids={i for i in ids if dot(m['normals'][i],normal)>=cosine-1e-12 and (s.mode=='connected' or all(abs(dot(sub(p,point),normal))<=tolerance for p in m['triangles'][i]))}
    if s.lower is not None:
        ids={i for i in ids if all(s.lower[d]<=m['centers'][i][d]<=s.upper[d] for d in range(3))}
    if s.mode=='connected':
        edges={};neighbors={i:set() for i in ids}
        for i in ids:
            t=m['triangles'][i]
            for a,b in ((0,1),(1,2),(2,0)):
                edge=tuple(sorted((t[a],t[b])))
                for other in edges.get(edge,[]):neighbors[i].add(other);neighbors[other].add(i)
                edges.setdefault(edge,[]).append(i)
        reached=set();todo=[s.triangle] if s.triangle in ids else []
        while todo:
            i=todo.pop()
            if i not in reached:reached.add(i);todo.extend(neighbors[i]-reached)
        ids=reached
    return ids


def proposals(case,body_name,preview_id=None):
    from core import plugin_workspace as store
    with store.db() as db:
        if preview_id:
            pin=store.get(db,'surface-preview',preview_id)
            records=[pin] if pin else []
        else:
            records=[json.loads(row[0]) for row in db.execute("SELECT value FROM records WHERE kind='surface-preview' ORDER BY rowid DESC LIMIT 100")]
    revision=case_access.revision(case)
    available=[]
    for pin in records:
        if pin.get('case')!=str(case.resolve()) or pin.get('body_name')!=body_name or pin.get('case_revision')!=revision:continue
        manifest=inside(case,STORE/'previews'/pin['preview_id']/'preview.json')
        if not manifest.is_file() or sha256(manifest)!=pin['digest']:continue
        if preview_id:return json.loads(manifest.read_text())
        available.append({'preview_id':pin['preview_id'],'names':pin['names']})
        if len(available)>=5:break
    if preview_id:raise HTTPException(409,'Proposal is stale, changed or belongs to another Case/Body')
    return available


def inspect(case,command):
    m=mesh(case,command.body_name);saved=state(case);body=saved['bodies'].get(command.body_name)
    planes={}
    for i,n in enumerate(m['normals']):
        key=tuple(round(v,4) for v in n)+(round(dot(n,m['centers'][i]),6),)
        planes.setdefault(key,[]).append(i)
    candidates=[]
    for ids in sorted(planes.values(),key=lambda ids:sum(m['areas'][i] for i in ids),reverse=True)[:12]:
        i=ids[0];candidates.append({**summary(m,ids),'selector':{'mode':'plane','triangle':i},'normal':m['normals'][i],'point':m['centers'][i]})
    result={'source_hash':m['source_hash'],'body_name':command.body_name,'bounds':m['bounds'],'triangle_count':len(m['triangles']),
        'candidate_surfaces':candidates,'proposals':proposals(case,command.body_name),'saved':body,'partition_revision':saved['revision'],'stale':bool(body and body['source_hash']!=m['source_hash']),
        'precision':'original_triangle_edges','units':'source coordinates; verify import units',
        'note':'Labels select complete original triangles by centroid for spatial limits; no triangle cutting or CAD reconstruction. Mesh roles and field boundary conditions are separate.'}
    previous=saved.get('previous_revision')
    if previous:
        previous_file=inside(case,STORE/'revisions'/f'{previous}.json')
        if previous_file.is_file():
            prior=json.loads(previous_file.read_text()).get('bodies',{}).get(command.body_name)
            if prior and prior.get('source_hash')==m['source_hash'] and all(isinstance(r.get('triangles'),list) for r in prior['regions']):result['previous']=prior
            elif prior:result['previous_stale']=True
    if command.include_triangles:result['triangles']=m['triangles']
    return result


def preview(case,command,expected):
    case_access.check_revision(case,expected);case_access.check_idle(case)
    m=mesh(case,command.body_name)
    if command.source_hash!=m['source_hash']:raise HTTPException(409,'Source STL changed; read current geometry and select again')
    current=state(case);used=set();metadata=json.loads((case/'.viscfd_metadata.json').read_text());names={m['name'] for m in metadata['workflow']['geometry']['params'].get('modules',[])}|{'Floor','Ceiling','Atmosphere_Open'}
    for body,record in current['bodies'].items():
        if body!=command.body_name:names.update(r['name'] for r in record['regions'])
    groups=[]
    for r in command.regions:
        ids=select(m,r.selector)
        if not ids:raise ValueError(f'Empty region: {r.name}')
        if ids&used:raise ValueError(f'Overlapping assignment: {r.name}; remove the overlap before preview')
        if r.name in names:raise ValueError(f'Conflicting patch name: {r.name}')
        names.add(r.name);used|=ids;groups.append({**r.model_dump(mode='json'),**summary(m,sorted(ids)),'triangles':sorted(ids)})
    remaining=set(range(len(m['triangles'])))-used
    if remaining:
        if not command.remainder:raise ValueError('Unassigned triangles need an explicit named remainder')
        if command.remainder.name in names:raise ValueError('Remainder name conflicts with another patch')
        groups.append({**command.remainder.model_dump(),**summary(m,sorted(remaining)),'triangles':sorted(remaining),'remainder':True})
    if not groups:raise ValueError('Name at least one region')
    pending=any(g['role'] in {'inlet','outlet'} for g in groups) and command.domain_kind!='fluid_boundary'
    key=uuid4().hex;directory=inside(case,STORE/'previews'/key);directory.mkdir(parents=True)
    artifact=directory/'partition.stl'
    with artifact.open('w') as f:
        for g in groups:
            f.write('solid '+g['name']+'\n')
            for i in g['triangles']:
                f.write('facet normal '+' '.join(format(v,'.17g') for v in m['normals'][i])+'\nouter loop\n')
                for p in m['triangles'][i]:f.write('vertex '+' '.join(format(v,'.17g') for v in p)+'\n')
                f.write('endloop\nendfacet\n')
            f.write('endsolid '+g['name']+'\n')
    record={'case_path':str(case.resolve()),'preview_id':key,'body_name':command.body_name,'case_revision':expected,'parent_revision':current['revision'],
        'source_hash':m['source_hash'],'surface_path':str(artifact.relative_to(case)),'surface_hash':sha256(artifact),'regions':groups,
        'domain_kind':command.domain_kind,'pending_intent':pending,'precision':'original_triangle_edges','command':command.model_dump(mode='json')}
    manifest=directory/'preview.json'
    manifest.write_text(json.dumps(record,allow_nan=False))
    from core import plugin_workspace as store
    with store.db() as db:store.put(db,'surface-preview',key,{'case':str(case.resolve()),'body_name':command.body_name,'case_revision':expected,'preview_id':key,'names':[g['name'] for g in groups],'digest':sha256(manifest)})
    return record


def apply(case,command,expected):
    case_access.check_revision(case,expected);case_access.check_idle(case)
    if not command.preview_id:raise ValueError('Preview is required before confirmation')
    directory=inside(case,STORE/'previews'/command.preview_id);record=json.loads((directory/'preview.json').read_text())
    from core import plugin_workspace as store
    with store.db() as db:pin=store.get(db,'surface-preview',command.preview_id)
    if not pin or pin['case']!=str(case.resolve()) or pin['digest']!=sha256(directory/'preview.json'):raise HTTPException(409,'Preview manifest changed or is not owned by this Case')
    current=state(case)
    if record.get('case_path')!=str(case.resolve()) or record['body_name']!=command.body_name or record['case_revision']!=expected or record['parent_revision']!=current['revision']:raise HTTPException(409,'Preview is stale or belongs to another Body; preview again')
    if record['pending_intent']:raise HTTPException(409,'Confirm that inlet/outlet surfaces bound the intended fluid domain; solid surfaces are not fluid openings')
    _,original=source(case,command.body_name)
    if sha256(original)!=record['source_hash'] or sha256(inside(case,record['surface_path']))!=record['surface_hash']:raise HTTPException(409,'Source or preview artifact changed; preview again')
    target=inside(case,STORE/'current.json');metadata=inside(case,'.viscfd_metadata.json')
    before=target.read_bytes() if target.exists() else None;meta_before=metadata.read_bytes()
    updated=json.loads(meta_before);params=updated['workflow']['geometry']['params'];revision=uuid4().hex
    params.update(surface_partition_revision=revision,mesh_pending=True,mesh_freshness='stale')
    new={'schema_version':1,'revision':revision,'previous_revision':current['revision'],'bodies':{**current['bodies'],command.body_name:record}}
    history=inside(case,STORE/'revisions');history.mkdir(exist_ok=True)
    (history/f'{revision}.json').write_text(json.dumps(new,allow_nan=False))
    def replace(path,data):
        tmp=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
        try:
            with tmp.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)
    try:
        replace(target,json.dumps(new,allow_nan=False).encode());replace(metadata,json.dumps(updated,allow_nan=False).encode())
    except Exception:
        if before is None:target.unlink(missing_ok=True)
        else:replace(target,before)
        replace(metadata,meta_before);raise
    return {'partition_revision':revision,'regions':record['regions'],'mesh':'stale','field_conditions':'not_modified'}


def operate(identity,request):
    from core import plugin_workspace as store
    case=store.resolve_case(request['case_id']);command=RegionCommand.model_validate(request['action']['command']);key=identity+':'+request['request_id']
    with case_access.case_lock(case):
        with store.db() as db:prior=store.get(db,'operation',key)
        if prior:
            if prior['request']!=request:raise HTTPException(409,'Request ID already used with different content')
            return {**prior,'status':'unknown'} if prior['status']=='started' else prior
        case_access.check_revision(case,request['expected_revision'])
        if command.mode=='apply' and (request.get('preview') or not request.get('confirm')):raise HTTPException(409,'Apply requires explicit confirmation and the reviewed preview ID')
        if command.mode!='apply' and not request.get('preview'):raise HTTPException(409,'Inspection and proposal require preview=true')
        operation={'operation_id':uuid4().hex,'case_id':request['case_id'],'request':request,'status':'started','at':time.time()}
        if command.mode=='apply':
            with store.db() as db:store.put(db,'operation',key,operation)
        try:
            result=inspect(case,command) if command.mode=='inspect' else preview(case,command,request['expected_revision']) if command.mode=='preview' else apply(case,command,request['expected_revision'])
        except Exception as error:
            if command.mode=='apply':
                operation.update(status='failed' if case_access.revision(case)==request['expected_revision'] else 'unknown',error=str(error))
                with store.db() as db:store.put(db,'operation',key,operation)
            if isinstance(error,(ValueError,FileNotFoundError,UnicodeError)):raise HTTPException(422,str(error)) from error
            raise
        if not command.include_triangles and 'regions' in result:
            result={**result,'regions':[{k:v for k,v in row.items() if k!='triangles'} for row in result['regions']]}
        response={'operation_id':operation['operation_id'],'case_id':request['case_id'],'request':request,'status':'applied' if command.mode=='apply' else 'not_executed','revision':case_access.revision(case),'result':result,'at':time.time()}
        if command.mode=='apply':
            with store.db() as db:store.put(db,'operation',key,response)
        return response
