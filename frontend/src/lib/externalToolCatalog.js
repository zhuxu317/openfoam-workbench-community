// An unavailable registry or an HTML proxy fallback must never replace a valid list.
const product = tool => ['freecad', 'fluent'].includes(tool?.product) &&
  typeof tool.name === 'string' && !!tool.name.trim() && typeof tool.version === 'string'

export function validToolCatalog(data) {
  return typeof data?.revision === 'string' && /^[a-f0-9]{64}$/.test(data.revision) &&
    Array.isArray(data.detected) && data.detected.every(product) &&
    Array.isArray(data.profiles) && data.profiles.every(tool => product(tool) &&
      typeof tool.id === 'string' && /^tool_[a-f0-9]{16}$/.test(tool.id) &&
      typeof tool.host === 'string' && ['workbench', 'external'].includes(tool.location))
}
