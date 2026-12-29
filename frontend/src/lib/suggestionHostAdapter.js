import { suggestionReferenceToken } from './suggestionAnnotation.js'
export function externalSuggestionPrompt(request) {
  return `${request.case_name || 'Workbench Case'} › ${request.target.label}: ${request.instruction} Reference ${request.reference || suggestionReferenceToken(request.suggestion_request_id)}`
}
export function createSuggestionHostAdapter(clipboard = globalThis.navigator?.clipboard) {
  return { capabilities: { transport: 'clipboard', composerInjection: false, automaticSend: false }, prompt: externalSuggestionPrompt,
    async handoff(request) {
      const text = externalSuggestionPrompt(request)
      if (!clipboard?.writeText) return { status: 'manual_copy', text }
      try { await clipboard.writeText(text); return { status: 'copied', text } }
      catch { return { status: 'manual_copy', text } }
    } }
}
