import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_NATIVE_CASE
test.skip(!caseName, 'Set PREPFOAM_NATIVE_CASE to a native trial Case for read-only UI evidence.')

test('native trial tree and markers distinguish short startup from qualification', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await expect(row).toBeVisible({ timeout: 30000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.locator('[data-testid="geometry-sprinklers-node"]')).toContainText('15', { timeout: 60000 })
  await expect(page.locator('[data-testid="geometry-ignitors-node"]')).toContainText('4')
  await expect(page.locator('[data-testid="geometry-materials-node"]')).toContainText('2')
  await expect(page.locator('[data-testid="geometry-sprinklers-node"]')).not.toContainText('Native')
  await expect(page.locator('[data-testid="geometry-sprinklers-node"] span[title]')).toHaveAttribute('title', /Native inputs; bounded startup tested/)
  await expect(page.locator('[data-testid="engineering-marker-heading"]')).toHaveAttribute('title', /RTI injector inputs exist/)
  await expect(page.locator('[data-testid="engineering-marker-controls"]')).not.toContainText('Native')
  await expect(page.getByRole('button', { name: /Monitor.*7/ })).toBeVisible()
  await expect(page.locator('[data-testid="draft-monitors-node"]')).toContainText('7')
  await page.screenshot({ path: '/tmp/ofw-fm-native-status-20260926.png', fullPage: true })
  expect(errors).toEqual([])
})
