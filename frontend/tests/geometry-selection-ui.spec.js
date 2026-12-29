import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const caseName = 'geometry_selection_e2e_disposable'
const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const sourceCase = path.join(repositoryRoot, 'data/cases/benchmark_mccaffrey_21p7kw')
const disposableCase = path.join(repositoryRoot, 'data/cases', caseName)

test.beforeAll(() => {
  fs.rmSync(disposableCase, { recursive: true, force: true })
  fs.cpSync(sourceCase, disposableCase, { recursive: true })
  for (const name of ['.viscfd_metadata.json', '.prepfoam_revisions.json', '.prepfoam_copilot.json']) {
    const target = path.join(disposableCase, name)
    if (!fs.existsSync(target)) continue
    const rewritten = fs.readFileSync(target, 'utf8')
      .replaceAll(sourceCase, disposableCase)
      .replaceAll('benchmark_mccaffrey_21p7kw', caseName)
    if (name === '.viscfd_metadata.json') {
      const metadata = JSON.parse(rewritten)
      metadata.workflow.labels = []
      fs.writeFileSync(target, JSON.stringify(metadata, null, 2))
    } else {
      fs.writeFileSync(target, rewritten)
    }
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

async function findSurfaceContext(page, canvas, menuName) {
  const box = await canvas.boundingBox()
  const candidates = [
    [0.50, 0.68], [0.50, 0.58], [0.42, 0.62], [0.58, 0.62],
    [0.50, 0.50], [0.38, 0.55], [0.62, 0.55], [0.50, 0.73],
  ]
  for (const [x, y] of candidates) {
    await page.mouse.click(box.x + box.width * x, box.y + box.height * y, { button: 'right' })
    const menu = page.getByRole('button', { name: menuName })
    if (await menu.count()) return menu
  }
  throw new Error('No selectable visible geometry surface was found')
}

test('face/body selection, BC deep-link, patch visibility and navigation coexist', async ({ page }) => {
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  await page.goto('/')
  await loadCase(page)

  const canvas = page.locator('canvas:visible').last()
  const initialBox = await canvas.boundingBox()
  await page.mouse.click(initialBox.x + initialBox.width * 0.5, initialBox.y + initialBox.height * 0.5, { button: 'right' })
  const contextMenu = page.getByTestId('geometry-selection-context-menu')
  await expect(contextMenu.getByRole('button', { name: 'Pointer / Navigation' })).toBeVisible()
  await expect(contextMenu.getByRole('button', { name: /Select Face/ })).toBeVisible()
  await expect(contextMenu.getByRole('button', { name: /Select Body/ })).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/geometry-selection/04-right-click-mode-menu.png', fullPage: true })
  await page.mouse.click(initialBox.x + initialBox.width * 0.25, initialBox.y + initialBox.height * 0.75)
  await expect(contextMenu).toHaveCount(0)

  const modeButton = page.getByRole('button', { name: /Geometry selection mode: Pointer/ })
  await modeButton.click()
  await page.getByRole('button', { name: /Select Face/ }).click()
  await expect(page.getByRole('button', { name: /Geometry selection mode: Select Face/ })).toBeVisible()

  const edit = await findSurfaceContext(page, canvas, 'Assign/Edit Boundary Condition')
  await expect(page.getByText('Unassigned', { exact: true }).last()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/geometry-selection/01-face-context.png', fullPage: true })
  await edit.click()
  await expect(page.getByText(/Geometry ›/).first()).toBeVisible()
  await expect(page.locator('select').filter({ has: page.locator('option[value=""]') }).first()).toHaveValue('')

  const hide = page.getByRole('checkbox', { name: /^Hide patch / }).first()
  await expect(hide).toBeVisible()
  await hide.click()
  await expect(page.getByRole('checkbox', { name: /^Show patch / }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Show All' })).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/geometry-selection/02-hidden-patch.png', fullPage: true })
  await page.getByRole('button', { name: 'Show All' }).click()
  await expect(page.getByRole('checkbox', { name: /^Show patch / })).toHaveCount(0)
  await page.getByRole('button', { name: 'Hide Patches panel' }).click()
  await expect(page.getByTitle('Show Patches panel')).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/geometry-selection/05-patch-panel-collapsed.png', fullPage: true })
  await page.getByTitle('Show Patches panel').click()
  await expect(page.getByRole('button', { name: 'Hide Patches panel' })).toBeVisible()

  const currentMode = page.getByRole('button', { name: /Geometry selection mode: Select Face/ })
  await currentMode.click()
  await page.getByRole('button', { name: /Select Body/ }).click()
  const box = await canvas.boundingBox()
  await page.mouse.click(box.x + box.width * 0.50, box.y + box.height * 0.68)
  await expect(page.getByText('body', { exact: true }).first()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/geometry-selection/03-body-selection.png', fullPage: true })

  const before = await page.getByText('body', { exact: true }).count()
  await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.55)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.62, box.y + box.height * 0.60, { steps: 8 })
  await page.mouse.up()
  expect(await page.getByText('body', { exact: true }).count()).toBe(before)
  await page.keyboard.press('Escape')
  await expect(page.getByText('body', { exact: true })).toHaveCount(0)
  expect(runtimeErrors).toEqual([])
})
