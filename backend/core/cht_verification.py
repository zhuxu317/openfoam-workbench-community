"""Isolated, bounded CHT teaching verification using compiler-owned inputs."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from fastapi import HTTPException

from core import case_access, jobs
from core.case_paths import safe_case_file
from core.cht_plate import PROFILE, inputs, files
from core.solvers import get_solver

KIND = 'cht-verification'
RELATIVE = '.prepfoam/results/cht'


def preview(case: Path) -> dict:
    from core.case_configuration import read_config
    config=read_config(case)
    if not config or config.solver_profile!=PROFILE:
        raise HTTPException(422,'Choose the explicit two-layer CHT teaching configuration')
    values, findings=inputs(config)
    if findings:
        raise HTTPException(422,{'message':'Review CHT teaching inputs','findings':findings})
    preset=get_solver(PROFILE)
    root=Path(preset.bashrc).parent.parent
    api=root/'META-INFO/api-info'
    observed=api.read_text() if preset.available() and api.is_file() else ''
    if not re.search(r'(?m)^api=2306\s*$',observed):
        raise HTTPException(422,'Configure an OpenCFD2306 installation with PREPFOAM_OPENFOAM_CHT_ROOT')
    native=files(config)
    return {'revision':case_access.revision(case),'configuration':config.model_dump(mode='json'),
            'files':native,'hashes':{p:hashlib.sha256(s.encode()).hexdigest() for p,s in native.items()},
            'limits':{'ranks':1,'cells':320,'wall_seconds':120,'iterations':int(values['end_time'])},
            'commands':[['blockMesh','-region','air'],['blockMesh','-region','plate'],['checkMesh','-allRegions','-allTopology','-allGeometry'],['chtMultiRegionSimpleFoam']],
            'scope':'Regenerated two-layer teaching inputs in an independent run folder. Existing native Case inputs and meshes are retained.'}


def start(case: Path, expected_revision: str, request_id: str) -> dict:
    from core.config import PROJECT_ROOT
    with case_access.case_lock(case):
        previous=next((j for j in jobs.all_jobs() if j.case_path==str(case.resolve()) and j.extra.get('kind')==KIND and j.extra.get('request_id')==request_id),None)
        if previous:
            if previous.extra['input_revision']!=expected_revision:
                raise HTTPException(409,'Request identity belongs to another input revision')
            return status(case,previous.id)
        case_access.check_revision(case,expected_revision);case_access.check_idle(case)
        plan=preview(case)
        log=safe_case_file(case,f'{RELATIVE}/logs/{request_id}.log');log.parent.mkdir(parents=True,exist_ok=True)
        job=jobs.new(str(case),str(log),kind=KIND,input_revision=expected_revision,request_id=request_id,
                     configuration=plan['configuration'],limits=plan['limits'])
        script=PROJECT_ROOT/'scripts/cht_verification_job.py'
        try:
            with log.open('xb') as handle:
                process=subprocess.Popen([sys.executable,str(script),job.id],cwd=case,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
            jobs.attach_process(job.id,process.pid,cwd=case,command=f'{script} {job.id}',mpi_ranks=1)
        except Exception as exc:
            jobs.finish(job.id,1,type(exc).__name__)
            raise
        return status(case,job.id)


def status(case: Path, job_id: str | None = None) -> dict:
    job=jobs.get(job_id) if job_id else jobs.latest_for_case(case,kinds={KIND})
    if not job:
        return {'status':'not_run'}
    if job.case_path!=str(case.resolve()) or job.extra.get('kind')!=KIND:
        raise HTTPException(404,'CHT job is not owned by this Case')
    summary_path=safe_case_file(case,f'{RELATIVE}/{job.id}/verification.json')
    summary=json.loads(summary_path.read_text()) if summary_path.is_file() and summary_path.stat().st_size<128_000 else None
    log=Path(job.log_path)
    expected=safe_case_file(case,f'{RELATIVE}/logs/{job.extra["request_id"]}.log')
    tail=''
    if log==expected and expected.is_file():
        with expected.open('rb') as handle:
            handle.seek(max(0,expected.stat().st_size-16000));tail=handle.read(16000).decode(errors='replace')
    return {'job_id':job.id,'request_id':job.extra['request_id'],'status':job.status,'input_revision':job.extra['input_revision'],
            'current':job.extra['input_revision']==case_access.revision(case),'summary':summary,'log_tail':tail,'error':job.error}


def field_values(text: str, patch: str) -> list[float]:
    from openfoam_dict import dictionary_evidence
    entries=dictionary_evidence(text)['entries']
    raw=next((r['value'] for r in entries if r['path']==['boundaryField',patch,'value'] and r['literal']),None)
    if not raw:raise ValueError(f'Missing literal temperature value on {patch}')
    if raw.startswith('uniform '):
        number=float(raw.split(maxsplit=1)[1])
        if not math.isfinite(number):raise ValueError('Non-finite interface temperature')
        return [number]
    match=re.fullmatch(r'nonuniform\s+List\s*<\s*scalar\s*>\s+(\d+)\s*\(([^()]*)\)',raw)
    if not match or not 1 <= int(match[1]) <= 50000:raise ValueError('Unbounded or unsupported interface values')
    numbers=[float(v) for v in match[2].split()]
    if len(numbers)!=int(match[1]) or not all(math.isfinite(v) for v in numbers):raise ValueError('Invalid interface values')
    return numbers


def audit(directory: Path, config) -> dict:
    values, findings = inputs(config)
    if findings:
        raise ValueError('Invalid two-layer teaching configuration')
    iteration = int(values['end_time'])
    expected_flux=(values['hot_temperature']-values['cold_temperature'])/(.01/.025+.01/1)
    expected_temperature=values['hot_temperature']-expected_flux*.01
    fluxes={}
    for region, patch in [('air','air_to_plate'),('plate','plate_to_air')]:
        path=directory/f'postProcessing/{region}/flux_{region}/0/wallHeatFlux.dat'
        lines=path.read_text().splitlines()
        selected = [row for line in lines if (row := line.split()) and row[1:2] == [patch]]
        if not selected or len(selected[-1]) != 5 or float(selected[-1][0]) != iteration or any(
                float(row[0]) >= iteration for row in selected[:-1]):
            raise ValueError(f'Expected one final heat flux for {patch} at iteration {iteration}')
        last = selected[-1]
        fluxes[region]={'minimum_W_m2':float(last[-3]),'maximum_W_m2':float(last[-2]),'integral_W':float(last[-1])}
        if not all(math.isfinite(v) for v in fluxes[region].values()):raise ValueError('Non-finite native heat flux')
    imbalance=abs(fluxes['air']['integral_W']+fluxes['plate']['integral_W'])/max(abs(fluxes['air']['integral_W']),1e-30)
    temperatures={region:field_values((directory/f'{iteration}/{region}/T').read_text(),patch)
                  for region,patch in [('air','air_to_plate'),('plate','plate_to_air')]}
    error=max(abs(v-expected_temperature) for data in temperatures.values() for v in data)
    # wallHeatFlux is positive into the air and negative out of the hot plate.
    flux_error = max(abs(sign * fluxes[region]['integral_W'] / .001 - expected_flux) / expected_flux
                     for region, sign in [('air', 1), ('plate', -1)])
    passed=imbalance<=.01 and flux_error<=.01 and error<=.01
    return {'status':'passed' if passed else 'failed','scope':'Two-layer thermal coupling/conservation only; not general CFD convergence or mechanical FSI.',
            'analytic_heat_flux_W_m2':expected_flux,'analytic_interface_temperature_K':expected_temperature,
            'native_fluxes':fluxes,'interface_temperature_minmax_K':{r:[min(v),max(v)] for r,v in temperatures.items()},
            'relative_interface_imbalance':imbalance,'relative_analytic_flux_error':flux_error,'temperature_error_K':error,
            'tolerances':{'relative_interface_imbalance':.01,'relative_analytic_flux_error':.01,'temperature_error_K':.01}}


def run(job_id: str):
    from core.case_configuration import Configuration
    job=jobs.get(job_id)
    if not job or job.extra.get('kind')!=KIND:raise ValueError('Unknown owned CHT verification job')
    case=Path(job.case_path)
    case_access.check_revision(case,job.extra['input_revision'])
    config=Configuration.model_validate(job.extra['configuration'])
    directory=safe_case_file(case,f'{RELATIVE}/{job.id}')
    directory.mkdir(parents=True,exist_ok=False)
    native=files(config)
    for name,text in native.items():
        target=directory/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
    commands=preview(case)['commands']
    results=[]
    for command in commands:
        label=command[0]+('-'+command[2] if command[0]=='blockMesh' else '')
        print('[stage] '+' '.join(command),flush=True)
        with (directory/('log.'+label)).open('w') as log:
            completed=subprocess.run(['bash','-c','source "$1" "" >/dev/null 2>&1 || exit; cd "$2" || exit; shift 2; exec "$@"','cht-verification',get_solver(PROFILE).bashrc,str(directory),*command],stdout=log,stderr=subprocess.STDOUT,timeout=110)
        results.append({'command':command,'return_code':completed.returncode})
        if completed.returncode:
            print((directory/('log.'+label)).read_text(errors='replace')[-8000:],flush=True)
            raise ValueError(f'{label} failed; inspect the retained native log')
        if command[0]=='checkMesh' and (directory/('log.'+label)).read_text().count('Mesh OK.')!=2:
            raise ValueError('Both physical regions must pass checkMesh')
    summary={**audit(directory,config),'commands':results,'input_revision':job.extra['input_revision'],
             'native_input_hashes':{p:hashlib.sha256(s.encode()).hexdigest() for p,s in native.items()},'limits':job.extra['limits']}
    (directory/'verification.json').write_text(json.dumps(summary,indent=2)+'\n')
    jobs.update_extra(job_id,summary_path=f'{RELATIVE}/{job.id}/verification.json')
    print(json.dumps(summary,indent=2),flush=True)
    if summary['status']!='passed':raise ValueError('Native thermal evidence exceeded the declared tolerances')
