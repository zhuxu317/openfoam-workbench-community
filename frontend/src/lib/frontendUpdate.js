export function frontendBuildIdentity(source, href) {
  try {
    const page = new URL(href), url = new URL(source || '', page)
    return url.origin === page.origin && /\/assets\/index-[\w-]+\.js$/.test(url.pathname) ? url.pathname : ''
  } catch { return '' }
}

export function updatedFrontendUrl(href, { project = false, casePath = '' } = {}) {
  const url = new URL(href)
  if (project) {
    url.search = ''
    url.hash = ''
    if (casePath) url.searchParams.set('project_case', casePath)
  } else {
    const hash = new URLSearchParams(url.hash.slice(1))
    for (const key of ['nav', 'from', 'workbench-session']) hash.delete(key)
    url.hash = hash.toString()
  }
  return url.href
}

export function monitorFrontendBuild({ host = window, fetchIndex = (...args) => fetch(...args),
  readModule = html => new DOMParser().parseFromString(html, 'text/html').querySelector('script[type="module"][src]')?.getAttribute('src'),
  onChange, intervalMs = 300000 }) {
  const href = host.location.href
  const loaded = frontendBuildIdentity(host.document.querySelector('script[type="module"][src]')?.getAttribute('src'), href)
  if (!loaded) return { check: async () => 'unavailable', dispose: () => {} }
  let pending, stopped = false, controller
  function check() {
    if (pending) return pending
    if (stopped || host.document.visibilityState === 'hidden') return Promise.resolve('unavailable')
    pending = readBuild().finally(() => { pending = null })
    return pending
  }
  async function readBuild() {
    controller = new AbortController()
    try {
      const index = new URL(href)
      index.search = ''; index.hash = ''
      const response = await fetchIndex(index.href, { cache: 'no-store', credentials: 'same-origin', signal: controller.signal })
      if (!response.ok) return 'unavailable'
      const html = await response.text()
      if (html.length > 256000) return 'unavailable'
      const served = frontendBuildIdentity(readModule(html), href)
      if (stopped || !served) return 'unavailable'
      onChange(served === loaded ? '' : served)
      return served === loaded ? 'current' : 'updated'
    } catch {
      return 'unavailable'
    }
  }
  const onVisible = () => { void check() }
  host.addEventListener('focus', onVisible)
  host.document.addEventListener('visibilitychange', onVisible)
  const timer = host.setInterval(onVisible, intervalMs)
  void check()
  return { check, dispose() {
    stopped = true; controller?.abort(); host.clearInterval(timer)
    host.removeEventListener('focus', onVisible)
    host.document.removeEventListener('visibilitychange', onVisible)
  } }
}
