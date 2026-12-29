"""Boundary-region GUI and Codex share the same deterministic commands."""
from uuid import uuid4
from fastapi import APIRouter
from pydantic import BaseModel,ConfigDict,Field
from core.case_paths import validate_case_path
from core import case_access,plugin_workspace as store
from core.surface_region_authoring import RegionCommand,operate,proposals
router=APIRouter(prefix='/surface-regions',tags=['surface-regions'])
class Request(BaseModel):
    model_config=ConfigDict(extra='forbid')
    case_path:str
    expected_revision:str=Field(pattern=r'^[a-f0-9]{64}$')
    request_id:str=Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    command:RegionCommand
    confirm:bool=False

@router.get('/context')
def context(case_path:str,body_name:str):
    case=validate_case_path(case_path);record=store.bind_case(case)
    with case_access.case_lock(case):
        return operate('workbench-ui',{'case_id':record['case_id'],'expected_revision':case_access.revision(case),'request_id':uuid4().hex,'preview':True,'confirm':False,'action':{'kind':'surface_regions','command':{'mode':'inspect','body_name':body_name,'include_triangles':True}}})

@router.post('/command')
def command(req:Request):
    case=validate_case_path(req.case_path);record=store.bind_case(case)
    return operate('workbench-ui',{'case_id':record['case_id'],'expected_revision':req.expected_revision,'request_id':req.request_id,'preview':req.command.mode!='apply','confirm':req.confirm,'action':{'kind':'surface_regions','command':req.command.model_dump(mode='json')}})

@router.get('/proposals')
def region_proposals(case_path:str,body_name:str,preview_id:str|None=None):
    case=validate_case_path(case_path)
    if preview_id is not None:
        import re
        from fastapi import HTTPException
        if not re.fullmatch(r'[a-f0-9]{32}',preview_id):raise HTTPException(422,'Invalid proposal identity')
    with case_access.case_lock(case):return {'proposals':proposals(case,body_name,preview_id)}
