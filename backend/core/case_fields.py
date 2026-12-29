"""Bounded literal field discovery shared by region and boundary inspection."""
from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import re

from fastapi import HTTPException

from core.case_paths import safe_case_file
from openfoam_dict import dictionary_evidence

MAX_TEXT = 2_000_000
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
FIELD_CLASS = re.compile(r'^(vol|surface|point)(Scalar|Vector|SphericalTensor|SymmTensor|Tensor)Field$')


def _dictionary_snapshot(path: Path, relative: str, *, block_spans: bool = False) -> tuple:
    """Read one bounded dictionary and retain its source alongside the parsed evidence."""
    if not path.is_file():
        return {}, [], None, None, ''
    with path.open('rb') as handle:
        prefix = handle.read(8192)
        header = re.sub(r'/\*.*?\*/|//[^\n]*', '', prefix.decode('utf-8', errors='replace'), flags=re.S)
        foamfile = re.search(r'\bFoamFile\s*\{([^{}]*)\}', header)
        if foamfile and re.search(r'\bformat\s+binary\s*;', foamfile[1]):
            return {}, [{'code': 'binary_input', 'source': relative}], None, None, header
        if path.stat().st_size > MAX_TEXT:
            return {}, [{'code': 'inspection_limit', 'source': relative}], None, None, header
        raw = prefix + handle.read(MAX_TEXT + 1 - len(prefix))
    if len(raw) > MAX_TEXT:
        return {}, [{'code': 'inspection_limit', 'source': relative}], None, None, header
    if b'\0' in raw:
        return {}, [{'code': 'binary_input', 'source': relative}], None, None, header
    try:
        text = raw.decode('utf-8')
        source = text
    except UnicodeDecodeError:
        text = raw.decode('utf-8', errors='replace')
        source = None
    evidence = dictionary_evidence(text, block_spans=block_spans)
    values = {tuple(row['path']): row['value'] for row in evidence['entries'] if row['literal']}
    unresolved = [{**row, 'source': relative} for row in evidence['unresolved']]
    return values, unresolved, source, evidence, header


def literal_dictionary(case: Path, relative: str) -> tuple[dict, list]:
    values, unresolved, *_ = _dictionary_snapshot(safe_case_file(case, relative), relative)
    return values, unresolved

def native_regions(case: Path) -> list[dict]:
    values, _ = literal_dictionary(case, 'constant/regionProperties')
    result = {}
    for kind, names in re.findall(r'([A-Za-z][A-Za-z0-9_]*)\s*\(\s*([^()]*)\)', values.get(('regions',), '')):
        for name in names.split():
            if NAME.fullmatch(name):
                result[name] = {'name': name, 'kind': kind, 'source': 'constant/regionProperties'}
    inspected = 0
    for parent in ('constant', '0', '0.orig'):
        folder = safe_case_file(case, parent)
        if not folder.is_dir():
            continue
        children = list(folder.iterdir())
        if len(children) > 2000:
            raise HTTPException(422, 'Region discovery exceeds the bounded directory limit')
        for path in children:
            if path.is_symlink() or not path.is_dir() or not NAME.fullmatch(path.name):
                continue
            if path.name in result:
                continue
            has_mesh = (path / 'polyMesh').is_dir()
            has_fields = False
            if parent != 'constant':
                for field in path.iterdir():
                    inspected += 1
                    if inspected > 2000:
                        raise HTTPException(422, 'Select declared regions for this large Case')
                    if not field.is_file() or field.is_symlink():
                        continue
                    with field.open('rb') as handle:
                        prefix = handle.read(8192).decode(errors='replace')
                    match = re.search(r'\bclass\s+([^;\s]+)\s*;', prefix)
                    if match and FIELD_CLASS.fullmatch(match[1]):
                        has_fields = True
                        break
            if has_mesh or has_fields:
                result.setdefault(path.name, {'name': path.name, 'kind': 'unknown', 'source': str(path.relative_to(case))})
    return list(result.values())


def field_time(case: Path, requested: str | None, region: str = '') -> str:
    if requested in (None, ''):
        return '0' if safe_case_file(case, f'0/{region}' if region else '0').is_dir() else '0.orig'
    if requested == 'latest':
        times = []
        for index, path in enumerate(case.iterdir()):
            if index > 10000:
                raise HTTPException(422, 'Select an explicit time for this large Case')
            if path.is_symlink() or not path.is_dir() or (region and not (path / region).is_dir()):
                continue
            try:
                value = float(path.name)
            except ValueError:
                continue
            if math.isfinite(value) and value >= 0:
                times.append((value, path.name))
        return max(times)[1] if times else field_time(case, None, region)
    try:
        valid = requested == '0.orig' or (math.isfinite(float(requested)) and float(requested) >= 0)
    except ValueError:
        valid = False
    if not valid or '/' in requested or '\\' in requested:
        raise HTTPException(400, 'Choose a non-negative numeric time, 0.orig or latest')
    return requested


def required_fields(case: Path, region: str = '') -> set[str]:
    prefix = f'constant/{region}/' if region else 'constant/'
    result = set()
    for filename in ('momentumTransport', 'turbulenceProperties'):
        values, _ = literal_dictionary(case, prefix + filename)
        simulation = values.get(('simulationType',), '')
        if simulation == 'laminar':
            continue
        model = values.get(('RAS', 'model'), values.get(('RAS', 'RASModel'), values.get(('LES', 'model'), values.get(('LES', 'LESModel'), ''))))
        if model in {'kOmegaSST', 'kOmega', 'kOmegaSSTSAS'}:
            result.update(('k', 'omega', 'nut'))
        elif model in {'kEpsilon', 'RNGkEpsilon', 'realizableKE'}:
            result.update(('k', 'epsilon', 'nut'))
        elif model in {'SpalartAllmaras', 'SpalartAllmarasDES'}:
            result.update(('nuTilda', 'nut'))
    control, _ = literal_dictionary(case, 'system/controlDict')
    application = control.get(('application',), '')
    kind = next((row['kind'] for row in native_regions(case) if row['name'] == region), '') if region else ''
    if application in {'chtMultiRegionFoam', 'chtMultiRegionSimpleFoam'} and kind in {'fluid', 'solid'}:
        result.add('T')
        thermo, _ = literal_dictionary(case, prefix + 'thermophysicalProperties')
        if thermo.get(('thermoType','type')) in {'heRhoThermo','heSolidThermo'}:
            result.add('p')
        if kind == 'fluid':
            result.add('U')
            if thermo.get(('thermoType','type')) == 'heRhoThermo':
                result.add('p_rgh')
    elif not region and application in {'simpleFoam', 'pimpleFoam', 'pisoFoam', 'icoFoam'}:
        result.update(('U', 'p'))
    return result


def field_catalog(case: Path, *, region: str = '', time_name: str | None = None,
                  relative_path: str | None = None,
                  inspect: Callable[[dict, str | None, dict | None], dict] | None = None) -> dict:
    if region and not NAME.fullmatch(region):
        raise HTTPException(400, 'Invalid region name')
    selected = field_time(case, time_name, region)
    prefix = f'{selected}/{region}' if region else selected
    folder = safe_case_file(case, prefix)
    required = set()
    if relative_path is None:
        if selected in {'0', '0.orig'}:
            required = required_fields(case, region)
        children = sorted(folder.iterdir()) if folder.is_dir() else []
    else:
        name = Path(relative_path).name
        children = [folder / name] if name not in {'', '.', '..'} and relative_path == f'{prefix}/{name}' else []
    fields, notices = {}, []
    if len(children) > 400:
        raise HTTPException(422, 'Field discovery exceeds the bounded file limit')
    for path in children:
        if not path.is_file() or path.is_symlink() or path.name.startswith('.'):
            continue
        relative = path.relative_to(case).as_posix()
        values, unresolved, source, evidence, header = _dictionary_snapshot(path, relative, block_spans=inspect is not None)
        field_class = values.get(('FoamFile', 'class'), '')
        if not field_class and unresolved:
            block = re.search(r'\bFoamFile\s*\{([^{}]*)\}', header)
            if block:
                for key in ('class', 'format'):
                    match = re.search(r'\b' + key + r'\s+([^;\s]+)\s*;', block[1])
                    if match:
                        values[('FoamFile', key)] = match[1]
                field_class = values.get(('FoamFile', 'class'), '')
        if not FIELD_CLASS.fullmatch(field_class):
            notices.extend(unresolved)
            continue
        row = {'field': path.name, 'relative_path': relative, 'region': region,
            'time_name': selected, 'field_class': field_class, 'dimensions': values.get(('dimensions',)),
            'format': values.get(('FoamFile', 'format'), 'unknown'), 'required': path.name in required,
            'status': 'unsupported' if unresolved and not values.get(('dimensions',)) else 'present',
            'source': 'native', 'unresolved': unresolved}
        if inspect is not None and row['status'] == 'present':
            row.update(inspect(row, source, evidence))
        fields[path.name] = row
    for name in sorted(required - fields.keys()):
        exists = safe_case_file(case, f'{prefix}/{name}').is_file()
        fields[name] = {'field': name, 'relative_path': f'{prefix}/{name}', 'region': region,
            'time_name': selected, 'field_class': None, 'dimensions': None, 'format': None,
            'required': True, 'status': 'unsupported' if exists else 'missing',
            'source': 'native' if exists else 'model_requirement', 'unresolved': []}
    return {'region': region, 'time_name': selected, 'fields': list(fields.values()), 'notices': notices}
