"""Exact external-chat review receipts; never writes scientific Case inputs."""
from __future__ import annotations

import json
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Candidate(Strict):
    profile: str | None = Field(None, max_length=100)
    application: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=80)
    distribution: str = Field(min_length=1, max_length=100)


class Decision(Strict):
    flow_mode: Literal['steady', 'transient']
    compressibility: Literal['incompressible', 'compressible']
    phase_model: Literal['single', 'multiphase']
    turbulence: Literal['laminar', 'ras', 'les']
    enabled_models: list[str] = Field(max_length=32)
    candidate: Candidate

    @model_validator(mode='after')
    def distinct_models(self):
        import re
        if len(set(self.enabled_models)) != len(self.enabled_models) or any(
                not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', model) for model in self.enabled_models):
            raise ValueError('Model identifiers must be distinct bounded identifiers')
        return self


class Review(Strict):
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    decision_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    verdict: Literal['ready_for_context', 'needs_changes']
    rationale: str = Field(min_length=1, max_length=6000)
    checks: list[str] = Field(min_length=1, max_length=16)
    limitations: list[str] = Field(min_length=1, max_length=16)

    @model_validator(mode='after')
    def bounded_lines(self):
        if any(not line.strip() or len(line) > 1000 for line in self.checks + self.limitations):
            raise ValueError('Review checks and limitations require bounded nonempty text')
        return self


def prepare(row):
    from core import plugin_workspace as store
    decision = Decision.model_validate(row['target_context']['details'].get('decision')).model_dump(mode='json')
    return {'decision': decision, 'decision_hash': store.digest(json.dumps(decision, sort_keys=True)),
            'study_basis': study_basis(store.resolve_case(row['case_id'])),
            'review': None, 'review_digest': None, 'acceptance': None,
            'guidance': 'Read the exact decision, saved Case, Simulation Plan and harness schematic. Explain profile/version fit, missing assumptions and runtime limits in the current chat. Stage a solver review; ask the human to confirm that exact review before accept_solver_review. This accepts workflow context only, never native compatibility, mesh validity or simulation results.'}


def study_basis(case):
    from core.simulation_plan import read_plan
    from core.case_schematic import observe
    schematic = observe(case)
    return {'plan_revision': read_plan(case)['revision'], 'schematic_fingerprint': schematic['fingerprint'],
            'geometry_revision': schematic['geometry_revision']}


def operate(identity, operation):
    from core import case_access, plugin_workspace as store
    from core import settings_suggestions as suggestions
    from core import interaction_sessions as interaction

    case_id, action = operation['case_id'], operation['action']
    case = store.resolve_case(case_id)
    key = identity + ':' + operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            prior = store.get(connection, 'operation', key)
            if store.get(connection, 'creation', key):
                store.fail(409, 'request_id_conflict', 'Request ID was used for Case creation')
        if prior:
            if prior['request'] != operation:
                store.fail(409, 'request_id_conflict', 'Use a new operation ID for a different review')
            return prior
        proposal = action.get('review')
        request_id = proposal['suggestion_request_id'] if proposal else action['suggestion_request_id']
        row = suggestions.read(request_id, case_id)
        context = row.get('solver_review')
        if not context or row['target'] != {'kind': 'solver', 'id': 'solver_physics', 'label': 'Solver physical decision'}:
            store.fail(422, 'solver_review_required', 'Select an exact Solver physical decision request')
        case_access.check_revision(case, operation['expected_revision'])
        if row['stale'] or row['base_revision'] != operation['expected_revision'] or context.get('basis_stale'):
            store.fail(409, 'solver_review_stale', 'Saved inputs, Simulation Plan or schematic changed; request a new physical review')
        result = {'operation_id': str(uuid4()), 'identity_id': identity, 'request': operation,
                  'case_id': case_id, 'revision': row['base_revision'], 'at': time.time(),
                  'suggestion_request_id': request_id, 'case_inputs_changed': False,
                  'native_validation': False}
        if action['kind'] == 'stage_solver_review':
            if row['status'] not in ('pending', 'proposed'):
                store.fail(410, 'solver_review_closed', 'Request is closed; create another review')
            review = Review.model_validate(proposal).model_dump(mode='json')
            if review['decision_hash'] != context['decision_hash']:
                store.fail(409, 'solver_decision_conflict', 'Review does not describe the exact requested choices')
            digest = store.digest(json.dumps(review, sort_keys=True))
            if context['review_digest'] and context['review_digest'] != digest:
                store.fail(409, 'solver_review_immutable', 'A staged review is immutable; create a new request')
            context.update(review=review, review_digest=digest, reviewed_by=identity)
            row['status'] = 'proposed'
            result.update(status='solver_review_staged', review_digest=digest, human_approval=False)
        else:
            if row['status'] != 'proposed' or not context['review'] or context['review']['verdict'] != 'ready_for_context':
                store.fail(409, 'solver_review_not_ready', 'Only a staged ready-for-context review can be accepted')
            if not operation.get('confirm') or not action['human_confirmation'].strip():
                store.fail(409, 'confirmation_required', 'Show this exact review in chat and obtain explicit human confirmation')
            if action['decision_hash'] != context['decision_hash'] or action['review_digest'] != context['review_digest']:
                store.fail(409, 'solver_review_conflict', 'The confirmed decision or review differs')
            if row['draft_dirty'] or row['source_dirty']:
                store.fail(409, 'solver_review_dirty', 'Preserve/save other Case drafts before requesting a new review')
            binding = operation.get('interaction')
            if not binding:
                store.fail(409, 'interaction_required', 'Acceptance needs the exact linked page; headless acceptance is forbidden')
            interaction.require_settings_display(identity, binding, case_id, row['base_revision'], row['draft_hash'])
            context['acceptance'] = {'accepted_by': identity, 'at': time.time(),
                                     'human_confirmation': action['human_confirmation'],
                                     'decision_hash': context['decision_hash'], 'review_digest': context['review_digest']}
            row.update(status='review_accepted', closed_at=time.time())
            result.update(status='solver_review_accepted', human_approval=True, decision_hash=context['decision_hash'])
        if operation.get('preview'):
            return {**result, 'status': 'validated', 'persisted': False, 'human_approval': False}
        with store.db() as connection:
            store.put(connection, 'settings_request', request_id, row)
            store.put(connection, 'operation', key, result)
            suggestions.trim_closed(connection, row)
        return result
