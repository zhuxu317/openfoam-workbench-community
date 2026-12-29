export const serverDirectoryKey = 'openfoam-workbench:browser-servers:v1'
export const serverScopes = ['local', 'lan', 'public']

export function browserServer(value) {
  const name = value.name?.trim()
  if (!name || name.length > 80 || !serverScopes.includes(value.scope)) throw new Error('profile')
  let address
  try { address = new URL(value.url.trim()) } catch { throw new Error('address') }
  const loopback = ['127.0.0.1', 'localhost', '[::1]'].includes(address.hostname)
  const usable = address.protocol === 'https:' || (address.protocol === 'http:' && loopback)
  if (!usable || address.username || address.password || address.search || address.hash || address.pathname !== '/'
      || (value.scope === 'public' && loopback) || (value.scope === 'local' && !loopback))
    throw new Error('address')
  return { name, scope: value.scope, url: address.origin }
}

export function parseBrowserServers(json) {
  try {
    const rows = JSON.parse(json || '[]')
    if (!Array.isArray(rows)) return []
    return rows.flatMap(row => {
      try { return [browserServer(row)] } catch { return [] }
    })
  } catch { return [] }
}

export function readBrowserServers(storage) {
  try { return parseBrowserServers(storage.getItem(serverDirectoryKey)) }
  catch { return [] }
}

export function mergeBrowserServers(configured, saved) {
  return [...new Map([...configured, ...saved].map(server => [server.url, server])).values()]
}

export function updateBrowserServer(rows, value, previousUrl = '') {
  const row = browserServer(value)
  const index = rows.findIndex(item => item.url === previousUrl)
  if (rows.some((item, i) => item.url === row.url && index !== i)) throw new Error('duplicate')
  return index < 0 ? [...rows, row] : rows.map((item, i) => i === index ? row : item)
}
