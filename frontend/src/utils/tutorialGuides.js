const tutorialScopes = {
  blank: 'planning',
  'channel-teaching': 'managed',
  'backward-step-teaching': 'managed',
  'cht-two-layer-tutorial': 'bounded',
  'fm-cartons-tutorial': 'historical',
  'datacenter-cooling-tutorial': 'planning',
  'car-aero-tutorial': 'planning',
  francis99: 'native',
  'urban-heatwave-campus': 'planning',
  'simple-rotor-tutorial': 'native',
  'electronics-cooling-ventola': 'native',
}

const sections = ['purpose', 'parameters', 'steps', 'checks', 'limits', 'prompt']

export function hasTemplateTutorial(key) {
  return Object.hasOwn(tutorialScopes, key)
}

export function templateTutorialScope(key) {
  return `tutorials.${tutorialScopes[key]}`
}

export function templateTutorial(template, language, translate) {
  if (!template || !hasTemplateTutorial(template.key)) return null
  const { key, importSource } = template
  return {
    id: key,
    language,
    title: translate(`project.templatePresetName_${key}`),
    entry: translate(importSource ? 'tutorials.import' : 'tutorials.create'),
    scope: translate(templateTutorialScope(key)),
    sections: sections.map(id => {
      const title = translate(`tutorials.${id}`)
      const content = translate(`tutorials.${key}_${id}`)
      if (id === 'steps' || id === 'checks') return { id, title, items: content.split('\n') }
      return { id, title, text: content }
    }),
  }
}

const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, char => entities[char])
}

function renderSection({ id, title, items, text }) {
  const tag = id === 'steps' ? 'ol' : 'ul'
  const body = items
    ? `<${tag}>${items.map(item => `<li>${escapeHtml(item)}</li>`).join('')}</${tag}>`
    : `<p>${escapeHtml(text)}</p>`
  return `<section><h2>${escapeHtml(title)}</h2>${body}</section>`
}

export function renderTutorialHtml(guide) {
  const title = escapeHtml(guide.title)
  return `<!doctype html>
<html lang="${escapeHtml(guide.language)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<style>
  body { margin: 0; color: #0f172a; font: 1rem/1.6 system-ui, sans-serif; }
  main { max-width: 46rem; margin: auto; padding: 2rem 1.25rem 3rem; }
  header { border-bottom: 1px solid #cbd5e1; padding-bottom: 1rem; }
  h1 { font-size: 1.8rem; line-height: 1.2; margin: 0 0 .75rem; }
  h2 { font-size: 1.1rem; margin: 1.25rem 0 .25rem; }
  p, ol, ul { margin: 0; }
  header p { color: #334155; }
  li + li { margin-top: .25rem; }
</style>
</head>
<body><main>
<header><h1>${title}</h1><p>${escapeHtml(guide.entry)}</p><p>${escapeHtml(guide.scope)}</p></header>
${guide.sections.map(renderSection).join('\n')}
</main></body>
</html>
`
}
