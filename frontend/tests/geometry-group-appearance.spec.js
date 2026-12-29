import { expect, test } from '@playwright/test'

async function loadDataCenter(page) {
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ hasText: 'showcase_data_center_ventilation' }).first().getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
}

test('Data Center group colors and face/group hiding stay synchronized without case edits', async ({ page }) => {
  const errors = []
  const edits = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(freecad|geometry|openscad)\//.test(request.url())) edits.push(request.url())
  })
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ hasText: 'showcase_data_center_ventilation' }).first().getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await page.getByRole('button', { name: 'Expand body Fluid domain' }).click()
  const faces = page.getByTestId('geometry-face-node')
  await expect(faces).toHaveCount(86)
  const groups = page.getByTestId('geometry-group')
  await expect(groups).toHaveCount(6)
  await expect(page.getByText('Display groups', { exact: true })).toHaveCount(0)
  await expect(page.getByText('CFD patch groups', { exact: true })).toHaveCount(0)
  const colors = await groups.getByTestId('group-color').evaluateAll(elements => elements.map(element => element.style.backgroundColor))
  expect(new Set(colors).size).toBe(6)
  await expect(groups.filter({ hasText: 'Supply inlet candidates' })).toContainText('inlet')

  await page.getByRole('button', { name: /Geometry selection mode:/ }).click()
  await page.getByRole('button', { name: /Select Face Select the stable/ }).click()
  const canvas = page.locator('canvas:visible').last()
  const menu = page.getByTestId('geometry-selection-context-menu')
  const bounds = await canvas.boundingBox()
  let hit = false
  let hitPoint
  for (const [x, y] of [[0.5, 0.5], [0.4, 0.6], [0.6, 0.5], [0.4, 0.4]]) {
    hitPoint = [bounds.x + bounds.width * x, bounds.y + bounds.height * y]
    await page.mouse.click(...hitPoint, { button: 'right' })
    if (await menu.getByRole('button', { name: /^Hide Group/ }).count()) { hit = true; break }
    await page.keyboard.press('Escape')
  }
  expect(hit).toBe(true)
  await menu.getByRole('button', { name: 'Create Face Group...' }).click()
  await expect(page.getByRole('dialog', { name: 'Geometry group' }).locator('input[type=checkbox]:checked')).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Geometry group' })).toHaveCount(0)
  await page.mouse.click(...hitPoint, { button: 'right' })
  const groupButton = menu.getByRole('button', { name: /^Hide Group/ }).first()
  const groupName = (await groupButton.innerText()).split(' · ')[1]
  const group = groups.filter({ hasText: groupName }).first()
  const groupCount = Number((await group.locator('[title$="face members"]').getAttribute('title')).split(' ')[0])
  await groupButton.click()
  await expect(menu).toHaveCount(0)
  await expect(group.getByTitle(`Show ${groupName}`, { exact: true })).toBeVisible()
  await expect(faces.getByRole('button', { name: /^Show face / })).toHaveCount(groupCount)
  await expect(faces.getByRole('button', { name: /^Hide face / })).toHaveCount(86 - groupCount)
  await group.getByTitle(`Show ${groupName}`, { exact: true }).click()
  await expect(faces.getByRole('button', { name: /^Hide face / })).toHaveCount(86)

  // Single-face masking is independent of a subsequent group mask.
  const member = faces.filter({ has: page.locator('[title="CFD patch: roomWalls"]') }).first()
  await member.getByRole('button', { name: /^Hide face / }).click()
  const room = groups.filter({ hasText: 'Room envelope' })
  await room.getByTitle('Hide Room envelope', { exact: true }).click()
  await room.getByTitle('Show Room envelope', { exact: true }).click()
  await expect(member.getByRole('button', { name: /^Show face / })).toBeVisible()
  await page.getByRole('button', { name: 'Open enclosure', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect.poll(() => canvas.evaluate(element => {
    const copy = document.createElement('canvas')
    copy.width = element.width; copy.height = element.height
    const context = copy.getContext('2d')
    context.drawImage(element, 0, 0)
    const pixels = context.getImageData(0, 0, copy.width, copy.height).data
    let colored = 0
    for (let i = 0; i < pixels.length; i += 4) if (Math.max(...pixels.slice(i, i + 3)) - Math.min(...pixels.slice(i, i + 3)) > 35) colored++
    return colored
  })).toBeGreaterThan(500)
  await page.screenshot({ path: '/tmp/prepfoam-group-colors-desktop.png' })
  await page.setViewportSize({ width: 1280, height: 800 })
  await expect(canvas).toBeVisible()
  await page.screenshot({ path: '/tmp/prepfoam-group-colors-compact.png' })
  await page.getByTestId('simulation-tree-splitter').dblclick()
  await page.setViewportSize({ width: 430, height: 860 })
  await expect(canvas).toBeVisible()
  await page.getByRole('button', { name: 'Hide Patches panel', exact: true }).click()
  await expect.poll(() => canvas.evaluate(element => element.toDataURL().length)).toBeGreaterThan(1000)
  await page.screenshot({ path: '/tmp/prepfoam-group-colors-mobile.png' })
  expect(edits).toEqual([])
  expect(errors).toEqual([])
})

test('typed named selections support Tree creation, editing, reload and deletion without CAD mutations', async ({ page }) => {
  let saved = []
  const edits = []
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(freecad|geometry|openscad)\//.test(request.url())) edits.push(request.url())
  })
  // Browser persistence contract is replayed; actual checkpoint/load is tested
  // against a temporary filesystem by the backend suite, never this user Case.
  await page.route('**/api/case/checkpoint', async route => {
    saved = route.request().postDataJSON().workflow.geometryGroups || []
    await route.fulfill({ json: {} })
  })
  await page.route('**/api/case/load', async route => {
    const response = await route.fetch()
    const data = await response.json()
    data.workflow_patch.geometryGroups = saved
    await route.fulfill({ response, json: data })
  })
  await page.goto('/')
  await loadDataCenter(page)
  const body = page.getByTestId('geometry-body-node').first()
  await body.getByRole('button', { name: 'Fluid domain', exact: true }).click({ button: 'right' })
  await page.getByTestId('geometry-tree-boundary-menu').getByRole('button', { name: 'Create Body Group...' }).click()
  const dialog = page.getByRole('dialog', { name: 'Geometry group' })
  await expect(dialog.getByLabel('Group entity kind')).toHaveValue('body')
  await expect(dialog.locator('input[type=checkbox]:checked')).toHaveCount(1)
  await dialog.getByLabel('Group name').fill('Room assembly')
  await dialog.locator('input[type=checkbox]').nth(1).check()
  await dialog.getByRole('button', { name: 'Save group' }).click()
  await expect.poll(() => saved.length).toBe(1)
  const bodyId = saved[0].group_id
  await page.getByRole('button', { name: 'Body groups', exact: true }).click()
  let row = page.getByTestId('geometry-group').filter({ hasText: 'Room assembly' })
  await expect(row.locator('[title="2 body members"]')).toBeVisible()
  await row.getByTitle('Hide Room assembly', { exact: true }).click()
  await expect(page.getByTestId('geometry-body-node').getByRole('button', { name: /^Show body / })).toHaveCount(2)
  await row.getByTitle('Show Room assembly', { exact: true }).click()
  await row.getByRole('button', { name: 'Expand group Room assembly' }).click()
  await row.getByTitle('Edit group Room assembly', { exact: true }).click()
  await dialog.getByLabel('Group name').fill('Assembly view')
  await dialog.getByRole('button', { name: 'Save group' }).click()
  await expect.poll(() => saved[0]?.name).toBe('Assembly view')
  expect(saved[0].group_id).toBe(bodyId)
  await page.getByRole('button', { name: 'Expand body Fluid domain' }).click()
  const face = page.getByTestId('geometry-face-node').first()
  await face.getByRole('button').first().click({ button: 'right' })
  await page.getByTestId('geometry-tree-boundary-menu').getByRole('button', { name: 'Create Face Group...' }).click()
  await expect(dialog.getByLabel('Group entity kind')).toHaveValue('face')
  await expect(dialog.locator('input[type=checkbox]:checked')).toHaveCount(1)
  await dialog.getByLabel('Group name').fill('Wall inspection')
  await dialog.locator('input[type=checkbox]').nth(1).check()
  await dialog.getByRole('button', { name: 'Save group' }).click()
  await expect.poll(() => saved.length).toBe(2)
  expect(saved.find(group => group.entity_kind === 'face').member_ids).toHaveLength(2)
  const before = structuredClone(saved)
  await page.reload()
  await loadDataCenter(page)
  row = page.getByTestId('geometry-group').filter({ hasText: 'Wall inspection' })
  await expect(row).toBeVisible()
  await expect(row).toContainText('Unassigned')
  await row.getByRole('button', { name: 'Expand group Wall inspection' }).click()
  await row.getByTitle('Edit group Wall inspection', { exact: true }).click()
  await expect(dialog.locator('input[type=checkbox]:checked')).toHaveCount(2)
  await dialog.getByLabel('Group name').fill('Assembly view')
  await dialog.getByRole('button', { name: 'Save group' }).click()
  await expect(dialog.getByRole('alert')).toContainText('already uses')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expect(saved).toEqual(before)
  page.once('dialog', prompt => prompt.accept())
  await row.getByTitle('Delete group Wall inspection', { exact: true }).click()
  await expect(row).toHaveCount(0)
  await expect.poll(() => saved.length).toBe(1)
  expect(saved[0].group_id).toBe(bodyId)
  expect(edits).toEqual([])
  expect(errors).toEqual([])
})
