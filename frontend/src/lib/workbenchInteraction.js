export const interactionHeaders = { 'X-Workbench-UI': '1' }

export function observedDisplayRevision(interaction, caseId, dirty = false) {
  return !dirty && interaction?.status === 'synced' && interaction.saved?.case_id === caseId
    ? interaction.saved.revision : null
}

// Per-tab state, not authorization. No credentials or screenshots are stored here.
export function pageIdentity(storage, hash, uuid = () => crypto.randomUUID()) {
  let previous = null
  try { previous = JSON.parse(storage.getItem('workbench:ui-page') || 'null') } catch {}
  const page = { ui_session_id: previous?.ui_session_id || uuid(), page_instance: uuid() }
  const task = new URLSearchParams(hash.replace(/^#/, '')).get('workbench-session')
  storage.setItem('workbench:ui-page', JSON.stringify(page))
  return { ...page, previous_page_instance: previous?.page_instance || null, client_session_id: task || null }
}

// sessionStorage is copied when a tab is duplicated. A live document lock makes
// that copy a new, unbound page rather than silently replacing the original tab.
export async function reservePageIdentity(storage, hash, locks = navigator.locks) {
  let page = pageIdentity(storage, hash)
  if (!locks) return { page, release: () => {} }
  let release
  const held = new Promise(resolve => { release = resolve })
  const reserve = id => new Promise(resolve => {
    locks.request(`workbench-page:${id}`, { ifAvailable: true }, async lock => {
      resolve(!!lock)
      if (lock) await held
    })
  })
  const duplicated = !await reserve(page.ui_session_id)
  if (duplicated) {
    storage.removeItem('workbench:ui-page')
    page = pageIdentity(storage, '')
    await reserve(page.ui_session_id)
  }
  return { page, release, duplicated }
}

export function displayKey(snapshot) {
  return [snapshot.binding?.binding_version, snapshot.saved?.case_id, snapshot.saved?.revision,
    snapshot.event?.sequence].join(':')
}

export class WorkbenchInteraction {
  constructor({ api, page, apply, dirty, notify, settingsContext }) {
    Object.assign(this, { api, page, apply, dirty, notify, settingsContext })
    this.registered = false
    this.binding = null
    this.epoch = 0
    this.lastKey = ''
    this.failedDisplay = null
    this.busy = false
    this.stopped = false
    this.order = null
    this.hold = false
    this.deciding = false
    this.pendingSince = null
  }
  post(route, body) { return this.api.post(`/api/codex-bridge/ui/${route}`, body, { headers: route === 'poll' ? { ...interactionHeaders, 'X-Workbench-Review': '1' } : interactionHeaders }).then(r => r.data) }
  pageBody() { return { ui_session_id: this.page.ui_session_id, page_instance: this.page.page_instance } }
  async decide(action) {
    if (this.stopped || !this.binding || this.deciding) return
    this.invalidate()
    this.deciding = true
    this.hold = true
    const epoch = this.epoch
    try {
      const binding = await this.post('follow', { ...this.pageBody(), binding_version: this.binding.binding_version, action })
      if (epoch !== this.epoch || this.stopped) return
      this.binding = binding
      this.failedDisplay = null
      this.hold = false
      this.notify({ status: ['pause','takeover'].includes(action) ? 'paused' : 'pending', binding })
    } catch (error) {
      if (!this.stopped) this.notify({ status: 'paused', binding: this.binding, detail: error.response?.data?.detail?.message || error.message })
    } finally {
      this.deciding = false
      void this.tick()
    }
  }
  async tick() {
    if (this.busy || this.stopped || this.deciding) return
    this.busy = true
    const epoch = this.epoch
    try {
      if (!this.registered) { await this.post('register', this.page); this.registered = true }
      let settings_context = null
      if (this.settingsContext && this.binding) {
        try { settings_context = await this.settingsContext() } catch {}
        if (epoch !== this.epoch || this.stopped) return
      }
      const snapshot = await this.post('poll', { ...this.pageBody(), dirty: this.dirty(), ...(this.settingsContext ? { settings_context } : {}) })
      if (epoch !== this.epoch || this.stopped) return
      if (snapshot.resume_required) this.lastKey = ''
      const previous = this.order, next = snapshot.binding
      if (next && previous?.session === next.client_session_id &&
          (next.binding_version < previous.version || (next.binding_version === previous.version &&
            (snapshot.event?.sequence || 0) < previous.sequence))) return
      if (next) this.order = { session: next.client_session_id, version: next.binding_version, sequence: snapshot.event?.sequence || 0 }
      this.binding = snapshot.binding
      if (!snapshot.binding) { this.failedDisplay = null; this.notify({ status: 'unbound', ...snapshot }); return }
      const key = displayKey(snapshot)
      const failureKey = JSON.stringify([snapshot.binding.client_session_id, key])
      const guided = next?.command?.step
      if (this.hold || ['manual','paused'].includes(next?.follow?.mode)) {
        this.notify({ ...snapshot, status: this.dirty() ? 'conflict' : 'paused',
          detail: this.hold ? 'Display changed. Review before resuming.' : next?.follow?.detail })
        return
      }
      if (!snapshot.saved) { this.notify({ status: 'pending', ...snapshot }); return }
      if (this.failedDisplay?.key !== failureKey) this.failedDisplay = null
      if (snapshot.event?.type === 'case_requires_review') {
        this.notify({ status: 'failed', ...snapshot, detail: 'The saved operation needs review; no complete update is claimed.' })
        return
      }
      const valid = () => epoch === this.epoch && !this.stopped
      if (this.dirty()) {
        this.notify({ status: 'conflict', ...snapshot })
        this.lastKey = ''
        return
      }
      if (this.failedDisplay) {
        this.notify({ status: 'failed', ...snapshot, detail: this.failedDisplay.detail, retryable: true })
        return
      }
      if (key === this.lastKey) { this.notify({ status: 'synced', ...snapshot }); return }
      this.notify({ status: 'pending', ...snapshot })
      let result
      if (guided && this.pendingSince?.key !== key) this.pendingSince = { key, start: Date.now() }
      try {
        if (guided && guided.revision !== snapshot.saved.revision)
          result = { status: 'failed', detail: 'Inputs changed. Request a new step from Codex.' }
        else result = await this.apply(snapshot, valid)
        if (valid() && guided && result?.status === 'pending' && Date.now() - this.pendingSince.start > 20000)
          result = { status: 'failed', detail: 'Target not visible. Check the viewport and try again.' }
      }
      catch (error) { result = { status: 'failed', detail: error.message } }
      if (!valid()) return
      if (!result || result.status === 'pending') return
      if (result.status === 'failed') this.failedDisplay = { key: failureKey, detail: result.detail }
      const uiStatus = this.dirty() ? 'conflict' : result.status === 'ready' ? 'synced' : result.status
      await this.post('ack', { ...(result.selection && ['synced', 'failed'].includes(uiStatus) ? { selection: result.selection } : {}), ...this.pageBody(), binding_version: snapshot.binding.binding_version,
        case_id: snapshot.saved.case_id, revision: snapshot.saved.revision, sequence: snapshot.event.sequence,
        ui_status: uiStatus, detail: result.detail?.slice(0, 500) || null })
      if (!valid()) return
      if (uiStatus === 'synced') this.lastKey = key
      this.notify({ status: uiStatus, ...snapshot, detail: result.detail, retryable: uiStatus === 'failed' })
    } catch (error) {
      if (epoch !== this.epoch || this.stopped) return
      this.lastKey = ''
      const detail = error.response?.data?.detail
      if (detail?.code === 'page_replaced') this.registered = false
      this.notify({ status: detail?.code === 'binding_conflict' || detail?.code === 'display_stale' || detail?.code === 'revision_conflict'
        ? 'pending' : 'offline', detail: detail?.message || error.message })
    } finally { this.busy = false }
  }
  invalidate() {
    this.epoch++
    this.lastKey = ''
    this.pendingSince = null
  }
  retry() {
    if (this.stopped) return
    this.invalidate()
    this.failedDisplay = null
    return this.tick()
  }
  async select(caseId) {
    this.invalidate()
    this.failedDisplay = null
    if (!this.binding) return
    const binding = await this.post('select', { ...this.pageBody(), binding_version: this.binding.binding_version, case_id: caseId })
    this.binding = binding
    this.hold = false
    this.order = { session: binding.client_session_id, version: binding.binding_version, sequence: 0 }
    this.notify({ status: 'pending', binding })
  }
  stop() { this.stopped = true; this.epoch++ }
}
