"""Explicit physical regions and paired interfaces, separate from CAD and mesh."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.case_fields import literal_dictionary, native_regions, field_catalog

NAME = r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$'


class MaterialValue(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    value: float | None = None
    unit: str = Field('', max_length=40)
    source: str = Field('', max_length=500)


class Region(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(pattern=NAME)
    kind: Literal['fluid', 'solid']
    material: str = Field('', max_length=120)
    properties: dict[str, MaterialValue] = Field(default_factory=dict, max_length=40)
    physics: list[str] = Field(default_factory=list, max_length=30)
    body_ids: list[str] = Field(default_factory=list, max_length=100)
    cell_zone: str = Field('', max_length=100)
    geometry_revision: str = Field('', max_length=100)


class InterfaceSide(BaseModel):
    model_config = ConfigDict(extra='forbid')
    region: str = Field(pattern=NAME)
    patch: str = Field(pattern=NAME)


class RegionInterface(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(pattern=NAME)
    kind: str = Field('thermal', pattern=NAME)
    side_a: InterfaceSide
    side_b: InterfaceSide
    model: str = Field('compressible::turbulentTemperatureCoupledBaffleMixed', max_length=160)
    parameters: dict[str, MaterialValue] = Field(default_factory=dict, max_length=30)


class RegionModel(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    regions: list[Region] = Field(default_factory=list, max_length=50)
    interfaces: list[RegionInterface] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def identities(self):
        names = {r.name for r in self.regions}
        if len(names) != len(self.regions) or len({i.name for i in self.interfaces}) != len(self.interfaces):
            raise ValueError('Region and interface names must be unique')
        used = set()
        bodies = [body for region in self.regions for body in region.body_ids]
        if len(bodies)!=len(set(bodies)):
            raise ValueError('A whole CAD body may belong to only one physical region; split it explicitly for different volumes')
        for pair in self.interfaces:
            if pair.side_a.region == pair.side_b.region:
                raise ValueError('An interface pairs two distinct regions')
            for side in (pair.side_a, pair.side_b):
                if side.region not in names:
                    raise ValueError('Interface region is not assigned')
                key = (side.region, side.patch)
                if key in used:
                    raise ValueError('A region patch may belong to only one paired interface')
                used.add(key)
        return self


def mesh_patches(case: Path, region: str) -> list[dict]:
    from core.blockmesh_import import _poly_mesh_patch_catalog
    return _poly_mesh_patch_catalog(case, region=region)


def native_interface_evidence(case: Path, rows: list[dict]) -> list[dict]:
    patches = {(row['name'], patch['name']): patch for row in rows for patch in row['patches']}
    temperatures = {}
    seen = set()
    interfaces = []

    def side(key):
        region, name = key
        patch = patches.get(key)
        if region not in temperatures:
            fields = next((row['fields']['fields'] for row in rows if row['name'] == region), [])
            field = next((field for field in fields if field['field'] == 'T' and field['status'] == 'present'), None)
            path = field['relative_path'] if field else None
            values = literal_dictionary(case, path)[0] if path else {}
            temperatures[region] = path, values
        path, values = temperatures[region]
        return {'region': region, 'patch': name, 'present': patch is not None,
                'mesh_patch_type': patch['mesh_patch_type'] if patch else None,
                'temperature': {'path': path, **{key: values.get(('boundaryField', name, key))
                                                for key in ('type', 'kappaMethod', 'Tnbr')}}}

    for key, patch in patches.items():
        peer = (patch.get('sample_region'), patch.get('sample_patch'))
        if not all(peer) or peer[0] == key[0]:
            continue
        reverse = patches.get(peer) or {}
        reciprocal = (reverse.get('sample_region'), reverse.get('sample_patch')) == key
        identity = tuple(sorted((key, peer))) if reciprocal else (key, peer)
        if identity in seen:
            continue
        seen.add(identity)
        interfaces.append({'sides': [side(key), side(peer)], 'reciprocal': reciprocal})
    return interfaces


def region_context(case: Path, *, time_name: str | None = None) -> dict:
    from core.case_configuration import read_config
    configuration = read_config(case)
    assigned = configuration.region_model if configuration else None
    native = native_regions(case)
    rows, issues = [], []
    by_name = {r.name: r for r in assigned.regions} if assigned else {}
    from core.case_configuration import META_FILE
    import json
    from core.case_paths import safe_case_file
    metadata_path = safe_case_file(case, META_FILE)
    metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() and metadata_path.stat().st_size<2_000_000 else {}
    current_geometry = (((metadata.get('workflow') or {}).get('geometry') or {}).get('params') or {}).get('studio_revision')
    for name in dict.fromkeys([r['name'] for r in native] + list(by_name)):
        observed = next((r for r in native if r['name'] == name), {})
        record = by_name.get(name)
        fields = field_catalog(case, region=name, time_name=time_name)
        patches = mesh_patches(case, name)
        thermo, unresolved = literal_dictionary(case, f'constant/{name}/thermophysicalProperties')
        if record and record.geometry_revision and current_geometry and record.geometry_revision!=current_geometry:
            issues.append({'object':name,'field':'region_model.'+name,'code':'geometry_mapping_stale',
                           'message':'CAD revision changed since this region assignment.','action':'Review body identities, zones and interface faces before rebinding the region to the current geometry revision.'})
        if record and observed.get('kind') in {'fluid','solid'} and record.kind!=observed['kind']:
            issues.append({'object':name,'field':'constant/regionProperties','code':'region_kind_mismatch',
                           'message':'Assigned type differs from the native region declaration.','action':'Review the saved assignment and native regionProperties together.'})
        rows.append({'name': name, 'kind': record.kind if record else observed.get('kind', 'unknown'),
                     'assignment': record.model_dump(mode='json') if record else None,
                     'native_source': observed.get('source'), 'patches': patches, 'fields': fields,
                     'thermo': {'.'.join(k): v for k, v in thermo.items()}, 'unresolved': unresolved})
        for field in fields['fields']:
            if field['status'] == 'missing':
                issues.append({'object': name, 'field': field['relative_path'], 'code': 'required_field_missing',
                               'message': f"Required {field['field']} field is missing.",
                               'action': 'Review the declared model and create or import this native field.'})
        if record and not observed:
            issues.append({'object': name, 'field': f'constant/{name}/polyMesh', 'code': 'region_not_generated',
                           'message': 'Assigned region has no native region evidence.',
                           'action': 'Review volume/zone ownership before explicitly generating the region mesh.'})
    pairs = []
    for pair in assigned.interfaces if assigned else []:
        sides = []
        for side in (pair.side_a, pair.side_b):
            row = next(r for r in rows if r['name'] == side.region)
            other = pair.side_b if side is pair.side_a else pair.side_a
            patch = next((p for p in row['patches'] if p['name'] == side.patch), None)
            sides.append({'region': side.region, 'patch': side.patch, 'present': patch is not None,
                          'mesh_patch_type': patch.get('mesh_patch_type') if patch else None})
            if patch is None:
                issues.append({'object': pair.name, 'field': f'constant/{side.region}/polyMesh/boundary',
                               'code': 'interface_patch_missing', 'message': f'{side.region}/{side.patch} is not emitted.',
                               'action': 'Generate or remap both native patches, then review their mapping and temperature conditions.'})
            elif pair.kind=='thermal' and (patch.get('sample_region'),patch.get('sample_patch'))!=(other.region,other.patch):
                issues.append({'object':pair.name,'field':patch['provenance'],'code':'interface_mapping_mismatch',
                               'message':f'{side.region}/{side.patch} does not map to its declared partner.',
                               'action':'Review sampleRegion/samplePatch (or a version-specific mapping implementation) on both sides.'})
        pairs.append({**pair.model_dump(mode='json'), 'sides': sides,
                      'status': 'patches_present' if all(s['present'] for s in sides) else 'needs_mapping',
                      'qualification': 'Mapping and heat conservation require native checks.'})
    return {'schema_version': 1, 'model': assigned.model_dump(mode='json') if assigned else None,
            'regions': rows, 'interfaces': pairs,
            'native_interfaces': native_interface_evidence(case, rows), 'issues': issues,
            'scope': 'Saved assignments and literal native evidence; no tools were run.'}
