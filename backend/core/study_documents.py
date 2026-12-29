"""Evidence-frozen reports and reviewed, scoped knowledge; no simulation dispatch."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from core import case_access, jobs
from core.case_documents import document_revision, read_bytes, write_bytes
from core.case_paths import safe_case_file

REPORT_ID = r'^[a-f0-9]{32}$'
DOC_FILES = {'report': '.prepfoam/report-draft.json', 'knowledge': '.prepfoam/knowledge.json'}


class ReportDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field('', max_length=160)
    summary: str = Field('', max_length=4000)
    method: str = Field('', max_length=16000)
    findings: str = Field('', max_length=16000)
    limitations: str = Field('', max_length=16000)
    conclusion: str = Field('', max_length=16000)


class KnowledgeEntry(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=160)
    applicability: str = Field(min_length=1, max_length=4000)
    observation: str = Field('', max_length=8000)
    recommendation: str = Field('', max_length=8000)
    limitations: str = Field('', max_length=4000)
    review: Literal['draft', 'reviewed', 'rejected'] = 'draft'
    reviewer: str = Field('', max_length=160)
    report_id: str = Field(pattern=REPORT_ID)
    evidence_paths: list[str] = Field(default_factory=list, max_length=40)
    tags: list[str] = Field(default_factory=list, max_length=20)


class KnowledgeDocument(BaseModel):
    model_config = ConfigDict(extra='forbid')
    entries: list[KnowledgeEntry] = Field(default_factory=list, max_length=100)


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def postprocessing_evidence(case: Path) -> tuple[dict,dict]:
    from core.case_inspection import bounded_read
    root=case/'postProcessing'
    if root.is_symlink():raise HTTPException(403,'Output evidence cannot follow symbolic links')
    candidates=[];count=0;truncated=False
    for directory,dirs,names in os.walk(root,followlinks=False):
        for name in dirs+names:
            count+=1
            if (Path(directory)/name).is_symlink():raise HTTPException(403,'Output evidence cannot follow symbolic links')
            if count>2000:truncated=True;break
        if truncated:break
        for name in names:
            path=Path(directory)/name
            if path.suffix.lower() not in {'','.dat','.csv','.txt','.json','.xy'} or not path.is_file():continue
            info=path.stat()
            if info.st_size<=4_000_000:candidates.append((info.st_mtime_ns,path,info))
    result={}
    for _,path,info in sorted(candidates,key=lambda row:(row[0],str(row[1])),reverse=True)[:20]:
        relative=path.relative_to(case).as_posix()
        data=bounded_read(case,relative,4_000_000)
        after=path.stat()
        if (info.st_size,info.st_mtime_ns,info.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
            raise HTTPException(409,'Output evidence changed during capture; retry after the current write')
        if b'\0' in data:continue
        result[relative]={'sha256':hashlib.sha256(data).hexdigest(),'size':len(data),
                          'tail':data[-8000:].decode(errors='replace'),'scope':'Saved output, not independently validated convergence'}
    return result,{'inspected_entry_limit':2000,'retained_file_limit':20,'truncated':truncated or len(candidates)>20}


def model_for(kind):
    if kind not in DOC_FILES:
        raise HTTPException(400, 'Unknown study document kind')
    return ReportDocument if kind == 'report' else KnowledgeDocument


def read_document(case: Path, kind: str) -> dict:
    model = model_for(kind)
    data = read_bytes(case, DOC_FILES[kind])
    base = {'revision': document_revision(data), 'document': model().model_dump(), 'updated_at': '', 'status': 'empty'}
    if not data:
        return base
    try:
        record = json.loads(data)
        if record['schema_version'] != 1:
            raise ValueError('Unsupported document schema')
        return {**base, 'document': model.model_validate(record['document']).model_dump(mode='json'), 'updated_at': record['updated_at'], 'status': 'authored'}
    except (ValueError, KeyError, TypeError):
        return {**base, 'status': 'invalid', 'detail': 'Invalid saved document is retained. Export it before replacing.'}


def report_record(case: Path, report_id: str) -> dict:
    if not re.fullmatch(REPORT_ID, report_id):
        raise HTTPException(400, 'Invalid report identity')
    data = read_bytes(case, f'.prepfoam/reports/{report_id}.json')
    if not data:
        raise HTTPException(404, 'Report is not available in this Case')
    try:
        record = json.loads(data)
        if record['id'] != report_id or record['schema_version'] != 1:
            raise ValueError('Invalid report identity')
        ReportDocument.model_validate(record['document'])
        if hashlib.sha256(json.dumps(record['evidence'],sort_keys=True,separators=(',',':')).encode()).hexdigest() != record['evidence_sha256']:
            raise ValueError('Frozen evidence changed')
        return record
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, 'Report record is invalid or its evidence changed')


def save_document(case: Path, kind: str, document: dict, expected: str) -> dict:
    model = model_for(kind).model_validate(document)
    with case_access.case_lock(case):
        if kind == 'knowledge':
            for entry in model.entries:
                report = report_record(case, entry.report_id)
                if any(p not in report['evidence']['files'] and p not in report['evidence'].get('artifacts',{}) for p in entry.evidence_paths):
                    raise HTTPException(422, 'Knowledge evidence must identify a file frozen in its source report')
                if entry.review == 'reviewed' and not entry.reviewer.strip():
                    raise HTTPException(422, 'Reviewed knowledge requires a named reviewer')
        record = {'schema_version':1, 'updated_at':now(), 'document':model.model_dump(mode='json')}
        write_bytes(case,DOC_FILES[kind],(json.dumps(record,ensure_ascii=False,indent=2)+'\n').encode(),expected)
        return read_document(case,kind)


def snapshot(case: Path, expected_revision: str) -> dict:
    from core.case_context import _source_files
    from core.case_fields import literal_dictionary, native_regions
    from core.case_inspection import inventory, bounded_read
    case_access.check_revision(case,expected_revision)
    before = inventory(case)
    sources = _source_files(case)
    if len(sources)>2000 or sum(p.stat().st_size for p in sources)>96_000_000:
        raise HTTPException(413,'Select a smaller bounded input snapshot for this report')
    files={}
    for path in sources:
        rel=path.relative_to(case).as_posix()
        files[rel]=hashlib.sha256(bounded_read(case,rel,64_000_000)).hexdigest()
    logs={}
    for rel in ('log.solver.txt','log.checkMesh','log.chtMultiRegionSimpleFoam'):
        path=safe_case_file(case,rel)
        if path.is_file():
            logs[rel]={'tail':bounded_read(case,rel,16000,tail=True).decode('utf-8',errors='replace'),'scope':'Saved log tail; not a convergence certificate'}
    recent=jobs.latest_for_case(case)
    run={k:v for k,v in asdict(recent).items() if k in {'id','status','started_at','finished_at','return_code','error','mpi_ranks'}} if recent else None
    control,_=literal_dictionary(case,'system/controlDict')
    native={}
    for path in sources:
        rel=path.relative_to(case).as_posix()
        if path.name in {'controlDict','thermophysicalProperties','regionProperties','turbulenceProperties','momentumTransport'}:
            values, unresolved=literal_dictionary(case,rel)
            native[rel]={'values':{'.'.join(k):v for k,v in values.items()},'unresolved':unresolved}
    from core.case_fields import field_time, field_catalog
    from core.case_configuration import read_config
    from core.solvers import get_solver
    config=read_config(case)
    preset=get_solver(config.solver_profile) if config and config.solver_profile else None
    regions=native_regions(case)
    results=[field_catalog(case,region=r['name'],time_name='latest') for r in regions] if regions else [field_catalog(case,time_name='latest')]
    artifacts,artifact_scan=postprocessing_evidence(case)
    from core.post_processing import frozen as frozen_post_processing, DOCUMENT as POST_PROCESSING_DOCUMENT
    post_processing, post_processing_artifacts = frozen_post_processing(case)
    artifacts.update(post_processing_artifacts)
    if read_bytes(case,POST_PROCESSING_DOCUMENT):
        files[POST_PROCESSING_DOCUMENT]=post_processing['plan']['revision']
    for catalog in results:
        if catalog['time_name'] in {'0','0.orig'}:continue
        for row in catalog['fields']:
            rel=row['relative_path'];path=safe_case_file(case,rel)
            if path.is_file() and path.stat().st_size<=4_000_000 and len(artifacts)<40:
                artifacts[rel]={'sha256':hashlib.sha256(bounded_read(case,rel,4_000_000)).hexdigest(),'size':path.stat().st_size}
    verification=None
    if recent and recent.extra.get('kind')=='cht-verification':
        from core.cht_verification import status as cht_status
        observed=cht_status(case,recent.id)
        verification={k:observed[k] for k in ('job_id','status','input_revision','current','summary','error')}
        if observed['summary']:
            rel=f'.prepfoam/results/cht/{recent.id}/verification.json'
            artifacts[rel]={'sha256':hashlib.sha256(read_bytes(case,rel)).hexdigest(),'scope':'Bounded native thermal verification receipt'}
    geometry=safe_case_file(case,'geometry/active.json')
    geometry_hash=hashlib.sha256(read_bytes(case,'geometry/active.json')).hexdigest() if geometry.is_file() else None
    from core.case_schematic import observe as observe_schematic
    schematic=observe_schematic(case)
    from core.project_diagrams import frozen as frozen_diagrams, MANIFEST as DIAGRAM_MANIFEST
    diagrams=frozen_diagrams(case)
    for rel in [DIAGRAM_MANIFEST]+([f'.prepfoam/project-diagrams/bundles/{diagrams["delivery"]["bundle"]}.json'] if diagrams['record'] else []):
        raw=read_bytes(case,rel)
        if raw:files[rel]=hashlib.sha256(raw).hexdigest()
    if diagrams['record']:
        from core.project_diagrams import image_asset
        for capture in diagrams['record'].get('captures',{}).values():
            image_asset(case,capture['sha256'])
            files[f'.prepfoam/project-diagrams/assets/{capture["sha256"]}.png']=capture['sha256']
    if hashlib.sha256(read_bytes(case,DIAGRAM_MANIFEST)).hexdigest()!=diagrams['delivery']['document_revision']:
        raise HTTPException(409,'Diagram delivery changed during report capture; read it again')
    files.update(schematic['source_files'])
    for relative,digest in schematic['source_files'].items():
        if hashlib.sha256(bounded_read(case,relative,8_000_000)).hexdigest()!=digest:
            raise HTTPException(409,'Schematic source changed during capture; retry after the current write')
    if before!=inventory(case):
        raise HTTPException(409,'Saved evidence changed during capture; retry after the active write finishes')
    if hashlib.sha256(read_bytes(case,POST_PROCESSING_DOCUMENT)).hexdigest()!=post_processing['plan']['revision']:
        raise HTTPException(409,'Post-processing definitions changed during capture; retry')
    case_access.check_revision(case,expected_revision)
    return {'captured_at':now(),'input_revision':expected_revision,'files':files,'geometry_active_sha256':geometry_hash,
            'application':control.get(('application',)),'regions':regions,'run':run,'logs':logs,
            'configuration':config.model_dump(mode='json') if config else None,'native':native,'schematic':schematic,'project_diagrams':diagrams,
            'environment':{'profile':config.solver_profile if config else None,'version':preset.openfoam_version if preset else None,
                           'runtime_present':preset.available() if preset else None,'scope':'Installation presence, not executable qualification'},
            'result_fields':results,'artifacts':artifacts,'artifact_scan':artifact_scan,'thermal_verification':verification,
            'post_processing':post_processing,
            'results_status':('thermal_verification_available' if verification['current'] else 'stale_thermal_verification') if verification and verification['summary'] else 'artifacts_present_unvalidated' if artifacts else 'no_result_fields',
            'qualification':'Frozen saved inputs and available records; no tool was run and no convergence claim is inferred.'}


def freeze_report(case: Path, expected_revision: str, draft_revision: str) -> dict:
    with case_access.case_lock(case):
        draft=read_document(case,'report')
        if draft['revision']!=draft_revision or draft['status']=='invalid':
            raise HTTPException(409,'Save and review the current report draft before freezing evidence')
        evidence=snapshot(case,expected_revision)
        report_id=uuid4().hex
        record={'schema_version':1,'id':report_id,'created_at':now(),'case_name':case.name,'document':draft['document'],
                'evidence':evidence,'evidence_sha256':hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
        encoded=(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n').encode()
        from core.case_documents import LIMIT
        if len(encoded)>LIMIT:
            raise HTTPException(413, f'Frozen evidence needs {len(encoded):,} bytes; the report limit is {LIMIT:,}. Reduce linked output histories before retrying. The report draft is retained.')
        write_bytes(case,f'.prepfoam/reports/{report_id}.json',encoded,document_revision(b''))
        return record


def list_reports(case: Path) -> list[dict]:
    root=safe_case_file(case,'.prepfoam/reports')
    rows=[]
    if root.is_dir():
        children=list(root.iterdir())
        if len(children)>200:
            raise HTTPException(413,'Report history exceeds the bounded list limit')
        for path in children:
            if path.suffix=='.json' and re.fullmatch(REPORT_ID,path.stem):
                record=report_record(case,path.stem)
                rows.append({'id':record['id'],'title':record['document']['title'] or record['case_name'],'created_at':record['created_at'],'input_revision':record['evidence']['input_revision']})
    return sorted(rows,key=lambda r:r['created_at'],reverse=True)


def render_report(record: dict,case: Path | None=None) -> str:
    from core.case_guide import CSS
    text=lambda value:escape(str(value))
    doc=record['document']; evidence=record['evidence']
    sections=''.join(f'<section id="{key}"><h2>{label}</h2><p class="plan-prose">{text(doc[key] or "Not recorded")}</p></section>' for key,label in [('summary','Summary'),('method','Method'),('findings','Findings'),('limitations','Limitations'),('conclusion','Conclusion')])
    if evidence.get('project_diagrams'):
        from core.project_diagrams import render_frozen
        from core.case_schematic import render as render_schematic
        fallback=render_schematic(evidence['schematic']) if not evidence['project_diagrams'].get('record') and evidence.get('schematic') else ''
        sections='<section id="schematic"><h2>Frozen project diagrams</h2>'+render_frozen(evidence['project_diagrams'],case)+fallback+'</section>'+sections
    elif evidence.get('schematic'):
        from core.case_schematic import render as render_schematic
        sections='<section id="schematic"><h2>Frozen configuration sketch</h2>'+render_schematic(evidence['schematic'])+'</section>'+sections
    links=''.join(f'<a href="#{key}">{label}</a>' for key,label in [('summary','Summary'),('method','Method'),('findings','Findings'),('limitations','Limitations'),('conclusion','Conclusion'),('evidence','Frozen evidence')])
    if evidence.get('schematic'):
        links='<a href="#schematic">Configuration sketch</a>'+links
    source_rows=''.join(f'<tr><th>{text(name)}</th><td><code>{text(digest)}</code></td></tr>' for name,digest in evidence['files'].items())
    processing=evidence.get('post_processing')
    if processing and processing['plan']['document']['quantities']:
        rows=[]
        for quantity in processing['plan']['document']['quantities']:
            output=processing['outputs'].get(quantity['table_id'])
            source=output['path'] if output and output['status']=='observed' else 'Saved intent · no linked output observed'
            details=''
            if output and output['status']=='observed':
                data=output['data']
                selected=[s for s in data['series'] if not quantity.get('series') or s['name']==quantity['series']]
                values='; '.join(f'{s["name"]}: {s["points"][-1][1]:.6g} at {s["points"][-1][0]:.6g}' for s in selected if s['points']) or 'Selected native column was not retained in this bounded snapshot'
                provenance='Historical inputs' if output['current'] is False else 'Saved source' if output['current'] is True else 'Input-to-output provenance unverified'
                bound=' · bounded prefix' if data.get('head_only') else ' · bounded tail' if data['tail_only'] else ''
                omitted=f'<p>{data["omitted_series"]} additional native series omitted from this snapshot.</p>' if data.get('omitted_series') else ''
                details=f'<p>{text(values)}</p><p>{text(data["axis"])} · {provenance}{bound}</p>'+omitted
            rows.append(f'<tr><th>{text(quantity["name"])}</th><td>{text(quantity["operation"])} {text(quantity["field"])}</td><td>{text(quantity["unit"] or "Unit not declared")}<p>{text(source)}</p>{details}</td></tr>')
        missing=f'<p>{processing["omitted_links"]} linked tables omitted from this bounded snapshot.</p>' if processing['omitted_links'] else ''
        sections+='<section id="quantities"><h2>Engineering quantities</h2><p>Declared units and operations are saved intent. Values below retain native column names; column-to-quantity meaning requires review.</p>'+missing+'<table>'+''.join(rows)+'</table></section>'
        links+='<a href="#quantities">Engineering quantities</a>'
    logs=''.join(f'<details><summary>{text(name)}</summary><pre><code>{text(row["tail"])}</code></pre></details>' for name,row in evidence['logs'].items())
    logs+='<details><summary>Native settings, environment and thermal evidence</summary><pre><code>'+text(json.dumps({k:evidence.get(k) for k in ('configuration','native','environment','result_fields','artifacts','thermal_verification')},ensure_ascii=False,indent=2))+'</code></pre></details>'
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{text(doc["title"] or record["case_name"])} · Report</title><style>{CSS}\npre{{white-space:pre-wrap;overflow-wrap:anywhere}}.plan-prose{{white-space:pre-wrap}}</style><body><div class="guide-layout"><aside class="guide-sidebar"><a class="guide-brand" href="#top">OPENFOAM WORKBENCH</a><p class="guide-case">{text(record["case_name"])}</p><nav>{links}</nav></aside><div class="guide-content"><header id="top"><p class="eyebrow">FROZEN REPORT · {text(record["created_at"])}</p><h1>{text(doc["title"] or record["case_name"])}</h1><p>{text(evidence["qualification"])}</p><code>Input revision {text(evidence["input_revision"])}</code></header><main>{sections}<section id="evidence"><h2>Frozen evidence</h2><p>Results status: {text(evidence["results_status"])}</p><p>Application: {text(evidence["application"] or "Unknown")}</p><p>Run record: {text(json.dumps(evidence["run"]))}</p><table>{source_rows}</table>{logs}</section><footer>Evidence SHA256 {text(record["evidence_sha256"])} · Report {text(record["id"])}</footer></main></div></div></body></html>'


def knowledge_markdown(document: dict) -> str:
    rows=['# Simulation knowledge','', 'Reference only. Review applicability before changing another Case.','']
    for entry in document['entries']:
        rows.extend([f'## {entry["title"]}', '', *[f'**{key}:** {entry[key]}' for key in ('applicability','observation','recommendation','limitations','review','reviewer','report_id')], '', 'Evidence: '+', '.join(entry['evidence_paths']), ''])
    return '\n'.join(rows)
