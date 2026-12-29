import { ref } from 'vue'

const headers = { 'X-Workbench-UI': '1' }
const validName = name => /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(name || '')

function reason(detail) {
  if (typeof detail === 'string') return detail.trim()
  if (Array.isArray(detail)) return detail.map(issue => issue?.msg).filter(Boolean).join(' · ')
  return [detail?.message, detail?.code].find(value => typeof value === 'string' && value.trim()) || ''
}

export function formatCaseRequestError(error) {
  const response = error?.response
  if (!response?.status) return error?.message || String(error)
  const data = response.data
  const content = typeof data === 'string' && data.includes('<') ? null : data
  const message = error?.message === `Request failed with status code ${response.status}` ? '' : error?.message
  const explanation = reason(content?.detail) || reason(content)
    || response.statusText || message || 'The server did not provide a reason.'
  return `HTTP ${response.status} · ${explanation}`
}

// Both the Case picker and Template library use the same frozen, durable request
// protocol. Losing a response or failing to open the resulting Case never
// authorizes a second creation with a new request ID.
export function useCaseCreation({ api, storage = globalThis.sessionStorage, key,
  onCreated, requestId = () => crypto.randomUUID().replaceAll('-', '') }) {
  function read() {
    try {
      const value = JSON.parse(storage?.getItem(key) || 'null')
      return value && validName(value.name) && /^[A-Za-z0-9_-]{1,80}$/.test(value.request_id)
        ? { ...value, preset: value.preset || 'blank' } : null
    } catch { return null }
  }
  const pending = ref(read()), busy = ref(false), error = ref('')
  function remember(value) {
    pending.value = value
    try {
      if (value) storage?.setItem(key, JSON.stringify(value))
      else storage?.removeItem(key)
    } catch { /* In-memory identity still protects this page. */ }
  }
  async function receive(data, context) {
    if (data.status === 'applied' && data.path) {
      const opened = await onCreated(data, context)
      if (opened === false) {
        error.value = `Created ${data.name || pending.value.name}. Open it from Load Case; the current Case was retained.`
        return false
      }
      remember(null)
      error.value = ''
      return true
    }
    if (data.status === 'failed') {
      remember(null)
      error.value = `Creation failed: ${reason(data.error) || 'The server did not provide a reason.'}`
    } else {
      const explanation = reason(data.error)
      error.value = `Creation status: ${data.status || 'unknown'}.${explanation ? ' ' + explanation : ''} Check the result or retry the same request.`
    }
    return false
  }
  async function check(context) {
    if (!pending.value || busy.value) return false
    busy.value = true
    error.value = ''
    try {
      const { data } = await api.get(`/api/codex-bridge/requests/${pending.value.request_id}`, { headers })
      return await receive(data, context)
    } catch (e) {
      error.value = `Creation result unavailable. Keep this request ID and check again: ${formatCaseRequestError(e)}`
      return false
    } finally { busy.value = false }
  }
  async function create(input, context) {
    if (busy.value) return false
    if (!validName(input.name)) {
      error.value = 'Use 1-64 letters, digits, underscores or hyphens for the Case name.'
      return false
    }
    if (pending.value && Object.keys(input).some(field => input[field] !== pending.value[field])) {
      error.value = 'Check the earlier creation result before changing the name or template.'
      return false
    }
    const request = JSON.parse(JSON.stringify(pending.value || { ...input, request_id: requestId() }))
    remember(request)
    busy.value = true
    error.value = ''
    let applied = false
    try {
      const { data } = await api.post('/api/codex-bridge/cases', request, { headers })
      applied = data.status === 'applied'
      return await receive(data, context)
    } catch (e) {
      error.value = formatCaseRequestError(e)
      // A definite validation rejection has no creation to recover. Conflicts and
      // transport failures retain identity until the user checks/retries it.
      const status = e.response?.status
      if (!applied && ((status >= 400 && status < 500 && ![408, 409, 429].includes(status))
          || (status === 409 && e.response?.data?.detail?.code === 'case_exists'))) remember(null)
      return false
    } finally { busy.value = false }
  }
  return { pending, busy, error, create, check }
}
