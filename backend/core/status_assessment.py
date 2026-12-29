"""Version-bound external-agent advice; never changes execution eligibility."""
from __future__ import annotations

import json
from pathlib import Path
import re
import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Finding(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    summary: str = Field(min_length=1, max_length=180)
    next_step: str = Field(min_length=1, max_length=240)
    sources: list[str] = Field(default_factory=list, max_length=4)

    @field_validator('sources')
    @classmethod
    def relative_sources(cls, values):
        if any(len(value)>200 or not value.strip() or Path(value).is_absolute() or '..' in Path(value).parts
               or '\\' in value or ':' in value for value in values):
            raise ValueError('Use bounded Case-relative evidence paths')
        return values


class Assessment(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    basis_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    summary: str = Field(min_length=1, max_length=180)
    findings: list[Finding] = Field(min_length=1, max_length=3)
    limitations: list[str] = Field(min_length=1, max_length=4)

    @field_validator('limitations')
    @classmethod
    def short_limits(cls, values):
        if any(not value.strip() or len(value)>300 for value in values):
            raise ValueError('Use short, explicit limitations')
        return values


def target_key(value):
    if not re.fullmatch(r'status:[a-z_]{1,40}(?::generate)?',value):
        raise ValueError('Select an exact module status or Generate availability reference')
    return value


def current_basis(case):
    from core import case_access, plugin_workspace as store
    from core.case_configuration import read_config
    from core.solver_review import study_basis
    from core.solvers import get_solver
    config=read_config(case)
    profile=get_solver(config.solver_profile) if config and config.solver_profile else None
    installation=None
    if profile:
        path=Path(profile.bashrc) if profile.bashrc else None
        stat=path.stat() if path and path.is_file() else None
        installation={'profile':profile.key,'version':profile.openfoam_version,
                      'bashrc_present':bool(stat),'size':stat.st_size if stat else None,
                      'mtime_ns':stat.st_mtime_ns if stat else None}
    with store.db() as connection:
        record=next((row for row in store.rows(connection,'case') if row['path']==str(case)),None)
        report=store.get(connection,'inspection',record['case_id']) if record else None
    report=report or {}
    basis={'input_revision':case_access.revision(case),'study':study_basis(case),'installation':installation,
           'inspection':{key:report.get(key) for key in ('input_revision','evidence_revision','checked_at')}}
    return basis,store.digest(json.dumps(basis,sort_keys=True))


def prepare(row):
    from core import plugin_workspace as store
    target_key(row['target']['id'])
    basis,digest=current_basis(store.resolve_case(row['case_id']))
    return {'basis':basis,'basis_hash':digest,'assessment':None,
            'guidance':'Inspect this exact Case, requested status and saved evidence. Browser observations are context, not verified facts. Read current inspection, configuration, native files and version capabilities as needed. Explain up to three root causes and concrete next steps using stage_status_assessment. State unknowns and inference. Advice never clears guards or authorizes edits, mesh or solver runs.'}


def latest(case,target_id):
    from core import plugin_workspace as store
    target_key(target_id)
    with store.db() as connection:record=store.get(connection,'status_assessment',str(case)+':'+target_id)
    if not record:return {'status':'absent','assessment':None}
    _,digest=current_basis(case)
    return {**record,'status':'stale' if digest!=record['basis_hash'] else 'current',
            'scope':'Codex advice only; execution guards and native validation are separate.'}


def operate(identity,operation):
    from core import case_access, plugin_workspace as store, settings_suggestions as suggestions
    value=Assessment.model_validate(operation['action']['assessment']).model_dump(mode='json')
    case=store.resolve_case(operation['case_id']);key=identity+':'+operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            prior=store.get(connection,'operation',key)
            if store.get(connection,'creation',key):store.fail(409,'request_id_conflict','Request ID was used for Case creation')
        if prior:
            if prior['request']!=operation:store.fail(409,'request_id_conflict','Use a new operation ID for different advice')
            return prior
        case_access.check_revision(case,operation['expected_revision'])
        row=suggestions.read(value['suggestion_request_id'],operation['case_id'])
        context=row.get('status_assessment')
        if not context:store.fail(422,'status_reference_required','Read an exact status reference first')
        if row['status'] not in ('pending','advice_ready'):store.fail(410,'status_request_closed','Create a new status reference')
        if row['stale'] or context.get('basis_stale') or context['basis_hash']!=value['basis_hash']:
            store.fail(409,'status_basis_stale','Inputs or evidence changed; request a fresh assessment')
        if context['assessment'] and context['assessment']!=value:
            store.fail(409,'status_assessment_immutable','Create a new reference for revised advice')
        record={'assessment':value,'case_id':row['case_id'],'target_id':target_key(row['target']['id']),
                'basis_hash':context['basis_hash'],'base_revision':row['base_revision'],
                'observation':row['target_context']['details'],'draft_hash':row['draft_hash'],
                'draft_dirty':row['draft_dirty'] or row['source_dirty'],'at':time.time(),'request_created_at':row['created_at']}
        result={'status':'status_assessment_staged','operation_id':str(uuid4()),'identity_id':identity,
                'at':record['at'],'request':operation,'case_id':row['case_id'],
                'revision':row['base_revision'],'case_inputs_changed':False,'native_validation':False}
        if operation.get('preview'):return {**result,'status':'validated','persisted':False}
        with store.db() as connection:previous=store.get(connection,'status_assessment',str(case)+':'+record['target_id'])
        if previous and previous['request_created_at']>record['request_created_at']:
            store.fail(409,'status_assessment_superseded','A newer requested assessment is already available')
        row['status_assessment']['assessment']=value
        row.update(status='advice_ready',closed_at=time.time())
        with store.db() as connection:
            store.put(connection,'settings_request',row['suggestion_request_id'],row)
            store.put(connection,'status_assessment',str(case)+':'+record['target_id'],record)
            store.put(connection,'operation',key,result)
            suggestions.trim_closed(connection,row)
        return result
