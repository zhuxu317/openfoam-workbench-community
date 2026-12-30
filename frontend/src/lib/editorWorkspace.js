export function normalizeEditorAddress(address) {
  const value = address.trim()
  if (!value) return ''
  if (!/^https?:\/\/[^/]+(?:\/editor\/?)?\/?$/i.test(value) || /[\s\\?#@]/.test(value))
    throw new Error('Invalid editor address')
  const url = new URL(value)
  if (url.username || url.password || !['/', '/editor', '/editor/'].includes(url.pathname) || url.search || url.hash || url.port === '0' ||
      !(url.protocol === 'https:' || (url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname))))
    throw new Error('Editor origin must be a local connector or configured HTTPS endpoint')
  return url.origin + (url.pathname === '/' ? '' : '/editor/')
}

export async function resolveCaseEditor(client, casePath, readEditor = (path, config) =>
  client.get('/api/codex-bridge/editor', { ...config, params: { case_path: path } })) {
  const { data: editor } = await readEditor(casePath, { headers: { 'X-Workbench-UI': '1' }, timeout: 4000 })
  if (editor.case_path !== casePath) throw new Error('Editor responded for a different Case')
  if (editor.status !== 'service_reachable') return editor
  const gateway = editor.browser_origin ? null
    : await client.get('/_ofw/editor', { timeout: 1000 }).then(response => response.data, () => null)
  const address = normalizeEditorAddress(editor.browser_origin || (gateway?.status === 'configured' ? gateway.origin : ''))
  return address ? { ...editor, address } : { ...editor, status: 'route_missing' }
}

export async function probeEditorPage(address, browserOrigin = globalThis.location?.origin, fetchPage = globalThis.fetch) {
  const url = new URL(address)
  if (url.origin !== browserOrigin) return 'browser_check_required'
  const response = await fetchPage(url, { signal: AbortSignal.timeout(3500), cache: 'no-store' })
  if ([401, 403].includes(response.status) || /\/login\/?$/.test(new URL(response.url || url).pathname))
    return 'login_required'
  if (!response.ok) return 'service_unavailable'
  const page = await response.text()
  return /vscode-workbench|workbench\.web\.main/i.test(page) ? 'entry_reachable' : 'service_unavailable'
}

export async function prepareLocalEditor(editor, browser = globalThis) {
  if (!editor.local_sign_in || browser.location?.hostname !== '127.0.0.1' ||
      browser.location.protocol !== 'http:' || !/^http:\/\/127\.0\.0\.1:\d+$/.test(editor.address)) return
  const port = new URL(editor.address).port
  try {
    await browser.fetch('/editor-' + port + '/ofw-login', {
      method: 'POST', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: { 'X-Workbench-UI': '1' }, signal: AbortSignal.timeout(4500),
    })
  } catch {
    // The editor's ordinary sign-in page is still usable when local verification fails.
  }
}

export function editorWorkspaceUrl(origin, casePath, sourcePath = '') {
  const url = new URL(normalizeEditorAddress(origin))
  url.searchParams.set('folder', casePath)
  if (sourcePath) {
    const segments = sourcePath.split('/')
    if (!casePath.startsWith('/') || segments.some(part => !part || part === '.' || part === '..' || /[\\\u0000-\u001f]/.test(part)))
      throw new Error('Editor file must be relative to the selected Case')
    const path = [...casePath.replace(/\/$/, '').split('/'), ...segments].map(encodeURIComponent).join('/')
    const file = `vscode-remote://${url.host}${path}`
    url.searchParams.set('payload', JSON.stringify([['openFile', file]]))
  }
  return url.toString()
}
