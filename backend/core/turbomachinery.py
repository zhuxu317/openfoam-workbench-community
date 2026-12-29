"""Trusted Project recipe; generated CAD remains an isolated Studio draft."""
from __future__ import annotations

import hashlib
import json
import math
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

TYPE_ID = 'workbench.turbomachinery'


class Parameters(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    blade_count: int = Field(default=8, ge=2, le=32, strict=True)
    hub_radius: float = Field(default=.03, ge=.001, le=10)
    tip_radius: float = Field(default=.1, ge=.002, le=20)
    blade_height: float = Field(default=.02, ge=.0002, le=5)
    blade_thickness: float = Field(default=.003, ge=.0001, le=1)
    disk_thickness: float = Field(default=.005, ge=.0002, le=1)
    sweep_angle: float = Field(default=30, ge=-65, le=65)
    speed_rpm: float = Field(default=1000, ge=-100000, le=100000)

    @model_validator(mode='after')
    def dimensions(self):
        if self.tip_radius <= self.hub_radius + self.blade_thickness:
            raise ValueError('Tip radius must exceed hub radius plus blade thickness')
        if self.blade_thickness >= self.hub_radius * .5:
            raise ValueError('Blade thickness must be below half the hub radius')
        if self.blade_thickness * self.blade_count >= self.hub_radius * 4:
            raise ValueError('Blade count and thickness leave insufficient space at the hub')
        return self


FIELDS = [
    ('blade_count', 'Blade count', 'count', 2, 32),
    ('hub_radius', 'Hub radius', 'm', .001, 10),
    ('tip_radius', 'Tip radius', 'm', .002, 20),
    ('blade_height', 'Blade height', 'm', .0002, 5),
    ('blade_thickness', 'Blade thickness', 'm', .0001, 1),
    ('disk_thickness', 'Disk thickness', 'm', .0002, 1),
    ('sweep_angle', 'Blade sweep', 'deg', -65, 65),
    ('speed_rpm', 'Rotation speed', 'rpm', -100000, 100000),
]

class MeshIntent(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    mesh_rotation_model: Literal['mrf','ami'] = 'mrf'
    mesh_reference_geometry: bool = False
    mesh_upstream_row_blades: int | None = Field(default=None, ge=0, le=1000, strict=True)
    mesh_runner_row_blades: int | None = Field(default=None, ge=0, le=1000, strict=True)
    mesh_downstream_row_blades: int | None = Field(default=None, ge=0, le=1000, strict=True)
    mesh_extent_mode: Literal['full-annulus','periodic-sector'] = 'full-annulus'
    mesh_axis_x: float = Field(default=0, ge=-1e6, le=1e6)
    mesh_axis_y: float = Field(default=0, ge=-1e6, le=1e6)
    mesh_axis_z: float = Field(default=1, ge=-1e6, le=1e6)
    mesh_origin_x: float = Field(default=0, ge=-1e5, le=1e5)
    mesh_origin_y: float = Field(default=0, ge=-1e5, le=1e5)
    mesh_origin_z: float = Field(default=0, ge=-1e5, le=1e5)
    mesh_rotor_radius: float = Field(default=.12, ge=1e-6, le=1e5)
    mesh_axial_min: float = Field(default=-.005, ge=-1e5, le=1e5)
    mesh_axial_max: float = Field(default=.03, ge=-1e5, le=1e5)
    mesh_target_size: float = Field(default=.001, ge=1e-6, le=1)
    mesh_gap_cells: int = Field(default=6, ge=3, le=30, strict=True)
    mesh_layers: int = Field(default=5, ge=0, le=30, strict=True)
    mesh_max_cells: int = Field(default=750000, ge=1000, le=20000000, strict=True)
    mesh_cell_zone: str = Field(default='rotor', pattern=r'^[A-Za-z][A-Za-z0-9_]{0,62}$')
    mesh_rotor_patch: str = Field(default='rotorInterface', pattern=r'^[A-Za-z][A-Za-z0-9_]{0,62}$')
    mesh_stator_patch: str = Field(default='statorInterface', pattern=r'^[A-Za-z][A-Za-z0-9_]{0,62}$')
    mesh_rotor_downstream_patch: str = Field(default='rotorDownstreamInterface', pattern=r'^[A-Za-z][A-Za-z0-9_]{0,62}$')
    mesh_stator_downstream_patch: str = Field(default='statorDownstreamInterface', pattern=r'^[A-Za-z][A-Za-z0-9_]{0,62}$')

    @model_validator(mode='after')
    def frame(self):
        if not any((self.mesh_axis_x,self.mesh_axis_y,self.mesh_axis_z)):
            raise ValueError('Rotation axis must be nonzero')
        if self.mesh_axial_min>=self.mesh_axial_max:
            raise ValueError('Axial end must be greater than axial start')
        ami_patch_names=(self.mesh_rotor_patch,self.mesh_stator_patch,
                         self.mesh_rotor_downstream_patch,self.mesh_stator_downstream_patch)
        if self.mesh_rotation_model=='ami' and len(set(ami_patch_names))!=len(ami_patch_names):
            raise ValueError('Sliding mesh requires four distinct patch names for upstream and downstream AMI pairs')
        return self

MESH_LABELS = dict(mesh_rotation_model='Rotation model',mesh_reference_geometry='Use imported reference geometry for mesh planning',
                   mesh_upstream_row_blades='Upstream stationary blade count (0 = none)',
                   mesh_runner_row_blades='Runner blade count (imported reference)',
                   mesh_downstream_row_blades='Downstream stationary blade count (0 = none)',
                   mesh_extent_mode='Circumferential extent',
                   mesh_axis_x='Axis X',mesh_axis_y='Axis Y',mesh_axis_z='Axis Z',
                   mesh_origin_x='Origin X',mesh_origin_y='Origin Y',mesh_origin_z='Origin Z',mesh_rotor_radius='Rotating-domain radius',
                   mesh_axial_min='Axial start from origin',mesh_axial_max='Axial end from origin',mesh_target_size='Target mesh size',
                   mesh_gap_cells='Cells across minimum gap',mesh_layers='Boundary layers',mesh_max_cells='Cell budget',mesh_cell_zone='Rotating cellZone',
                   mesh_rotor_patch='Rotor upstream AMI patch',mesh_stator_patch='Stator upstream AMI patch',
                   mesh_rotor_downstream_patch='Rotor downstream AMI patch',mesh_stator_downstream_patch='Stator downstream AMI patch')

def mesh_parameters():
    defaults=MeshIntent().model_dump();rows=[]
    for name,label in MESH_LABELS.items():
        kind=('boolean' if name=='mesh_reference_geometry' else
              'string' if name in {'mesh_rotation_model','mesh_extent_mode','mesh_cell_zone','mesh_rotor_patch','mesh_stator_patch',
                                   'mesh_rotor_downstream_patch','mesh_stator_downstream_patch'} else 'number')
        unit=('blades' if name.endswith('_row_blades') else
              'm' if any(s in name for s in ('origin_','radius','axial_','target_size')) else '')
        bounds=next((x for x in MeshIntent.model_fields[name].metadata if hasattr(x,'ge')),None)
        upper=next((x for x in MeshIntent.model_fields[name].metadata if hasattr(x,'le')),None)
        rows.append(dict(name=name,label=label,kind=kind,unit=unit,
                         minimum=bounds.ge if bounds else None,maximum=upper.le if upper else None,binding='mesh_intent.'+name.removeprefix('mesh_')))
    return rows

def mesh_intent(values,speed_rpm):
    optional={'mesh_reference_geometry','mesh_upstream_row_blades','mesh_runner_row_blades',
              'mesh_downstream_row_blades','mesh_extent_mode'}
    patches={'mesh_rotor_patch','mesh_stator_patch','mesh_rotor_downstream_patch','mesh_stator_downstream_patch'}
    required=set(MeshIntent.model_fields)-optional
    if values.get('mesh_rotation_model')!='ami':required-=patches
    missing=required-values.keys()
    if missing:return dict(validation='missing',issues=['Set the missing mesh intent parameters: '+', '.join(sorted(missing))+'.'])
    geometry_values={**Parameters().model_dump(),**{k:v for k,v in values.items() if k in Parameters.model_fields}}
    raw={**MeshIntent().model_dump(),**{k:v for k,v in values.items() if k in MeshIntent.model_fields}}
    if speed_rpm is None:return dict(validation='missing',issues=['Set rotation speed before deriving angular velocity.'])
    try:mesh=MeshIntent.model_validate(raw)
    except ValidationError as error:
        return dict(validation='invalid',issues=[str('.'.join(map(str,e['loc'])))+': '+e['msg'] for e in error.errors()])
    axis=[mesh.mesh_axis_x,mesh.mesh_axis_y,mesh.mesh_axis_z];length=math.hypot(*axis);axis=[x/length for x in axis]
    origin=[mesh.mesh_origin_x,mesh.mesh_origin_y,mesh.mesh_origin_z]
    blocking=[];review=[]
    tip_radius=geometry_values.get('tip_radius');axial_max=geometry_values.get('disk_thickness',0)+geometry_values.get('blade_height',0)
    default_frame=all(abs(x-y)<1e-9 for x,y in zip(axis,[0,0,1])) and all(abs(x)<1e-9 for x in origin)
    if mesh.mesh_reference_geometry:
        alignment='requires-manual-reference-frame'
        review.append('Imported reference geometry keeps its original coordinates. Confirm its rotation axis, origin and fluid-region bounds against the saved mesh before using this cylinder.')
    elif default_frame:
        if tip_radius is not None and mesh.mesh_rotor_radius<=tip_radius:
            blocking.append(f'Rotating-domain radius {mesh.mesh_rotor_radius:g} m must exceed the generated concept tip radius {tip_radius:g} m.')
        if mesh.mesh_axial_min>0:
            blocking.append('The rotating-domain axial start must include the generated concept base at z = 0 m.')
        if mesh.mesh_axial_max<axial_max:
            blocking.append(f'Rotating-domain axial end {mesh.mesh_axial_max:g} m does not include the generated concept end at z = {axial_max:g} m.')
        alignment='matches-generated-concept-frame' if not blocking else 'does-not-enclose-generated-concept'
    else:
        alignment='requires-manual-frame-review'
        review.append('Generated concept starts centered on +Z. Confirm that its Geometry Studio transform matches this custom mesh axis and origin.')
    if mesh.mesh_reference_geometry:
        row_counts={
            'upstream_stationary':mesh.mesh_upstream_row_blades,
            'runner':mesh.mesh_runner_row_blades,
            'downstream_stationary':mesh.mesh_downstream_row_blades,
        }
    else:
        row_counts={
            'upstream_stationary':0 if mesh.mesh_upstream_row_blades is None else mesh.mesh_upstream_row_blades,
            'runner':geometry_values.get('blade_count') if mesh.mesh_runner_row_blades is None else mesh.mesh_runner_row_blades,
            'downstream_stationary':0 if mesh.mesh_downstream_row_blades is None else mesh.mesh_downstream_row_blades,
        }
        if any(row_counts[name] for name in ('upstream_stationary','downstream_stationary')):
            review.append('The generated radial-impeller concept does not include stationary blade rows. Select imported reference geometry before using those row counts for pitch planning.')
    unknown_rows=[name for name,count in row_counts.items() if count is None]
    active_counts=[count for count in row_counts.values() if count is not None and count>0]
    common_divisor=0
    for count in active_counts:
        common_divisor=math.gcd(common_divisor,count)
    sector_angle=360/common_divisor if common_divisor>0 else None
    sector_blades={name:count//common_divisor for name,count in row_counts.items() if count is not None and count>0} if common_divisor>0 else {}
    periodicity_status='not-requested'
    if mesh.mesh_extent_mode=='periodic-sector':
        periodicity_status='invalid'
        if unknown_rows:
            blocking.append('Periodic-sector compatibility cannot be assessed until every imported blade-row count is declared: '+', '.join(unknown_rows)+'.')
        elif not active_counts:
            blocking.append('Periodic-sector mode requires at least one declared blade row.')
        elif common_divisor<=1:
            blocking.append('The declared blade rows have no common sector smaller than 360°. Use a full-annulus mesh or review a pitch-change interface method.')
        else:
            periodicity_status='candidate-only'
            review.append(f'A {sector_angle:g}° rotational sector is a geometric pitch candidate ({common_divisor} sectors per annulus; blade counts per sector {sector_blades}). Verify periodic boundaries, row interfaces and phase alignment before meshing.')
    elif unknown_rows:
        review.append('Some imported blade-row counts are unknown; the full-annulus extent remains valid as a planning choice, but periodic-sector reduction is not assessed.')
    elif common_divisor==1 and len(active_counts)>1:
        review.append('The declared row counts have no common periodic sector smaller than 360°. Full annulus is required for a pitch-matched mesh unless a pitch-change interface method is separately designed.')
    elif common_divisor>1 and len(active_counts)>1:
        review.append(f'The declared rows admit a {sector_angle:g}° common-pitch candidate, but this plan keeps the requested full annulus.')
    elif common_divisor>1 and len(active_counts)==1:
        review.append(f'The declared rotating row has a {sector_angle:g}° single-row pitch candidate; this plan keeps the full annulus and creates no periodic boundaries.')
    periodicity=dict(mode=mesh.mesh_extent_mode,status=periodicity_status,row_blade_counts=row_counts,
                     common_sector_count=common_divisor or None,sector_angle_deg=sector_angle,
                     blades_per_sector=sector_blades,unknown_rows=unknown_rows,
                     creates_periodic_boundaries=False)
    mrf = mesh.mesh_rotation_model == 'mrf'
    domain_role = ('Candidate selector for fluid cells in the MRF cellZone only; it does not create a mesh interface. '
                   'Audit cell and patch ownership. Where the selected OpenFOAM release supports it, keep stationary '
                   'wall faces out of MRF wall-velocity correction with nonRotatingPatches; do not subtract owner '
                   'cells blindly.') if mrf else (
                   'Candidate envelope for the rotating fluid region only. It does not create a mesh or AMI surfaces; '
                   'build and review matched cyclicAMI patch coverage against the actual fluid geometry.')
    return dict(validation='invalid' if blocking else 'valid-intent',issues=blocking,review_findings=review,
                geometry_alignment=alignment,
                generated_concept_extent=None if mesh.mesh_reference_geometry else dict(axis=[0,0,1],origin_m=[0,0,0],radial_max_m=tip_radius,
                                              axial_min_m=0,axial_max_m=axial_max),
                periodicity=periodicity,
                rotation_model=mesh.mesh_rotation_model,axis=axis,origin_m=origin,
                angular_velocity_rad_s=speed_rpm*2*math.pi/60,
                domain=dict(shape='cylinder',intent_kind='mrf-cellZone-selector' if mrf else 'ami-rotating-region-envelope',
                            radius_m=mesh.mesh_rotor_radius,point1_m=[o+a*mesh.mesh_axial_min for o,a in zip(origin,axis)],
                            point2_m=[o+a*mesh.mesh_axial_max for o,a in zip(origin,axis)],role=domain_role,
                            creates_mesh=False,creates_interface=False),
                cell_zone=mesh.mesh_cell_zone,thermophysical_region=None,
                ami_interfaces=([dict(position='upstream',rotating_patch=mesh.mesh_rotor_patch,stationary_patch=mesh.mesh_stator_patch),
                                 dict(position='downstream',rotating_patch=mesh.mesh_rotor_downstream_patch,stationary_patch=mesh.mesh_stator_downstream_patch)]
                                if mesh.mesh_rotation_model=='ami' else []),
                targets=dict(size_m=mesh.mesh_target_size,cells_across_gap=mesh.mesh_gap_cells,boundary_layers=mesh.mesh_layers,max_cells=mesh.mesh_max_cells),
                scope='Saved mesh intent only. Review native version, fluid-domain ownership, surface quality, interfaces, y+ and compute budget before generating files.')

SOURCE = '''from build123d import *
import math
r0 = params["hub_radius"]
r1 = params["tip_radius"]
t = params["blade_thickness"]
a = math.radians(params["sweep_angle"])
left = [((r0+(r1-r0)*j/24)*math.cos(a*j/24+t/(2*(r0+(r1-r0)*j/24))), (r0+(r1-r0)*j/24)*math.sin(a*j/24+t/(2*(r0+(r1-r0)*j/24)))) for j in range(25)]
right = [((r0+(r1-r0)*j/24)*math.cos(a*j/24-t/(2*(r0+(r1-r0)*j/24))), (r0+(r1-r0)*j/24)*math.sin(a*j/24-t/(2*(r0+(r1-r0)*j/24)))) for j in range(24,-1,-1)]
with BuildSketch() as section:
    Polygon(left+right, align=None)
blade = Pos(0,0,params["disk_thickness"])*extrude(section.sketch, amount=params["blade_height"])
disk = Cylinder(r1, params["disk_thickness"], align=(Align.CENTER,Align.CENTER,Align.MIN))
hub = Cylinder(r0, params["blade_height"]+params["disk_thickness"], align=(Align.CENTER,Align.CENTER,Align.MIN))
result = {"hub_disk": disk+hub}
for i in range(params["blade_count"]):
    result[f"blade_{i+1}"] = Rot(0,0,360*i/params["blade_count"])*blade
'''


def template():
    from core.custom_systems import Manifest
    manifest = Manifest(
        id=TYPE_ID, version='1.2.0', name='Turbomachinery', category='geometry',
        description='A radial impeller concept generator with explicit rotating-domain and multi-row periodicity planning. Reference turbine and pump CAD may also be exchanged through Files.',
        software='Geometry Studio / OpenCFD OpenFOAM',
        ports=[dict(id='source', label='Reference CAD', direction='in', data_type='geometry'),
               dict(id='geometry', label='Runner / impeller geometry', direction='out', data_type='geometry'),
               dict(id='mesh', label='Fluid-domain mesh', direction='out', data_type='mesh'),
               dict(id='setup', label='Rotation and mesh plan', direction='out', data_type='parameters')],
        parameters=[dict(name=name, label=label, kind='number', unit=unit, minimum=low, maximum=high)
                    for name,label,unit,low,high in FIELDS]+mesh_parameters(),
        agent_notes='The built-in generator is a radial impeller concept, not Francis-99 or FDA reference geometry. Preserve reference CAD and experimental operating points. Imported machine rows may be entered for a full-annulus versus common-pitch sector feasibility review; a periodic-sector candidate is not a generated cyclic boundary or validated interface. A single rotating row in sliding-mesh mode needs two distinct upstream/downstream cyclicAMI patch pairs. Separate solids, fluid domains, rotating cellZone, AMI patches and thermophysical regions. MRF dictionary placement/options vary by OpenFOAM year release: inspect the selected installation rather than assuming one universal mapping. Audit cell and patch ownership; do not blindly subtract cells because they also own a stationary wall face. Where supported, configure stationary wall faces through the release-native nonRotatingPatches behavior. No automatic mesh, native files, solver or parameter-sweep execution. Review the generated Studio draft before Commit and Apply.',
    )
    return dict(id=TYPE_ID, plugin=dict(manifest=manifest.model_dump(mode='json'), origin='Workbench built-in recipe', commit=''),
                values={**Parameters().model_dump(),**MeshIntent().model_dump(exclude_none=True)}, recipe='radial-impeller-v1')


def _builtin_manifests():
    """Pin trusted recipes while preserving exact saved 1.0.0 and 1.1.0 manifests."""
    current=template()['plugin']['manifest']
    old_patch_fields={'mesh_rotor_downstream_patch','mesh_stator_downstream_patch'}
    v11={**current,'version':'1.1.0',
         'agent_notes':'The built-in generator is a radial impeller concept, not Francis-99 or FDA reference geometry. Preserve reference CAD and experimental operating points. Imported machine rows may be entered for a full-annulus versus common-pitch sector feasibility review; a periodic-sector candidate is not a generated cyclic boundary or validated interface. Separate solids, fluid domains, rotating cellZone, AMI patches and thermophysical regions. MRF dictionary placement/options vary by OpenFOAM year release: inspect the selected installation rather than assuming one universal mapping. Audit cell and patch ownership; do not blindly subtract cells because they also own a stationary wall face. Where supported, configure stationary wall faces through the release-native nonRotatingPatches behavior. No automatic mesh, native files, solver or parameter-sweep execution. Review the generated Studio draft before Commit and Apply.',
         'parameters':[dict(row) for row in current['parameters'] if row['name'] not in old_patch_fields]}
    for row in v11['parameters']:
        if row['name']=='mesh_rotor_patch':row['label']='Rotor AMI patch'
        elif row['name']=='mesh_stator_patch':row['label']='Stator AMI patch'
    v10={**v11,'version':'1.0.0',
         'description':'A radial impeller concept generator with explicit rotating-domain and mesh planning. Reference turbine and pump CAD may also be exchanged through Files.',
         'agent_notes':'The built-in generator is a radial impeller concept, not Francis-99 or FDA reference geometry. Preserve reference CAD and experimental operating points. Separate solids, fluid domains, rotating cellZone, AMI patches and thermophysical regions. No automatic mesh, native files, solver or parameter-sweep execution. Review the generated Studio draft before Commit and Apply.',
         'parameters':[row for row in v11['parameters'] if row['name'] not in {
             'mesh_reference_geometry','mesh_upstream_row_blades','mesh_runner_row_blades',
             'mesh_downstream_row_blades','mesh_extent_mode'}]}
    return [current,v11,v10]


def is_builtin_manifest(value):
    return value in _builtin_manifests()


def is_builtin_upgrade(before,after):
    current,*previous=_builtin_manifests()
    return before in previous and after==current


def recipe(values, *, require_complete=False):
    if require_complete:
        missing=set(Parameters.model_fields)-{'speed_rpm'}-values.keys()
        if missing:
            raise ValueError('Set the missing System parameters: '+', '.join(sorted(missing)))
    unknown=set(values)-Parameters.model_fields.keys()-MeshIntent.model_fields.keys()
    if unknown:raise ValueError('Unknown System parameters: '+', '.join(sorted(unknown)))
    parameters = Parameters.model_validate({k:v for k,v in values.items() if k in Parameters.model_fields})
    data = parameters.model_dump()
    if require_complete and 'speed_rpm' not in values:data.pop('speed_rpm')
    source_parameters = {name: dict(value=data[name], unit=unit, label=label)
                         for name,label,unit,_,_ in FIELDS if name != 'speed_rpm'}
    all_values={**data,**MeshIntent().model_dump(),**{k:v for k,v in values.items() if k in MeshIntent.model_fields}}
    basis = hashlib.sha256(json.dumps(all_values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return dict(recipe='radial-impeller-v1', parameter_basis=basis, source_code=SOURCE,
                source_parameters=source_parameters, units='m', values=all_values,
                scope='Geometry draft only. This concept does not reproduce a reference turbine or pump.',
                mesh_plan=dict(
                    status='requires-domain-and-mesh-review',
                    intent=mesh_intent(values,data.get('speed_rpm')),
                    steady='MRF cellZone in one fluid region; set axis/origin/speed and rotating walls explicitly.',
                    transient='Sliding mesh requires a rotating fluid volume and separately reviewed upstream and downstream cyclicAMI patch pairs.',
                    geometry='Solid blades and hub are not the rotating fluid domain or a thermophysical region.',
                    controls=['Blade leading/trailing edges and passage gaps', 'Hub, shroud and tip-clearance refinement',
                              'Boundary layers and measured y+', 'Interface coverage, mesh quality and conservation'],
                    tools='Use blockMesh plus snappyHexMesh or an imported qualified mesh; no dedicated blade mesher is assumed. The saved cell budget is a planning target, not a resource reservation; the selected host and shared scheduler still govern any mesh job.',
                ))


def saved_instance(case, instance_id, expected_revision, input_revision):
    from fastapi import HTTPException
    from core import case_access, custom_systems
    case_access.check_revision(case, input_revision)
    project = custom_systems.read_project(case)
    if project['revision'] != expected_revision:
        raise HTTPException(409, 'Systems changed. Save or compare your draft before generating geometry.')
    instance = next((i for i in project['document']['instances'] if i['id'] == instance_id and not i['archived']), None)
    if not instance or instance['type_id'] != TYPE_ID:
        raise HTTPException(422, 'Choose an active Turbomachinery System')
    installed = next(p['manifest'] for p in project['document']['plugins'] if p['manifest']['id'] == TYPE_ID)
    if not is_builtin_manifest(installed):
        raise HTTPException(409, 'This System is not the pinned built-in generator definition')
    return instance
