import test from 'node:test'
import assert from 'node:assert/strict'

import {
  canonicalCopilotCommand,
  matchCopilotCommands,
} from '../src/utils/copilotCommands.js'


const commands = [
  { command: '/status' },
  { command: '/check' },
  { command: '/clear' },
]


test('commands use the standard forward-slash prefix', () => {
  assert.equal(canonicalCopilotCommand('\\check'), '\\check')
  assert.equal(canonicalCopilotCommand('/CHECK'), '/check')
})


test('command suggestions accept only forward-slash commands', () => {
  assert.deepEqual(matchCopilotCommands('\\ch', commands), [])
  assert.deepEqual(matchCopilotCommands('/ch', commands), [{ command: '/check' }])
  assert.deepEqual(matchCopilotCommands('check', commands), [])
})
