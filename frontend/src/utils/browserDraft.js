const prefix = 'ofw:configuration-draft:v1:'
const maxText = 1_000_000

export function readBrowserDraft(storage, caseId) {
  if (!storage || !caseId) return null
  try {
    const value = JSON.parse(storage.getItem(prefix + caseId) || 'null')
    return value?.version === 1 && typeof value.text === 'string' && value.text.length <= maxText
      && typeof value.baseText === 'string' && value.baseText.length <= maxText
      && typeof value.baseRevision === 'string' && value.text !== value.baseText ? value : null
  } catch { return null }
}

export function writeBrowserDraft(storage, caseId, draft) {
  if (!storage || !caseId) return false
  try {
    if (!draft || draft.text === draft.baseText) storage.removeItem(prefix + caseId)
    else {
      if (draft.text.length > maxText || draft.baseText.length > maxText) return false
      storage.setItem(prefix + caseId, JSON.stringify({ version: 1, ...draft }))
    }
    return true
  } catch { return false }
}
