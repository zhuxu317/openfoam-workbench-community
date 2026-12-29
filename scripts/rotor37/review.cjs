// Exercise the local viewer and real Workbench without using an existing desktop tab.
const { chromium } = require('../../frontend/node_modules/playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs/promises')

async function review() {
  const port = Number(process.argv[2] || 18337)
  const out = process.argv[3]
  if (out) await fs.mkdir(out, { recursive: true })
  const url = 'http://127.0.0.1:' + port + '/rotor37/'
  const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader'] })
  try {
    const page = await browser.newPage({ viewport: { width: 1380, height: 880 } })
    const issues = []
    page.on('pageerror', (e) => issues.push(e.message))
    page.on('response', (r) => {
      if (r.status() >= 400) issues.push([r.status(), r.url().split('?')[0]])
    })
    const snap = async (name) => {
      if (out) await page.screenshot({ path: path.join(out, name + '.png'), fullPage: true })
    }
    await page.goto(url + '#import')
    await page.getByText('导入与核对').waitFor()
    await page.waitForLoadState('networkidle')
    assert.equal((await page.locator('#state').innerText()).includes('试算结束'), true)
    await snap('import')
    const data = await (await page.request.get(url + 'data')).json()
    assert.equal(data.exchange.step_sha256, data.mesh.step_sha256)
    assert.equal(data.residuals.values[data.status.iterations].p > 0, true)
    await page.locator('#play').click()
    await page.getByText('生成叶片毛坯').waitFor({ timeout: 10000 })
    await page.locator('#play').click()
    await page.locator('#next').click()
    await page.getByText('扣除叶片实体').waitFor()
    await page.locator('nav button').nth(4).click()
    await page.getByRole('button', { name: '叶片', exact: true }).click()
    await page.waitForLoadState('networkidle')
    assert.match(await page.locator('#heading').innerText(), /叶片/)
    await snap('blade')
    await page.locator('nav button').nth(5).click()
    await page.locator('#historyPlay').click()
    await page.locator('#seek').focus()
    await page.keyboard.press('Home')
    await page.waitForTimeout(100)
    if (data.history.length > 1)
      assert.equal(await page.locator('#counter').textContent(), '第 ' + data.history[0].step + ' 步')
    await page.keyboard.press('End')
    assert.equal(await page.locator('#counter').textContent(), '第 ' + data.status.iterations + ' 步')
    await snap('monitor')
    await page.locator('nav button').nth(6).click()
    await page.locator('#mach canvas').waitFor()
    assert.equal(await page.locator('#warning').isVisible(), false)
    await snap('section')
    await page.setViewportSize({ width: 415, height: 815 })
    await page.waitForTimeout(250)
    assert.ok(
      await page.evaluate(() => document.body.scrollWidth <= document.documentElement.clientWidth),
    )
    await snap('mobile')
    await page.setViewportSize({ width: 1380, height: 880 })
    for (const view of ['Geometry', 'Mesh', 'Results']) {
      await page.goto(url + 'workspace?view=' + view)
      if (view === 'Geometry')
        await page
          .getByText(/Imported CAD.*Fluid.step/)
          .first()
          .waitFor()
      if (view === 'Mesh') await page.getByText('Boundary face edges', { exact: true }).first().waitFor()
      if (view === 'Results') {
        const select = page
          .locator('select')
          .filter({ has: page.locator('option', { hasText: 'MaRel' }) })
          .last()
        await select.waitFor()
        await select.selectOption({ label: 'MaRel' })
        await page.waitForFunction(() =>
          Array.from(document.querySelectorAll('select')).some((el) => el.value === 'MaRel'),
        )
      }
      await page.waitForTimeout(1600)
      await snap(view)
      await page.goto(url)
    }
    assert.deepEqual(issues, [])
    console.log(
      'Passed CAD handoff, replay, mesh, monitor, section, mobile width and three Workbench views',
    )
  } finally {
    await browser.close()
  }
}
review().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
