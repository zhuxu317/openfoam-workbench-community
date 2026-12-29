import { expect, test } from '@playwright/test'

const caseName = 'benchmark_mccaffrey_21p7kw'

test('Show Case exposes the active OpenFOAM path and bounded directory tree', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByText(new RegExp(`loaded · ${caseName}`))).toBeVisible({ timeout: 30_000 })

  await page.getByRole('button', { name: 'show case', exact: true }).click()
  await expect(page.getByText(`OpenFOAM Case · ${caseName}`)).toBeVisible()
  await expect(page.getByText(new RegExp(`${caseName}$`)).first()).toBeVisible()
  await expect(page.getByText('constant', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('system', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('controlDict', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'open folder', exact: true }).last()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/case-overview/show-case-tree.png', fullPage: true })
  await page.getByRole('button', { name: '×', exact: true }).last().click()
  await expect(page.getByText(`OpenFOAM Case · ${caseName}`)).toHaveCount(0)
})
