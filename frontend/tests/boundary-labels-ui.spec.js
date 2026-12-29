import { expect, test } from '@playwright/test'

test('metadata-only labeling displays real Data Center mesh patches without an AI image', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: 'showcase_data_center_ventilation' }).first()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: /^Auto-label all/ }).first().click()
  await page.getByLabel('Labeling method').selectOption('metadata')
  const responsePromise = page.waitForResponse(response => response.url().includes('/vision/auto-label'))
  await page.getByRole('button', { name: /^(Label unresolved|Auto-label all)$/ }).click()
  const response = await responsePromise
  expect(response.ok()).toBe(true)
  const result = await response.json()
  expect(result.model).toBe('Metadata')
  expect(result.view_url).toBe('')
  expect(result.labels.some(label => label.patch === 'FluidDomain')).toBe(true)
  expect(result.labels.some(label => label.patch === 'supplyInlets')).toBe(false)
  await expect(page.getByTestId('boundary-label-summary')).toContainText('FluidDomain')
  await page.screenshot({ path: '/tmp/prepfoam-boundary-metadata.png' })
  expect(errors).toEqual([])
})

for (const switchCase of [false, true]) {
  test(`dispatcher labeling ${switchCase ? 'rejects changed Case' : 'preserves concurrent user edits and reports review'}`, async ({ page }) => {
    await page.goto('/')
    let requestBody
    await page.route('**/api/vision/auto-label', async route => {
      requestBody = route.request().postDataJSON()
      await page.evaluate(changed => {
        if (changed) window.labelingWorkflow.geometry.case_path = '/cases/new'
        else window.labelingWorkflow.labels[0].role = 'user edit during request'
      }, switchCase)
      await route.fulfill({ json: {
        labels: [{ patch: 'inlet', semantic_role: 'AI role', review_status: 'needs_review' }],
        view_url: '', warnings: ['Inlet direction needs review.'],
      } })
    })
    const state = await page.evaluate(async () => {
      const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
      window.labelingWorkflow = { geometry: { case_path: '/cases/original' }, labels: [{ patch: 'inlet', role: 'original user value' }] }
      const updates = []
      const messages = []
      const dispatcher = new AgentDispatcher({
        getWorkflow: () => window.labelingWorkflow,
        updateWorkflow: update => updates.push(update),
        setCurrentNode: () => {}, setAgentSection: () => {}, clientRefs: {},
        say: (speaker, message) => messages.push(message),
      })
      try {
        const result = await dispatcher.run([{ kind: 'auto_label_bcs', strategy: 'metadata' }])
        return { updates, messages, error: result.error || null }
      } catch (error) { return { updates, messages, error: String(error) } }
    })
    expect(requestBody.strategy).toBe('metadata')
    expect(requestBody.existing_labels[0].role).toBe('original user value')
    if (switchCase) {
      expect(state.updates).toEqual([])
      expect(state.error).toContain('Case changed')
    } else {
      expect(state.error).toBeNull()
      expect(state.updates[0].labels[0].role).toBe('user edit during request')
      expect(state.messages.join('\n')).toContain('need review; no field boundary conditions were changed')
    }
  })
}
