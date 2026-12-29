import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { coreCaseTests } from './coreCases.js'

test('core gate inventory retains critical save, recovery, stale callback, reconnect, Check and annotation scenarios', () => {
  assert.equal(new Set(coreCaseTests).size, coreCaseTests.length)
  const saved = readFileSync(new URL('./case-save-ui.spec.js', import.meta.url), 'utf8')
  const plots = readFileSync(new URL('./boundary-explanation-ui.spec.js', import.meta.url), 'utf8')
  const studio = readFileSync(new URL('./geometry-studio-session-ui.spec.js', import.meta.url), 'utf8')
  const allSources = readdirSync(new URL('.',import.meta.url)).filter(name=>name.endsWith('.spec.js')).map(name=>readFileSync(new URL(name,import.meta.url),'utf8'))
  for (const title of coreCaseTests) {
    if (title.startsWith('scientific inlet charts')) {
      assert.match(plots, /for \(const width of \[320, 820\]\)/)
      assert.match(plots, /for \(const nonzero of \[false, true\]\)/)
    } else if (/^blockMesh-only [23]D Case/.test(title)) {
      assert.ok(saved.includes('for (const dimensions of [2, 3]) test(`blockMesh-only ${dimensions}D Case opens Mesh and dictionary without a Geometry proxy or implicit generation`'))
    } else assert.ok(allSources.some(source=>source.includes(`test('${title}'`)), `Core case missing: ${title}`)
  }
  for (const required of ['revision conflict', 'during save', 'stale workflow recovery', 'Case A stored draft',
    'persisted solver task', 'obsolete solver reattachment', 'Check evaluates saved inputs', 'synchronous real menu gesture',
    'server Case-load native catalogs', 'native catalogs stay in their original Case',
    'equal-identity parent evidence polls', 'rejects an older Check response', 'retries only on explicit user request'])
    assert.ok(coreCaseTests.some(title => title.includes(required)), `Core contract omitted: ${required}`)
  const config = readFileSync(new URL('../playwright.core.config.js', import.meta.url), 'utf8')
  assert.ok(config.includes('coreCaseTests.map(escape)'))
  assert.ok(!config.includes('measurement-ui.spec') && !config.includes('live.spec'))
})
