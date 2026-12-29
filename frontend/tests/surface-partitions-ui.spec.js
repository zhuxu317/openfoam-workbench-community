import { test, expect } from '@playwright/test'

test('stale partition drafts do not reopen authoring in Geometry', async ({ page }) => {
  const caseName = process.env.PREPFOAM_PARTITION_CASE
  test.skip(!caseName, 'Select an existing local geometry Case; this test does not write it')
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  // Mutate only the response in this browser; the Case on disk is untouched.
  await page.route('**/api/case/load', async route => {
    const response = await route.fetch()
    const body = await response.json()
    body.workflow_patch.geometry.params.surface_partition_preview = {
      preview_id: 'retired-draft', body_name: 'DrivAerBody', selection_url: '/must-not-fetch.stl',
    }
    await route.fulfill({ response, json: body })
  })
  const retiredRequests = []
  page.on('request', request => {
    if (request.url().includes('/surface-partitions/') || request.url().includes('/must-not-fetch.stl')) retiredRequests.push(request.url())
  })
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ hasText: caseName }).first().getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  const canvas = page.locator('canvas:visible').last()
  await expect.poll(() => canvas.evaluate(el => el.toDataURL().length)).toBeGreaterThan(1000)
  const bounds = await canvas.boundingBox()
  await canvas.click({ button: 'right', position: { x: bounds.width * 0.55, y: bounds.height * 0.65 } })
  await expect(page.getByRole('button', { name: 'Show All', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /Partition surface/ })).toHaveCount(0)
  await expect(page.getByTestId('surface-partition-panel')).toHaveCount(0)
  await page.screenshot({ path: '/tmp/prepfoam-external-cad-boundary.png' })
  expect(retiredRequests).toEqual([])
  expect(errors).toEqual([])
})

test('cached Copilot partition actions fail without calling removed endpoints', async ({ page }) => {
  await page.goto('/')
  const requests = []
  await page.route('**/api/surface-partitions/**', route => { requests.push(route.request().url()); return route.abort() })
  const results = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const workflow = { geometry: { case_path: '/cases/isolated', params: {} } }
    let changed = false
    const agent = new AgentDispatcher({ getWorkflow: () => workflow, updateWorkflow: () => { changed = true },
      setCurrentNode: () => {}, setAgentSection: () => {}, say: () => {}, clientRefs: {} })
    const preview = await agent.run([{ kind: 'surface.partition_preview', body_name: 'Body', patch_name: 'roof' }])
    const apply = await agent.run([{ kind: 'surface.partition_apply', preview_id: 'old' }])
    return { preview, apply, changed }
  })
  expect(results.preview.completed).toBe(0)
  expect(results.apply.completed).toBe(0)
  expect(results.preview.error).toBeTruthy()
  expect(results.apply.error).toBeTruthy()
  expect(results.changed).toBe(false)
  expect(requests).toEqual([])
})

test('saved region exports retain their existing snappy job path', async ({ page }) => {
  await page.goto('/')
  let payload
  let oldGenerator = false
  await page.route('**/api/geometry/generate', route => { oldGenerator = true; return route.fulfill({ json: {} }) })
  await page.route('**/api/openscad/mesh/start', route => {
    payload = route.request().postDataJSON()
    return route.fulfill({ json: { job_id: 'partition-test' } })
  })
  await page.route('**/api/openscad/mesh/status/partition-test', route => route.fulfill({ json: {
    status: 'done', result: { case_path: '/cases/partitioned', patches: ['roof', 'Body_remaining'], params: { mesh_pending: false } },
  } }))
  const result = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const workflow = { geometry: { case_path: '/cases/partitioned', params: {
      source: 'hybrid_imported_cad_openscad', surface_partition_revision: 'confirmed', cell_size: 0.6, nproc: 1,
    } } }
    const agent = new AgentDispatcher({ getWorkflow: () => workflow, updateWorkflow: patch => Object.assign(workflow, patch),
      setCurrentNode: () => {}, setAgentSection: () => {}, say: () => {}, clientRefs: {} })
    return { run: await agent.run([{ kind: 'generate_geometry' }]), workflow }
  })
  expect(result.run.completed).toBe(1)
  expect(payload.case_path).toBe('/cases/partitioned')
  expect(payload.mesh_backend).toBe('snappy')
  expect(oldGenerator).toBe(false)
  expect(result.workflow.geometry.patches).toContain('roof')
})
