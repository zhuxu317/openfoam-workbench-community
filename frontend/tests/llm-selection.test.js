import assert from 'node:assert/strict'
import test from 'node:test'


function storageMock() {
  const values = new Map()
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  }
}


test('new prepFOAM sessions default to xhigh reasoning and fast tier', async () => {
  globalThis.localStorage = storageMock()
  const selection = await import(`../src/stores/llmSelection.js?fresh=${Date.now()}`)

  assert.equal(selection.llmSelection.reasoning, 'xhigh')
  assert.equal(selection.llmSelection.fast, true)

  selection.selectProviderDefaults({
    default_model: 'gpt-5.6-sol',
    default_reasoning_effort: 'xhigh',
    default_fast: true,
    models: [{
      id: 'gpt-5.6-sol',
      reasoning_efforts: ['low', 'medium', 'high', 'xhigh'],
      supports_fast: true,
    }],
  })

  assert.equal(selection.llmSelection.model, 'gpt-5.6-sol')
  assert.equal(selection.llmSelection.reasoning, 'xhigh')
  assert.equal(selection.llmSelection.fast, true)
})


test('saved v2 choices remain user-controlled after the one-time default migration', async () => {
  globalThis.localStorage = storageMock()
  localStorage.setItem('visioncfd:llm-selection:v2', JSON.stringify({
    provider: 'codex', model: 'gpt-5.6-sol', reasoning: 'medium', fast: false,
  }))
  const selection = await import(`../src/stores/llmSelection.js?saved=${Date.now()}`)

  selection.loadLlmSelection()

  assert.equal(selection.llmSelection.reasoning, 'medium')
  assert.equal(selection.llmSelection.fast, false)
})
