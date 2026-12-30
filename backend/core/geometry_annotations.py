"""Immutable geometry screenshot notes; pixels never imply a CAD selection."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from pathlib import Path
import re
import struct
import time
import tempfile
import os

from fastapi import HTTPException
from core.case_paths import safe_case_file
from core.geometry_studio import GeometrySession, active, read_json, write_json


def annotation_path(case: Path, annotation_id: str):
    if not re.fullmatch(r'ga_[a-f0-9]{32}', annotation_id):
        raise HTTPException(400, 'Invalid geometry annotation ID')
    return safe_case_file(case, f'geometry/annotations/{annotation_id}.json')


def png(value):
    if not isinstance(value, str) or not value.startswith('data:image/png;base64,') or len(value) > 12_000_000:
        raise HTTPException(422, 'Annotation requires a bounded PNG image')
    try:
        data = base64.b64decode(value.split(',', 1)[1], validate=True)
        if data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
            raise ValueError()
        width, height = struct.unpack('>II', data[16:24])
        if not 0 < width <= 16384 or not 0 < height <= 16384:
            raise ValueError()
    except (ValueError, binascii.Error, struct.error) as error:
        raise HTTPException(422, 'Invalid PNG screenshot') from error
    return {'sha256': hashlib.sha256(data).hexdigest(), 'width': width, 'height': height}, data


def save_annotation(case: Path, session_id: str, version: int, annotation_id: str, packet: dict):
    if len(json.dumps(packet, allow_nan=False)) > 25_000_000:
        raise HTTPException(413, 'Geometry annotation is too large')
    context = packet.get('geometry_context', {})
    if packet.get('case_path') != str(case) or context.get('session_id') != session_id or context.get('session_version') != version:
        raise HTTPException(409, 'Annotation identity does not match its frozen geometry capture')
    studio = GeometrySession(case, session_id, require_open=False)
    metadata = studio.state.get('artifact_metadata', {}).get(str(version), {})
    if context.get('document_id') != metadata.get('document_id', studio.spec['document_id']):
        raise HTTPException(409, 'Annotation belongs to another geometry document')
    patch_map = read_json(studio.artifact_path('patch-map.json', version))
    known = {face['id'] for face in patch_map.get('faces', [])}
    selected = context.get('selected_face_ids', [])
    if not isinstance(selected, list) or not all(isinstance(item, str) for item in selected) or not set(selected).issubset(known):
        raise HTTPException(422, 'Annotation references unknown CAD faces')
    bodies = context.get('selected_body_ids', [])
    if not isinstance(bodies, list) or not all(isinstance(item, str) for item in bodies) or not set(bodies).issubset({face['body_id'] for face in patch_map.get('faces', [])}):
        raise HTTPException(422, 'Annotation references unknown geometry bodies')
    document = packet.get('annotation_document', {})
    if document.get('schema_version') != 1 or document.get('renderer') != 'konva' or not isinstance(document.get('marks'), list):
        raise HTTPException(422, 'Unsupported editable annotation document')
    return _store(case, annotation_id, packet, document)


def check_plan_sketch(case, design):
    if not design or not design.sketch_id:
        return
    for annotation_id in [design.sketch_id, *design.extra_sketch_ids]:
        row = get_annotation(case, annotation_id)
        if row['geometry_context'].get('source') != 'simulation-plan':
            raise HTTPException(422, 'Choose a drawing from this Simulation Plan.')


def save_plan_sketch(case: Path, revision: str, packet: dict):
    from core.case_access import check_revision
    from uuid import uuid4

    check_revision(case, revision)
    document = packet['annotation_document']
    try:
        length = len(json.dumps(document, allow_nan=False))
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, 'Invalid drawing values.') from exc
    if (document.get('schema_version') != 1 or document.get('renderer') != 'konva'
            or not isinstance(document.get('marks'), list) or len(document['marks']) > 1000
            or length > 1_000_000):
        raise HTTPException(422, 'Use a smaller editable Plan drawing.')
    packet.update(case_path=str(case), geometry_context={
        'source': 'simulation-plan', 'case_revision': revision,
        'selected_face_ids': [], 'selected_body_ids': []})
    return _store(case, 'ga_' + uuid4().hex, packet, document)


def _store(case, annotation_id, packet, document):
    decoded = {key: png(packet.get(key)) for key in ('image_data_url', 'original_image_data_url')}
    images = {key: value[0] for key, value in decoded.items()}
    for image in images.values():
        if image['width'] != document.get('width') or image['height'] != document.get('height'):
            raise HTTPException(422, 'Editable annotation coordinates differ from the screenshot dimensions')
    digest = hashlib.sha256(json.dumps(packet, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    path = annotation_path(case, annotation_id)
    if path.is_file():
        previous = read_json(path)
        if previous['packet_hash'] != digest:
            raise HTTPException(409, 'Annotation ID already belongs to different content')
        return summary(previous, case)
    for info, data in decoded.values():
        target = safe_case_file(case, 'geometry/annotations/images/' + info['sha256'] + '.png')
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            fd, name = tempfile.mkstemp(prefix='.image-', dir=target.parent)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(data); stream.flush(); os.fsync(stream.fileno())
                Path(name).replace(target)
            finally:
                Path(name).unlink(missing_ok=True)
    row = {'schema_version': 1, 'annotation_id': annotation_id, 'created_at': time.time(),
           'packet_hash': digest, 'images': images, 'packet': {key: value for key, value in packet.items() if key not in decoded}}
    write_json(path, row)
    return summary(row, case)


def summary(row: dict, case: Path):
    packet = row['packet']; context = packet['geometry_context']
    if context.get('source') == 'simulation-plan':
        from core.case_access import revision
        current = revision(case) == context['case_revision']
    else:
        current = context.get('base_revision') == active(case).get('revision')
    return {key: row[key] for key in ('annotation_id', 'created_at', 'packet_hash', 'images')} | {
        'user_intent': packet.get('user_intent', ''), 'geometry_context': context,
        'base_is_current': current,
        'interpretation': 'Screenshot marks are pixel-space guidance. Only selected_face_ids are explicit geometry selections.'}


def list_annotations(case: Path):
    root = safe_case_file(case, 'geometry/annotations')
    rows = [summary(read_json(path), case) for path in root.glob('ga_*.json') if re.fullmatch(r'ga_[a-f0-9]{32}\.json', path.name)]
    return sorted(rows, key=lambda row: row['created_at'], reverse=True)


def get_annotation(case: Path, annotation_id: str, *, include_images: bool = False):
    path = annotation_path(case, annotation_id)
    if not path.is_file():
        raise HTTPException(404, 'Geometry annotation not found')
    row = read_json(path)
    packet = dict(row['packet'])
    if include_images:
        for key, info in row['images'].items():
            if not re.fullmatch(r'[a-f0-9]{64}', info['sha256']):
                raise HTTPException(422, 'Invalid stored image identity')
            image = safe_case_file(case, 'geometry/annotations/images/' + info['sha256'] + '.png').read_bytes()
            if hashlib.sha256(image).hexdigest() != info['sha256']:
                raise HTTPException(409, 'Stored annotation image changed')
            packet[key] = 'data:image/png;base64,' + base64.b64encode(image).decode()
    return {**summary(row, case), 'packet': packet}
