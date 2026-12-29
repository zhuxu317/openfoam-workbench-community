"""Case-scoped study documents; scientific execution is owned elsewhere."""
from __future__ import annotations

import json
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from core import case_access
from core.study_documents import (read_document, save_document, freeze_report, list_reports,
                                  report_record, render_report, knowledge_markdown)

router=APIRouter(prefix='/case/study',tags=['study-documents'])


def resolve(path):
    from api.case import _plan_case
    return _plan_case(path)


SURFACE_SETS = '.prepfoam/regional-selections.json'


class SurfaceSet(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    group_id: str = Field(pattern=r'^selection:[a-f0-9]{32}$')
    name: str = Field(min_length=1, max_length=80)
    member_ids: list[str] = Field(min_length=1, max_length=512)
    surface_basis: str = Field(pattern=r'^(plan|mesh):[a-f0-9]{64}$')


class SaveSurfaceSets(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    document_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    groups: list[SurfaceSet] = Field(max_length=100)


def _surface_sets(case):
    from core.case_documents import read_bytes, document_revision
    raw = read_bytes(case, SURFACE_SETS)
    try:
        saved = json.loads(raw) if raw else []
        if not isinstance(saved, list):
            raise ValueError()
        groups = [SurfaceSet.model_validate(row).model_dump() for row in saved]
    except ValueError as error:
        raise HTTPException(409, 'Check the existing regional selections document.') from error
    return dict(revision=case_access.revision(case), document_revision=document_revision(raw), groups=groups)


@router.get('/surface-selections')
def surface_sets(case_path: str):
    case = resolve(case_path)
    with case_access.case_lock(case):
        return _surface_sets(case)


@router.put('/surface-selections')
def save_surface_sets(req: SaveSurfaceSets):
    from core.boundary_review import boundary_review
    from core.case_documents import write_bytes
    from core.ventola_mesh import evidence
    case = resolve(req.case_path)
    with case_access.case_lock(case):
        case_access.check_revision(case, req.expected_revision)
        old = {item['group_id']: item for item in _surface_sets(case)['groups']}
        groups = [g.model_dump() for g in req.groups]
        if (len({g.name.casefold() for g in req.groups}) != len(groups) or
                len({g.group_id for g in req.groups}) != len(groups)):
            raise HTTPException(422, 'Choose unique selection names and IDs.')
        review = boundary_review(case)
        rows = review['patches']
        ids = {p['id'] for p in rows if p['region']}
        mesh = (evidence(case) or {}) if review['adapter'] == 'ventola-v1' else {}
        invalid = {'duplicate_patch', 'incomplete_mesh', 'missing_mesh_patch', 'mesh_mismatch',
                   'undeclared', 'interface_pair', 'face_coverage'}
        for item in groups:
            if old.get(item['group_id']) == item:
                continue
            members = item['member_ids']
            if len(ids) != len(rows) or len(set(members)) != len(members) or not set(members) <= ids:
                raise HTTPException(422, 'Review regional patch IDs.')
            if invalid.intersection(review['issues']) or any(invalid.intersection(p['issues']) for p in rows):
                raise HTTPException(409, 'Regional boundaries changed.')
            if any(p['generated'] for p in rows):
                if (mesh.get('preview', {}).get('revision') != req.expected_revision or
                        not all(p['generated'] for p in rows)):
                    raise HTTPException(409, 'Mesh evidence changed.')
                source = 'mesh'
            elif mesh.get('freshness') == 'stale':
                raise HTTPException(409, 'Recheck the current boundary inventory.')
            else:
                source = 'plan'
            if item['surface_basis'] != source + ':' + req.expected_revision:
                raise HTTPException(409, 'Review selection against the current Case.')
        case_access.check_revision(case, req.expected_revision)
        raw = json.dumps(groups, ensure_ascii=False, separators=(',', ':')).encode()
        revision = write_bytes(case, SURFACE_SETS, raw, req.document_revision)
        return dict(revision=req.expected_revision, document_revision=revision, groups=groups)


class SaveDocumentRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    case_path: str
    kind: Literal['report','knowledge']
    expected_revision: str=Field(pattern=r'^[a-f0-9]{64}$')
    document: dict


class FreezeRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    case_path: str
    expected_revision: str=Field(pattern=r'^[a-f0-9]{64}$')
    draft_revision: str=Field(pattern=r'^[a-f0-9]{64}$')


class ChtRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    case_path: str
    expected_revision: str=Field(pattern=r'^[a-f0-9]{64}$')
    request_id: str=Field(pattern=r'^[a-f0-9-]{36}$')
    confirm: Literal[True]


class VentolaRequest(ChtRequest):
    preview_hash: str = Field(pattern=r'^[a-f0-9]{64}$')


@router.get('/ventola/preview')
def ventola_preview(case_path: str):
    from core.ventola_job import preview
    return preview(resolve(case_path))


@router.get('/ventola/status')
def ventola_status(case_path: str):
    from core.ventola_job import status
    return status(resolve(case_path))


@router.post('/ventola/start')
def ventola_start(req: VentolaRequest):
    from core.ventola_job import start
    return start(resolve(req.case_path), req)


@router.get('/cht/preview')
def cht_preview(case_path: str):
    from core.cht_verification import preview
    case=resolve(case_path)
    with case_access.case_lock(case):return preview(case)


@router.post('/cht/start')
def cht_start(req: ChtRequest):
    from core.cht_verification import start
    return start(resolve(req.case_path),req.expected_revision,req.request_id)


@router.get('/cht/status')
def cht_status(case_path: str):
    from core.cht_verification import status
    return status(resolve(case_path))


@router.get('/ventola/surface/{region}/{patch}.vtp')
def ventola_surface(case_path: str, region: str, patch: str, revision: str, sha: str):
    from core.ventola_mesh import surface
    data = surface(resolve(case_path), region, patch, revision, sha)
    return Response(data, media_type='application/octet-stream',
                    headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get('/document')
def get_document(case_path: str,kind: Literal['report','knowledge']):
    case=resolve(case_path)
    with case_access.case_lock(case):
        return {**read_document(case,kind),'input_revision':case_access.revision(case)}


@router.put('/document')
def put_document(req: SaveDocumentRequest):
    from pydantic import ValidationError
    try:
        return save_document(resolve(req.case_path),req.kind,req.document,req.expected_revision)
    except ValidationError as exc:
        raise HTTPException(422,str(exc))


@router.get('/reports')
def reports(case_path: str):
    return {'reports':list_reports(resolve(case_path))}


@router.post('/reports')
def create_report(req: FreezeRequest):
    return freeze_report(resolve(req.case_path),req.expected_revision,req.draft_revision)


@router.get('/report',response_class=HTMLResponse)
def report_html(case_path: str,report_id: str,download: bool=False):
    case=resolve(case_path)
    record=report_record(case,report_id)
    headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
             'Content-Security-Policy':"default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-downloads"}
    if download:
        headers['Content-Disposition']="attachment; filename=report.html; filename*=UTF-8''"+quote(case.name+'-report.html',safe='')
    return HTMLResponse(render_report(record,case),headers=headers)


@router.get('/knowledge/export')
def export_knowledge(case_path: str):
    content=knowledge_markdown(read_document(resolve(case_path),'knowledge')['document'])
    return Response(content,media_type='text/markdown',headers={'Content-Disposition':'attachment; filename=knowledge.md','X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})


@router.get('/report/reference',response_class=HTMLResponse)
def reference_report(case_id: str,report_id: str):
    from core.plugin_workspace import resolve_case
    return report_html(str(resolve_case(case_id)),report_id)


@router.get('/knowledge/search')
def knowledge_search(q: str='', reviewed_only: bool=True):
    from core import plugin_workspace as workspace
    if len(q)>200:
        raise HTTPException(400,'Search terms exceed the size limit')
    with workspace.db() as connection:
        records=workspace.rows(connection,'case')
    rows=[]
    for record in records[:200]:
        try:
            case=workspace.resolve_case(record['case_id'])
            document=read_document(case,'knowledge')
            for entry in document['document']['entries']:
                if reviewed_only and entry['review']!='reviewed': continue
                if q.casefold() not in ' '.join(str(entry[k]) for k in ('title','applicability','observation','tags')).casefold():continue
                source=report_record(case,entry['report_id'])
                rows.append({'case_id':record['case_id'],'case_name':case.name,'entry':entry,
                             'input_revision':source['evidence']['input_revision'],'evidence_sha256':source['evidence_sha256']})
                if len(rows)>=100:return {'matches':rows,'truncated':True,'scope':'Authorized workspace Cases only; reference, never automatic application'}
        except HTTPException:
            continue
    return {'matches':rows,'truncated':len(records)>200,'scope':'Authorized workspace Cases only; reference, never automatic application'}
