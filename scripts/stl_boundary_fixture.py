"""Small independent fluid-volume STL fixtures; no mesher or solver is launched."""
from pathlib import Path
import json

def box_triangles(size=(3.,1.,1.), divisions=4):
    triangles=[]
    for axis in range(3):
        a,b=[d for d in range(3) if d!=axis]
        for side in (0,1):
            for u in range(divisions):
                for v in range(divisions):
                    points=[]
                    for x,y in ((u,v),(u+1,v),(u+1,v+1),(u,v+1)):
                        p=[0.,0.,0.];p[axis]=size[axis]*side;p[a]=size[a]*x/divisions;p[b]=size[b]*y/divisions;points.append(p)
                    for ids in ((0,1,2),(0,2,3)):
                        t=[points[i] for i in ids];p,q,r=t;n=((q[1]-p[1])*(r[2]-p[2])-(q[2]-p[2])*(r[1]-p[1]),(q[2]-p[2])*(r[0]-p[0])-(q[0]-p[0])*(r[2]-p[2]),(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]))
                        if n[axis]*(1 if side else -1)<0:t=[t[0],t[2],t[1]]
                        triangles.append(t)
    return triangles

def create(case:Path,kind='pipe'):
    from core.plugin_case_seed import create_mesh_smoke
    create_mesh_smoke(case)
    surface=case/'geometry/Flow.stl';surface.parent.mkdir()
    triangles=box_triangles((3.,1.,1.) if kind=='pipe' else (2.,2.,.5),4)
    with surface.open('w') as f:
        f.write('solid Flow\n')
        for t in triangles:
            f.write('facet normal 0 0 0\nouter loop\n')
            for p in t:f.write('vertex '+' '.join(map(str,p))+'\n')
            f.write('endloop\nendfacet\n')
        f.write('endsolid Flow\n')
    size=[3.,1.,1.] if kind=='pipe' else [2.,2.,.5]
    metadata={'workflow':{'caseName':case.name,'geometry':{'case_path':str(case),'case_name':case.name,'success':True,'mesh_kind':'snappyHexMesh','domain':size,'bounds':{'min':[0,0,0],'max':size},'params':{'source':'hybrid_imported_cad_openscad','modules':[{'name':'Flow','body_id':'Flow','stl_path':'geometry/Flow.stl','stl_url':'/results/static/'+case.name+'/geometry/Flow.stl','bbox_min':[0,0,0],'bbox_max':size,'n_triangles':len(triangles),'faces':[],'enabled':True}]}},'solverConfig':{'application':'pimpleFoam','profile':'pimpleFoam-v2206'}}}
    (case/'.viscfd_metadata.json').write_text(json.dumps(metadata))
    write_demo_notes(case,kind)
    return surface


def write_demo_notes(case: Path, kind: str):
    """Two engineering projections from the fixture's actual original STL vertices."""
    from html import escape
    vertices=[]
    for line in (case/'geometry/Flow.stl').read_text().splitlines():
        words=line.split()
        if words and words[0]=='vertex':vertices.append(tuple(map(float,words[1:])))
    triangles=[vertices[i:i+3] for i in range(0,len(vertices),3)]
    folder=case/'engineering';folder.mkdir(exist_ok=True)
    for filename,axes,title in [('overview.svg',(0,2),'Engineering overview: X-Z'),('layout.svg',(0,1),'Spatial plan: X-Y')]:
        a,b=axes;max_a=max(p[a] for p in vertices);max_b=max(p[b] for p in vertices)
        scale=min(540/max_a,280/max_b)
        paths=[]
        for t in triangles:
            coords=' '.join(f'{60+p[a]*scale:.4f},{370-p[b]*scale:.4f}' for p in t)
            paths.append(f'<polygon points="{coords}" fill="none" stroke="#5c718b" stroke-width="0.6"/>')
        (folder/filename).write_text('<svg xmlns="http://www.w3.org/2000/svg" width="720" height="450" viewBox="0 0 720 450">'
            '<rect width="720" height="450" fill="#f7fafc"/>'
            '<g font-family="sans-serif" fill="#22324a"><text x="30" y="36" font-size="22">'+escape(kind+' — '+title)+'</text>'
            '<text x="30" y="65" font-size="14">Actual source STL triangle projection; fixture coordinates in metres</text>'
            +''.join(paths)+f'<text x="30" y="415" font-size="14">Extent in this view: {max_a:g} × {max_b:g} m. No flow solution shown.</text></g></svg>')
    (folder/'README.md').write_text('# '+kind+' boundary-region acceptance fixture\n\n'
        '![Engineering overview](overview.svg)\n\n![Spatial plan](layout.svg)\n\n'
        'This is an independent fluid-volume mesh/field-read fixture, not a validated CFD result. '
        'The plate is a shallow fluid volume with a heated zone on its top wall, not an inlet on a solid plate. '
        'Review the staged proposal for Body Flow in Geometry → Boundary regions. '
        'Cancel and reopen before explicitly confirming. Resume the acceptance script only after saving.\n\n'
        'The heater request is X/Y=0.55–1.45 m; selecting complete original triangles gives actual '
        'X/Y=0.5–1.5 m and area1 m². See the preview rather than assuming exact cutting. '
        'Mesh quality limitations are in log.checkMesh and the root acceptance.json; do not run a solver from this fixture.\n')
