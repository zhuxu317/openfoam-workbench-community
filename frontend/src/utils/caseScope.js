export function canonicalCasePath(value) {
  const raw = String(value || '').trim().replaceAll('\\', '/')
  if (!raw) return ''
  const absolute = raw.startsWith('/')
  const drive = /^[A-Za-z]:\//.test(raw) ? raw.slice(0, 2) : ''
  const body = drive ? raw.slice(2) : raw
  const parts = []
  for (const part of body.split('/')) {
    if (!part || part === '.') continue
    if (part === '..') {
      if (parts.length && parts.at(-1) !== '..') parts.pop()
      else if (!absolute && !drive) parts.push(part)
      continue
    }
    parts.push(part)
  }
  const prefix = drive ? `${drive}/` : absolute ? '/' : ''
  return `${prefix}${parts.join('/')}` || (absolute ? '/' : drive ? `${drive}/` : '')
}

export function workflowMeshAvailable(workflow) {
  return Boolean(
    canonicalCasePath(workflow?.geometry?.mesh_path)
    || workflow?.caseStatus?.has_mesh === true,
  )
}

export function workflowMeshPending(workflow) {
  return workflow?.geometry?.params?.mesh_pending === true
    && !workflowMeshAvailable(workflow)
}

export function createCaseRequestGate() {
  let generation = 0
  let caseKey = ''

  return {
    begin(path = '') {
      generation += 1
      caseKey = canonicalCasePath(path)
      return { generation, caseKey }
    },
    capture(path = caseKey) {
      return { generation, caseKey: canonicalCasePath(path) }
    },
    accepts(token, path = token?.caseKey) {
      return Boolean(token)
        && token.generation === generation
        && canonicalCasePath(path) === caseKey
        && token.caseKey === caseKey
    },
    adopt(path, token) {
      if (!token || token.generation !== generation) return false
      caseKey = canonicalCasePath(path)
      token.caseKey = caseKey
      return true
    },
    get generation() { return generation },
    get caseKey() { return caseKey },
  }
}
