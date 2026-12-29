import { expect, test } from '@playwright/test'

const caseName = 'benchmark_fm_rack_2x6x3'

test('validated filmRegion is visible as a switchable Mesh overlay', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByText(new RegExp(`loaded · ${caseName}`))).toBeVisible({ timeout: 30_000 })

  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const viewer = page.locator('section[data-boundary-surface-actors]').last()
  await expect(viewer).toHaveAttribute('data-surface-film-actors', '1', { timeout: 120_000 })
  await expect(viewer).toHaveAttribute('data-surface-film-visible', 'true')

  const filmControl = page.getByText('Surface film · 6,610 cells')
  await expect(filmControl).toBeVisible()
  await filmControl.click()
  await expect(viewer).toHaveAttribute('data-surface-film-visible', 'false')
  await filmControl.click()
  await expect(viewer).toHaveAttribute('data-surface-film-visible', 'true')

  await page.screenshot({
    path: '../docs/evidence/surface-film/mesh-film-overlay.png',
    fullPage: true,
  })
})
