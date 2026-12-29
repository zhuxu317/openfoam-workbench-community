export function caseGuideUrl(casePath, origin = window.location.origin) {
  if (!casePath) return ''
  const url = new URL('/api/case/guide', origin)
  url.searchParams.set('case_path', casePath)
  return url.toString()
}

export function planUrl(casePath) {
  return casePath ? '/?flow_plan=' + encodeURIComponent(casePath) : ''
}
