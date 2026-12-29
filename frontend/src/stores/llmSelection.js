import { reactive } from 'vue'

const STORAGE_KEY = 'visioncfd:llm-selection:v2'

export const llmSelection = reactive({
  provider: 'codex',
  model: '',
  reasoning: 'xhigh',
  fast: true,
})

export function loadLlmSelection() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (saved && typeof saved === 'object' && saved.provider === 'codex') Object.assign(llmSelection, saved)
    llmSelection.provider = 'codex'
  } catch {}
}

export function saveLlmSelection() {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(llmSelection)) } catch {}
}

export function selectProviderDefaults(provider, force = false) {
  if (!provider) return
  if (force || !llmSelection.model) {
    llmSelection.model = provider.default_model || provider.models?.[0]?.id || ''
  }
  const model = provider.models?.find(entry => entry.id === llmSelection.model)
  const efforts = model?.reasoning_efforts || []
  if (force || (model && !efforts.includes(llmSelection.reasoning))) {
    llmSelection.reasoning = model?.default_reasoning_effort
      || provider.default_reasoning_effort
      || efforts[0]
      || ''
  }
  if (force) {
    llmSelection.fast = Boolean(model?.supports_fast && provider.default_fast !== false)
  } else if (model && !model.supports_fast) {
    llmSelection.fast = false
  }
  saveLlmSelection()
}

export function llmHeaders() {
  const headers = {}
  if (llmSelection.provider) headers['X-LLM-Provider'] = llmSelection.provider
  if (llmSelection.model) headers['X-LLM-Model'] = llmSelection.model
  if (llmSelection.reasoning) headers['X-LLM-Reasoning'] = llmSelection.reasoning
  if (llmSelection.fast) headers['X-LLM-Fast'] = 'true'
  return headers
}
