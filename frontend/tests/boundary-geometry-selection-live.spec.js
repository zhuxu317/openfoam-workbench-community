import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_NATIVE_CASE
test.skip(!caseName, 'Set PREPFOAM_NATIVE_CASE to a Case with saved mesh-boundary previews.')

test('tree selection replaces geometry highlights with exact mesh patch surfaces', async ({ page }) => {
  test.setTimeout(180_000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  const canvas = page.locator('[data-testid="geometry-three-canvas"]')
  await expect(canvas).toBeVisible({ timeout: 60000 })
  const wood = page.locator('[data-testid="surface-candidate-group"]').filter({ hasText: 'Wood pallets' })
  await wood.getByRole('button', { name: 'Wood pallets - 36 pallet envelopes', exact: true }).click()
  await expect(canvas).not.toHaveAttribute('data-highlight-patch-ids', '')

  const patches = page.locator('[data-testid="mesh-boundary-node"]')
  const names = await patches.evaluateAll(nodes => nodes.map(node => node.dataset.patchName))
  expect(names).toEqual(expect.arrayContaining(['floor', 'ceiling', 'sides']))
  expect(names.filter(name => name.startsWith('region0_to_'))).toHaveLength(2)
  for (const [index, name] of names.entries()) {
    const item = patches.nth(index)
    await item.focus()
    await item.press('Enter')
    await expect(canvas).toHaveAttribute('data-highlight-patch-ids', name)
    await expect(canvas).toHaveAttribute('data-rendered-boundary-patch', name, { timeout: 60000 })
    await expect(page.locator('[data-testid="boundary-surface-notice"]')).toHaveCount(0)
    if (name === 'floor') await page.screenshot({ path: '/tmp/ofw-boundary-floor-geometry.png' })
    if (name.startsWith('region0_to_cardboardRegion')) await page.screenshot({ path: '/tmp/ofw-boundary-cardboard-geometry.png' })
  }

  await wood.getByRole('button', { name: 'Wood pallets - 36 pallet envelopes', exact: true }).click()
  await expect(canvas).not.toHaveAttribute('data-rendered-boundary-patch', /./)
  await expect(canvas).not.toHaveAttribute('data-highlight-patch-ids', '')

  await page.locator('[data-testid="geometry-sprinklers-node"]').click()
  await page.locator('[data-testid="draft-sprinkler-row"]').first().click()
  const details = page.locator('[data-testid="managed-device-drafts"]')
  await expect(details).toBeVisible()
  await expect(details).not.toContainText('Native inputs · 10-step startup tested')
  await expect(details).not.toContainText('Positioned marker · viewport illustration only')
  await expect(details.getByRole('button', { name: 'Locate in geometry' })).toHaveCount(0)
  await expect(details).toContainText('Parameter')
  await expect(details).toContainText('Source')
  await expect(canvas).toHaveAttribute('data-selected-engineering-id', /Sprinkler/)
  await expect(canvas).not.toHaveAttribute('data-rendered-boundary-patch', /./)
  await page.screenshot({ path: '/tmp/ofw-sprinkler-selected-geometry.png' })
  expect(errors).toEqual([])
})
