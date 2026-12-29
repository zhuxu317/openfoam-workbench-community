import { test, expect } from '@playwright/test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

const casePath = process.env.PREPFOAM_PRACTICE_CASE
test.skip(!casePath, 'Set PREPFOAM_PRACTICE_CASE to a disposable, newly prepared practice Case; no AI or solver is invoked.')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-practice-live-'))

test('real practice mesh is visible; walkthrough opens a real screenshot with the roof task', async ({ page }) => {
  const errors = [], forbidden = []
  page.on('pageerror', error => errors.push(error.message))
  // Do not enumerate unrelated Cases/templates or dispatch AI/solver requests.
  await page.route('**/api/geometry/templates', route => route.fulfill({ json: [] }))
  await page.route('**/api/case/list', route => route.fulfill({ json: { cases: [] } }))
  await page.route(/\/api\/(copilot\/(plan|continue)|solver\/(run|prepare))/, route => {
    forbidden.push(route.request().url())
    return route.abort()
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Tutorial options' }).click()
  await page.getByRole('button', { name: path.basename(casePath), exact: true }).click()
  await expect(page.getByText('Meet your workspace', { exact: true })).toBeVisible({ timeout: 60000 })
  await expect(page.getByRole('button', { name: /Mesh 22,500\s*cells/ })).toBeVisible({ timeout: 30000 })
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible({ timeout: 60000 })
  await page.screenshot({ path: path.join(artifacts, 'practice-mesh.png'), fullPage: true })
  const before = await page.request.get('/api/case/practice/status', { params: { case_path: casePath } }).then(r => r.json())
  await page.route('**/api/case/practice/status?**', route => route.fulfill({ json: { ...before, index: 1 } }))
  await page.getByRole('button', { name: 'Open Geometry and BC', exact: true }).click()
  // Advance only the test UI; preserve the user's new Case at the first step.
  await page.route('**/api/case/practice/advance', route => route.fulfill({ json: { ...before, index: 1 } }))
  await page.getByRole('button', { name: 'Reviewed, continue' }).click()
  await page.getByRole('button', { name: 'Screenshot + AI', exact: true }).click()
  await expect(page.getByPlaceholder(/^e.g. The horizontal line/)).toHaveValue('Add a wall here, 0.5 m wide and 0.1 m thick.', { timeout: 25000 })
  const pixels = await page.locator('canvas').evaluateAll(canvases => canvases.map(canvas => {
    const context = canvas.getContext('2d')
    if (!context) return 0
    const data = context.getImageData(0, 0, canvas.width, canvas.height).data
    let nonblank = 0
    for (let i = 0; i < data.length; i += 4) if (data[i + 3] && (data[i] < 200 || data[i + 1] < 200 || data[i + 2] < 200)) nonblank++
    return nonblank
  }))
  expect(Math.max(...pixels)).toBeGreaterThan(1000)
  await page.screenshot({ path: path.join(artifacts, 'practice-annotation.png'), fullPage: true })
  expect(forbidden).toEqual([])
  expect(errors).toEqual([])
  const after = await page.request.get('/api/case/practice/status', { params: { case_path: casePath } }).then(r => r.json())
  expect(after.completed).toEqual(before.completed)
  console.log(`Real practice screenshots: ${artifacts}`)
})

test('Load Case opens the prepared practice from the real server list', async ({ page }) => {
  const errors = [], forbidden = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/geometry/templates', route => route.fulfill({ json: [] }))
  await page.route(/\/api\/(copilot\/(plan|continue)|solver\/(run|prepare)|blockmesh\/generate)/, route => {
    forbidden.push(route.request().url())
    return route.abort()
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({
    has: page.getByText(path.basename(casePath), { exact: true }),
  })
  await expect(row).toBeVisible({ timeout: 30000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Case identity', exact: true })).toContainText(path.basename(casePath))
  await expect(page.getByRole('button', { name: /Mesh 22,500\s*cells/ })).toBeVisible({ timeout: 30000 })
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible({ timeout: 60000 })
  await page.screenshot({ path: path.join(artifacts, 'practice-loaded.png'), fullPage: true })
  expect(forbidden).toEqual([])
  expect(errors).toEqual([])
  console.log(`Real Load Case screenshot: ${artifacts}`)
})

test('dimensions highlight and current patch menus stay manual across narrow layout and reload', async ({page}) => {
  const errors=[], forbidden=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.route('**/api/geometry/templates',route=>route.fulfill({json:[]}))
  await page.route(/\/api\/(copilot\/(plan|continue)|solver\/(run|prepare)|blockmesh\/generate)/,route=>{forbidden.push(route.request().url());return route.abort()})
  await page.goto('/')
  await page.getByRole('button',{name:'Load Case',exact:true}).click()
  await page.getByRole('row').filter({has:page.getByText(path.basename(casePath),{exact:true})}).getByRole('button',{name:'Load',exact:true}).click()
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible({timeout:60000})
  const dimension=page.getByRole('button',{name:'Reference Base / outlet width',exact:true})
  await dimension.click()
  await expect(dimension).toHaveAttribute('aria-pressed','true')
  await expect(page.getByTestId('mesh-dimension-name').filter({has:dimension})).toHaveClass(/border-amber-500/)
  await expect(page.getByTestId('blockmesh-dimension-overlay').locator('line[stroke-width="3"]')).toHaveCount(1)
  await dimension.click({button:'right'})
  await expect(page.getByRole('menu',{name:'Dimension reference'}).getByRole('button',{name:'AI suggestion',exact:true})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu',{name:'Dimension reference'})).toHaveCount(0)
  await page.getByTestId('mesh-patch-name').filter({hasText:/^inlet$/}).click({button:'right'})
  await expect(page.getByTestId('mesh-patch-context-menu').getByRole('button',{name:'AI suggestion',exact:true})).toBeVisible()
  await page.keyboard.press('Escape')
  await page.setViewportSize({width:820,height:850})
  await expect(page.getByRole('button',{name:'Case identity',exact:true})).toContainText(path.basename(casePath))
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.reload()
  await expect(page.getByRole('button',{name:'Case identity',exact:true})).toContainText(path.basename(casePath))
  expect(forbidden).toEqual([]);expect(errors).toEqual([])
})
