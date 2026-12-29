import test from 'node:test'
import assert from 'node:assert/strict'
import { useTemplateLibrary } from '../src/lib/templateLibraryController.js'
import { projectSchematicSystems } from '../src/utils/projectSchematic.js'
import { projectTemplates } from '../src/utils/projectTemplates.js'
import { i18n } from '../src/i18n/index.js'
import { renderTutorialHtml, templateTutorial, templateTutorialScope } from '../src/utils/tutorialGuides.js'

function library(api, overrides = {}) {
  return useTemplateLibrary({ api, beforeImport: () => ({}), openCase: () => true,
    onImported: () => {}, pickError: error => error.message, ...overrides })
}

test('an older catalog response cannot replace a newer catalog or loading state', async () => {
  const finish = []
  const state = library({ get: url => url.endsWith('/gallery') ? Promise.resolve({ data: {} })
    : new Promise(resolve => finish.push(resolve)) })
  const old = state.loadTemplates(), current = state.loadTemplates()
  finish[1]({ data: { templates: [{ key: 'current', kind: 'user_case' }] } })
  await current
  finish[0]({ data: { templates: [{ key: 'obsolete', kind: 'user_case' }] } })
  await old
  assert.equal(state.templates.value[0].key, 'current')
  assert.equal(state.catalogLoading.value, false)
})

test('catalog errors stay visible and a retry can recover', async () => {
  let fail = true
  const state = library({ get: async () => {
    if (fail) throw new Error('catalog unavailable')
    return { data: { templates: [] } }
  } })
  await state.loadTemplates()
  assert.equal(state.tplError.value, 'catalog unavailable')
  fail = false
  await state.loadTemplates()
  assert.equal(state.tplError.value, '')
})

test('canceling a draft switch performs no template creation or Case load', async () => {
  let requests = 0, loads = 0
  const state = library({ post: () => requests++ }, { beforeImport: () => null, openCase: () => loads++ })
  state.openGalleryCopy({ key: 'blank', name: 'Empty Case', preset: 'blank' })
  await state.createGalleryCopy()
  assert.equal(requests, 0)
  assert.equal(loads, 0)
  assert.equal(state.galleryCopy.value.open, true)
})

test('an empty Case has an accessible generic Setup cell before choosing physics', () => {
  const systems = projectSchematicSystems({ geometry: { case_path: '/cases/empty', params: {} } })
  assert.equal(systems.find(row => row.id === 'foam-generic').bound, true)
  assert.equal(systems.find(row => row.id === 'foam-generic').status, 'Select physics')
  assert.equal(systems.find(row => row.id === 'simplefoam').bound, false)
})

test('the channel template sends its required teaching variant and advertises its actual solver', async () => {
  const requests = [], opened = []
  const state = library({ post: async (_url, body) => {
    requests.push(body)
    return { data: { status: 'applied', path: '/cases/channel' } }
  } }, { openCase: path => { opened.push(path); return true } })
  const channel = projectTemplates.find(row => row.key === 'channel-teaching')
  assert.match(channel.solver, /pimpleFoam.*transient laminar/)
  state.openGalleryCopy({ ...channel, preset: channel.key })
  await state.createGalleryCopy()
  assert.equal(requests[0].teaching_variant, 'constant_uniform')
  assert.equal(requests[0].preset, 'channel-teaching')
  assert.deepEqual(opened, ['/cases/channel'])
})

test('a registered Example Case copies its exact source revision through the shared creation API', async () => {
  const requests = [], context = { generation: 7 }, loads = []
  const state = library({
    get: async () => ({ data: { case_id: 'source-case', revision: 'a'.repeat(64) } }),
    post: async (url, body) => {
      requests.push({ url, body })
      return { data: { status: 'applied', path: '/cases/copy' } }
    },
  }, { beforeImport: () => context, openCase: (path, ticket) => { loads.push([path, ticket]); return true } })
  state.openGalleryCopy({ name: 'Source', case_path: '/cases/source', kind: 'user_case' })
  await state.createGalleryCopy()
  assert.equal(requests.length, 1)
  assert.equal(requests[0].url, '/api/codex-bridge/cases')
  assert.equal(requests[0].body.source_case_id, 'source-case')
  assert.equal(requests[0].body.source_revision, 'a'.repeat(64))
  assert.equal(requests[0].body.include_mesh, true)
  assert.deepEqual(loads, [['/cases/copy', context]])
})

const guideFor = (template, language) => templateTutorial(template, language,
  key => i18n.global.t(key, {}, { locale: language }))

test('every starter has a complete bilingual guide with its actual entry and a scoped workflow', () => {
  const expectedSections = ['purpose', 'parameters', 'steps', 'checks', 'limits', 'prompt']
  for (const template of projectTemplates) {
    const english = guideFor(template, 'en')
    const chinese = guideFor(template, 'zh-CN')
    assert.ok(english && chinese, template.key)
    assert.equal(english.entry, template.importSource ? 'Import native inputs from the server' : 'Create an independent Case')
    assert.match(english.scope, /^(Managed tutorial|Bounded native verification|Configuration and planning|Historical source|Native inputs)/)
    for (const guide of [english, chinese]) {
      assert.deepEqual(guide.sections.map(section => section.id), expectedSections, template.key)
      assert.doesNotMatch(guide.title, /^project\./)
      for (const section of guide.sections) {
        assert.ok(section.title.trim(), template.key)
        for (const text of section.items ?? [section.text]) {
          assert.ok(text.trim(), template.key)
          assert.doesNotMatch(text, /^tutorials\./, template.key)
        }
      }
    }
    assert.notDeepEqual(english.sections, chinese.sections, template.key)
  }
  assert.equal(templateTutorialScope('fm-cartons-tutorial'), 'tutorials.historical')
  assert.equal(templateTutorialScope('channel-teaching'), 'tutorials.managed')
  assert.equal(templateTutorialScope('cht-two-layer-tutorial'), 'tutorials.bounded')
  assert.equal(guideFor({ key: 'unregistered' }, 'en'), null)
})

test('tutorial export produces standalone, escaped HTML with structured workflow and checks', () => {
  const guide = guideFor(projectTemplates.find(template => template.key === 'channel-teaching'), 'zh-CN')
  const html = renderTutorialHtml({ ...guide, title: '<script>"&\'</script>' })
  assert.match(html, /^<!doctype html>\n<html lang="zh-CN">/)
  assert.match(html, /<h1>&lt;script&gt;&quot;&amp;&#39;&lt;\/script&gt;<\/h1>/)
  assert.match(html, /<h2>操作步骤<\/h2><ol><li>/)
  assert.match(html, /<h2>验收指标<\/h2><ul><li>/)
  assert.match(html, /0\.48 L\/min/)
  assert.doesNotMatch(html, /<(script|link)\b|\ssrc=/i)
})
