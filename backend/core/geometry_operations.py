"""Previewed, idempotent plugin commands over the same Geometry Studio sessions."""
from __future__ import annotations

import time
from uuid import uuid4

from fastapi import HTTPException
from core import case_access
from core.geometry_studio import GeometryCommand, GeometrySession, active, import_revision, open_session


def inspect(case, command: GeometryCommand):
    if command.mode == 'open':
        if command.base_revision != active(case).get('revision'):
            raise HTTPException(409, 'Active geometry changed; read the current geometry before opening a draft')
        return None, {'effect': 'create isolated geometry draft', 'base_revision': command.base_revision}
    studio = GeometrySession(case, command.session_id)
    studio.check_version(command.version)
    candidate = None
    if command.mode == 'operation':
        candidate = studio.operation_spec(command.operation)
    elif command.mode == 'settings':
        candidate = studio.settings_spec(command.spec)
    elif command.mode == 'source':
        candidate = studio.source_spec(command.source_code, {key: value.model_dump(mode='json') for key, value in command.source_parameters.items()})
    elif command.mode in {'undo', 'redo'}:
        cursor = studio.state['cursor'] + (-1 if command.mode == 'undo' else 1)
        if not 0 <= cursor < len(studio.state['history']):
            raise HTTPException(409, 'No history entry in that direction')
        candidate = studio.state['history'][cursor]['spec']
    elif command.mode in {'commit', 'adopt'}:
        if active(case).get('revision') != studio.state['base_revision']:
            raise HTTPException(409, 'Active geometry changed since this draft opened')
        if command.mode == 'commit' and studio.response()['validation']['status'] != 'passed':
            raise HTTPException(422, 'Inspect and correct the geometry before creating a revision')
        if command.mode == 'adopt' and studio.state.get('committed_revision') != command.revision:
            raise HTTPException(409, 'This draft changed after Commit; review and commit it again')
    return studio, {'effect': 'adopt geometry and invalidate changed mesh inputs' if command.mode == 'adopt' else 'geometry draft only; native files and adopted geometry retained',
                    'session_id': command.session_id, 'version': command.version,
                    'spec_hash': studio.spec_hash(candidate or studio.spec), 'comparison': studio.response().get('comparison')}


def apply(case, case_id, command, studio):
    if command.mode == 'open':
        return {'session': open_session(case, case_id, 'build123d', command.base_revision)}
    if command.mode == 'operation':
        return {'session': studio.operation(command.operation)}
    if command.mode == 'settings':
        return {'session': studio.apply(studio.settings_spec(command.spec), 'Settings / patch map')}
    if command.mode == 'source':
        return {'session': studio.apply_source(command.source_code, {key: value.model_dump(mode='json') for key, value in command.source_parameters.items()})}
    if command.mode in {'undo', 'redo'}:
        return {'session': studio.undo_redo(-1 if command.mode == 'undo' else 1)}
    if command.mode == 'commit':
        manifest = studio.commit()
        return {'geometry_revision': manifest['revision'], 'manifest': {key: value for key, value in manifest.items() if key != 'session'}, 'session': manifest['session']}
    result = import_revision(case, command.revision, studio.state['base_revision'])
    studio.state['base_revision'] = command.revision
    studio.persist()
    return {'geometry_revision': result['revision'], 'mesh_stale': result['mesh_stale'], 'impact': result['impact'], 'session': studio.response()}


def operate(identity, request):
    from core import plugin_workspace as store
    case = store.resolve_case(request['case_id'])
    key = identity + ':' + request['request_id']
    with case_access.case_lock(case):
        with store.db() as db:
            old = store.get(db, 'operation', key)
            creation = store.get(db, 'creation', key)
        if creation:
            store.fail(409, 'request_id_conflict', 'Request ID already created a Case')
        if old:
            if old['request'] != request:
                store.fail(409, 'request_id_conflict', 'Retry only the identical request ID and payload')
            return {**old, 'status': 'unknown'} if old['status'] == 'started' else old
        case_access.check_revision(case, request['expected_revision'])
        action = request['action']; command = GeometryCommand.model_validate(action['command'])
        studio, plan = inspect(case, command)
        normalized = {key: value for key, value in action.items() if key != 'preview_id'}
        if request.get('preview'):
            preview_id = str(uuid4())
            record = {'identity': identity, 'case_id': request['case_id'], 'revision': request['expected_revision'],
                      'action': normalized, 'plan': plan, 'at': time.time()}
            result = {'status': 'not_executed', 'preview_id': preview_id, 'plan': plan, 'case_id': request['case_id'],
                      'revision': request['expected_revision'], 'validation': 'syntax-and-version-only; kernel build has not run',
                      'request': request, 'identity_id': identity, 'at': time.time()}
            with store.db() as db:
                store.put(db, 'geometry-preview', preview_id, record)
                store.put(db, 'operation', key, result)
            return result
        if not request.get('confirm'):
            store.fail(409, 'confirmation_required', 'Review the exact geometry command and explicitly confirm its application')
        with store.db() as db:
            preview = store.get(db, 'geometry-preview', action.get('preview_id', ''))
        if not preview or preview['identity'] != identity or preview['case_id'] != request['case_id'] or preview['revision'] != request['expected_revision'] or preview['action'] != normalized or preview['plan'] != plan or time.time() - preview['at'] > 900:
            store.fail(409, 'preview_required', 'Preview this exact current Case/session/version and command first')
        result = {'operation_id': str(uuid4()), 'identity_id': identity, 'case_id': request['case_id'],
                  'request': request, 'at': time.time(), 'status': 'started'}
        with store.db() as db:
            store.put(db, 'operation', key, result)
        try:
            result['result'] = apply(case, request['case_id'], command, studio)
            result.update(status='applied', revision=case_access.revision(case), committed_at=time.time(),
                          native_mesh_run=False, solver_run=False, adopted_geometry=command.mode == 'adopt')
        except Exception as error:
            changed = case_access.revision(case) != request['expected_revision']
            if studio:
                try:
                    changed = changed or GeometrySession(case, command.session_id).state['version'] != command.version
                except HTTPException:
                    changed = True
            result.update(status='partial_failure' if changed else 'failed', revision=case_access.revision(case),
                          error=error.detail if isinstance(error, HTTPException) else type(error).__name__,
                          recovery='Read the exact geometry session and request status before retrying; no automatic replay or rollback is claimed.')
        with store.db() as db:
            store.put(db, 'operation', key, result)
        return result
