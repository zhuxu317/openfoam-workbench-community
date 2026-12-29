import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const dispatcher = readFileSync(new URL('../src/lib/agent_dispatcher.js', import.meta.url), 'utf8')
const catalogText = readFileSync(
  new URL('../src/generated/actionCatalog.json', import.meta.url),
  'utf8',
)
const catalog = JSON.parse(catalogText)

function between(start, end) {
  const first = dispatcher.indexOf(start)
  const last = dispatcher.indexOf(end, first + start.length)
  assert.notEqual(first, -1, `missing source marker: ${start}`)
  assert.notEqual(last, -1, `missing source marker: ${end}`)
  return dispatcher.slice(first, last)
}

function caseKinds(start, end) {
  return [...between(start, end).matchAll(/case '([a-z_.]+)'/g)]
    .map(match => match[1])
    .sort()
}

test('generated Action Catalog is complete, deterministic metadata', () => {
  assert.equal(catalog.catalog_version, 1)
  assert.equal(catalog.action_schema_version, 1)
  assert.equal(catalog.actions.length, 86)
  assert.deepEqual(
    catalog.actions.map(action => action.type),
    catalog.actions.map(action => action.type).toSorted(),
  )
  assert.equal(new Set(catalog.actions.map(action => action.type)).size, catalog.actions.length)
  for (const kind of ['native_startup','channel_verification','stage_solver_review', 'accept_solver_review', 'geometry_draft','project_diagrams','stage_status_assessment','post_processing','parameter_study','stage_plan_change'])
    assert.ok(catalog.actions.some(action => action.type === kind))
  assert.ok(catalog.actions.every(action => action.description.length > 0))
  assert.ok(catalog.actions.every(action => (
    action.requires_section ? action.section !== null : action.section === null
  )))
  assert.ok(!catalogText.includes('/data/'))
  assert.ok(!catalogText.toLowerCase().includes('timestamp'))
  assert.ok(!catalogText.includes('core.actions.'))
  const native = catalog.actions.find(action => action.type === 'native_startup')
  assert.equal(native.backend_executor_key, 'native_startup.operate')
  assert.equal(native.requires_frontend_handler, false)
})

test('explicit execute handlers match only actions that require frontend handlers', () => {
  const expected = catalog.actions
    .filter(action => action.requires_frontend_handler)
    .map(action => action.frontend_handler_key)
    .toSorted()
  const handlers = caseKinds('  async _execute(a) {', '\n  async _waitForSolverDone')
  assert.deepEqual(handlers, expected)
})

test('dispatcher consumes generated section and node metadata', () => {
  assert.match(dispatcher, /from '\.\.\/generated\/actionCatalog\.json'/)
  assert.doesNotMatch(dispatcher, /const SECTION_OF_KIND = \{/)
  assert.doesNotMatch(dispatcher, /const NODE_OF_KIND = \{/)
  const metadata = Object.fromEntries(catalog.actions.map(action => [action.type, action]))
  assert.equal(metadata.generate_blockmesh.section, 'geometry')
  assert.equal(metadata.set_blockmesh_dimensions.section, 'geometry')
  assert.equal(metadata.update_probe.section, 'monitor')
  assert.equal(metadata.remove_probe.section, 'monitor')
  assert.equal(metadata.narrate.section, null)
  assert.equal(metadata.navigate.node_type, null)
  assert.equal(metadata.set_viewport_mode.node_type, null)
})

test('dynamic description formatting remains explicit behavior', () => {
  const formatters = caseKinds('export function describeAction', 'export class AgentDispatcher')
  assert.deepEqual(formatters, catalog.actions.filter(action => action.requires_frontend_handler).map(action => action.type).toSorted())
})
