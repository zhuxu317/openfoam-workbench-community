"""Bounded orthographic configuration diagrams and their machine-readable basis."""
from __future__ import annotations

import hashlib
from html import escape
import json
import math
from pathlib import Path

from core.case_paths import safe_case_file
from core.simulation_plan import PLAN_FILE, read_plan


def bounds(value):
    if not isinstance(value, dict):
        return None
    lo, hi = value.get('min'), value.get('max')
    if not all(isinstance(row, list) and len(row) == 3 for row in (lo, hi)):
        return None
    if any(type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 1e8 for row in (lo, hi) for n in row):
        return None
    return {'min': lo, 'max': hi} if all(a <= b for a, b in zip(lo, hi)) else None


def observe(case: Path) -> dict:
    sources, notices = {}, []
    obj = lambda value: value if isinstance(value, dict) else {}
    rows = lambda value: value if isinstance(value, list) else []
    def reject_constant(value):
        raise ValueError('Non-finite JSON constant: '+value)
    def document(relative, limit=1_500_000):
        path = safe_case_file(case, relative)
        if not path.is_file():
            return {}
        if path.stat().st_size > limit:
            notices.append(relative + ': diagram inspection size limit; inspect the source separately.')
            return {}
        data = path.read_bytes()
        sources[relative] = hashlib.sha256(data).hexdigest()
        try:
            value = json.loads(data, parse_constant=reject_constant)
            return value if isinstance(value, dict) else {}
        except ValueError:
            notices.append(relative + ': invalid JSON; no geometry or boundary values inferred.')
            return {}

    config = document('.prepfoam_configuration.json')
    document(PLAN_FILE, 256_000)
    plan = read_plan(case)
    if plan['status'] == 'invalid':
        notices.append(plan['detail'])
    authored = plan['document'].get('schematic') or {}
    active = document('geometry/active.json')
    revision = active.get('revision')
    bodies, domain = [], None
    if revision:
        import re
        if not isinstance(revision, str) or not re.fullmatch(r'r[0-9]{6}', revision):
            notices.append('Invalid active geometry revision; geometry inspection skipped.')
        else:
            prefix = f'geometry/revisions/{revision}/'
            # Imported surface manifests retain triangle patch membership and
            # may exceed the small narrative-document budget.
            manifest = document(prefix + 'manifest.json', 8_000_000)
            if manifest.get('export_units', manifest.get('units')) != 'm':
                notices.append('Diagram requires explicit metre geometry bounds; other units were not inferred.')
            else:
                domain = bounds(manifest.get('bounds'))
                entities = document(prefix + 'entity-map.json')
                for body in rows(entities.get('bodies'))[:80]:
                    if not isinstance(body, dict):
                        continue
                    box = bounds(body.get('bounds'))
                    if box and isinstance(body.get('id'), str):
                        bodies.append({'id': body['id'][:200], 'label': str(body.get('label') or body['id'])[:200], 'bounds_m': box})
                if len(rows(entities.get('bodies'))) > 80:
                    notices.append('Diagram shows at most 80 body envelopes; the original geometry is retained.')
    geometry = obj(config.get('geometry'))
    parameters = obj(config.get('parameters'))
    declared = bounds({'min': geometry.get('domain_min_m', obj(parameters.get('domain_min_m')).get('value')),
                       'max': geometry.get('domain_max_m', obj(parameters.get('domain_max_m')).get('value'))})
    if declared:
        domain = declared
    for box in rows(geometry.get('boxes'))[:80] if not bodies else []:
        if not isinstance(box, dict):
            continue
        position, size = box.get('position_m'), box.get('size_m')
        if isinstance(position, list) and isinstance(size, list) and len(position) == len(size) == 3 and all(type(n) in (int,float) for n in position+size):
            candidate = bounds({'min': position, 'max': [a+b for a, b in zip(position, size)]})
            if candidate:
                label = str(box.get('name') or 'Unnamed box')[:200]
                bodies.append({'id': label, 'label': label, 'bounds_m': candidate})
    if not domain and bodies:
        domain = {'min': [min(body['bounds_m']['min'][i] for body in bodies) for i in range(3)],
                  'max': [max(body['bounds_m']['max'][i] for body in bodies) for i in range(3)]}
    if not declared:
        from core.blockmesh_import import parse_blockmesh_summary
        path = safe_case_file(case, 'system/blockMeshDict')
        if path.is_file() and path.stat().st_size <= 256_000:
            sources['system/blockMeshDict'] = hashlib.sha256(path.read_bytes()).hexdigest()
            summary = parse_blockmesh_summary(path)
            vertices = summary.get('vertices', [])
            if vertices:
                domain = bounds({'min': [min(p[i] for p in vertices) for i in range(3)],
                                 'max': [max(p[i] for p in vertices) for i in range(3)]})

    markers = [dict(marker, source=PLAN_FILE, basis='Authored study intent') for marker in authored.get('markers', [])]
    for index, boundary in enumerate(rows(config.get('boundaries'))[:40]):
        if not isinstance(boundary, dict):
            continue
        values = obj(boundary.get('parameters'))
        def value(key, default=''):
            observed = obj(values.get(key)).get('value')
            return default if observed is None else observed
        if any(marker.get('patch') and marker['patch'] == value('native_patch') for marker in markers):
            continue
        conditions = [f'{key}: {str(entry.get("value"))[:90]} {entry.get("unit", "")} [{entry.get("status", "basis not recorded")}]'
                      for key, entry in list(values.items())[:8] if key not in ('native_patch', 'physical_role', 'role') and isinstance(entry, dict)]
        markers.append({'id': f'saved_boundary_{index}', 'label': str(boundary.get('name', f'Boundary {index+1}'))[:160],
                        'role': str(value('physical_role', value('role', 'other'))), 'target_body': str(boundary.get('target') or ''),
                        'patch': str(value('native_patch')), 'region': str(value('region')), 'position_m': None, 'direction': None,
                        'condition': '; '.join(conditions), 'note': '', 'source': '.prepfoam_configuration.json', 'basis': 'Saved boundary intent'})
    by_id = {body['id']: body for body in bodies}
    from core.region_model import mesh_patches
    patch_cache = {}
    for marker in markers:
        body = by_id.get(marker.get('target_body'))
        marker['anchor_m'] = marker.get('position_m') or ([sum(pair)/2 for pair in zip(body['bounds_m']['min'], body['bounds_m']['max'])] if body else None)
        marker['anchor_basis'] = 'Authored coordinates' if marker.get('position_m') else 'Target body envelope centre; not an exact surface' if body else 'Location not defined'
        region = marker.get('region') or ''
        if region not in patch_cache:
            import re
            if re.fullmatch(r'[A-Za-z0-9_-]*', region):
                path = f'constant/{region+"/" if region else ""}polyMesh/boundary'
                native = safe_case_file(case, path)
                if native.is_file() and native.stat().st_size <= 1_000_000:
                    sources[path] = hashlib.sha256(native.read_bytes()).hexdigest()
                    patch_cache[region] = {row['name'] for row in mesh_patches(case, region)}
            patch_cache.setdefault(region, set())
        marker['native_patch_status'] = 'present_topology_only' if marker.get('patch') in patch_cache[region] else 'unverified_or_not_generated'
    setup_values = [{'name': str(key)[:160], 'value': entry.get('value'), 'unit': str(entry.get('unit') or '')[:80],
                     'status': str(entry.get('status') or 'basis not recorded')[:80],
                     'source': str(entry.get('source') or '')[:500], 'note': str(entry.get('note') or '')[:1000]}
                    for key, entry in list(parameters.items())[:32] if isinstance(entry, dict)]
    from core.case_context import mesh_files
    mesh_sources={path.relative_to(case).as_posix():[path.stat().st_size,path.stat().st_mtime_ns,path.stat().st_ctime_ns] for path in mesh_files(case)}
    result = {'schema_version': 1, 'kind': 'orthographic_envelopes', 'units': 'm', 'case_name': case.name,
              'mesh_sources':mesh_sources,
              'geometry_revision': revision, 'geometry_hash': active.get('geometry_hash'),
              'domain_m': domain, 'domain_basis': 'Saved domain intent' if declared else 'Observed geometry/dictionary extent' if domain else 'Not defined',
              'bodies': bodies, 'markers': markers, 'setup_values': setup_values, 'caption': authored.get('caption', ''), 'source_files': sources,
              'notices': notices, 'scope': 'Configuration schematic, not solved flow, an exact CAD surface or native boundary-condition validation. Arrows require an explicitly authored direction.'}
    result['fingerprint'] = hashlib.sha256(json.dumps(result, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return result


def svg(data: dict) -> str:
    text = lambda value: escape(str(value), quote=True)
    box = data['domain_m']
    if not box:
        return '<p class="notice">No bounded geometry/domain observed. Add a geometry or define the saved domain before drawing its configuration.</p>'
    colors = {'inlet': '#087f8c', 'outlet': '#c26720', 'heat_source': '#b33f43', 'wall': '#52647a', 'interface': '#714fc3'}
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 430" role="img" aria-labelledby="schematic-title schematic-description"><title id="schematic-title">Configuration schematic</title><desc id="schematic-description">Top and side projections of saved body envelopes with numbered boundary intent markers. Unlocated boundaries are listed separately.</desc><defs><marker id="flow-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0 L7 3.5 L0 7 Z" fill="context-stroke"/></marker></defs>']
    for view, vertical, offset in [('Plan · XY', 1, 0), ('Side · XZ', 2, 550)]:
        ranges = [max(box['max'][axis]-box['min'][axis], 1e-6) for axis in (0, vertical)]
        scale = min(440/ranges[0], 290/ranges[1])
        width, height = ranges[0]*scale, ranges[1]*scale
        x0, y0 = offset+55+(440-width)/2, 62+(290-height)/2
        def point(value):
            return x0+(value[0]-box['min'][0])*scale, y0+height-(value[vertical]-box['min'][vertical])*scale
        parts.append(f'<text x="{offset+55}" y="30" font-size="18" font-weight="600">{view} (m)</text><rect x="{x0:.3f}" y="{y0:.3f}" width="{width:.3f}" height="{height:.3f}" fill="#f7f9fc" stroke="#97a6b8" stroke-dasharray="6 4"/>')
        for index, body in enumerate(data['bodies']):
            bounds_m = body['bounds_m']
            x, y = point([bounds_m['min'][0], bounds_m['max'][1], bounds_m['max'][2]])
            w = max((bounds_m['max'][0]-bounds_m['min'][0])*scale, 2)
            h = max((bounds_m['max'][vertical]-bounds_m['min'][vertical])*scale, 2)
            floor = bounds_m['max'][2]-bounds_m['min'][2] < .15
            parts.append(f'<g><title>{text(body["label"])}</title><rect x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" fill="{"#e3e8ee" if floor else "#c2d9ed"}" fill-opacity=".7" stroke="#557696"/><text x="{x+w/2:.3f}" y="{y+h/2+4:.3f}" text-anchor="middle" font-size="12" fill="#25394e">{index+1}</text></g>')
        for index, marker in enumerate(data['markers']):
            anchor = marker['anchor_m']
            if not anchor:
                continue
            x, y = point(anchor)
            color = colors.get(marker['role'], '#996a17')
            direction = marker.get('direction')
            if direction:
                length = math.hypot(direction[0], direction[vertical])
                if length > 0:
                    dx, dy = direction[0]/length*38, -direction[vertical]/length*38
                    start = (x-dx, y-dy) if marker['role'] == 'inlet' else (x, y)
                    end = (x, y) if marker['role'] == 'inlet' else (x+dx, y+dy)
                    parts.append(f'<line x1="{start[0]:.3f}" y1="{start[1]:.3f}" x2="{end[0]:.3f}" y2="{end[1]:.3f}" stroke="{color}" stroke-width="3" marker-end="url(#flow-arrow)"/>')
            parts.append(f'<g><title>{text(marker["label"])} · {text(marker["anchor_basis"])}</title><circle cx="{x:.3f}" cy="{y:.3f}" r="12" fill="white" stroke="{color}" stroke-width="2"/><text x="{x:.3f}" y="{y+4:.3f}" text-anchor="middle" font-size="11" fill="{color}">B{index+1}</text></g>')
        parts.append(f'<text x="{offset+55}" y="390" font-size="12" fill="#52647a">X: {box["min"][0]:g} … {box["max"][0]:g} m · {"Y" if vertical==1 else "Z"}: {box["min"][vertical]:g} … {box["max"][vertical]:g} m</text>')
    return ''.join(parts)+'</svg>'


def render(data: dict) -> str:
    text = lambda value: escape(str(value), quote=True)
    bodies = ''.join(f'<li><strong>{index+1}</strong> {text(body["label"])} <code>{text(body["id"])}</code></li>' for index, body in enumerate(data['bodies']))
    markers = ''.join(f'<tr><th scope="row">B{index+1} · {text(marker["label"])}</th><td>{text(marker["role"])}<br>{text(marker["condition"])}</td><td>{text(marker["target_body"] or "No body target")}<br>{text(marker["anchor_basis"])}</td><td>{text(marker["region"] or "default region")} / {text(marker["patch"] or "patch not mapped")}<br>{text(marker["native_patch_status"])}</td><td>{text(marker["basis"])}<br>{text(marker["note"])}</td></tr>' for index, marker in enumerate(data['markers']))
    notices = ''.join('<p class="notice">'+text(note)+'</p>' for note in data['notices'])
    values = ''.join(f'<tr><th scope="row">{text(row["name"])}</th><td>{text(row["value"])} {text(row["unit"])}</td><td>{text(row["status"])}</td><td>{text(row["source"])} {text(row["note"])}</td></tr>' for row in data.get('setup_values', []))
    parameters = f'<details><summary>Saved setup values</summary><p class="muted">These are saved assumptions. A heat-load value does not establish its native zone/field mapping.</p><table><thead><tr><th>Parameter</th><th>Value / unit</th><th>Basis</th><th>Source / note</th></tr></thead><tbody>{values}</tbody></table></details>' if values else ''
    return f'<figure class="configuration-schematic">{svg(data)}<figcaption>{text(data["caption"] or "Saved configuration: body envelopes and declared boundary intent.")} Geometry revision: {text(data["geometry_revision"] or "not available")}. {text(data["domain_basis"])}.</figcaption></figure>{notices}<p class="muted">{text(data["scope"])}</p><ul class="schematic-legend">{bodies}</ul><div class="table-scroll"><table><thead><tr><th>Boundary / source</th><th>Role / condition</th><th>Location</th><th>Native patch evidence</th><th>Basis / notes</th></tr></thead><tbody>{markers or "<tr><td colspan=5>No boundary intent recorded. Add markers in Edit Simulation Plan.</td></tr>"}</tbody></table></div>{parameters}<p class="muted">Schematic fingerprint <code>{data["fingerprint"]}</code>. Exact source paths and geometry IDs are also available to the Workbench plugin through Case Harness.</p>'


def rendered_delivery_scene(data: dict, view: str, capture: dict) -> list[dict]:
    import textwrap
    marks=[]
    def text(x,y,label,**extra):marks.append({'kind':'text','x':x,'y':y,'label':str(label),**extra})
    text(24,30,'Engineering plan · real surfaces' if view=='engineering_plan' else 'Spatial overview · real surfaces',size=24)
    width,height=960,960*capture['height']/capture['width']
    marks.append({'kind':'image','x':24,'y':64,'width':width,'height':height,'href':capture['href']})
    anchors={row['marker_id']:row for row in capture['annotations']}
    colors={'inlet':'#087d9d','outlet':'#b67520','heat_source':'#b34941','interface':'#714fc3'}
    y=76;labels=[]
    for index,marker in enumerate(data['markers']):
        anchor=anchors.get(marker['id']);color=colors.get(marker['role'],'#44556a')
        role=marker['role'].replace('_',' ').title()
        for line in textwrap.wrap(f'B{index+1} · {role} · {marker["label"]}',44):text(1020,y,line,color=color,size=17);y+=23
        for line in textwrap.wrap(marker['condition'] or 'Condition not specified',50):text(1020,y,line,size=16);y+=21
        basis=anchor['kind'].replace('_',' ') if anchor else 'Not located in this view'
        text(1020,y,basis,size=14,color='#64748b' if anchor else '#9b661f');y+=34
        if not anchor:continue
        x,py=24+anchor['screen'][0]*width,64+anchor['screen'][1]*height
        lx,ly=min(x+22,966),max(78,py-12)
        while any(abs(lx-a)<44 and abs(ly-b)<22 for a,b in labels):ly+=23
        labels.append((lx,ly))
        marks.extend([{'kind':'line','x':x,'y':py,'x2':lx,'y2':ly,'stroke':color},
                      {'kind':'circle','x':x,'y':py,'radius':4,'fill':'#ffffff','stroke':color,'marker_id':marker['id']}])
        text(lx+3,ly,f'B{index+1}',color=color,size=16,marker_id=marker['id'])
        direction=anchor.get('direction')
        if direction and view=='engineering_plan':
            dx,dy=direction[0]*width,direction[1]*height;length=math.hypot(dx,dy)
            if length:marks.append({'kind':'line','x':x,'y':py,'x2':x+dx/length*38,'y2':py+dy/length*38,'arrow':True,'stroke':color})
    bottom=max(64+height,y)+35
    orientation=capture['plane'].upper()+' plan' if view=='engineering_plan' else 'isometric overview'
    text(24,bottom,f'{capture["renderer"]} · {capture["source_mode"]} · {orientation} · visible surfaces',size=15)
    if capture.get('framing')=='surface_detail':
        text(24,bottom-24,'Surface detail; saved domain is much larger. Check geometry/domain units separately.',size=15,color='#9b661f')
    text(24,bottom+23,'Surface location is not boundary-condition validation. Unlocated markers remain in the legend.',size=15)
    return marks


def delivery_scene(data: dict, view: str, capture: dict | None=None) -> list[dict]:
    if capture:return rendered_delivery_scene(data,view,capture)
    marks = []
    def mark(kind, **values):
        marks.append({'kind': kind, **values})
    def text(x, y, label, **extra):
        mark('text', x=x, y=y, label=str(label), **extra)
    text(32, 30, 'Engineering plan · setup review' if view == 'engineering_plan' else 'Spatial overview · project explanation', size=20)
    text(32,52,'Envelope draft · approximate shapes, not the rendered geometry',size=12,color='#9b661f')
    box = data['domain_m']
    if not box:
        text(32, 90, 'Waiting for saved geometry or blockMesh extents.'); return marks
    low, high = box['min'], box['max']
    extent = [max(b-a, 1e-6) for a, b in zip(low, high)]
    if view == 'engineering_plan':
        scale = min(600/extent[0], 330/extent[1])
        x0, y0 = 40+(600-extent[0]*scale)/2, 70+(330-extent[1]*scale)/2
        def point(p):return [x0+(p[0]-low[0])*scale, y0+(high[1]-p[1])*scale]
        mark('rect', x=x0, y=y0, width=extent[0]*scale, height=extent[1]*scale, fill='#f4f7fa', stroke='#708296')
        for index, body in enumerate(data['bodies']):
            lo, hi = body['bounds_m']['min'], body['bounds_m']['max']
            x, y = point([lo[0],hi[1],hi[2]])
            mark('rect',x=x,y=y,width=max((hi[0]-lo[0])*scale,2),height=max((hi[1]-lo[1])*scale,2),fill='#dce6ef',stroke='#607a92',body_id=body['id'])
            text(x+4,y+16,str(index+1),body_id=body['id'],size=12)
        text(40,440,f'X {low[0]:g} … {high[0]:g} m · Y {low[1]:g} … {high[1]:g} m')
    else:
        scale=min(600/(extent[0]+.7*extent[1]),300/(.25*extent[0]+.4*extent[1]+.8*extent[2]))
        def point(p):return [45+.7*extent[1]*scale+((p[0]-low[0])-.7*(p[1]-low[1]))*scale,
                            80+.8*extent[2]*scale+(.25*(p[0]-low[0])+.4*(p[1]-low[1])-.8*(p[2]-low[2]))*scale]
        floor=[point(p) for p in ([low[0],low[1],low[2]],[high[0],low[1],low[2]],[high[0],high[1],low[2]],[low[0],high[1],low[2]])]
        mark('polygon',points=floor,fill='#f4f7fa',stroke='#b8c6d3')
        for index, body in sorted(enumerate(data['bodies']),key=lambda item:sum(item[1]['bounds_m']['min'][:2])):
            lo, hi=body['bounds_m']['min'],body['bounds_m']['max']
            vertices=[point(p) for p in ([lo[0],lo[1],lo[2]],[hi[0],lo[1],lo[2]],[hi[0],hi[1],lo[2]],[lo[0],hi[1],lo[2]],
                                        [lo[0],lo[1],hi[2]],[hi[0],lo[1],hi[2]],[hi[0],hi[1],hi[2]],[lo[0],hi[1],hi[2]])]
            for ids,fill in (([1,2,6,5],'#b8c8d8'),([3,2,6,7],'#d7e2ec'),([4,5,6,7],'#ecf2f7')):
                mark('polygon',points=[vertices[i] for i in ids],fill=fill,stroke='#70869a',body_id=body['id'])
            centre=point([(lo[0]+hi[0])/2,(lo[1]+hi[1])/2,hi[2]])
            text(centre[0],centre[1]-5,str(index+1),body_id=body['id'],size=12)
        text(40,440,'Body envelopes · not exact CAD · no solved field')
    colors={'inlet':'#087d9d','outlet':'#b67520','heat_source':'#b34941'}
    located_labels={}
    for index, marker in enumerate(data['markers']):
        label=marker['role'].replace('_',' ').title() if marker['role']!='other' else 'Role not declared'
        text(690,76+index*45,f'B{index+1} · {label} · {marker["label"]}',color=colors.get(marker['role'],'#44556a'),size=13)
        condition=marker['condition'][:42] or 'Condition not specified'
        text(690,94+index*45,condition,size=12)
        if index>=7:
            text(690,454,'More boundary/source details in the table below.');break
        anchor=marker['anchor_m']
        if anchor:
            x,y=point(anchor)
            location=(round(x,4),round(y,4))
            if location in located_labels:
                located_labels[location]['label']+=f', B{index+1}'
            else:
                mark('circle',x=x,y=y,radius=10,fill='#ffffff',stroke=colors.get(marker['role'],'#556a7e'),marker_id=marker['id'])
                text(x+13,y-7,f'B{index+1}',size=12,marker_id=marker['id'])
                located_labels[location]=marks[-1]
            if view=='engineering_plan' and marker.get('direction'):
                end=[a+b for a,b in zip(anchor,marker['direction'])]
                dest=point(end);dx,dy=dest[0]-x,dest[1]-y;length=math.hypot(dx,dy)
                if length:
                    mark('line',x=x,y=y,x2=x+dx/length*35,y2=y+dy/length*35,arrow=True,stroke=colors.get(marker['role'],'#556a7e'),marker_id=marker['id'])
        else:
            text(690,111+index*45,'Location not defined',size=11,color='#9b661f')
    if not data['markers']:text(690,82,'Boundary locations / roles not defined.')
    offset=max(250,120+min(len(data['markers']),8)*45)
    values=[row for row in data['setup_values'] if not isinstance(row['value'],(list,dict))][:4]
    if offset+len(values)*22<475:
        for i,row in enumerate(values):
            text(690,offset+i*22,f'{row["name"][:23]}: {row["value"]} {row["unit"]} [{row["status"]}]',size=12)
    text(32,490,'Saved intent / example values retain their source status. Drawing review does not validate native inputs.',size=12)
    return marks


def delivery_svg(data: dict, view: str, capture: dict | None=None) -> str:
    from xml.etree.ElementTree import Element, SubElement, tostring
    scene=delivery_scene(data,view,capture)
    height=max(row.get('y',0)+row.get('height',0) for row in scene)+20 if capture else 520
    root=Element('svg',{'xmlns':'http://www.w3.org/2000/svg','viewBox':f'0 0 {1480 if capture else 1000} {height}','role':'img','aria-label':view.replace('_',' ')})
    SubElement(root,'title').text=view.replace('_',' ').title()
    for row in scene:
        kind=row['kind'];attrs={'fill':row.get('fill','none'),'stroke':row.get('stroke','none'),'stroke-width':'1.3'}
        attrs.update({key:str(row[key]) for key in ('x','y','width','height') if key in row})
        attrs.update({'data-'+key.replace('_','-'):row[key] for key in ('body_id','marker_id') if key in row})
        if kind=='image':
            attrs.update(href=row['href']);SubElement(root,'image',attrs)
        elif kind=='text':
            attrs.update(fill=row.get('color','#26384a'),stroke='none',**{'font-size':str(row.get('size',14)),'font-family':'Arial, sans-serif'})
            SubElement(root,'text',attrs).text=row['label']
        elif kind=='polygon':
            attrs['points']=' '.join(f'{x:.4f},{y:.4f}' for x,y in row['points']);SubElement(root,'polygon',attrs)
        elif kind=='circle':
            attrs.update(cx=attrs.pop('x'),cy=attrs.pop('y'),r=str(row['radius']));SubElement(root,'circle',attrs)
        elif kind=='line':
            attrs.update(x1=attrs.pop('x'),y1=attrs.pop('y'),x2=str(row['x2']),y2=str(row['y2']))
            SubElement(root,'line',attrs)
            if row.get('arrow'):
                dx,dy=row['x2']-row['x'],row['y2']-row['y'];angle=math.atan2(dy,dx)
                points=[(row['x2'],row['y2'])]+[(row['x2']-8*math.cos(angle+a),row['y2']-8*math.sin(angle+a)) for a in (-.45,.45)]
                SubElement(root,'polygon',{'points':' '.join(f'{x:.4f},{y:.4f}' for x,y in points),'fill':row['stroke']})
        else:SubElement(root,'rect',attrs)
    return tostring(root,encoding='unicode')


def delivery_drawio(data: dict, captures: dict | None=None) -> str:
    from xml.etree.ElementTree import Element, SubElement, tostring
    root=Element('mxfile',{'host':'OpenFOAM Workbench','type':'device'})
    for view in ('engineering_plan','spatial_overview'):
        page=SubElement(root,'diagram',{'id':view,'name':view.replace('_',' ').title()})
        scene=delivery_scene(data,view,(captures or {}).get(view))
        height=max(row.get('y',0)+row.get('height',0) for row in scene)+20 if captures else 520
        graph=SubElement(page,'mxGraphModel',{'page':'1','pageWidth':'1480' if captures else '1000','pageHeight':str(height),'grid':'1'})
        cells=SubElement(graph,'root');SubElement(cells,'mxCell',{'id':'0'});SubElement(cells,'mxCell',{'id':'1','parent':'0'})
        for index,row in enumerate(scene):
            element=SubElement(cells,'UserObject',{'id':f'{view}-{index}','label':row.get('label',''),
                **{key:row[key] for key in ('body_id','marker_id') if key in row}})
            x,y=row.get('x',0),row.get('y',0);w,h=row.get('width',0),row.get('height',0)
            style=f'fillColor={row.get("fill","none")};strokeColor={row.get("stroke","none")};'
            if row['kind']=='image':
                style+=f'shape=image;imageAspect=0;image={row["href"]};'
            elif row['kind']=='text':
                style+=f'text;html=0;align=left;verticalAlign=bottom;fontSize={row.get("size",14)};fontColor={row.get("color","#26384a")};'
                y-=row.get('size',14)+3;w,h=max(30,len(row['label'])*row.get('size',14)*.62),row.get('size',14)+6
            elif row['kind']=='circle':
                radius=row['radius'];x-=radius;y-=radius;w=h=2*radius;style+='ellipse;'
            elif row['kind']=='polygon':
                x=min(p[0] for p in row['points']);y=min(p[1] for p in row['points'])
                w=max(p[0] for p in row['points'])-x;h=max(p[1] for p in row['points'])-y
                # A bounded custom stencil preserves the projected face, rather than an axis-aligned replacement.
                from base64 import b64encode
                import zlib
                points=row['points'];shape=Element('shape',{'name':'Projected face','w':str(max(w,1)),'h':str(max(h,1)),'aspect':'variable'})
                path=SubElement(SubElement(shape,'foreground'),'path')
                for i,(px,py) in enumerate(points):SubElement(path,'move' if i==0 else 'line',{'x':str(px-x),'y':str(py-y)})
                SubElement(path,'close');SubElement(shape.find('foreground'),'fillstroke')
                packed=zlib.compress(tostring(shape))[2:-4]
                style+='shape=stencil('+b64encode(packed).decode()+');'
            if row['kind']=='line':
                cell=SubElement(element,'mxCell',{'edge':'1','parent':'1','style':style+f'endArrow={"block" if row.get("arrow") else "none"};'})
                geometry=SubElement(cell,'mxGeometry',{'relative':'1','as':'geometry'})
                for suffix,px,py in [('sourcePoint',row['x'],row['y']),('targetPoint',row['x2'],row['y2'])]:SubElement(geometry,'mxPoint',{'x':str(px),'y':str(py),'as':suffix})
            else:
                cell=SubElement(element,'mxCell',{'vertex':'1','parent':'1','style':style})
                SubElement(cell,'mxGeometry',{'x':str(x),'y':str(y),'width':str(max(w,1)),'height':str(max(h,1)),'as':'geometry'})
    return tostring(root,encoding='unicode')
