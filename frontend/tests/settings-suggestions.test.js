import test from 'node:test'
import assert from 'node:assert/strict'
import { settingsAdvice, draftHash } from '../src/utils/settingsSuggestions.js'
const request = { suggestion_request_id: 'request-a', case_id: 'case-a', base_revision: 'a'.repeat(64), draft_hash: 'b'.repeat(64), target: { kind: 'mesh', id: 'mesh', label: 'Mesh' } }
const proposal = { schema_version: 1, suggestion_request_id: request.suggestion_request_id, case_id: request.case_id, base_revision: request.base_revision, draft_hash: request.draft_hash, target: request.target,
  changes: [{ key: 'mesh.cells_x', before: 24, after: 48, unit: 'cells', reason: 'Compare axial resolution.' }], advice: 'Verify mesh sensitivity.' }
test('built-in chat advice shows legible exact choices and never claims application', () => {
  const row = { ...request, proposal }
  const before = structuredClone(row)
  const text = settingsAdvice(row)
  assert.match(text, /Cells X: 24 cells → 48 cells/)
  assert.match(text, /Compare axial resolution/)
  assert.match(text, /Advice only; no settings were saved/)
  assert.match(text, /explicitly confirm/)
  assert.match(text, /request-a/); assert.match(text, /case-a/)
  assert.match(text, new RegExp(request.base_revision))
  assert.deepEqual(row, before)
})
test('unsupported and dirty observations retain exact recovery guidance in chat', () => {
  const text = settingsAdvice({ ...request, draft_dirty: true, proposal: { ...proposal, changes: [] } })
  assert.match(text, /Unsaved edits were captured/)
  assert.match(text, /select the target again/)
  assert.doesNotMatch(text, /Cells X:/)
  assert.match(settingsAdvice(request), /exact suggestion request is prepared/)
})
test('field-output steps and solver seconds remain explicit in chat choices', () => {
  const text = settingsAdvice({ ...request, proposal: { ...proposal, changes: [
    { key: 'solver.write_interval', before: 5, after: 10, unit: 'steps', reason: 'Bound storage.' },
    { key: 'solver.delta_t', before: .01, after: .005, unit: 's', reason: 'Compare stability.' },
  ] } })
  assert.match(text, /5 steps → 10 steps/)
  assert.match(text, /0.01 s → 0.005 s/)
})
test('configuration fingerprint remains exact across byte-identical retries', async () => {
  const text = '{"parameters":{"mesh_cells":{"value":[24,12,2]}}}'
  assert.equal(await draftHash(text), await draftHash(text))
  assert.notEqual(await draftHash(text), await draftHash(text.replace('24', '48')))
})

import { createSuggestionHostAdapter, externalSuggestionPrompt } from '../src/lib/suggestionHostAdapter.js'
test('external fallback is compact and does not embed technical workflow or raw identities', async () => {
  const row = { ...request, suggestion_request_id:'12345678-1234-4234-8234-123456789abc', case_name:'Channel', instruction:'Compare mesh density.' }
  let copied = ''
  const adapter = createSuggestionHostAdapter({writeText:async text=>{copied=text}})
  assert.deepEqual(adapter.capabilities,{transport:'clipboard',composerInjection:false,automaticSend:false})
  assert.equal((await adapter.handoff(row)).status,'copied')
  assert.match(copied,/Channel › Mesh/); assert.match(copied,/Reference WB-/)
  assert.doesNotMatch(copied,/headless|apply_settings_proposal|case-a|base_revision|\{/)
  assert.equal((await createSuggestionHostAdapter(null).handoff(row)).text, externalSuggestionPrompt(row))
  assert.equal((await createSuggestionHostAdapter({writeText:async()=>{throw Error('denied')}}).handoff(row)).status,'manual_copy')
})
