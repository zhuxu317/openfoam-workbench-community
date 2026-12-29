import { expect, test } from '@playwright/test'

const enabled = process.env.PREPFOAM_LIVE_LAUNCH_GALLERY === '1'
test.skip(!enabled, 'Opt in against the isolated development gallery.')

const titles = [
  'Lid-driven cavity',
  'Function inlet · time-ramped parabolic channel',
  'Cylinder crossflow',
  'Backward-facing step',
  'Differentially heated cavity',
  'Pool fire 2D practice',
  'FM Fire · Ren2017 rack fire (2×6×3)',
]

test('seven launch lessons have factual covers and independent-copy details', async ({ page }) => {
  test.setTimeout(120_000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const { user_entries: entries } = await (await page.request.get('/api/case/gallery')).json()
  await page.goto('/')
  await expect(page.getByTestId('example-case-card')).toHaveCount(7)
  await expect(page.getByRole('button', { name: /pool_fire_roof_practice_dev/ })).toHaveCount(0)
  for (const title of titles) {
    const card = page.getByTestId('example-case-card')
      .filter({ has: page.getByRole('button', { name: title, exact: true }) })
    const image = card.getByRole('img', { name: title })
    await expect.poll(() => image.evaluate(element => element.complete && element.naturalWidth > 0)).toBe(true)
  }
  await page.getByRole('heading', { name: 'Example Cases', exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: '/tmp/ofw-launch-gallery-top-20260930.png' })
  await page.getByRole('button', { name: titles.at(-1), exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: '/tmp/ofw-launch-gallery-bottom-20260930.png' })
  for (const title of titles) {
    const entry = entries.find(item => item.name === title)
    expect(entry, title).toBeTruthy()
    for (const field of ['learning_goal', 'ai_prompt', 'geometry_source', 'mesh_method', 'validation_scope']) {
      expect(entry[field], `${title}: ${field}`).toBeTruthy()
    }
    await page.getByRole('button', { name: title, exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Create Example Case copy' })
    await expect(dialog).toContainText('Learning goal')
    await expect(dialog).toContainText('Try with AI')
    await expect(dialog).toContainText('Geometry source')
    await expect(dialog).toContainText('Mesh method')
    await expect(dialog).toContainText('Validation scope')
    await expect(dialog).toContainText('without inherited runtime validation')
    for (const field of ['learning_goal', 'ai_prompt', 'geometry_source', 'mesh_method', 'validation_scope']) {
      await expect(dialog, `${title}: ${field}`).toContainText(entry[field])
    }
    if (title === 'Lid-driven cavity') {
      await expect(dialog).toContainText('Native blockMesh dictionary')
      await page.screenshot({ path: '/tmp/ofw-launch-gallery-detail-20260930.png', fullPage: true })
    }
    await dialog.getByRole('button', { name: 'Cancel' }).click()
  }
  await page.reload()
  await expect(page.getByTestId('example-case-card')).toHaveCount(7)
  expect(errors).toEqual([])
})

test('lid lesson creates a separate Case from its gallery card', async ({ page }) => {
  const title = 'Lid-driven cavity'
  const { user_entries: entries } = await (await page.request.get('/api/case/gallery')).json()
  const source = entries.find(entry => entry.name === title)
  expect(source).toBeTruthy()
  const sourceUrl = `/api/codex-bridge/binding?case_path=${encodeURIComponent(source.case_path)}`
  const before = await (await page.request.get(sourceUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  await page.goto('/')
  await page.getByRole('button', { name: title, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Example Case copy' })
  const name = 'launchqa_browser_cavity_20260930'
  await dialog.getByTestId('example-case-copy-name').fill(name)
  await dialog.getByTestId('example-case-copy-submit').click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(name, { timeout: 45_000 })
  const after = await (await page.request.get(sourceUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(after.revision).toBe(before.revision)
  const copied = await (await page.request.get(`/api/codex-bridge/binding?case_path=${encodeURIComponent(source.case_path.replace(/[^/]+$/, name))}`,
    { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(copied.case_id).not.toBe(before.case_id)
  expect(copied.has_results).toBeFalsy()
})

test('all seven cards create independent Cases through the browser', async ({ browser, request }) => {
  test.skip(process.env.PREPFOAM_LIVE_ALL_LAUNCH_COPIES !== '1', 'Creates seven isolated QA Cases.')
  test.setTimeout(420_000)
  const { user_entries: entries } = await (await request.get('/api/case/gallery')).json()
  const copies = []
  for (const [index, title] of titles.entries()) {
    const source = entries.find(entry => entry.name === title)
    expect(source, title).toBeTruthy()
    const sourceUrl = `/api/codex-bridge/binding?case_path=${encodeURIComponent(source.case_path)}`
    const headers = { 'X-Workbench-UI': '1' }
    const before = await (await request.get(sourceUrl, { headers })).json()
    const name = `launchui_${index + 1}_20260930_final`
    const context = await browser.newContext({ baseURL: process.env.PREPFOAM_UI_URL || 'http://127.0.0.1:5173' })
    try {
      const page = await context.newPage()
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      await page.goto('/')
      await page.getByRole('button', { name: title, exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Create Example Case copy' })
      await expect(dialog).toContainText('Learning goal')
      await expect(dialog).toContainText('Try with AI')
      await expect(dialog).toContainText('Geometry source')
      await expect(dialog).toContainText('Mesh method')
      await expect(dialog).toContainText('Validation scope')
      await dialog.getByTestId('example-case-copy-name').fill(name)
      await dialog.getByTestId('example-case-copy-submit').click()
      await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(name, { timeout: 90_000 })
      expect(errors, title).toEqual([])
    } finally {
      await context.close()
    }
    const after = await (await request.get(sourceUrl, { headers })).json()
    expect(after.revision, title).toBe(before.revision)
    const copyPath = source.case_path.replace(/[^/]+$/, name)
    const copied = await (await request.get(`/api/codex-bridge/binding?case_path=${encodeURIComponent(copyPath)}`, { headers })).json()
    expect(copied.case_id, title).not.toBe(before.case_id)
    expect(copied.has_results, title).toBeFalsy()
    copies.push({ title, name, case_id: copied.case_id })
  }
  console.log(JSON.stringify({ ui_created_copies: copies }))
})
