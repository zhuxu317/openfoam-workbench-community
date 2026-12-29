import assert from 'node:assert/strict'
import test from 'node:test'

import { quotePosixArgument, terminalCommand } from '../src/codexTerminal'


test('terminal launch arguments are safely quoted', () => {
  assert.equal(quotePosixArgument('/workspace/case'), '/workspace/case')
  assert.equal(quotePosixArgument('/workspace/case with spaces'), "'/workspace/case with spaces'")
  assert.equal(quotePosixArgument("name'; touch /tmp/pwned; '"), "'name'\\''; touch /tmp/pwned; '\\'''")
  const command = terminalCommand([
    '/usr/bin/python',
    '/repo/backend/prepfoam_cli.py',
    'agent',
    'open',
    '--case',
    '/workspace/case with spaces',
  ])
  assert.equal(
    command,
    "/usr/bin/python /repo/backend/prepfoam_cli.py agent open --case '/workspace/case with spaces'",
  )
})


test('terminal launch rejects control-character injection', () => {
  assert.throws(() => terminalCommand([]), /empty/)
  assert.throws(() => terminalCommand(['codex', 'case\nmalicious']), /control/)
  assert.throws(() => terminalCommand(['codex', 'case\0malicious']), /control/)
})
