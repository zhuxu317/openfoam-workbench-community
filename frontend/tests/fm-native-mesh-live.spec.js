import { expect, test } from '@playwright/test'

const caseName = process.env.PREPFOAM_FM_LIVE_CASE
test.skip(!caseName, 'Requires an explicitly selected isolated FM live Case')

test('published FM mesh renders after loading a saved Case', async ({ page }) => {
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible({ timeout: 30_000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(caseName, { timeout: 30_000 })
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const viewer = page.locator('section[data-boundary-surface-actors]').last()
  await expect(page.getByTestId('mesh-display-layers')).toBeVisible({ timeout: 90_000 })
  await expect(viewer).not.toHaveAttribute('data-boundary-surface-actors', '0')
  await expect(page.getByTestId('no-mesh-state')).toHaveCount(0)
  await expect(page.getByText('Mesh matches recorded inputs; physics setup is separate.')).toBeVisible()
  await page.screenshot({ path: '/tmp/ofw-fm-formal-mesh-live.png', fullPage: true })
  expect(runtimeErrors).toEqual([])
})
