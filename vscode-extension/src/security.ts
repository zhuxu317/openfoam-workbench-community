import path from 'node:path'


export function apiPathAndQuery(rawUrl: string): { pathname: string; search: string } {
  const parsed = new URL(rawUrl, 'http://prepfoam.invalid')
  if (parsed.origin !== 'http://prepfoam.invalid') {
    throw new Error('Webview API requests must use relative /api URLs')
  }
  const decoded = decodeURIComponent(parsed.pathname)
  if (!decoded.startsWith('/api/') && decoded !== '/api') {
    throw new Error('Webview request is outside the prepFOAM API namespace')
  }
  if (decoded.split('/').includes('..')) {
    throw new Error('Webview API path traversal is not allowed')
  }
  return {
    pathname: decoded.slice(4) || '/',
    search: parsed.search,
  }
}


export function isPathWithin(root: string, candidate: string): boolean {
  const relative = path.relative(path.resolve(root), path.resolve(candidate))
  return relative === '' || (!relative.startsWith(`..${path.sep}`) && relative !== '..' && !path.isAbsolute(relative))
}


export function withCasePath(body: unknown, casePath: string): unknown {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return body
  const record = body as Record<string, unknown>
  if (!record.case_path && record.case_name) return { ...record, case_path: casePath }
  return body
}


export function assertSelectedCasePath(value: unknown, selectedCase: string): void {
  if (value == null || value === '') return
  if (typeof value !== 'string' || path.resolve(value) !== path.resolve(selectedCase)) {
    throw new Error('Webview request attempted to address a case outside the selected workspace case')
  }
}


export function assertSelectedCaseName(value: unknown, selectedCase: string): void {
  if (value == null || value === '') return
  if (typeof value !== 'string' || value !== path.basename(selectedCase)) {
    throw new Error('Webview request attempted to address a case other than the selected workspace case')
  }
}
