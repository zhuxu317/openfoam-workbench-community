"""Authorized task-to-tab routing. Session identifiers are never credentials."""
from __future__ import annotations

import json
import time
import uuid

from core import case_access, plugin_workspace as store

BOOT_ID = str(uuid.uuid4())
UI_TTL = 3


def _authorization(c, session):
    row = store.get(c, 'identity', session['identity_id'])
    if not row or row['revoked'] or row['expires'] <= time.time() or row['workspace_id'] != session['workspace_id']:
        return None
    return row


def _identity(c, session):
    if not _authorization(c, session):
        store.fail(403, 'authorization_revoked', 'The task connection is no longer authorized. Do not auto-pair.')


def _session(c, session_id, owner=None):
    row = store.get(c, 'interaction', session_id)
    if not row:
        store.fail(404, 'interaction_not_found', 'Begin an explicit task interaction first.')
    if owner and row['identity_id'] != owner:
        store.fail(403, 'interaction_denied', 'This task belongs to another authorized connection.')
    _identity(c, row)
    return row


def _heartbeat_clock():
    # Include Linux suspend time, but ignore NTP and manual clock changes.
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


def _live(ui):
    if not ui or ui.get('boot_id') != BOOT_ID or 'seen_tick' not in ui:
        return False
    return 0 <= _heartbeat_clock() - ui['seen_tick'] < UI_TTL


def _ui(c, ui_id, page_instance):
    ui = store.get(c, 'ui_session', ui_id)
    if not ui or ui['page_instance'] != page_instance or ui['boot_id'] != BOOT_ID:
        store.fail(409, 'page_replaced', 'This page registration is stale; register the current document again.')
    return ui


def _save_session(c, row):
    store.put(c, 'interaction', row['client_session_id'], row)


def _bind(c, session, ui):
    if ui.get('client_session_id') not in (None, session['client_session_id']):
        store.fail(409, 'page_already_bound', 'Select a separate page for this task.')
    if session.get('ui_session_id') not in (None, ui['ui_session_id']):
        previous = store.get(c, 'ui_session', session['ui_session_id'])
        if _live(previous):
            store.fail(409, 'task_already_bound', 'This task already has a live page; reopen its existing display URL.')
        if previous:
            previous['client_session_id'] = None
            store.put(c, 'ui_session', previous['ui_session_id'], previous)
    session['ui_session_id'] = ui['ui_session_id']
    session['binding_version'] += 1
    session['command'] = None
    if session.get('follow'):
        session['follow'] = {'mode': 'manual'}
    ui['client_session_id'] = session['client_session_id']
    _save_session(c, session)
    store.put(c, 'ui_session', ui['ui_session_id'], ui)


def begin(owner, request_id, label, ui_session_id=None):
    ws = store.workspace()
    request = {'label': label, 'ui_session_id': ui_session_id}
    with store.db() as c:
        old = store.get(c, 'interaction_request', owner + ':' + request_id)
        if old:
            if old['request'] != request:
                store.fail(409, 'request_id_conflict', 'Interaction request ID has different parameters.')
            return _session(c, old['client_session_id'], owner)
        row = {'client_session_id': str(uuid.uuid4()), 'identity_id': owner, 'workspace_id': ws['workspace_id'],
               'label': label, 'case_id': None, 'ui_session_id': None, 'binding_version': 0,
               'command': None, 'created_at': time.time()}
        _identity(c, row)
        if ui_session_id:
            ui = store.get(c, 'ui_session', ui_session_id)
            if not _live(ui):
                store.fail(409, 'ui_offline', 'The selected page is unavailable.')
            _bind(c, row, ui)
        _save_session(c, row)
        store.put(c, 'interaction_request', owner + ':' + request_id,
                  {'request': request, 'client_session_id': row['client_session_id']})
    return row


def register_ui(ui_session_id, page_instance, previous_page_instance=None, client_session_id=None):
    ws = store.workspace()
    with store.db() as c:
        old = store.get(c, 'ui_session', ui_session_id)
        if old and old['page_instance'] != page_instance and old['page_instance'] != previous_page_instance and _live(old):
            store.fail(409, 'page_already_open', 'This tab ID is live in another document.')
        linked = old.get('client_session_id') if old else None
        prior_session = store.get(c, 'interaction', linked) if linked else None
        if linked and (not prior_session or prior_session['workspace_id'] != ws['workspace_id'] or not _authorization(c, prior_session)):
            linked = None
        if linked and client_session_id and linked != client_session_id:
            store.fail(409, 'page_already_bound', 'Open the new task in a separate tab.')
        ui = {'ui_session_id': ui_session_id, 'page_instance': page_instance, 'workspace_id': ws['workspace_id'],
              'boot_id': BOOT_ID, 'seen_at': time.time(), 'seen_tick': _heartbeat_clock(), 'client_session_id': linked,
              'displayed_case_id': None, 'displayed_revision': None, 'ui_status': 'pending', 'dirty': False}
        session_id = client_session_id or linked
        if session_id:
            session = _session(c, session_id)
            if session['workspace_id'] != ws['workspace_id']:
                store.fail(403, 'workspace_denied', 'This display link belongs to another workspace.')
            _bind(c, session, ui)
        store.put(c, 'ui_session', ui_session_id, ui)
    return ui


def list_ui():
    ws = store.workspace()
    with store.db() as c:
        return {'workspace_id': ws['workspace_id'], 'pages': [
            {k: r.get(k) for k in ('ui_session_id', 'client_session_id', 'displayed_case_id', 'ui_status', 'seen_at')}
            for r in store.rows(c, 'ui_session') if r['workspace_id'] == ws['workspace_id'] and _live(r)]}


SECTIONS = {'geometry': 'geom_params', 'boundaries': 'bc_overview', 'mesh': 'mesh_overview', 'solver': 'solver_select'}
SETTINGS = {'materials', 'ignitors', 'sprinklers', 'surface_film', 'monitors', 'inspection'}


def _plane_normal(modules, face_ids):
    normals = set()
    for module in modules:
        for face in module.get('faces') or []:
            if face.get('face_id') not in face_ids:
                continue
            normal = face.get('normal')
            if face.get('surface_type') != 'Plane' or not isinstance(normal, list) or len(normal) != 3:
                return None
            axis = max(range(3), key=lambda i: abs(normal[i]))
            if any(abs(abs(n) - int(i == axis)) > 1e-6 for i, n in enumerate(normal)):
                return None
            normals.add(('+' if normal[axis] > 0 else '-') + 'XYZ'[axis])
    return normals.pop() if len(normals) == 1 else None


def _target(saved, kind, target, step):
    if kind == 'focus_section':
        if target not in SECTIONS and (step or target not in SETTINGS):
            store.fail(422, 'unsupported_section', 'Choose a supported workspace section.')
        return {'node': SECTIONS.get(target)}
    if kind == 'present_case':
        return {'node': 'geom_params'}
    geometry = saved['workflow'].get('geometry') or {}
    params = geometry.get('params') or {}
    patches = set(geometry.get('patches') or [])
    patches.update(p['name'] for p in saved['case_status'].get('mesh_boundary_patches') or [])
    modules = params.get('modules') or []
    faces = {f['face_id'] for body in modules for f in body.get('faces') or [] if f.get('face_id')}
    mapping = params.get('rotor37_faces') or {}
    mapped = mapping.get(target)
    if mapping and target in patches:
        if (not isinstance(mapped, list) or len(mapped) != (2 if target == 'blade' else 1)
                or any(not isinstance(f, str) or f not in faces for f in mapped)
                or len(mapped) != len(set(mapped))
                or any(f in group for f in mapped for k, group in mapping.items() if k != target and isinstance(group, list))):
            store.fail(409, 'mapping_changed', 'The saved CAD face set is incomplete or ambiguous. Review the mapping.')
    if kind == 'focus_boundary':
        if target not in patches or target == 'overview':
            store.fail(422, 'component_not_found', 'Choose an exact saved patch name.')
        expected = {'node': 'bc_' + target, 'patch': target, 'face_ids': sorted(mapped or [])}
        if step.get('expected_normal'):
            expected['normal'] = _plane_normal(modules, mapped or [])
        if step.get('field'):
            from core.solver_field_catalog import boundary_field_catalog
            matches = [r for r in boundary_field_catalog(store.resolve_case(saved['case_id']), target)
                       if r['field'] == step['field'] and r.get('patch_type') and r.get('relative_path')]
            if len(matches) != 1:
                store.fail(422, 'field_not_found', 'Choose one readable field on this patch in the default region.')
            field = matches[0]
            expected.update(field=field['field'], path=field['relative_path'], patch_type=field['patch_type'])
        return expected
    body = next((m for m in modules if target in (m.get('name'), m.get('entity_id'), m.get('body_id'))), None)
    if not target or not (target in patches or target in faces or body):
        store.fail(422, 'component_not_found', 'Choose an exact saved geometry identity.')
    ids = mapped or [f['face_id'] for f in (body or {}).get('faces') or [] if f.get('face_id')] or [target]
    return {'node': 'bc_' + target if mapped else 'geom_params', 'face_ids': sorted(ids)}


def command(owner, session_id, command_id, binding_version, case_id, kind='present_case', target=None, step=None):
    request = {'binding_version': binding_version, 'case_id': case_id, 'kind': kind, 'target': target}
    if step:
        request['step'] = step
    key = session_id + ':' + command_id
    with case_access.operation_lock:
        with store.db() as c:
            _session(c, session_id, owner)
            prior = store.get(c, 'ui_command', key)
            if prior:
                if prior['request'] != request:
                    store.fail(409, 'command_id_conflict', 'Display command ID has different parameters.')
                return prior
        if (kind == 'focus_boundary' and not step) or (
            kind != 'focus_boundary' and step and (step.get('field') or step.get('expected_normal'))
        ):
            store.fail(422, 'invalid_step', 'Use focus_boundary with a revision-pinned step for boundary fields.')
        case = store.resolve_case(case_id)
        with case_access.case_lock(case):
            if step:
                case_access.check_revision(case, step['revision'])
            saved = store.state(case_id) if kind in ('highlight_component', 'focus_boundary') else None
            expected = _target(saved, kind, target, step)
            with store.db() as c:
                row = _session(c, session_id, owner)
                if row['binding_version'] != binding_version:
                    store.fail(409, 'binding_conflict', 'Read the current page binding before presenting again.', binding_version=row['binding_version'])
                if kind != 'present_case' and row['case_id'] != case_id:
                    store.fail(409, 'case_target_conflict', 'Focus and highlight cannot change the task Case.')
                follow_state = row.get('follow')
                if follow_state and (row['command'] or follow_state['mode'] == 'manual' or not step):
                    store.fail(409, 'review_pending', 'Wait for the user to resume or finish the current step.')
                shown = (follow_state or {}).get('shown')
                if shown and shown['revision'] != step['revision']:
                    store.fail(409, 'display_stale', 'Review the changed inputs before resuming.')
                if step and row.get('command'):
                    store.fail(409, 'review_pending', 'Wait for the previous display command.')
                if step and row['case_id'] != case_id:
                    store.fail(409, 'case_target_conflict', 'Present the Case first, then review it on its bound page.')
                row['case_id'] = case_id
                row['binding_version'] += 1
                result = {'command_id': command_id, 'request': request, 'binding_version': row['binding_version'],
                          'case_id': case_id, 'kind': kind, 'target': target}
                if step:
                    result.update(step=step, expected=expected)
                    row['follow'] = {'mode': (follow_state or {}).get('mode', 'paused')}
                row['command'] = result
                _save_session(c, row)
                store.put(c, 'ui_command', key, result)
    return result


def follow(ui_session_id, page_instance, binding_version, action):
    with store.db() as c:
        ui = _ui(c, ui_session_id, page_instance)
        row = _session(c, ui['client_session_id'])
        if not _live(ui) or row['ui_session_id'] != ui_session_id or row['binding_version'] != binding_version:
            store.fail(409, 'binding_conflict', 'Refresh the current step first.')
        if not row.get('follow'):
            store.fail(409, 'no_review', 'Wait for a supervised step first.')
        if action == 'once' and not (row['command'] or {}).get('step'):
            store.fail(409, 'no_step', 'Wait for a step to review.')
        if action in ('follow', 'once') and ui.get('dirty'):
            store.fail(409, 'draft_pending', 'Review your draft before resuming.')
        if action == 'takeover':
            row['command'] = None
        row['follow'] = {'mode': {'takeover': 'manual', 'once': 'once', 'pause': 'paused', 'follow': 'auto'}[action]}
        # Invalidate an in-flight acknowledgement even when the same step is resumed.
        row['binding_version'] += 1
        _save_session(c, row)
        return row


def _changed_keys(previous, current):
    return sorted(key for key in previous.keys() | current.keys() if previous.get(key) != current.get(key))


def _event_hashes(case, saved):
    values = {**saved['workflow'], 'configuration': saved['configuration'], 'controls': saved['controls']}
    sections = {key: store.digest(json.dumps(value, sort_keys=True)) for key, value in values.items()}
    revision, manifest = case_access.revision_manifest(case)
    if revision != saved['revision']:
        store.fail(409, 'revision_conflict', 'Case inputs changed during observation. Read the current revision again.')
    inputs = {name: digest for name, digest in manifest.items()
              if (name.startswith(('0/', '0.orig/', 'system/')) or
                  (name.startswith('constant/') and not name.startswith('constant/polyMesh')) or name == 'freeform.scad')}
    return sections, inputs


def _record_change(case, saved, previous):
    case_id = saved['case_id']
    hashes, inputs = _event_hashes(case, saved)
    files = _changed_keys(previous.get('input_hashes', {}), inputs)
    with store.db() as c:
        seq = store.get(c, 'interaction_sequence', 'global') or {'value': 0}
        seq['value'] += 1
        operations = (o for o in store.rows(c, 'operation')
                      if o.get('case_id') == case_id and o.get('revision') == saved['revision']
                      and o.get('case_inputs_changed') is not False)
        operation = max(operations, key=lambda o: o['at'], default={})
        status = operation.get('status', 'observed')
        event = {'type': 'case_changed' if status in ('applied', 'observed') else 'case_requires_review',
                 'sequence': seq['value'], 'case_id': case_id, 'revision': saved['revision'],
                 'operation_id': operation.get('operation_id'), 'operation_status': status,
                 'changed_sections': _changed_keys(previous.get('hashes', {}), hashes),
                 'changed_files': files[:100], 'changed_files_truncated': len(files) > 100,
                 'input_change_origin': 'workbench_operation' if operation else 'external_or_untracked',
                 'hashes': hashes, 'input_hashes': inputs, 'observed_at': time.time(),
                 'committed_at': operation.get('committed_at')}
        store.put(c, 'interaction_sequence', 'global', seq)
        store.put(c, 'case_event', case_id, event)
    return event


def observe(case_id):
    """Refresh live state each poll, but compute file and section diffs once per saved revision."""
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        saved = store.state_with_input_changes(case_id)
        with store.db() as c:
            event = store.get(c, 'case_event', case_id) or {}
        if event.get('revision') != saved['revision'] or event.get('operation_status') == 'proposal_staged':
            event = _record_change(case, saved, event)
    return saved, {k: v for k, v in event.items() if k not in ('hashes', 'input_hashes')}


def status(owner, session_id):
    # Route changes and writes use this same cooperative lock. Never combine a
    # former binding with a newer Case snapshot into a successful acknowledgement.
    with case_access.operation_lock:
        return _status(owner, session_id)


def _status(owner, session_id):
    with store.db() as c:
        session = _session(c, session_id, owner)
        ui = store.get(c, 'ui_session', session['ui_session_id']) if session['ui_session_id'] else None
    saved, event = observe(session['case_id']) if session['case_id'] else (None, None)
    ui_status = 'offline'
    acknowledged = bool(ui and ui.get('client_session_id') == session_id and saved and event
                        and event['type'] == 'case_changed'
                        and ui.get('ack_binding_version') == session['binding_version']
                        and ui.get('ack_case_id') == session['case_id']
                        and ui.get('ack_revision') == saved['revision'])
    if _live(ui) and ui.get('client_session_id') == session_id:
        if ui.get('dirty'):
            ui_status = 'conflict'
        elif session.get('follow', {}).get('mode') in ('manual', 'paused') and not acknowledged:
            ui_status = 'paused'
        elif acknowledged and ui.get('ui_status') in ('synced', 'failed', 'conflict'):
            ui_status = ui['ui_status']
        else:
            ui_status = 'pending'
    return {**session, 'ui_status': ui_status, 'saved_revision': saved['revision'] if saved else None,
            'ui_detail': ui.get('detail') if acknowledged and ui_status in ('failed', 'conflict') else None,
            'displayed_revision': ui.get('displayed_revision') if ui else None,
            'displayed_case_id': ui.get('displayed_case_id') if ui else None,
            'displayed_at': ui.get('displayed_at') if ui else None, 'event': event}


def heartbeat(ui_session_id, page_instance, dirty=False, settings_context=None, review_capable=False):
    with store.db() as c:
        ui = _ui(c, ui_session_id, page_instance)
        resume_required = not _live(ui)
        if resume_required:
            for key in ('ack_binding_version', 'ack_case_id', 'ack_revision', 'displayed_case_id',
                        'displayed_revision', 'displayed_at'):
                ui.pop(key, None)
            ui['ui_status'] = 'pending'
        ui['seen_at'] = time.time()
        ui['seen_tick'] = _heartbeat_clock()
        ui['dirty'] = dirty
        ui['settings_context'] = settings_context
        session = _session(c, ui['client_session_id']) if ui.get('client_session_id') else None
        if session and session.get('follow') and (resume_required or dirty) and session['follow']['mode'] != 'manual':
            session.update(follow={'mode': 'manual'}, command=None, binding_version=session['binding_version'] + 1)
            _save_session(c, session)
        store.put(c, 'ui_session', ui_session_id, ui)
    if not session:
        return {'ui_session_id': ui_session_id, 'workspace_id': ui['workspace_id'], 'binding': None,
                'resume_required': resume_required}
    saved, event = observe(session['case_id']) if session['case_id'] else (None, None)
    if session.get('follow'):
        if not review_capable:
            # Earlier clients apply commands on receipt, before a user could choose Step.
            return {'ui_session_id': ui_session_id, 'workspace_id': ui['workspace_id'], 'binding': None,
                    'resume_required': True}
        step = (session.get('command') or {}).get('step') or session['follow'].get('shown')
        if step and saved and step['revision'] != saved['revision']:
            with store.db() as c:
                current = _session(c, session['client_session_id'])
                if current['binding_version'] == session['binding_version']:
                    current.update(follow={'mode': 'manual', 'detail': 'Inputs changed. Request a new step.'},
                                   command=None, binding_version=current['binding_version'] + 1)
                    _save_session(c, current)
                    session = current
    return {'ui_session_id': ui_session_id, 'workspace_id': ui['workspace_id'], 'binding': session,
            'saved': saved, 'event': event, 'resume_required': resume_required}


def acknowledge(ui_session_id, page_instance, binding_version, case_id, revision, sequence, ui_status, detail=None, selection=None):
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        case_access.check_revision(case, revision)
        return _acknowledge(ui_session_id, page_instance, binding_version, case_id, revision, sequence, ui_status, detail, selection)


def _acknowledge(ui_session_id, page_instance, binding_version, case_id, revision, sequence, ui_status, detail, selection):
    with store.db() as c:
        ui = _ui(c, ui_session_id, page_instance)
        row = _session(c, ui['client_session_id'])
        event = store.get(c, 'case_event', case_id)
        if row['binding_version'] != binding_version or row['case_id'] != case_id:
            store.fail(409, 'binding_conflict', 'A late display acknowledgement cannot change the current target.')
        if not event or event['sequence'] != sequence or event['revision'] != revision:
            store.fail(409, 'display_stale', 'The acknowledgement belongs to an older saved snapshot.')
        follow_state = row.get('follow')
        command = row.get('command') or {}
        if follow_state and follow_state['mode'] in ('manual', 'paused'):
            store.fail(409, 'review_paused', 'The user has paused this interaction.')
        if command.get('step') and ui_status == 'synced':
            if not _live(ui) or ui['dirty'] or command['step']['revision'] != revision:
                store.fail(409, 'display_stale', 'The step no longer matches the clean saved revision.')
            expected = command['expected']
            if command['step'].get('expected_normal') and expected.get('normal') != command['step']['expected_normal']:
                store.fail(409, 'normal_mismatch', 'This CAD plane does not match the requested normal.')
            if not selection or any(selection.get(k) != v for k, v in expected.items()):
                store.fail(409, 'target_mismatch', 'The rendered selection differs from the requested step.')
            if (((expected.get('face_ids') or expected['node'] == 'geom_params') and selection['view'] != 'geometry')
                    or (expected.get('patch') and not expected['face_ids'] and selection['view'] != 'mesh')
                    or (expected['node'] == 'mesh_overview' and selection['view'] != 'mesh')):
                store.fail(409, 'target_mismatch', 'The target is in a different view.')
            row['follow'] = {'mode': 'paused' if follow_state['mode'] == 'once' else 'auto',
                             'shown': {'command_id': command['command_id'], 'step': command['step'],
                                       'selection': selection, 'revision': revision}}
        if follow_state and ui_status != 'synced':
            row['follow'] = {'mode': 'paused', 'detail': detail}
            if selection and command.get('step') and command['step']['revision'] == revision:
                row['follow']['observed'] = selection
            _save_session(c, row)
        ui.update(ack_binding_version=binding_version, ack_case_id=case_id, ack_revision=revision,
                  ui_status=ui_status, detail=detail, seen_at=time.time(), seen_tick=_heartbeat_clock())
        if ui_status == 'synced':
            ui.update(displayed_case_id=case_id, displayed_revision=revision, displayed_at=time.time())
        store.put(c, 'ui_session', ui_session_id, ui)
        if ui_status == 'synced':
            row['command'] = None
            _save_session(c, row)
    return {'accepted': True, 'ui_status': ui_status}


def select_ui(ui_session_id, page_instance, binding_version, case_id):
    if case_id:
        store.resolve_case(case_id)
    with store.db() as c:
        ui = _ui(c, ui_session_id, page_instance)
        row = _session(c, ui['client_session_id'])
        if row['binding_version'] != binding_version:
            store.fail(409, 'binding_conflict', 'Refresh binding before changing its target.')
        if row.get('follow'):
            row['follow'] = {'mode': 'manual'}
        row.update(case_id=case_id, command=None, binding_version=row['binding_version'] + 1)
        ui.update(ui_status='pending', displayed_case_id=case_id, displayed_revision=None)
        _save_session(c, row)
        store.put(c, 'ui_session', ui_session_id, ui)
    return row


def require_display(owner, session_id, binding_version, case_id=None, revision=None):
    state = status(owner, session_id)
    if state['binding_version'] != binding_version:
        store.fail(409, 'binding_conflict', 'The user changed the page target; read interaction state again.')
    if state.get('follow') and case_id is None:
        store.fail(409, 'review_pending', 'Use a separate interaction to create another Case during review.')
    if state.get('follow') and (state['follow']['mode'] != 'auto' or state.get('command')):
        store.fail(409, 'review_pending', 'The linked page has paused or is reviewing a step.')
    if state['ui_status'] == 'offline':
        store.fail(409, 'ui_offline', 'Open the bound page before interactive mutation; nothing was executed.')
    if case_id is not None and (state['case_id'] != case_id or state['ui_status'] != 'synced' or state['displayed_revision'] != revision):
        store.fail(409, 'display_not_ready', 'Present this exact Case and revision before mutation.', ui_status=state['ui_status'])
    if case_id is None and state['ui_status'] in ('conflict', 'failed'):
        store.fail(409, 'display_not_ready', 'Resolve the page conflict or display failure before creation.')
    return state


def require_settings_display(owner, binding, case_id, revision, draft_hash):
    state = require_display(owner, binding['client_session_id'], binding['binding_version'], case_id, revision)
    with store.db() as c:
        ui = store.get(c, 'ui_session', state['ui_session_id'])
        expected = {'case_id': case_id, 'base_revision': revision, 'draft_hash': draft_hash}
        if not _live(ui) or ui.get('dirty') or ui.get('settings_context') != expected:
            store.fail(409, 'settings_display_conflict', 'The exact clean configuration fingerprint is not current on the linked page. Preserve drafts and capture a new request.')
        for other in store.rows(c, 'ui_session'):
            if _live(other) and other.get('dirty') and (other.get('displayed_case_id') == case_id or (other.get('settings_context') or {}).get('case_id') == case_id):
                store.fail(409, 'settings_display_conflict', 'Another live page has unsaved edits for this Case. Review them before application.')
    return state
