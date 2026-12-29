import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { poolFireTutorial as lesson, tutorialCaseIssue, tutorialPrompt } from '../src/utils/poolFireTutorial.js'

test('Tutorial cover uses a small self-contained schematic without case data', () => {
  const cover = readFileSync(new URL('../src/assets/template-covers/pool-fire.svg', import.meta.url), 'utf8')
  assert.match(cover, /<svg[^>]*width="448" height="448"/)
  assert.match(cover, /Pool fire with roof and probes · schematic/)
  assert.doesNotMatch(cover, /<image|<script|href=|data:/i)
  assert.ok(cover.length < 100 * 1024)
})

function workflow() {
  return { geometry: { case_path: '/test/copy', bounds: structuredClone(lesson.bounds),
    params: { source: 'openfoam-blockmesh', dimensionality: { dimensionality: 2, empty_axis: 'z' } } } }
}

test('lesson parameters describe roof and probes in fluid, not solid temperatures', () => {
  assert.equal(lesson.units, 'm')
  assert.equal(lesson.source.tutorial_name, 'smallPoolFire2D')
  assert.equal(lesson.source.version, 'OpenFOAM-v2206')
  for (const probe of lesson.probes) {
    assert.equal(probe.position[2], 0)
    assert.ok(probe.position.every((value, axis) => value > lesson.bounds.min[axis] && value < lesson.bounds.max[axis]))
    assert.ok(!probe.position.every((value, axis) => value >= lesson.roof.min[axis] && value <= lesson.roof.max[axis]))
  }
  for (const step of lesson.steps) assert.ok(!tutorialPrompt(step.id).includes('{{'))
  assert.equal(tutorialPrompt('roof'), 'Add a wall here, 0.5 m wide and 0.1 m thick.')
  assert.equal(tutorialPrompt('run'), 'Run for 3 s and save temperatures every 0.1 s.')
  for (const step of lesson.steps) {
    assert.ok(tutorialPrompt(step.id).length < 120)
    assert.ok(step.agent_instruction.length > step.prompt.length)
  }
  assert.match(lesson.steps.find(step => step.id === 'roof').agent_instruction, /Do not add a solid region/)
  assert.throws(() => tutorialPrompt('unknown'), /Unknown/)
})

test('all nine sequential steps have bounded UI targets, gates and real prompt references', () => {
  assert.deepEqual(lesson.walkthrough.map(step => step.id), ['workspace','roof','boundary','mesh','solver','initial','probes','run','results'])
  for (const step of lesson.walkthrough) {
    assert.ok(['geometry','mesh','solver','ics','monitor','results'].includes(step.section))
    assert.ok(['review','roof','mesh','probes','samples','report'].includes(step.gate))
    if (step.prompt_step) assert.ok(tutorialPrompt(step.prompt_step).trim().length > 0)
  }
  assert.equal(lesson.walkthrough.find(step=>step.id==='initial').node, 'ic_defaults')
})

test('roof and probes require Screenshot + AI, never direct device insertion or autostart', () => {
  for (const id of ['roof','probes']) {
    const step = lesson.walkthrough.find(step=>step.id===id)
    assert.equal(step.interaction, 'annotation')
    assert.notEqual(step.gate, 'review')
    assert.ok(['rectangle','circle'].includes(step.tool))
    assert.match(lesson.steps.find(item => item.id === id).agent_instruction, /Do not [^.]*run the solver/)
  }
  assert.equal(lesson.walkthrough.find(step=>step.id==='run').interaction, 'draft')
})

test('lesson coordinates require authoritative 2D bounds; extent alone or wrong axis cannot pass', () => {
  const state = workflow()
  assert.equal(tutorialCaseIssue(state), '')
  assert.notEqual(tutorialCaseIssue({}), '')
  delete state.geometry.bounds
  assert.notEqual(tutorialCaseIssue(state), '')
  state.geometry.bounds = structuredClone(lesson.bounds)
  state.geometry.bounds.min[1] = 1
  assert.notEqual(tutorialCaseIssue(state), '')
  state.geometry.bounds = structuredClone(lesson.bounds)
  state.geometry.params.dimensionality.empty_axis = 'y'
  assert.notEqual(tutorialCaseIssue(state), '')
})
