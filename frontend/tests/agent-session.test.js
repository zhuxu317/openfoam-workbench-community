import test from 'node:test'
import assert from 'node:assert/strict'

import {
  canTakeOverAgentSession,
  emptyAgentSession,
  isSharedAgentSession,
  mergeAgentSession,
  visibleAgentActivity,
} from '../src/utils/agentSession.js'


test('persistent and ephemeral Codex modes are explicit', () => {
  const loading = emptyAgentSession(true)
  assert.equal(loading.mode, 'loading')
  const persistent = mergeAgentSession(loading, {
    mode: 'persistent',
    shared_session: true,
    status: 'ready',
    thread_id: 'thread-a',
  })
  assert.equal(isSharedAgentSession(persistent), true)
  const fallback = mergeAgentSession(persistent, {
    mode: 'ephemeral',
    shared: false,
    fallback_reason: 'socket unavailable',
  })
  assert.equal(isSharedAgentSession(fallback), false)
  assert.equal(fallback.fallback_reason, 'socket unavailable')
  assert.equal(canTakeOverAgentSession(persistent), false)
  assert.equal(canTakeOverAgentSession({
    ...persistent,
    turn: { client: 'terminal', status: 'running' },
  }), true)
})


test('normalized activity excludes hidden reasoning and keeps visible operations', () => {
  const visible = visibleAgentActivity([
    { type: 'reasoning', content: 'hidden' },
    { type: 'turn.started', turn_id: 'turn-a' },
    { type: 'command', command: 'prepfoam validate', status: 'completed' },
    { type: 'file.change', files: ['system/controlDict'] },
    { type: 'terminal.session.started', status: 'running' },
    { type: 'terminal.session.ended', status: 'idle' },
    { type: 'turn.taken_over', previous_client: 'terminal' },
    { type: 'turn.complete', status: 'completed' },
  ])
  assert.deepEqual(visible.map(event => event.type), [
    'turn.started',
    'command',
    'file.change',
    'terminal.session.started',
    'terminal.session.ended',
    'turn.taken_over',
    'turn.complete',
  ])
})
