"""Reproducible, fixed-size channel acceptance experiment. See PARAMETER_STUDIES.md."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

SPEEDS = {'DP1': 0.01, 'DP2': 0.02, 'DP3': 0.03, 'repeat': 0.02}
MONITORS = {
    'inletQ': ('boundary_xmin', 'sum', 'phi'),
    'outletQ': ('boundary_xmax', 'sum', 'phi'),
    'inletP': ('boundary_xmin', 'areaAverage', 'p'),
    'outletP': ('boundary_xmax', 'areaAverage', 'p'),
}
STEPS = 3000
DT = 0.02
RHO = 1000.0


def inputs(speed):
    from core.channel_teaching import configuration
    from core.case_preparation import pimple_files
    config = configuration('constant_uniform')
    config.inlet_function.time_values_s_mps = [(0., speed)]
    inlet = next(b for b in config.boundaries if b.name == config.inlet_function.patch)
    inlet.parameters['velocity'].value = [speed, 0, 0]
    for key, value in dict(mesh_cells=[48, 16, 8], end_time=STEPS*DT, delta_t=DT, write_interval=5.).items():
        config.parameters[key].value = value
    config = type(config).model_validate(config.model_dump(mode='json'))
    files = pimple_files(config)
    functions = []
    for name, (patch, operation, field) in MONITORS.items():
        functions.append(f"""    {name}
    {{
        type surfaceFieldValue;
        libs (fieldFunctionObjects);
        regionType patch;
        name {patch};
        operation {operation};
        fields ({field});
        writeFields false;
        writeControl timeStep;
        writeInterval 1;
        writePrecision 12;
        log false;
    }}""")
    files['system/controlDict'] += '\nfunctions\n{\n' + '\n'.join(functions) + '\n}\n'
    return config, files


def hashes(root):
    paths = sorted(p for p in root.rglob('*') if p.is_file() and p != root/'receipt.json')
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    for name, speed in SPEEDS.items():
        case = root/name
        config, files = inputs(speed)
        for key, value in files.items():
            (case/key).parent.mkdir(parents=True, exist_ok=True)
            (case/key).write_text(value)
        (case/'configuration.json').write_text(config.model_dump_json(indent=2))
    (root/'inputs.json').write_text(json.dumps({name: hashes(root/name) for name in SPEEDS}, indent=2))


def solve(root):
    if os.environ.get('WM_PROJECT_VERSION') != 'v2206':
        raise ValueError('Source stock OpenFOAM v2206 before running this experiment')
    manifest = json.loads((root/'inputs.json').read_text())
    for name in ('DP2', 'DP1', 'DP3', 'repeat'):
        case = root/name
        before = hashes(case)
        if before != manifest[name] or (case/'receipt.json').exists():
            raise ValueError(f'{name}: expected an untouched prepared input directory')
        started = time.time()
        print(name, 'started', flush=True)
        for tool in ('blockMesh', 'checkMesh', 'pimpleFoam'):
            args = [tool, '-allGeometry', '-allTopology'] if tool == 'checkMesh' else [tool]
            log = case/('log.' + tool)
            with log.open('x') as out:
                subprocess.run(args, cwd=case, env=dict(os.environ, PWD=str(case)),
                               stdout=out, stderr=subprocess.STDOUT, timeout=300, check=True)
            if tool == 'checkMesh' and 'Mesh OK.' not in log.read_text():
                raise ValueError(f'{name}: checkMesh failed')
        after = hashes(case)
        if any(after.get(key) != value for key, value in before.items()):
            raise ValueError('Solver inputs changed')
        (case/'receipt.json').write_text(json.dumps(dict(started=started, finished=time.time(),
            version=os.environ['WM_PROJECT_VERSION'], host=os.uname().nodename, files=after), indent=2))
        print(name, 'completed', round(time.time()-started, 2), 'seconds', flush=True)


def visualize(root):
    """Export on the solver host, leaving the four completed runs unchanged."""
    import shutil
    import tempfile
    if os.environ.get('WM_PROJECT_VERSION') != 'v2206':
        raise ValueError('Source stock OpenFOAM v2206 before exporting')
    output = root.parent/'visuals'
    output.mkdir()
    for name in ('DP1', 'DP2', 'DP3'):
        source = root/name
        receipt = json.loads((source/'receipt.json').read_text())
        if hashes(source) != receipt['files']:
            raise ValueError('Run changed before VTK conversion')
        with tempfile.TemporaryDirectory(dir=output) as temp:
            work = Path(temp)/('channel_flow_' + name)
            shutil.copytree(source, work)
            dest = output/name
            dest.mkdir()
            for folder, args in [('meshVTK', ['-constant', '-time', 'constant', '-no-fields']), ('VTK', ['-noZero'])]:
                with (dest/('log.' + folder)).open('x') as out:
                    subprocess.run(['foamToVTK', '-noFunctionObjects', '-name', folder, *args], cwd=work,
                                   env=dict(os.environ, PWD=str(work)), stdout=out, stderr=subprocess.STDOUT,
                                   check=True, timeout=180)
                shutil.move(work/folder, dest/folder)
            record = {'files': hashes(dest), 'run': hashlib.sha256((source/'receipt.json').read_bytes()).hexdigest()}
            (dest/'receipt.json').write_text(json.dumps(record, indent=2))
            print(name, len(list((dest/'VTK').glob('*/internal.vtu'))), 'snapshots', flush=True)


SUMMARY = 'postProcessing/channelStudy/0/window.dat'
DEPENDENCIES = {key: f'postProcessing/{key}/0/surfaceFieldValue.dat' for key in MONITORS}


def monitor(path, key):
    rows = path.read_text().splitlines()
    patch, operation, field = MONITORS[key]
    if not any(f'patch {patch}' in line for line in rows[:5]) or not any(
            f'{operation}({field})' in line for line in rows[:5]):
        raise ValueError(f'Wrong monitor definition: {path}')
    series = []
    for line in rows:
        if not line.strip() or line.startswith('#'):
            continue
        t, value = map(float, line.split())
        if not math.isfinite(value) or not math.isclose(t, (len(series)+1)*DT, abs_tol=1e-10, rel_tol=0):
            raise ValueError(f'Non-finite or misaligned series: {path}')
        series.append(value)
    if len(series) != STEPS:
        raise ValueError(f'Incomplete series: {path}')
    return series


def evaluate(case, speed):
    from core.case_check import mesh_log_evidence
    receipt = json.loads((case/'receipt.json').read_text())
    if receipt['version'] != 'v2206' or hashes(case) != receipt['files']:
        raise ValueError(f'{case.name}: changed or missing remote evidence')
    config, expected = inputs(speed)
    if any((case/path).read_bytes() != content.encode() for path, content in expected.items()) or (
            json.loads((case/'configuration.json').read_text()) != json.loads(config.model_dump_json())):
        raise ValueError(f'{case.name}: input does not match the fixed study design')
    mesh = mesh_log_evidence((case/'log.checkMesh').read_text())
    log = (case/'log.pimpleFoam').read_text()
    steps = re.findall(r'(?m)^Time = (\S+)$', log)
    if (not mesh['check_mesh_ok'] or mesh['cells'] != 6144 or 'FOAM FATAL' in log or
            not log.rstrip().endswith('End') or len(steps) != STEPS or float(steps[-1]) != DT*STEPS or
            not all((case/'60'/key).is_file() for key in ('U','p','phi'))):
        raise ValueError(f'{case.name}: incomplete solver or mesh evidence')
    table = {key: monitor(case/file, key) for key, file in DEPENDENCIES.items()}
    dp = [(a-b)*RHO for a, b in zip(table['inletP'], table['outletP'])]
    window = round(5/DT)
    pressure = math.fsum(dp[-window:])/window
    previous = math.fsum(dp[-2*window:-window])/window
    inlet = table['inletQ'][-window:]
    outlet = table['outletQ'][-window:]
    if min(outlet) <= 0 or max(inlet) >= 0 or min(pressure, previous) <= 0:
        raise ValueError('Unexpected direction or pressure loss')
    flow = math.fsum(outlet)*60000/window
    balance = max(abs((a+b)/a) for a,b in zip(inlet, outlet))
    drift = abs(pressure/previous-1)
    if balance >= 0.005 or drift >= 0.01 or abs(flow/(speed*0.04*0.01*60000)-1) >= 0.01:
        raise ValueError(f'{case.name}: balance, pressure drift or flow check failed')
    return dict(flow=flow, pressure=pressure, balance=balance, drift=drift)


def verify(root):
    if any(path.is_symlink() for path in root.rglob('*')):
        raise ValueError('Use an unlinked copy of the experiment')
    values = {name: evaluate(root/name, speed) for name, speed in SPEEDS.items()}
    visuals = root.parent/'visuals'
    if visuals.exists():
        if visuals.is_symlink() or any(p.is_symlink() for p in visuals.rglob('*')):
            raise ValueError('Use an unlinked copy of the visualization data')
        for name in ('DP1', 'DP2', 'DP3'):
            folder = visuals/name
            info = json.loads((folder/'receipt.json').read_text())
            if (info['run'] != hashlib.sha256((root/name/'receipt.json').read_bytes()).hexdigest()
                    or hashes(folder) != info['files']
                    or len(list((folder/'meshVTK').glob('*/internal.vtu'))) != 1
                    or len(list((folder/'VTK').glob('*/internal.vtu'))) != 12):
                raise ValueError(f'{name}: incomplete or mismatched VTK export')
    if abs(values['repeat']['pressure']/values['DP2']['pressure']-1) >= 0.02:
        raise ValueError('Repeated pressure differs by at least 2%')
    print(json.dumps(values, indent=2))
    return values


def save_native_metadata(case, config):
    from api.case import _reconstruct_metadata
    from core.case_configuration import solver_profile_workflow
    metadata = _reconstruct_metadata(case)
    metadata['workflow']['solverConfig'] = solver_profile_workflow(config, None)
    (case/'.viscfd_metadata.json').write_text(json.dumps(metadata, indent=2))


def install_point(source, case, speed):
    from core import jobs, case_access, result_evidence
    import shutil
    shutil.copytree(source, case, symlinks=True)
    values = evaluate(case, speed)
    visuals = source.parent.parent/'visuals'/source.name
    if visuals.exists():
        for key in ('meshVTK', 'VTK'):
            shutil.copytree(visuals/key, case/key)
        shutil.copyfile(visuals/'receipt.json', case/'visualization-receipt.json')
    config, _ = inputs(speed)
    save_native_metadata(case, config)
    receipt = json.loads((case/'receipt.json').read_text())
    revision = case_access.revision(case)
    job = jobs.new(str(case), str(case/'log.pimpleFoam'), kind='channel-study-import',
                   input_revision=revision, stage='importing', remote_host=receipt['host'],
                   remote_started=receipt['started'], remote_finished=receipt['finished'])
    try:
        table = case/SUMMARY
        table.parent.mkdir(parents=True, exist_ok=False)
        table.write_text(f"# Time pressure_Pa flow_L_min\n60 {values['pressure']:.15g} {values['flow']:.15g}\n")
        receipts = result_evidence.capture_tables(case)
        if set(receipts) != {*DEPENDENCIES.values(), SUMMARY} or any(
                receipts[key]['sha256'] != receipt['files'][key] for key in DEPENDENCIES.values()):
            raise ValueError('Missing or changed table during transfer')
        case_access.check_revision(case, revision)
        jobs.update_extra(job.id, stage='imported', result={
            'table_receipts': receipts, 'table_dependencies': {SUMMARY: list(DEPENDENCIES.values())},
            'startup_only': False, 'scientific_review': 'pending', 'window_s': [55,60],
            'rho_kg_m3': RHO, 'checks': values})
        jobs.finish(job.id, 0)
    except Exception as exc:
        jobs.finish(job.id, 1, str(exc))
        raise


def install(root):
    from core import case_access, case_paths, custom_systems, simulation_plan, parameter_studies as study
    from core.actions import ACTION_CATALOG
    from core.harness_context import load_selection, stage_prompt
    from core.project_diagrams import status
    from core.plugin_workspace import SUPPORTED
    values = verify(root)
    if 'parameter_study' not in ACTION_CATALOG or 'parameter_study' not in SUPPORTED:
        raise ValueError('Parameter study action unavailable')
    parent = case_paths.DEFAULT_CASES_ROOT
    if not os.environ.get('PREPFOAM_CASES_ROOT') or not os.environ.get('PREPFOAM_JOB_DB'):
        raise ValueError('Select the installation Case root and its job database explicitly')
    case = parent/'channel_flow_study'
    targets = {name: parent/('channel_flow_' + name) for name in SPEEDS if name != 'repeat'}
    if any(p.exists() or p.is_symlink() for p in (case, *targets.values())):
        raise FileExistsError('Refusing to overwrite an existing study or point')
    config, files = inputs(0.02)
    case.mkdir()
    for path, content in files.items():
        (case/path).parent.mkdir(parents=True, exist_ok=True)
        (case/path).write_text(content)
    save_native_metadata(case, config)
    plan = simulation_plan.PlanDocument(title='Channel flow · 三工况压降比较',
        summary='比较三个入口速度下的出口流量与压降。基准算例只保存输入，计算结果分别保留在三个设计点中。',
        objectives='在出口流量至少 0.45 L/min 的设计点中选择平均压降最低的一项。',
        geometry_scope='300 × 40 × 10 mm 矩形流道，+X 方向均匀入口，出口运动学压力为零，四壁无滑移。',
        modeling_plan='OpenFOAM v2206 pimpleFoam · 层流 · 48 × 16 × 8 · Δt = 0.02 s · 60 s。水的运动黏度 1e-6 m²/s，换算密度取 1000 kg/m³。',
        validation_plan='比较 (50,55] 和 (55,60] s 压降均值，变化小于 1%。末段通量不平衡小于 0.5%，流量误差小于 1%，DP2 重复偏差小于 2%。')
    simulation_plan.save_plan(case, plan, simulation_plan.read_plan(case)['revision'])
    revision = case_access.revision(case)
    for name, path in targets.items():
        install_point(root/name, path, SPEEDS[name])
    for path in (case, *targets.values()):
        print(path.name, stage_prompt(load_selection(path))[:150], status(path)['capture_recipe']['available_sources'])
    instance = 'channel_study'

    def action(mode, **kwargs):
        return study.dispatch(case, dict(mode=mode, instance_id=instance, **kwargs), revision)

    catalog = action('catalog')
    action('create', project_revision=catalog['project_revision'], title='Channel flow', position=[83, 45])
    project = custom_systems.read_project(case)
    project['document']['links'].append({'source': 'foam-generic-case-out', 'target': instance + ':case'})
    custom_systems.save_project(case, project['document'], project['revision'], revision)
    parameters = [dict(id='speed', name='Inlet speed', unit='m/s', values=list(SPEEDS.values())[:3],
                       configuration_path='boundaries.boundary_xmin.parameters.velocity.value.0')]
    points = action('grid', parameters=parameters)['points']
    current = action('read')
    for point, name in zip(points, targets):
        point['name'] = name
    definition = current['definition']
    definition.update(parameters=parameters, points=points, notes=plan.validation_plan, metrics=[
        dict(id='dp', name='Pressure drop', unit='Pa', path=SUMMARY, series='pressure_Pa', goal='minimize'),
        dict(id='q', name='Outlet flow', unit='L/min', path=SUMMARY, series='flow_L_min', lower=0.45)])
    current = action('save', definition=definition, document_revision=current['document_revision'])
    for point in points:
        path = targets[point['name']]
        current = action('bind', document_revision=current['document_revision'], point_id=point['id'],
                         target_case_path=str(path), target_revision=case_access.revision(path))
    observed = action('read')
    print(json.dumps(observed['summary']))
    if observed['summary']['screening_point_id'] != points[1]['id'] or observed['summary']['comparable'] != 3:
        raise ValueError('Inspect saved points, parameters and evidence')
    write_report(case, observed, values)
    return observed


def write_report(case, observed, values):
    from core import study_documents as reports
    rows = observed['rows']
    winner = next(r for r in rows if r['id'] == observed['summary']['screening_point_id'])
    findings = []
    for row in rows:
        key = row['name']
        result = values[key]
        findings.append(f"{key}    {row['values']['speed']:.2f} m/s    {result['flow']:.3f} L/min    "
                        f"{result['pressure']:.6f} Pa    " + ('满足流量约束' if row['feasible'] else '流量不足'))
    findings.append(f"DP2 独立重算压降 {values['repeat']['pressure']:.6f} Pa。")
    findings.append(f"末段最大流量不平衡 {max(v['balance'] for v in values.values()):.3g}，"
                    f"最大相邻窗口压降相对变化 {max(v['drift'] for v in values.values()):.3g}。")
    for row in rows:
        findings.append(f"{Path(row['case_path']).name} · {row['task']['job_id']}\n"
                        f"输入版本 {row['input_revision']}\n比较表 {row['metrics']['dp']['data_fingerprint']}")
    document = dict(title='Channel flow · 三工况压降比较',
        summary=f"在出口流量至少 0.45 L/min 的条件下，{winner['name']} 的压降最低。"
                "基准算例保存研究设计，以下结果来自三个独立算例。此报告冻结了生成时的约束与结果。",
        method="OpenFOAM v2206 · pimpleFoam · 6,144 cells · 0–60 s · Δt = 0.02 s。四壁无滑移。"
               "取 (55,60] s 的 250 个等间隔样本，出口 phi 求和并换算为 L/min。进出口面积平均 p 之差乘以 1000 kg/m³ 得到压降。"
               "对照 (50,55] s，检查相邻窗口压降变化、质量守恒以及重复工况。"
               "各点原始记录位于 postProcessing/{inletQ,outletQ,inletP,outletP}/0/surfaceFieldValue.dat 和 log.pimpleFoam。",
        findings='\n\n'.join(findings), limitations="仅比较已计算的三个速度，单一网格与步长，未做网格或时间步独立性验证。"
            "修改算例或约束后，请以参数研究中重新核对的结果为准。",
        conclusion=f"初筛建议入口速度 {winner['values']['speed']:.2f} m/s，流量 {winner['metrics']['q']['value']:.3f} L/min，"
                   f"平均压降 {winner['metrics']['dp']['value']:.6f} Pa。")
    original = reports.read_document(case, 'report')
    draft = reports.save_document(case, 'report', document, original['revision'])
    snapshot = reports.freeze_report(case, observed['input_revision'], draft['revision'])
    print('report', snapshot['id'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'solve', 'visualize', 'verify', 'install'])
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    {'prepare': prepare, 'solve': solve, 'visualize': visualize, 'verify': verify, 'install': install}[args.action](args.root.resolve())
