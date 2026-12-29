import { test } from 'node:test'
import assert from 'node:assert/strict'
import { computed } from 'vue'
import fs from 'node:fs'
import { checkResources } from '../scripts/checkI18n.mjs'
import { i18n, locale, setLanguage, uiText, missingTranslations, formatCount, formatDate, labelById, languages, registerLanguage, preferenceKey, reasonMessage } from '../src/i18n/index.js'
import { statusHelpTarget } from '../src/utils/treeNavigationModel.js'

test('shipped language modules have identical keys, parameters and valid text messages', () => {
  const report = checkResources(); assert.deepEqual(report.errors, []); assert.ok(report.keys > 400)
})
test('saved file counts use the English singular for one file only', () => {
  setLanguage('en')
  const label = count => uiText('project.inputChanges_count', { count })
  assert.equal(label(0), '0 saved files')
  assert.equal(label(1), '1 saved file')
  assert.equal(label(2), '2 saved files')
})
test('every translated component explicitly imports its display function', () => {
  for (const name of fs.readdirSync(new URL('../src/components/', import.meta.url)).filter(n => n.endsWith('.vue'))) {
    const source = fs.readFileSync(new URL('../src/components/' + name, import.meta.url), 'utf8')
    if (source.includes('uiText(')) assert.match(source, /import\s*\{[^}]*\buiText\b[^}]*\}\s*from\s*['"][^'"]*i18n\/index.js['"]/, name)
  }
})
test('display labels react to switching without mutating original identifiers or numeric inputs', () => {
  const input = { node: 'mesh_controls', deltaT: .00001, unknown: 'Vendor.Custom' }
  const snapshot = JSON.stringify(input), label = computed(() => labelById('project', 'title_' + input.node, input.node))
  setLanguage('en'); assert.equal(label.value, 'Mesh › Controls')
  setLanguage('zh-CN'); assert.equal(label.value, '网格 › 控制')
  assert.equal(JSON.stringify(input), snapshot); assert.equal(labelById('physics', input.unknown, input.unknown), input.unknown)
  assert.equal(setLanguage('ja'), false); assert.equal(languages.find(l => l.code === 'ja').available, false)
  setLanguage('en')
})
test('incomplete extension falls back to English and reports the missing key', () => {
  i18n.global.setLocaleMessage('test', {}); locale.value = 'test'
  assert.equal(uiText('common.save'), 'Save')
  assert.ok(missingTranslations().some(v => v.locale === 'test' && v.key === 'common.save'))
  setLanguage('en')
})
test('interpolation treats user strings as text and numeric formatting is display-only', () => {
  setLanguage('zh-CN'); const value = '<img src=x onerror=alert(1)>'
  assert.ok(uiText('common.deleteNamed', { name: value }).includes(value))
  assert.equal(formatCount(12345), '12,345'); setLanguage('en')
})
test('a later registered language restores its preference without forking feature code', () => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  try {
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: key => key === preferenceKey ? 'ja' : null, setItem() {} } })
    registerLanguage('ja', '日本語', { common: { save: '保存' } })
    assert.equal(locale.value, 'ja'); assert.equal(uiText('common.save'), '保存')
    assert.equal(uiText('mesh.generate'), 'Generate')
  } finally {
    languages.find(l => l.code === 'ja').available = false
    setLanguage('en')
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage); else delete globalThis.localStorage
  }
})
test('legacy absent timestamps cannot prevent draft recovery and valid timestamps follow locale', () => {
  for (const value of [undefined, NaN, 'invalid legacy timestamp']) assert.equal(formatDate(value), '—')
  const stamp = '2026-11-02T08:00:00Z', display = computed(() => formatDate(stamp))
  setLanguage('en'); const english = display.value
  setLanguage('zh-CN'); assert.notEqual(display.value, english)
  assert.equal(stamp, '2026-11-02T08:00:00Z'); setLanguage('en')
})
test('localized availability reasons cannot change canonical advice observations', () => {
  const observation = () => statusHelpTarget('mesh', 'Mesh', { key: 'review', detail: 'Saved evidence' }, { disabled: true, busy: false, ...reasonMessage('mesh.saveFirst') }).details
  setLanguage('en'); const original = JSON.stringify(observation())
  setLanguage('zh-CN'); assert.equal(JSON.stringify(observation()), original)
  assert.equal(uiText(reasonMessage('mesh.saveFirst').reasonKey), '请先保存或检查当前算例草稿。')
  setLanguage('en')
})
