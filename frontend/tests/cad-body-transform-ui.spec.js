import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const caseName = 'cad_body_transform_e2e_disposable'
const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const sourceCase = path.join(repositoryRoot, 'data/cases/freecad_import_mesh_demo')
const disposableCase = path.join(repositoryRoot, 'data/cases', caseName)

test.beforeAll(() => {
  fs.rmSync(disposableCase, { recursive: true, force: true })
  fs.cpSync(sourceCase, disposableCase, { recursive: true })
  for (const name of ['.viscfd_metadata.json', '.prepfoam_revisions.json', '.prepfoam_copilot.json']) {
    const target = path.join(disposableCase, name)
    if (!fs.existsSync(target)) continue
    const rewritten = fs.readFileSync(target, 'utf8')
      .replaceAll(sourceCase, disposableCase)
      .replaceAll('freecad_import_mesh_demo', caseName)
    fs.writeFileSync(target, rewritten)
  }
})

test.afterAll(() => fs.rmSync(disposableCase, { recursive: true, force: true }))

async function loadCase(page) {
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(page.getByRole('button', { name: /Geometry selection mode: Pointer/ })).toBeVisible()
  await page.waitForTimeout(1200)
}

async function openBodyMenu(page) {
  const mode = page.getByRole('button', { name: /Geometry selection mode:/ })
  if (await mode.getAttribute('aria-label') !== 'Geometry selection mode: Select Body') {
    await mode.click()
    await page.getByRole('button', { name: /Select Body/ }).click()
  }
  const canvas = page.locator('canvas:visible').last()
  const box = await canvas.boundingBox()
  const candidates = [[0.5, 0.6], [0.45, 0.55], [0.55, 0.55], [0.5, 0.7], [0.4, 0.65]]
  for (const [x, y] of candidates) {
    await page.mouse.click(box.x + box.width * x, box.y + box.height * y, { button: 'right' })
    const move = page.getByRole('button', { name: 'Move Body...' })
    if (await move.count()) return move
  }
  throw new Error('No Imported CAD Body was found in the viewport')
}

test('keyboard Body transform previews locally, cancels, and applies once on Enter', async ({ page }) => {
  const requests = []
  await page.route('**/api/freecad/transform', async route => {
    requests.push(route.request().postDataJSON())
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      case_name: caseName,
      case_path: disposableCase,
      provider_status: 'experimental',
      workflow_patch: {},
    }) })
  })
  await page.goto('/')
  await loadCase(page)

  await openBodyMenu(page)
  await page.getByRole('button', { name: 'Move Body...' }).click()
  const hud = page.getByTestId('cad-body-transform-hud')
  await expect(hud).toBeVisible()
  await page.keyboard.press('y')
  await page.keyboard.press('ArrowRight')
  await expect(hud).toContainText('Previewed +0.01 m on Y.')
  await hud.getByLabel('Move step in metres').click()
  await page.keyboard.press('Escape')
  await expect(hud).toHaveCount(0)
  expect(requests).toHaveLength(0)

  await openBodyMenu(page)
  await page.getByRole('button', { name: 'Rotate Body...' }).click()
  await page.keyboard.press('z')
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('Enter')
  await expect(hud).toHaveCount(0)
  await expect.poll(() => requests.length).toBe(1)
  const payload = requests[0]
  expect(payload.case_path).toBe(disposableCase)
  expect(payload.actor).toBe('user')
  expect(Object.values(payload.transforms)).toHaveLength(1)
  const transform = Object.values(payload.transforms)[0]
  expect(transform.mode).toBe('absolute')
  expect(transform.quaternion_xyzw[2]).toBeCloseTo(Math.sin(2.5 * Math.PI / 180))
  expect(transform.quaternion_xyzw[3]).toBeCloseTo(Math.cos(2.5 * Math.PI / 180))
})
