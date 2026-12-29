import { expect, test } from '@playwright/test'


test('Results selects a manifest run and plays its generated Simulation Result video', async ({ page }) => {
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: 'benchmark_mccaffrey_21p7kw' }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'results', exact: true }).click()

  const source = page.getByTitle('Choose the active workspace case or an immutable Benchmark run')
  await expect(source).toBeVisible({ timeout: 30_000 })
  await source.selectOption('benchmark')
  await expect(page.getByText(/G5 · t=30 s/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('button', { name: 'videos (2)' })).toBeVisible()
  await page.getByRole('button', { name: 'videos (2)' }).click()
  const video = page.locator('video')
  await expect(video).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText(/1920×1080 · H.264/)).toBeVisible()
  await expect(page.getByRole('link', { name: 'download MP4' })).toBeVisible()
  await page.screenshot({
    path: '../docs/evidence/benchmark/results-run-selector-video.png',
    fullPage: true,
  })
  expect(runtimeErrors).toEqual([])
})
