const channelName = 'ofw:geometry-revisions:v1'
const messageType = 'geometry-adopted'
const revisionPattern = /^r\d{6}$/

export function publishGeometryRevision(host, casePath, revision) {
  if (!host.BroadcastChannel || !casePath || !revisionPattern.test(revision)) return
  const channel = new host.BroadcastChannel(channelName)
  channel.postMessage({ type: messageType, case_path: casePath, revision })
  channel.close()
}

export function createGeometrySynchronization({ host, scope, hasDrafts, loading, readCurrent, refresh, onPending, onFresh, onError }) {
  let disposed = false, running = null, again = false
  const sameCase = captured => {
    const now = scope()
    return !disposed && now.casePath === captured.casePath && now.generation === captured.generation
  }

  async function inspect() {
    const captured = scope()
    if (disposed || !captured.casePath || loading()) return
    try {
      const active = await readCurrent(captured.casePath)
      if (!sameCase(captured) || scope().revision !== captured.revision) return
      const revision = active.revision || ''
      if (revision === captured.revision) { onFresh({ casePath: captured.casePath, revision }); return }
      if (revision && !revisionPattern.test(revision)) throw new Error('Invalid active geometry revision')
      const pending = { casePath: captured.casePath, revision }
      const canApply = () => sameCase(captured) && scope().revision === captured.revision && !hasDrafts() && !loading()
      if (!canApply()) { onPending(pending); return }
      const result = await refresh(captured.casePath, canApply)
      if (!sameCase(captured)) return
      if (result) onFresh({ ...pending, revision: scope().revision })
      else onPending(pending)
    } catch (error) { if (sameCase(captured)) onError(error) }
  }

  async function check() {
    if (disposed) return
    if (running) { again = true; return running }
    running = inspect()
    try { await running }
    finally {
      running = null
      if (again && !disposed) { again = false; await check() }
    }
  }
  function visible() { if (host.document?.visibilityState !== 'hidden') void check() }
  const channel = host.BroadcastChannel ? new host.BroadcastChannel(channelName) : null
  if (channel) channel.onmessage = event => {
    const data = event.data
    if (data?.type === messageType && data.case_path === scope().casePath && revisionPattern.test(data.revision)) void check()
  }
  host.addEventListener('focus', visible)
  host.document?.addEventListener('visibilitychange', visible)
  return { check, dispose() {
    disposed = true; channel?.close()
    host.removeEventListener('focus', visible)
    host.document?.removeEventListener('visibilitychange', visible)
  } }
}
