export function suggestionAnnotationContext(reference, requestId = crypto.randomUUID()) {
  if (!reference.case_id || !reference.input_revision || !reference.kind || !reference.id)
    throw new Error('Select a saved target again before adding a reference.')
  const metadata = { reference: suggestionReferenceToken(requestId) }
  function shorten(value, limit) {
    const text = String(value)
    if (text.length <= limit) return text
    let cut = text.slice(0, limit - 1)
    if (/[\uD800-\uDBFF]$/.test(cut)) cut = cut.slice(0, -1)
    return cut + '…'
  }
  if (reference.intent === 'recommendation') {
    if (reference.workspace_id) {
      const routed = { ...metadata, workspace_id: reference.workspace_id, browser_origin: reference.browser_origin }
      const prompt = shorten(reference.prompt, 175)
      const room = 240 - metadata.reference.length - prompt.length - ' ·  '.length
      const caseLabel = shorten(reference.case_name || 'Case', room)
      const initialComment = `${prompt} · ${caseLabel} ${metadata.reference}`
      return { metadata: routed, initialComment, mode: 'default', omitScreenshot: true }
    }
    const prompt = shorten(reference.prompt, 180)
    const room = 240 - metadata.reference.length - prompt.length - ' ·  '.length
    const caseLabel = shorten(reference.case_name || 'Case', Math.max(1, room))
    return { metadata, initialComment: `${caseLabel} · ${prompt} ${metadata.reference}`, mode: 'default' }
  }
  if (reference.intent === 'node_reference') {
    const room = 240 - metadata.reference.length - ' ›  · '.length
    const caseLabel = shorten(reference.case_name || 'Case', Math.floor(room / 2))
    const targetLabel = shorten(reference.label || reference.id, room - caseLabel.length)
    return { metadata, initialComment: `${caseLabel} › ${targetLabel} · ${metadata.reference}`, mode: 'default' }
  }
  const instruction = reference.id.startsWith('status:')
    ? 'Explain this exact status using saved evidence. Stage concise status assessment with root causes and next steps. Mark unknowns; no edits or runs.'
    : reference.id === 'project_diagrams'
    ? 'Follow this Case Harness diagram policy. Use real geometry/mesh for plan + spatial views. Keep unknowns. Documentation only; no mesh/solve or scientific edits. Do not mark human-reviewed.'
    : reference.id === 'solver_physics'
    ? 'Use Workbench to review this exact physics decision and Plan/harness. Stage solver review, explain limits, then ask me to confirm. No native writes or runs.'
    : 'Give concise advice: 3–5 choices. Discuss only; make no changes unless I explicitly ask.'
  const observation = reference.value == null ? '' : ` (${shorten(reference.value, 32)} ${shorten(reference.unit || '', 12)})`
  const room = 240 - instruction.length - observation.length - 6
  const caseLabel = shorten(reference.case_name || 'this Case', Math.floor(room / 2))
  const targetLabel = shorten(reference.label || reference.id, room - caseLabel.length)
  const initialComment = `${caseLabel} › ${targetLabel}${observation}. ${instruction}`
  return { metadata, initialComment, mode: 'default' }
}

export function requestSuggestionAnnotation(element, context, document = globalThis.document) {
  try {
    const host = document?.oai?.annotation
    if (typeof host?.request !== 'function') return { status: 'unavailable' }
    const view = document.defaultView
    const rect = element?.getBoundingClientRect?.()
    if (!view || view.top !== view || !(element instanceof view.HTMLElement) || !element.isConnected
        || element.ownerDocument !== document || !rect || rect.width <= 0 || rect.height <= 0
        || rect.bottom <= 0 || rect.right <= 0 || rect.top >= view.innerHeight || rect.left >= view.innerWidth
        || view.getComputedStyle(element).visibility !== 'visible') return { status: 'invalid_target' }
    // This method stays synchronous: the browser requires the original menu gesture.
    return host.request(element, context)?.accepted === true ? { status: 'accepted' } : { status: 'refused' }
  } catch { return { status: 'failed' } }
}

export function suggestionReferenceToken(requestId) {
  if (!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(requestId))
    throw new Error('Reference needs an exact request UUID.')
  const bytes = requestId.replaceAll('-', '').match(/../g).map(hex => String.fromCharCode(parseInt(hex, 16))).join('')
  return 'WB-' + btoa(bytes).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '')
}
export function compactSuggestionReference(reference, requestId) {
  const { initialComment, metadata } = suggestionAnnotationContext(reference, requestId)
  if (reference.intent === 'recommendation') {
    const summary = `${reference.case_name || 'Case'} · ${reference.prompt} ${metadata.reference}`
    const description = reference.details?.description
    return reference.workspace_id
      ? [summary, description, `Workbench: ${reference.workspace_id} · ${reference.browser_origin}`].filter(Boolean).join('\n')
      : summary
  }
  return reference.intent === 'node_reference' ? initialComment : `${initialComment} Reference ${metadata.reference}`
}
