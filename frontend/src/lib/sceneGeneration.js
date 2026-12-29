export function sceneValidationMessage(detail) {
  if (detail?.stage !== 'scene_validation') return ''
  const rows = (detail.scene_rejections || []).map(item => {
    const target = [item.collection, item.name || (item.index != null ? `[${item.index}]` : '')].filter(Boolean).join(' / ')
    const issues = (item.issues || []).map(issue => `${issue.path?.join('.') || 'device'}: ${issue.message}`)
    if (item.missing_fields?.length) issues.push(`Missing: ${item.missing_fields.join(', ')}`)
    return `${target}: ${item.reason}${issues.length ? ` (${issues.join('; ')})` : ''}`
  })
  return [detail.msg, ...rows].filter(Boolean).join('\n')
}

function generationError(detail, fallback) {
  const error = new Error(sceneValidationMessage(detail) || detail?.msg || fallback)
  error.sceneDetail = detail
  return error
}

export function requireGeneratedScene(result) {
  if (result.scene_rejections?.length) {
    throw generationError({
      stage: 'scene_validation',
      msg: 'Generated geometry and device changes were not accepted. The previous draft is unchanged.',
      scene_rejections: result.scene_rejections,
    })
  }
  if (!String(result.scad_code || '').trim()) throw new Error('Generation returned no OpenSCAD geometry. The previous draft is unchanged.')
  return result
}

// Do not publish a successful draft until the complete stream has been checked.
export async function readSceneGenerationStream(body, onProgress) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result = null
  let ended = false
  function consume(line) {
    if (!line.trim()) return
    const event = JSON.parse(line)
    if (event.kind === 'error') throw generationError(event.detail, event.msg || 'Reference generation failed.')
    if (event.kind === 'done') {
      if (result) throw new Error('Generation returned multiple drafts. The previous draft is unchanged.')
      result = requireGeneratedScene(event)
    } else {
      onProgress(event)
    }
  }
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) { ended = true; break }
      buffer += decoder.decode(value, { stream: true })
      let newline
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline)
        buffer = buffer.slice(newline + 1)
        consume(line)
      }
    }
    consume(buffer + decoder.decode())
    if (!result) throw new Error('Generation ended without a completed draft. The previous draft is unchanged.')
    return result
  } finally {
    if (!ended) await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
