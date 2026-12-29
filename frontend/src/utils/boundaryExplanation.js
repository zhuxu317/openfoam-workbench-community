import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { supportedInletDefinition } from './inletPreview.js'

export function boundaryImagePath(path) {
  if (typeof path !== 'string' || path.includes('..')) return ''
  return /^\/assets\/[A-Za-z0-9_-]+\.(?:png|webp|jpe?g)$/.test(path)
    || /^\/src\/assets\/(?:real-examples\/)?[A-Za-z0-9_-]+\.(?:png|webp|jpe?g)$/.test(path)
    || /^\/api\/case\/gallery\/cover\/user_case_[0-9a-f]{16}(?:\?v=[0-9a-f]{1,64})?$/.test(path)
    ? path : ''
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character])
}

export function renderBoundaryMarkdown(markdown) {
  const renderer = new marked.Renderer()
  renderer.html = () => ''
  renderer.image = ({ href, text }) => {
    const path = boundaryImagePath(href)
    return path ? `<img src="${escapeHtml(path)}" alt="${escapeHtml(text || 'Boundary illustration')}" loading="lazy" referrerpolicy="no-referrer">` : ''
  }
  renderer.link = ({ tokens }) => renderer.parser.parseInline(tokens)
  return DOMPurify.sanitize(marked.parse(String(markdown || '').slice(0, 8192), {
    gfm: true, breaks: true, renderer,
  }), {
    ALLOWED_TAGS: ['p', 'br', 'strong', 'em', 's', 'code', 'pre', 'ul', 'ol', 'li',
      'blockquote', 'h2', 'h3', 'h4', 'hr', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'img'],
    ALLOWED_ATTR: ['src', 'alt', 'loading', 'referrerpolicy'],
  })
}

export function inletExplanationMarkdown(definition) {
  if (!supportedInletDefinition(definition)) return ''
  const rows = definition.time_values_s_mps
  let schedule
  if (definition.temporal_profile === 'constant') schedule = `Constant mean speed: **${rows[0][1]} m/s**.`
  else {
    const phases = []
    for (let i = 1; i < rows.length; i++) {
      const [start, from] = rows[i - 1], [end, to] = rows[i]
      const slope = (to - from) / (end - start), previous = phases.at(-1)
      if (previous && Math.abs(previous.slope - slope) <= 1e-12 * Math.max(1, Math.abs(slope))) {
        previous.end = end; previous.to = to
      } else phases.push({ start, end, from, to, slope })
    }
    schedule = phases.length > 3
      ? `Piecewise-linear table: **${rows.length} samples** from **0 to ${rows.at(-1)[0]} s**, with mean speeds between **${Math.min(...rows.map(row => row[1]))} and ${Math.max(...rows.map(row => row[1]))} m/s**. Final speed **${rows.at(-1)[1]} m/s** is held afterwards.`
      : phases.map((phase, index) => {
        const last = index === phases.length - 1
        const interval = `**${phase.start}-${phase.end} s**`
        if (phase.from === phase.to) {
          const period = last ? `After **${phase.start} s**` : interval
          return `${period}: ${phase.to === 0 ? 'zero' : `hold **${phase.to} m/s**`}`
        }
        const start = index === 0 && phase.from !== 0 ? ` from **${phase.from} m/s**` : ''
        const ramp = phase.to < phase.from ? 'linear decrease' : 'linear ramp'
        return `${interval}: ${ramp}${start} to mean **${phase.to} m/s**`
          + (last ? `; after **${phase.end} s**: hold **${phase.to} m/s**` : '')
      }).join('; ') + '.'
    schedule = schedule.charAt(0).toUpperCase() + schedule.slice(1)
  }
  const spatial = definition.spatial_profile === 'parabolic_y'
    ? 'Parabolic Y profile: zero at edges, peak **1.5 times the mean**.'
    : 'Uniform across Y: peak equals the mean.'
  return `${schedule}\n\n${spatial}`
}
