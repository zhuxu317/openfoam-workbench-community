import assert from 'node:assert/strict'
import test from 'node:test'

import { hasCompletedResultArtifact } from '../src/utils/agentOutcome.js'


test('a successful temperature report is a deterministic result artifact', () => {
  assert.equal(hasCompletedResultArtifact([
    { kind: 'run_solver' },
    { kind: 'report_patch_temperature', monitor_name: 'wall_max_T', patch: 'wall' },
  ]), true)
})


test('solver completion alone still requires outcome verification', () => {
  assert.equal(hasCompletedResultArtifact([{ kind: 'run_solver' }]), false)
})
