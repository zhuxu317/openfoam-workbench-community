"""Case-owned setup explanations from saved inputs; no execution or inferred defaults."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from core.case_paths import safe_case_file
from core.solvers import get_solver
from core.tutorial_projects import read_project
from core.simulation_plan import PLAN_FILE, read_plan
from openfoam_dict import dictionary_evidence

GUIDE_FILE = '.prepfoam/reports/case-guide.html'
USER_GUIDE = 'https://www.openfoam.com/documentation/user-guide'
TUTORIAL_GUIDE = 'https://www.openfoam.com/documentation/tutorial-guide'
REFERENCES = {
    'general': {'title': 'OpenCFD case structure and tutorial guide', 'url': TUTORIAL_GUIDE,
                'version': 'OpenCFD documentation; select your installed release',
                'reason': 'Learn how 0/, constant/ and system/ form a Case. Select physics before borrowing numerical values.'},
    'channel': {'title': 'Cavity — transient incompressible flow', 'url': TUTORIAL_GUIDE,
                'version': 'Related OpenCFD tutorial; paths and application vary by release',
                'path_hint': 'incompressible/icoFoam/cavity',
                'reason': 'A small transient laminar reference for velocity/pressure fields, time stepping and mesh refinement. Its moving-wall boundary is different from this channel inlet.'},
    'step': {'title': 'pitzDaily — backward-facing-step quickstart', 'url': 'https://doc.openfoam.com/2306/quickstart/',
             'version': 'OpenCFD v2306 documentation', 'path_hint': 'incompressible/simpleFoam/pitzDaily',
             'reason': 'A related separation/reattachment setup. The documented k–epsilon example differs from the Workbench k–omega SST step; review turbulence fields and wall treatment.'},
    'car': {'title': 'motorBike — external-flow tutorial', 'url': TUTORIAL_GUIDE,
            'version': 'Related OpenCFD tutorial; locate the matching release',
            'path_hint': 'incompressible/simpleFoam/motorBike',
            'reason': 'Compare external-domain sizing, surface refinement and force reporting. The simplified teaching car is a different geometry; ground motion, wheel rotation and force reference area need a Case-specific choice.'},
    'cooling': {'title': 'Buoyant heat-transfer tutorials', 'url': TUTORIAL_GUIDE,
                'version': 'Related OpenCFD heat-transfer family; locate the matching release',
                'path_hint': 'heatTransfer/buoyantPimpleFoam',
                'reason': 'Compare gravity, thermophysical properties, temperature and pressure boundary fields. Server heat loads, fans and porous losses need their own mapped sources; a geometric rack does not impose a heat load.'},
    'fire': {'title': 'FM FireFOAM — burningBoxesSuppression', 'url': 'https://github.com/fmglobal/fireFoam',
             'version': 'FM FireFOAM v2306; bundled snapshot commit 3868e9c5a440b76945d169d86437fbe82e0e1063',
             'path_hint': 'tutorials/burningBoxesSuppression/README.md',
             'reason': 'The bundled carton reference covers coupled fuel/film inputs. Use its exact fork, region topology and material provenance; stock fireFoam and a CAD envelope do not reproduce these models.'},
}
PRESET_TOPIC = {'channel-teaching': 'channel', 'backward-step-teaching': 'step',
                'car-aero-tutorial': 'car', 'datacenter-cooling-tutorial': 'cooling', 'fm-cartons-tutorial': 'fire'}
MEANINGS = {
    'end_time': 'Requested stopping horizon. Choose it from the physical event or convergence study; this value alone does not establish convergence.',
    'endTime': 'Stopping value from the native controlDict. For a steady solver interpret it together with its iteration/time convention.',
    'max_iterations': 'Iteration budget for the selected steady adapter; residual and engineering-quantity convergence require separate review.',
    'delta_t': 'Initial transient time step. Check Courant number, model time scales and temporal refinement; adaptive stepping may change the actual step.',
    'deltaT': 'Native initial step or steady pseudo-time increment. Review adjustTimeStep, maxCo and the selected solver convention.',
    'write_interval': 'Output cadence. Its unit depends on the configured writeControl, not on the numeric value alone.',
    'writeInterval': 'Native output cadence interpreted with writeControl (for example timeStep or runTime).',
    'writeControl': 'Selects how output is scheduled; read this before interpreting writeInterval.',
    'maxCo': 'Courant-number target for applicable adaptive transient solvers; not proof that the chosen step is accurate.',
    'mesh_cells': 'Structured cell counts in X/Y/Z. Test mesh independence instead of treating teaching counts as a production mesh.',
    'kinematic_viscosity': 'Kinematic viscosity in m²/s for the declared fluid and temperature. Relate it to velocity and length when checking Reynolds number.',
    'initial_velocity': 'Velocity initial condition, distinct from the inlet boundary condition.',
    'initial_pressure': 'Pressure initial condition. Kinematic pressure and absolute pressure use different units.',
    'turbulence_model': 'Selected closure. Required fields and wall treatment depend on the OpenFOAM distribution and version.',
    'inlet_velocity': 'Inlet speed or vector. Base it on the operating condition and review direction, profile and turbulence inputs.',
    'inlet_temperature': 'Inlet thermal condition. Check units and the chosen thermophysical model.',
    'carton_size': 'Side length of each CAD carton envelope; native fuel regions and material definitions need a separate update.',
    'horizontal_gap': 'Clear horizontal gap between the two carton envelopes.',
    'tier_pitch': 'Centre-to-centre vertical spacing of carton tiers, not their clear vertical gap.',
    'body_length': 'Length of the simplified car body. Wheels retain independent construction positions.',
    'cabin_height': 'Cabin height above the teaching body. Recheck surface quality and downstream mesh after changing it.',
    'rack_height': 'Height of rack envelopes; heat-source and airflow models are separate settings.',
}


def references_for(preset='', application='', profile=''):
    topic = PRESET_TOPIC.get(preset)
    if not topic:
        topic = ('fire' if profile.startswith('fm-') else 'cooling' if application.startswith('buoyant')
                 else 'step' if application == 'simpleFoam' else 'channel' if application in ('pimpleFoam', 'icoFoam') else None)
    keys = [topic, 'general'] if topic else ['general']
    return [{'id': key, **REFERENCES[key]} for key in keys]


def _value(value):
    if value is None:
        return 'Not set'
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)


def observe(case: Path, *, name=None):
    digests, notices = {}, []
    def read(relative, limit=256_000):
        path = safe_case_file(case, relative)
        if not path.is_file():
            return None
        if path.stat().st_size > limit:
            notices.append(f'{relative}: exceeds the guide inspection limit; inspect the source directly.')
            return None
        data = path.read_bytes()
        digests[relative] = hashlib.sha256(data).hexdigest()
        return data.decode('utf-8', errors='replace')
    def document(relative):
        text = read(relative)
        if text is None:
            return {}
        try:
            value = json.loads(text)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
        notices.append(f'{relative}: invalid JSON; values were not inferred.')
        return {}

    config = document('.prepfoam_configuration.json')
    project = read_project(case) or {}
    plan = read_plan(case)
    read(PLAN_FILE)
    if plan['status'] == 'invalid':
        notices.append(plan['detail'])
    read('.prepfoam/project.json', 128_000)
    provenance_path = '.prepfoam/tutorial-source.json'
    provenance = document(provenance_path)
    if not provenance:
        provenance_path = '.prepfoam/tutorial-working-copy.json'
        provenance = document(provenance_path)
    active = document('geometry/active.json')
    revision = active.get('revision', '')
    model = document(f'geometry/revisions/{revision}/model-spec.json') if isinstance(revision, str) and re.fullmatch(r'r\d{6}', revision) else {}
    profile = get_solver(config.get('solver_profile', '')) if isinstance(config.get('solver_profile'), str) else None
    groups = []
    def group(title, rows):
        if rows:
            groups.append({'title': title, 'rows': rows})
    def row(key, value, source, unit='', origin='Saved setting', note=''):
        return {'key': key, 'value': _value(value), 'unit': unit or '', 'source': source, 'origin': origin,
                'meaning': MEANINGS.get(key, 'Review the saved definition and its model/version before changing it.'), 'note': note}
    def parameters(values, prefix):
        result = []
        if not isinstance(values, dict):
            return result
        for key, value in list(values.items())[:500]:
            if isinstance(value, dict) and 'value' in value:
                result.append(row(key, value['value'], prefix + '/' + key, value.get('unit'),
                                  value.get('status', 'Saved setting'), ' · '.join(str(value[k]) for k in ('source', 'note') if value.get(k))))
            else:
                result.append(row(key, value, prefix + '/' + key))
        return result
    group('Simulation parameters', parameters(config.get('parameters'), '.prepfoam_configuration.json#parameters'))
    group('Physics intent', parameters(config.get('intent'), '.prepfoam_configuration.json#intent'))
    for section in ('geometry', 'backward_step', 'inlet_function', 'run_execution', 'solver_selection'):
        if isinstance(config.get(section), dict):
            group(section.replace('_', ' ').title(), parameters(config[section], '.prepfoam_configuration.json#' + section))
    for section in ('boundaries', 'materials', 'ignitors', 'sprinklers', 'monitors'):
        components = config.get(section, [])
        for index, component in enumerate(components[:200] if isinstance(components, list) else []):
            if isinstance(component, dict):
                group(section.title() + ' · ' + str(component.get('name', index)), parameters(component.get('parameters'), f'.prepfoam_configuration.json#{section}/{index}/parameters'))
    group('CAD construction dimensions', parameters((model.get('source') or {}).get('parameters'), f'geometry/revisions/{revision}/model-spec.json#source/parameters'))
    for index, operation in enumerate(model.get('operations', [])[:100]):
        group('CAD feature · ' + str(operation.get('id', index)), parameters(operation, f'geometry/revisions/{revision}/model-spec.json#operations/{index}'))
    provenance_rows = [row(key, value, provenance_path, origin='Initialization provenance')
                       for key, value in provenance.items() if not isinstance(value, (dict, list))]
    group('Initialization source', provenance_rows)
    known = {'schema_version', 'solver_profile', 'notes', 'parameters', 'intent', 'geometry', 'backward_step',
             'inlet_function', 'run_execution', 'solver_selection', 'boundaries', 'materials', 'ignitors', 'sprinklers', 'monitors'}
    group('Additional saved settings', parameters({key:value for key,value in config.items()
                                                   if key not in known and value is not None and value != [] and value != {}}, '.prepfoam_configuration.json'))
    native, native_application = [], ''
    budget, count, row_count = 1_500_000, 0, 0
    for folder in ('system', 'constant', '0', '0.orig'):
        if count >= 80 or row_count >= 600 or budget <= 0:
            break
        base = safe_case_file(case, folder)
        if not base.is_dir():
            continue
        for current, directories, files in os.walk(base, followlinks=False):
            if count >= 80 or row_count >= 600 or budget <= 0:
                break
            directories[:] = sorted(d for d in directories if d not in ('polyMesh', 'triSurface', 'boundaryData') and not (Path(current) / d).is_symlink())
            for filename in sorted(files):
                path = Path(current) / filename
                if path.is_symlink() or path.suffix in ('.gz', '.stl', '.obj', '.glb', '.step', '.brep'):
                    continue
                size = path.stat().st_size
                if count >= 80 or row_count >= 600:
                    notices.append('Native dictionary inspection is bounded to80 files,600 entries and1.5MB. Additional inputs remain in the Case.')
                    break
                if size > 128_000 or size > budget:
                    notices.append('Native dictionary inspection is bounded to80 files,600 entries and1.5MB. Additional inputs remain in the Case.')
                    continue
                relative = path.relative_to(case).as_posix()
                text = read(relative, 128_000)
                count += 1; budget -= size
                parsed = dictionary_evidence(text or '')
                rows = []
                for entry in parsed['entries']:
                    if entry['path'][0] == 'FoamFile' or row_count >= 600:
                        continue
                    key = '/'.join(entry['path'])
                    if relative == 'system/controlDict' and entry['path'] == ['application'] and entry['literal']:
                        native_application = entry['value'].strip('"')
                    rows.append(row(key, entry['value'], relative + ':' + str(entry['line']),
                                    origin='Native literal' if entry['literal'] else 'Unresolved expression'))
                    rows[-1]['meaning'] = MEANINGS.get(entry['path'][-1], 'Observed native entry. Its meaning depends on this dictionary, model and OpenFOAM release.')
                    row_count += 1
                if rows or parsed['unresolved']:
                    native.append({'title': relative, 'rows': rows, 'unresolved': bool(parsed['unresolved'])})
    application = native_application or (profile.application if profile else '')
    version = (profile.openfoam_version if profile else provenance.get('openfoam_version')) or 'Not recorded'
    if profile and native_application and native_application != profile.application:
        notices.append('Configured solver intent differs from native controlDict application; review both before preparation or execution.')
    from core.case_schematic import observe as observe_schematic
    schematic = observe_schematic(case)
    digests.update(schematic['source_files'])
    notes = [str(note) for note in config.get('notes', []) if isinstance(note, str)]
    return {'case_name': name or case.name, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'profile': config.get('solver_profile') or 'Not selected', 'application': application or 'Not recorded',
            'version': version, 'native_application': native_application or 'No literal application observed',
            'project': project, 'plan': plan, 'schematic': schematic, 'provenance': provenance, 'groups': groups, 'native': native, 'notes': notes,
            'references': references_for(project.get('tutorial_id', ''), application, config.get('solver_profile') or ''),
            'notices': sorted(set(notices)), 'fingerprint': hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()}


def _link(url, label):
    parsed = urlsplit(str(url))
    if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.password:
        return escape(str(label))
    return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(str(label))} ↗</a>'


def render(case: Path, *, name=None, case_path=None, snapshot=False):
    data = observe(case, name=name)
    from core.case_schematic import render as render_schematic
    from core.project_diagrams import render as render_diagrams
    schematic = render_diagrams(case,data['schematic'])+'<details><summary>Boundary/source evidence and original projections</summary>'+render_schematic(data['schematic'])+'</details>'
    def text(value):return escape(str(value))
    def table(rows):
        body = ''.join('<tr><th scope="row">'+text(row['key'])+'</th><td><code>'+text(row['value'])+'</code> '+text(row['unit'])+
                       '</td><td>'+text(row['meaning'])+('<p class="muted">'+text(row['note'])+'</p>' if row['note'] else '')+
                       '</td><td class="source"><code>'+text(row['source'])+'</code><br>'+text(row['origin'])+'</td></tr>' for row in rows)
        return '<div class="table-scroll"><table><thead><tr><th>Parameter</th><th>Saved value / unit</th><th>How to choose / interpret</th><th>Source / provenance</th></tr></thead><tbody>'+body+'</tbody></table></div>'
    project = data['project']
    plan = data['plan']['document']
    flow = plan.get('external_flow')
    flow_summary = ''
    if flow:
        flow_summary = (
            '<section id="external-flow"><h2>External flow</h2>'
            f'<p>{text(flow["body_id"])} · {text(flow["revision"])} · {text(flow["speed"])} m/s '
            f'· direction {text(flow["direction"])} · inlet {text(flow["inlet_face"])}</p>'
            f'<p>Upstream / downstream / side clearance (mm) · '
            + ' / '.join(format(flow[key] * 1000, '.6g') for key in ('upstream', 'downstream', 'clearance'))
            + '</p><p>Saved design intent only. This snapshot is read-only. Edit the live Simulation Plan in Workbench.</p></section>'
        )
    if plan.get('design'):
        from core.plan_design import design_rows
        rows = ''.join(f'<tr><th>{text(k)}</th><td>{text(v)}</td></tr>' for k, v in design_rows(plan['design']))
        flow_summary += ('<section id="design"><h2>Simulation design</h2>'
                         '<p>Read-only planning snapshot. Native inputs and results require separate verification.</p>'
                         f'<table>{rows}</table></section>')
    def narrative(key, placeholder):
        return '<div class="plan-prose">'+text(plan[key])+'</div>' if plan[key].strip() else '<p class="muted empty-plan">'+text(placeholder)+'</p>'
    authored_references = ''
    for ref in plan['references']:
        title = text(ref['title'])
        if ref['case_id']:
            title = '<a href="/api/case/plan/reference?case_id='+quote(ref['case_id'], safe='')+'" target="_blank" rel="noopener noreferrer">'+title+' ↗</a>'
        elif ref['url']:
            parsed = urlsplit(ref['url'])
            if parsed.scheme in {'http', 'https'} and parsed.netloc and not parsed.username and not parsed.password:
                title = '<a href="'+text(ref['url'])+'" target="_blank" rel="noopener noreferrer">'+title+' ↗</a>'
        authored_references += '<article class="reference"><h3>'+title+'</h3><p class="muted">'+text(ref['kind'])+' · '+text(ref['version'] or 'Version not recorded')+'</p><p class="plan-prose"><strong>Use as a reference:</strong> '+text(ref['relevance'] or 'Not recorded')+'</p><p class="plan-prose"><strong>Key differences:</strong> '+text(ref['differences'] or 'Not recorded')+'</p></article>'
    references = ''.join('<article class="reference"><h3>'+_link(ref['url'], ref['title'])+'</h3><p class="muted">'+text(ref['version'])+'</p><p>'+text(ref['reason'])+'</p>'+
                         ('<code>'+text(ref['path_hint'])+'</code>' if ref.get('path_hint') else '')+'</article>' for ref in data['references'])
    settings = ''.join('<section class="setting-group"><h3>'+text(group['title'])+'</h3>'+table(group['rows'])+'</section>' for group in data['groups'])
    dictionaries = ''.join('<details'+(' open' if group['title']=='system/controlDict' else '')+'><summary>'+text(group['title'])+'</summary>'+
                           ('<p class="notice">Includes, macros or other unresolved syntax are shown as observations; they were not evaluated.</p>' if group['unresolved'] else '')+table(group['rows'])+'</details>' for group in data['native'])
    notes = [*data['notes'], *project.get('assumptions', [])]
    source_notes = project.get('sources', [])
    walkthrough = ''.join('<li><strong>'+text(step['title'])+'</strong><p>'+text(step['description'])+'</p></li>' for step in project.get('steps', []))
    notices = ''.join('<p class="notice">'+text(note)+'</p>' for note in data['notices'])
    destination = str(case_path or case)
    download = '/api/case/guide?case_path='+quote(destination, safe='')+'&amp;download=true'
    mode = 'Initialization snapshot' if snapshot else 'Current saved-input view'
    decisions = ('<ul>' + ''.join('<li>' + text(note) + '</li>' for note in notes) + '</ul>'
                 if notes else '<p>No modeling rationale has been supplied. Record fluid/material data, boundary assumptions, resolution and convergence criteria before running.</p>')
    sources = ('<h3>Case source notes</h3><ul>' + ''.join('<li>' + text(source) + '</li>' for source in source_notes) + '</ul>'
               if source_notes else '')
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{text(plan['title'] or data['case_name'])} · Simulation Plan</title><style>{CSS}</style></head>
<body>
<div class="guide-layout">
<aside class="guide-sidebar">
<a class="guide-brand" href="#top">SIMULATION PLAN</a><p class="guide-case">{text(data['case_name'])}</p>
<nav aria-label="Guide sections">
<a href="#schematic"><span aria-hidden="true">↗</span>Configuration sketch</a>
<a href="#overview"><span aria-hidden="true">01</span>Background</a>
<a href="#objectives"><span aria-hidden="true">02</span>Objectives</a>
<a href="#references"><span aria-hidden="true">03</span>Reference Cases</a>
<a href="#modeling"><span aria-hidden="true">04</span>Modeling plan</a>
<a href="#validation"><span aria-hidden="true">05</span>Verification plan</a>
<a href="#geometry"><span aria-hidden="true">06</span>Geometry workflow</a>
<a href="#settings"><span aria-hidden="true">07</span>Configuration appendix</a>
<a href="#native"><span aria-hidden="true">08</span>Native files</a>
<a href="#decisions"><span aria-hidden="true">09</span>Existing notes</a>
<a class="guide-download" href="{download}">Download HTML <span aria-hidden="true">↓</span></a></nav>
</aside>
<div class="guide-content">
<header id="top"><p class="eyebrow">OPENFOAM WORKBENCH · SIMULATION PLAN</p>
<h1>{text(plan['title'] or data['case_name'])}</h1>
<p>{text(plan['summary'] or project.get('summary') or 'Define the study background, objectives, reference Cases and modeling approach in Project → Simulation Plan → Edit plan.')}</p>
<div class="meta"><span>{text(data['case_name'])}</span><span>{'Plan authored' if data['plan']['status'] == 'authored' else 'Plan not written'}</span><span>{text(mode)}</span><span>{text(data['version'])}</span></div>
<p class="muted">Plan updated (UTC): {text(data['plan']['updated_at'] or 'Not recorded')}. Edit the narrative in the Simulation Plan module; configuration observations below follow saved Case inputs.</p></header>
<main>
{notices}
<section id="schematic"><h2>Configuration sketch</h2>{schematic}<p class="muted">Add or refine inlet, outlet and thermal-source markers in Edit Simulation Plan. These plan markers do not create mesh patches or boundary fields.</p></section>
<section id="overview"><h2>Project background</h2>{narrative('background', 'Not written. Describe the engineering context, the problem and the study scope in Edit plan.')}
<details><summary>Case at a glance</summary><dl><dt>Configured solver profile</dt><dd>{text(data['profile'])}</dd>
<dt>Declared release</dt><dd>{text(data['version'])}</dd><dt>Native application</dt><dd>{text(data['native_application'])}</dd>
<dt>Generated (UTC)</dt><dd>{text(data['generated_at'])}</dd></dl>
<p class="muted">Configuration intent and native files are presented separately; preparation and native checks establish whether they agree.</p></details></section>
<section id="objectives"><h2>Study objectives</h2>{narrative('objectives', 'Not written. State the questions, quantities of interest, comparisons and acceptance criteria.')}</section>
<section id="references"><h2>Reference Cases</h2>
{authored_references or '<p class="muted empty-plan">No project references recorded. Add sources, relevance and key differences in Edit plan.</p>'}
<details><summary>Tutorial references</summary><p>Related examples, selected from saved settings. Locate the matching distribution/release; these are separate from the references authored for this project.</p>{references}</details></section>
{flow_summary}
<section id="modeling"><h2>Modeling plan</h2>{narrative('modeling_plan', 'Not written. Describe physical assumptions, geometry simplifications, candidate solver, boundary conditions and mesh approach.')}</section>
<section id="validation"><h2>Verification &amp; validation plan</h2>{narrative('validation_plan', 'Not written. Describe conservation checks, mesh/time sensitivity and experimental or literature comparisons.')}</section>
<section id="geometry"><h2>Geometry workflow</h2><h3>Simple edits in Workbench</h3>{narrative('geometry_scope', 'Record available dimensions, body transforms, their dependencies and the parts that must remain unchanged.')}
<h3>External CAD handoff</h3>{narrative('external_geometry', 'For detailed modeling, use an available external CAD tool. Codex assistance depends on the actual control interfaces on the user’s computer. Retain the native project and export a supported exchange format such as STEP; import as a new geometry revision, compare it, then review boundary mapping and regenerate the mesh when required. Triangle imports support inspection and placement, not exact CAD editing.')}</section>
<section id="settings"><h2>Current configuration appendix</h2>
<p class="notice">Saved inputs only. Browser drafts are not included. Example values and tutorial similarity do not establish physical validity or runnable compatibility.</p>
<details><summary>Saved parameters</summary>
<p class="muted">A parameter’s provenance records its author’s basis. Unknown values remain unset. Add modeling rationale to configuration notes or each parameter’s source/note; no new physics schema is required.</p>
{settings or '<p>No structured settings have been saved yet. Choose physics or inspect the native files below.</p>'}</details></section>
<section id="native"><h2>Native dictionary observations</h2>
<p class="muted">Literal entries and their file lines are read without OpenFOAM execution. Includes, macros and code are not expanded. A field’s dimensions entry describes its units.</p>
<details><summary>Inspect saved native files</summary>{dictionaries or '<p>No bounded native dictionaries observed. Native files may still need preparation.</p>'}</details></section>
<section id="decisions"><h2>Modeling decisions &amp; workflow</h2>{decisions}
{'<ol>' + walkthrough + '</ol>' if walkthrough else ''}{sources}
<p>Review geometry and region mapping → boundary/initial fields and physical models → numerical controls → native preparation and mesh checks → explicit execution → engineering validation.</p></section>
<footer><p>Inspect native settings in Workbench before editing. This page does not apply settings, generate a mesh, start a solver or create optimization variables.</p>
<p>Saved-input fingerprint <code>{data['fingerprint']}</code></p>
<p>{_link(USER_GUIDE, 'OpenCFD User Guide')} · {_link('https://www.openfoam.com/documentation/user-guide/6-solving/6.1-time-and-data-inputoutput-control', 'Time and output controls')}</p></footer>
</main></div></div></body></html>"""


def write_initial_guide(case: Path, *, name=None, case_path=None):
    from core.project_diagrams import initialize
    initialize(case)
    target = safe_case_file(case, GUIDE_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Creation owns a new staging directory; never replace a user-authored report.
    with target.open('x', encoding='utf-8') as handle:
        handle.write(render(case, name=name, case_path=case_path, snapshot=True))


CSS = '''
.configuration-schematic{margin:0;overflow-x:auto}.configuration-schematic svg{display:block;width:100%;min-width:900px;height:auto;border:1px solid #dce3eb;border-radius:6px;background:white}.configuration-schematic figcaption{margin:12px 0;color:#52647a;font-size:13px}.schematic-legend{display:flex;flex-wrap:wrap;gap:8px 24px;padding-left:20px;font-size:12px}@media print{.configuration-schematic{break-inside:avoid}.configuration-schematic svg{min-width:0}}
:root{color-scheme:light;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#243247;background:#f3f5f8;font-size:15px;line-height:1.6}
*{box-sizing:border-box}body{margin:0}
.guide-layout{display:grid;grid-template-columns:232px minmax(0,1fr);max-width:1480px;margin:auto;min-height:100vh}
.guide-content{min-width:0}
header,section,footer{overflow-wrap:anywhere}
.guide-sidebar{position:sticky;top:0;align-self:start;height:100dvh;display:flex;flex-direction:column;overflow-y:auto;padding:32px 16px 20px;background:white;border-right:1px solid #dce3eb}
.guide-brand{font-size:11px;font-weight:700;letter-spacing:.13em;text-decoration:none}
.guide-case{font-size:12px;color:#596b82;overflow-wrap:anywhere;margin:10px 8px 28px 0}
nav{display:flex;flex:1;flex-direction:column;gap:5px}
nav a{display:flex;align-items:center;gap:10px;padding:10px 11px;border-radius:5px;text-decoration:none;font-size:13px;color:#43566e}
nav a span{font-size:10px;font-weight:600;color:#8293aa}
nav a:hover{background:#edf3fb;color:#2359a3}
a:focus-visible{outline:2px solid #3270c1;outline-offset:3px}
nav .guide-download{margin-top:auto;border-top:1px solid #dce3eb;border-radius:0;padding-top:16px;color:#2359a3}
body:not(:has(:target)) nav a[href="#overview"],
body:has(#overview:target) nav a[href="#overview"],body:has(#top:target) nav a[href="#overview"],
body:has(#references:target) nav a[href="#references"],body:has(#settings:target) nav a[href="#settings"],
body:has(#native:target) nav a[href="#native"],body:has(#decisions:target) nav a[href="#decisions"]{background:#e8f0fc;color:#1e559b;font-weight:600}
header,main{width:100%;margin:auto;padding:24px 32px}header{padding-top:44px;padding-bottom:8px;scroll-margin-top:20px}
.eyebrow{font-size:11px;font-weight:700;letter-spacing:.14em;color:#315fa8}
h1{font-size:32px;line-height:1.25;overflow-wrap:anywhere}h2{font-size:21px;color:#172d4d;margin-top:0}h3{font-size:15px;margin:0 0 8px}
.meta{display:flex;flex-wrap:wrap;gap:8px;font-size:12px}.meta span{border:1px solid #d2dce8;border-radius:4px;padding:3px 9px;background:white}
a{color:#2359a3;text-underline-offset:3px}main{padding-top:20px}
section{background:white;border:1px solid #dce3eb;border-radius:6px;padding:24px;margin-bottom:20px;scroll-margin-top:20px}
section:target{outline:2px solid #aec7ea;outline-offset:2px}
.reference{border-left:3px solid #4677b8;padding:5px 16px;margin:20px 0}.reference p{margin:5px 0}
.plan-prose{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85}.empty-plan{font-style:italic}
.muted,.source,footer{color:#596b82;font-size:12px}.notice{border-left:3px solid #b47b23;padding:10px 14px;background:#fff7e8;font-size:13px}
.table-scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px;text-align:left}
td,th{padding:10px 12px;border-bottom:1px solid #e2e8ef;vertical-align:top}thead{background:#f0f4f8;color:#405771}
tbody th{font-weight:600;min-width:150px}td:nth-child(2){min-width:150px;color:#182c45}td:nth-child(3){min-width:230px}
code{font-family:ui-monospace,Consolas,monospace;font-size:12px;font-weight:400;white-space:pre-wrap;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:220px 1fr;gap:10px}dt{font-size:13px;font-weight:600}dd{margin:0;overflow-wrap:anywhere}
details{border-top:1px solid #dce3eb;padding:12px 0}summary{cursor:pointer;font-weight:600}
.setting-group{padding:0;border:0;border-radius:0;margin:24px 0}li p{margin:3px 0 12px}footer{padding:16px 0 32px}
@media(max-width:900px){
 .guide-layout{display:block}.guide-sidebar{z-index:10;height:auto;padding:8px 12px;overflow:visible;border-right:0;border-bottom:1px solid #dce3eb}
 .guide-brand,.guide-case{display:none}nav{flex-direction:row;overflow-x:auto;gap:4px}nav a{white-space:nowrap;flex-shrink:0;padding:8px 10px}
 nav .guide-download{margin-top:0;border:0;padding:8px 10px}section,header{scroll-margin-top:76px}
}
@media(max-width:680px){header,main{padding-left:16px;padding-right:16px}section{padding:16px}h1{font-size:26px}dl{grid-template-columns:1fr;gap:3px}dd{margin-bottom:12px}}
@media print{
 :root{background:white;font-size:12px}.guide-layout{display:block}.guide-sidebar{display:none}header,main{max-width:none;padding:10px 0}
 section{break-inside:avoid}section:target{outline:0}details:not([open]){display:none}a{color:inherit}footer{font-size:10px}
}
'''
