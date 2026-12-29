"""Case-owned diagram deliveries with independent revisions and source-based freshness."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from html import escape
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4
import re
import time
import base64
import struct
import zlib

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from core.case_documents import read_bytes, write_bytes, document_revision
from core.case_documents import document_path
from core.case_schematic import observe, delivery_svg, delivery_drawio

MANIFEST='.prepfoam/project-diagrams/manifest.json'
VIEWS={'engineering_plan':('Engineering plan','Setup review'), 'spatial_overview':('Spatial overview','Project explanation')}
SCOPE='Documentation only. Generation/review does not validate native inputs, mesh, boundary mapping or solved results.'


class DiagramCommand(BaseModel):
    model_config=ConfigDict(extra='forbid')
    mode: Literal['generate','review']
    document_revision: str=Field(pattern=r'^[a-f0-9]{64}$')
    reviewer: str=Field('',max_length=160)
    captures: dict[str,'RenderedView'] | None = None
    allow_envelope: bool = False


class FigureAnchor(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    marker_id: str=Field(max_length=160)
    point: list[float]=Field(min_length=3,max_length=3)
    screen: list[float]=Field(min_length=2,max_length=2)
    kind: Literal['declared_coordinate','patch_surface','body_surface']
    entity: str=Field(max_length=200)
    direction: list[float] | None=Field(None,min_length=2,max_length=2)


class RenderedView(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    image_data_url: str=Field(max_length=2_800_000)
    width: int=Field(ge=64,le=2048)
    height: int=Field(ge=64,le=2048)
    camera: dict
    renderer: Literal['three','vtk']
    source_mode: Literal['geometry','mesh']
    source_basis: str=Field(pattern=r'^[a-f0-9]{64}$')
    visible_entities: list[str]=Field(min_length=1,max_length=400)
    annotations: list[FigureAnchor]=Field(default_factory=list,max_length=100)
    plane: Literal['xy','xz','yz']='xy'
    framing: Literal['source_bounds','domain_context','surface_detail']='source_bounds'
    clipping_planes: list[dict]=Field(default_factory=list,max_length=12)


DiagramCommand.model_rebuild()


def png_bytes(capture):
    prefix='data:image/png;base64,'
    try:
        if not capture.image_data_url.startswith(prefix):raise ValueError()
        raw=base64.b64decode(capture.image_data_url[len(prefix):],validate=True)
        if len(raw)>2_000_000 or raw[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError()
        offset=8; compressed=[]; header=None; ended=False
        while offset<len(raw):
            length=struct.unpack('>I',raw[offset:offset+4])[0];kind=raw[offset+4:offset+8]
            payload=raw[offset+8:offset+8+length];crc=raw[offset+8+length:offset+12+length]
            if len(payload)!=length or len(crc)!=4 or zlib.crc32(kind+payload)!=struct.unpack('>I',crc)[0]:raise ValueError()
            if header is None and kind!=b'IHDR':raise ValueError()
            if kind==b'IHDR':
                if header is not None or length!=13:raise ValueError()
                width,height,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',payload)
                if (width,height)!=(capture.width,capture.height) or depth!=8 or color not in (2,6) or compression or filtering or interlace:raise ValueError()
                header=(width,height,3 if color==2 else 4)
            elif kind==b'IDAT':compressed.append(payload)
            elif kind==b'IEND':
                if length:raise ValueError()
                ended=True
            elif kind[0]&32==0:raise ValueError()
            offset+=length+12
            if ended:break
        if not ended or offset!=len(raw) or not compressed:raise ValueError()
        stride=header[0]*header[2]+1;expected=stride*header[1]
        decoder=zlib.decompressobj();pixels=decoder.decompress(b''.join(compressed),expected+1)
        if len(pixels)!=expected or not decoder.eof or decoder.unused_data or any(pixels[i] not in range(5) for i in range(0,expected,stride)):raise ValueError()
        return raw
    except (ValueError,struct.error,zlib.error,IndexError):
        raise HTTPException(422,'Figure must be a bounded non-interlaced RGB/RGBA PNG matching its declared dimensions.')


def validate_camera(capture):
    import math
    camera=capture.camera
    def vector(value):return isinstance(value,list) and len(value)==3 and all(type(n) in (int,float) and math.isfinite(n) and abs(n)<1e15 for n in value)
    if (not all(vector(camera.get(key)) for key in ('position','focalPoint','viewUp'))
        or camera.get('parallelProjection') is not True
        or type(camera.get('parallelScale')) not in (int,float)
        or not math.isfinite(camera['parallelScale']) or camera['parallelScale']<=0):
        raise HTTPException(422,'Document figures require a finite orthographic camera and scale.')
    try:
        if len(json.dumps({'camera':camera,'clip':capture.clipping_planes},allow_nan=False))>12_000:raise ValueError()
        for clip in capture.clipping_planes:
            if set(clip)!={'normal','constant'} or not vector(clip['normal']) or type(clip['constant']) not in (int,float):raise ValueError()
    except (TypeError,ValueError):raise HTTPException(422,'Figure camera/clipping metadata is invalid or too large.')


def validate_projection(capture,anchor):
    import math
    camera=capture.camera
    def unit(v):
        length=math.hypot(*v)
        if length<1e-20:raise HTTPException(422,'Figure camera orientation is degenerate.')
        return [n/length for n in v]
    def cross(a,b):return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
    forward=unit([b-a for a,b in zip(camera['position'],camera['focalPoint'])])
    right=unit(cross(forward,camera['viewUp']));up=cross(right,forward)
    delta=[a-b for a,b in zip(anchor.point,camera['focalPoint'])]
    dot=lambda a,b:sum(x*y for x,y in zip(a,b))
    projected=[.5+dot(delta,right)/(2*camera['parallelScale']*capture.width/capture.height),.5-dot(delta,up)/(2*camera['parallelScale'])]
    if any(abs(a-b)>1e-4 for a,b in zip(projected,anchor.screen)):raise HTTPException(422,'Figure labels do not match their saved world coordinates and camera.')


class DiagramReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    reviewer: str=Field(min_length=1,max_length=160)
    at: str
    basis: dict[str,str]


class DiagramManifest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    schema_version: Literal[1]=1
    bundle: str | None=Field(None,pattern=r'^[a-f0-9]{32}$')
    review: DiagramReview | None=None
    bundle_sha256: str | None=Field(None,pattern=r'^[a-f0-9]{64}$')
    created_at: str=''
    generated_at: str=''
    basis: dict[str,str]=Field(default_factory=dict)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def stamp():return datetime.now(timezone.utc).isoformat(timespec='seconds')


def basis(data):
    geometry={key:data[key] for key in ('case_name','geometry_revision','geometry_hash','domain_m','bodies')}
    geometry['mesh_sources']=data.get('mesh_sources',{})
    return {'spatial_overview':digest(geometry),
            'engineering_plan':digest({'geometry':geometry,'markers':data['markers'],'values':data['setup_values'],'caption':data['caption']})}


def _read(case):
    raw=read_bytes(case,MANIFEST)
    if not raw:return {'schema_version':1,'bundle':None,'review':None},document_revision(raw)
    try:
        value=DiagramManifest.model_validate_json(raw).model_dump()
        return value,document_revision(raw)
    except (ValueError,TypeError,AttributeError):
        raise HTTPException(409,'Invalid diagram manifest is retained; inspect it before replacement.')


def validate_svg(text):
    from xml.etree import ElementTree as ET
    if '<!doctype' in text.lower() or '<!entity' in text.lower():raise ValueError('Document declarations are forbidden')
    try:root=ET.fromstring(text)
    except ET.ParseError as error:raise ValueError('Invalid SVG') from error
    allowed={'viewBox','role','aria-label','x','y','x1','y1','x2','y2','width','height','fill','stroke','stroke-width',
             'font-size','font-family','points','cx','cy','r','data-body-id','data-marker-id','href'}
    if root.tag!='{http://www.w3.org/2000/svg}svg':raise ValueError('Expected an SVG root')
    for node in root.iter():
        if node.tag.split('}')[-1] not in {'svg','title','text','rect','circle','polygon','line','image'} or set(node.attrib)-allowed:raise ValueError('Unsupported SVG element or attribute')
        if 'href' in node.attrib and (node.tag.split('}')[-1]!='image' or not re.fullmatch(r'/api/case/diagrams/image\?case_path=[A-Za-z0-9%_.~-]+&sha256=[a-f0-9]{64}',node.attrib['href'])):raise ValueError('Unsupported diagram image source')
        if any(not re.fullmatch(r'none|#[a-fA-F0-9]{6}',node.attrib[key]) for key in ('fill','stroke') if key in node.attrib):raise ValueError('Unsupported SVG paint')


def initialize(case):
    if read_bytes(case,MANIFEST):return
    value={'schema_version':1,'bundle':None,'review':None,'created_at':stamp()}
    write_bytes(case,MANIFEST,(json.dumps(value,indent=2)+'\n').encode(),document_revision(b''))


def _bundle(case,manifest):
    identifier=manifest.get('bundle')
    if not identifier:return None
    raw=read_bytes(case,f'.prepfoam/project-diagrams/bundles/{identifier}.json')
    try:
        if hashlib.sha256(raw).hexdigest()!=manifest.get('bundle_sha256'):raise ValueError()
        record=json.loads(raw)
        if record['id']!=identifier or record['schema_version'] not in (1,2) or set(record['files'])!={'engineering_plan.svg','spatial_overview.svg','source.drawio'}:raise ValueError()
        for name,text in record['files'].items():
            if not isinstance(text,str) or hashlib.sha256(text.encode()).hexdigest()!=record['hashes'][name]:raise ValueError()
            if name.endswith('.svg'):validate_svg(text)
        if set(record['basis'])!=set(VIEWS) or any(not re.fullmatch(r'[a-f0-9]{64}',value) for value in record['basis'].values()):raise ValueError()
        for capture in record.get('captures',{}).values():image_asset(case,capture['sha256'])
        return record
    except (ValueError,KeyError,TypeError):
        raise HTTPException(409,'Diagram bundle is missing or changed; the saved manifest is retained.')


def status(case, data=None):
    data=data or observe(case)
    manifest,revision=_read(case)
    bundle=_bundle(case,manifest)
    current=basis(data)
    recipe=capture_recipe(case,data)
    rows=[]
    for key,(title,purpose) in VIEWS.items():
        reviewed=manifest.get('review') and manifest['review']['reviewer'].strip() and manifest['review']['basis'].get(key)==current[key]
        state='waiting_geometry' if not data['domain_m'] and not recipe['available_sources'] else 'not_generated' if not bundle else 'stale' if current[key]!=bundle['basis'][key] else 'reviewed' if reviewed else 'needs_review'
        rows.append({'id':key,'title':title,'purpose':purpose,'status':state,'source_basis':current[key],
                     'generated_basis':bundle['basis'][key] if bundle else None,'style':key,
                     'artifact':f'.prepfoam/project-diagrams/bundles/{manifest["bundle"]}.json' if bundle else None})
    return {'schema_version':1,'document_revision':revision,'registered':bool(read_bytes(case,MANIFEST)),
            'policy':documentation_policy(),'capture_recipe':recipe,
            'capture_status':'current' if bundle and bundle.get('captures') and bundle['basis']==current else 'real_surfaces_required' if recipe['available_sources'] else 'waiting_for_surfaces',
            'rendering':'real_surfaces' if bundle and bundle.get('captures') else 'envelopes',
            'capture_images':{view:capture['sha256'] for view,capture in bundle.get('captures',{}).items()} if bundle else {},
            'bundle':manifest.get('bundle'),'generated_at':manifest.get('generated_at'),'review':manifest.get('review'),
            'views':rows,'tasks':[{'id':row['id'],'status':row['status'],'purpose':row['purpose']} for row in rows if row['status']!='reviewed'],
            'unknowns':[{'id':row['id'],'label':row['label'],'location':row['anchor_basis'],'role':row['role'],
                         'patch_status':row['native_patch_status']} for row in data['markers'] if row['anchor_m'] is None or row['role']=='other' or row['native_patch_status']!='present_topology_only'],
            'scope':SCOPE,'next_step':documentation_policy()['agent_prompt']}


def documentation_policy():
    from core.config import PROJECT_ROOT
    return json.loads((PROJECT_ROOT/'harness/common/project_diagrams.json').read_text())


def capture_recipe(case,data):
    from core.case_paths import safe_case_file
    sources=[]
    if data.get('geometry_revision') and data.get('bodies'):
        surface=safe_case_file(case,f'geometry/revisions/{data["geometry_revision"]}/surface.stl')
        if surface.is_file():sources.append('geometry')
    metadata=safe_case_file(case,'.viscfd_metadata.json')
    if 'geometry' not in sources and metadata.is_file() and metadata.stat().st_size<=1_500_000:
        try:
            geometry=json.loads(metadata.read_text()).get('workflow',{}).get('geometry') or {}
            modules=(geometry.get('params') or {}).get('modules') or []
            if modules and all(isinstance(row,dict) and row.get('stl_url') for row in modules):sources.append('geometry')
        except (ValueError,AttributeError):pass
    meshes={}
    for relative in data.get('mesh_sources',{}):
        path=Path(relative);meshes.setdefault(path.parent,set()).add(path.name.removesuffix('.gz'))
    if any({'points','faces','boundary'}<=names for names in meshes.values()):sources.append('mesh')
    box=data.get('domain_m');plane='xy'
    if box:
        extent=[b-a for a,b in zip(box['min'],box['max'])]
        plane=('yz','xz','xy')[min(range(3),key=lambda axis:extent[axis])]
    return {'source':sources[0] if sources else None,'available_sources':sources,'plane':plane,
            'views':list(VIEWS),'status':'available' if sources else 'waiting_for_surfaces',
            'reason':'Saved surface assets are available; open the selected viewer and capture its actual data.' if sources else 'No saved geometry preview or existing mesh surface is available. Keep an approximate source draft; documentation cannot launch meshing.',
            'browser_action':'Generate from real surfaces','batch_command':'npm run diagrams:render -- --case-path <explicit-case-path> --apply',
            'allow_envelope_requires_explicit_choice':True}


def execute(case,command,expected_revision,preview=False):
    from core import case_access
    value=DiagramCommand.model_validate(command)
    with case_access.case_lock(case):
        case_access.check_revision(case,expected_revision)
        manifest,revision=_read(case)
        if value.document_revision!=revision:raise HTTPException(409,'Diagram delivery changed; reload its current revision.')
        data=observe(case);current=basis(data)
        assets={}
        if value.mode=='review' and value.captures:raise HTTPException(422,'Review does not accept replacement images.')
        if value.mode=='generate':
            if not data['domain_m'] and not value.captures:raise HTTPException(409,'Waiting for saved geometry or blockMesh extents; no drawing was fabricated.')
            if not value.captures and capture_recipe(case,data)['available_sources'] and not value.allow_envelope:
                raise HTTPException(409,'Real surfaces are available. Follow Harness capture_recipe, or explicitly choose allow_envelope=true for an approximate draft.')
            identifier=uuid4().hex
            captures={}
            if value.captures:
                if set(value.captures)!=set(VIEWS):raise HTTPException(422,'Capture both engineering plan and spatial overview.')
                from urllib.parse import urlencode,quote
                markers={row['id']:row for row in data['markers']}
                for key,capture in value.captures.items():
                    if capture.source_basis!=current[key]:raise HTTPException(409,'Figure source changed; refresh and capture again.')
                    validate_camera(capture)
                    if any(len(entity)>200 for entity in capture.visible_entities):raise HTTPException(422,'Figure entity metadata is too large.')
                    seen=set()
                    for anchor in capture.annotations:
                        marker=markers.get(anchor.marker_id)
                        expected=marker.get({'patch_surface':'patch','body_surface':'target_body','declared_coordinate':'id'}[anchor.kind]) if marker else None
                        if not marker or anchor.marker_id in seen or expected!=anchor.entity or any(n<0 or n>1 for n in anchor.screen):raise HTTPException(422,'Figure anchors must identify saved markers and matching surfaces.')
                        if anchor.kind=='declared_coordinate' and tuple(anchor.point)!=tuple(marker.get('position_m') or ()):raise HTTPException(422,'Declared figure coordinates differ from saved Plan coordinates.')
                        validate_projection(capture,anchor)
                        seen.add(anchor.marker_id)
                    raw=png_bytes(capture);sha=hashlib.sha256(raw).hexdigest();assets[sha]=raw
                    captures[key]={**capture.model_dump(exclude={'image_data_url'}),'sha256':sha,
                                   'href':'/api/case/diagrams/image?'+urlencode({'case_path':str(case),'sha256':sha},quote_via=quote)}
            files={key+'.svg':delivery_svg(data,key,captures.get(key)) for key in VIEWS}
            for image in files.values():validate_svg(image)
            files['source.drawio']=delivery_drawio(data,captures)
            record={'schema_version':2 if captures else 1,'captures':captures,'id':identifier,'basis':current,'source_files':data['source_files'],
                    'source_data':data,'files':files,'hashes':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in files.items()},'generated_at':stamp()}
            encoded=(json.dumps(record,ensure_ascii=False)+'\n').encode()
            if len(encoded)>512_000:raise HTTPException(413,'Diagram bundle exceeds its bounded size limit.')
            manifest.update(bundle=identifier,bundle_sha256=hashlib.sha256(encoded).hexdigest(),generated_at=record['generated_at'],review=None,basis=current)
        else:
            record=_bundle(case,manifest)
            if not record or record['basis']!=current:raise HTTPException(409,'Generate current diagrams before recording their review.')
            if not value.reviewer.strip():raise HTTPException(422,'A named reviewer is required; generation is not human review.')
            manifest['review']={'reviewer':value.reviewer.strip(),'at':stamp(),'basis':current}
        if preview:return {'status':'validated','case_inputs_changed':False,'mode':value.mode,'persisted':False}
        if basis(observe(case))!=current:raise HTTPException(409,'Geometry or boundary intent changed while the diagrams were prepared.')
        if value.mode=='generate':
            for sha,raw in assets.items():
                target=document_path(case,f'.prepfoam/project-diagrams/assets/{sha}.png')
                if target.exists():
                    if image_asset(case,sha)!=raw:raise HTTPException(409,'Immutable diagram image changed.')
                else:
                    import os
                    target.parent.mkdir(parents=True,exist_ok=True)
                    temporary=document_path(case,f'.prepfoam/project-diagrams/assets/{uuid4().hex}.tmp')
                    try:
                        with temporary.open('xb') as output:output.write(raw);output.flush();os.fsync(output.fileno())
                        os.replace(temporary,target)
                    finally:temporary.unlink(missing_ok=True)
            write_bytes(case,f'.prepfoam/project-diagrams/bundles/{identifier}.json',encoded,document_revision(b''))
        write_bytes(case,MANIFEST,(json.dumps(manifest,indent=2)+'\n').encode(),revision)
        return {'status':'diagram_'+('generated' if value.mode=='generate' else 'reviewed'),'case_inputs_changed':False,'documentation':status(case,data)}


def operate(identity,operation):
    from core import plugin_workspace as store, case_access
    key=identity+':'+operation['request_id']
    with store.db() as connection:prior=store.get(connection,'operation',key)
    if prior:
        if prior['request']!=operation:store.fail(409,'request_id_conflict','Use a new ID for a different diagram operation.')
        return prior
    case=store.resolve_case(operation['case_id'])
    with case_access.case_lock(case):
        with store.db() as connection:
            if store.get(connection,'creation',key):store.fail(409,'request_id_conflict','Request ID belongs to Case creation.')
        action=operation['action'];command={key:action[key] for key in DiagramCommand.model_fields if key in action}
        result=execute(case,command,operation['expected_revision'],operation.get('preview',False))
        receipt={**result,'operation_id':str(uuid4()),'identity_id':identity,'at':time.time(),
                 'request':operation,'case_id':operation['case_id'],'revision':operation['expected_revision']}
        if not operation.get('preview'):
            with store.db() as connection:store.put(connection,'operation',key,receipt)
        return receipt


def artifact(case,name):
    if name not in {'engineering_plan.svg','spatial_overview.svg','source.drawio'}:raise HTTPException(404,'Unknown diagram artifact')
    manifest,_=_read(case);record=_bundle(case,manifest)
    if not record:raise HTTPException(404,'No diagram bundle generated')
    return inline_images(case,record,record['files'][name],drawio=name.endswith('.drawio'))


def inline_images(case,record,content,drawio=False):
    for capture in record.get('captures',{}).values():
        encoded=base64.b64encode(image_asset(case,capture['sha256'])).decode()
        inline='data:image/png,'+encoded if drawio else 'data:image/png;base64,'+encoded
        content=content.replace(escape(capture['href'],quote=True),inline)
    return content


def image_asset(case,sha256):
    if not re.fullmatch(r'[a-f0-9]{64}',sha256):raise HTTPException(404,'Unknown diagram image')
    path=document_path(case,f'.prepfoam/project-diagrams/assets/{sha256}.png')
    if not path.is_file():raise HTTPException(404,'Diagram image is unavailable')
    if path.stat().st_size>2_000_000:raise HTTPException(413,'Diagram image exceeds its bounded limit')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=sha256:raise HTTPException(409,'Immutable diagram image changed; retain the report and inspect its assets.')
    return raw


def frozen(case):
    manifest,_=_read(case)
    return {'delivery':status(case),'record':_bundle(case,manifest)}


def render_frozen(snapshot,case=None):
    delivery=snapshot['delivery'];record=snapshot.get('record');parts=[]
    for row in delivery['views']:
        parts.append(f'<h3>{escape(row["title"])} · {escape(row["status"].replace("_"," "))}</h3>')
        if record:
            image=record['files'][row['id']+'.svg']
            validate_svg(image)
            if case is not None:image=inline_images(case,record,image)
            parts.append('<figure class="configuration-schematic">'+image+'</figure>')
    return ''.join(parts)+'<p class="muted">'+escape(SCOPE)+'</p>'


def render(case,data):
    delivery=status(case,data);manifest,_=_read(case);record=_bundle(case,manifest)
    parts=[]
    for row in delivery['views']:
        state=row['status'].replace('_',' ')
        parts.append(f'<h3>{escape(row["title"])} · {state}</h3><p class="muted">{escape(row["purpose"])}</p>')
        image=inline_images(case,record,record['files'][row['id']+'.svg']) if record else delivery_svg(data,row['id'])
        parts.append('<figure class="configuration-schematic">'+image+'</figure>')
    note='Saved diagram bundle; source and review states are listed above. ' if record else 'Live previews are not delivered or human-reviewed until recorded. '
    if delivery['capture_status']=='waiting_for_surfaces':parts.append('<p class="notice">Waiting for real surfaces. No geometry preview or existing mesh is available; these envelope/source drawings remain approximate. Documentation does not generate a mesh.</p>')
    elif delivery['capture_status']=='real_surfaces_required':parts.append('<p class="notice">Real surfaces are available. Generate both views from the existing Geometry or Mesh source; envelope drafts do not complete the real-surface documentation task.</p>')
    return ''.join(parts)+'<p class="muted">'+note+escape(SCOPE)+'</p>'
