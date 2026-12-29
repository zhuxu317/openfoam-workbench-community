const freezePalette = palette => Object.freeze(palette)

const PALETTES = Object.freeze({
  neutral: freezePalette({
    row: 'border-l-2 border-slate-300 bg-slate-50 text-slate-700',
    selected: 'border-l-4 border-slate-500 bg-slate-200 text-slate-900 ring-1 ring-slate-300',
    marker: 'bg-slate-300',
    name: 'text-slate-500',
    meta: 'text-slate-400',
    type: 'border-slate-300 bg-slate-100 text-slate-500',
  }),
  vector: freezePalette({
    row: 'border-l-4 border-blue-600 bg-blue-50 text-blue-950',
    selected: 'border-l-4 border-blue-700 bg-blue-100 text-blue-950 ring-1 ring-blue-300',
    marker: 'bg-blue-600 ring-2 ring-blue-100',
    name: 'text-blue-900',
    meta: 'text-blue-800',
    type: 'border-blue-300 bg-blue-100 text-blue-800 font-semibold',
  }),
  pressure: freezePalette({
    row: 'border-l-4 border-indigo-600 bg-indigo-50 text-indigo-950',
    selected: 'border-l-4 border-indigo-700 bg-indigo-100 text-indigo-950 ring-1 ring-indigo-300',
    marker: 'bg-indigo-600 ring-2 ring-indigo-100',
    name: 'text-indigo-900',
    meta: 'text-indigo-800',
    type: 'border-indigo-300 bg-indigo-100 text-indigo-800 font-semibold',
  }),
  turbulence: freezePalette({
    row: 'border-l-4 border-violet-600 bg-violet-50 text-violet-950',
    selected: 'border-l-4 border-violet-700 bg-violet-100 text-violet-950 ring-1 ring-violet-300',
    marker: 'bg-violet-600 ring-2 ring-violet-100',
    name: 'text-violet-900',
    meta: 'text-violet-800',
    type: 'border-violet-300 bg-violet-100 text-violet-800 font-semibold',
  }),
  thermal: freezePalette({
    row: 'border-l-4 border-amber-600 bg-amber-50 text-amber-950',
    selected: 'border-l-4 border-amber-700 bg-amber-100 text-amber-950 ring-1 ring-amber-300',
    marker: 'bg-amber-600 ring-2 ring-amber-100',
    name: 'text-amber-900',
    meta: 'text-amber-800',
    type: 'border-amber-300 bg-amber-100 text-amber-800 font-semibold',
  }),
  phase: freezePalette({
    row: 'border-l-4 border-emerald-600 bg-emerald-50 text-emerald-950',
    selected: 'border-l-4 border-emerald-700 bg-emerald-100 text-emerald-950 ring-1 ring-emerald-300',
    marker: 'bg-emerald-600 ring-2 ring-emerald-100',
    name: 'text-emerald-900',
    meta: 'text-emerald-800',
    type: 'border-emerald-300 bg-emerald-100 text-emerald-800 font-semibold',
  }),
  scalar: freezePalette({
    row: 'border-l-4 border-sky-600 bg-sky-50 text-sky-950',
    selected: 'border-l-4 border-sky-700 bg-sky-100 text-sky-950 ring-1 ring-sky-300',
    marker: 'bg-sky-600 ring-2 ring-sky-100',
    name: 'text-sky-900',
    meta: 'text-sky-800',
    type: 'border-sky-300 bg-sky-100 text-sky-800 font-semibold',
  }),
})

const GROUPS = Object.freeze([
  { key: 'present', label: 'Available fields' },
  { key: 'unsupported', label: 'Unsupported here' },
  { key: 'missing', label: 'Missing fields' },
])

/**
 * Keep Boundary field display rules independent from source-file I/O.
 * The returned class map is intentionally stable and safe to reuse in templates.
 */
export function fieldTone(field = {}) {
  const name = String(field.field || '').toLowerCase()
  const fieldClass = String(field.field_class || '').toLowerCase()
  if (field.status !== 'present') return PALETTES.neutral
  if (fieldClass.includes('vector')) return PALETTES.vector
  if (fieldClass.includes('tensor')) return PALETTES.scalar
  if (['p', 'p_rgh', 'ph_rgh'].includes(name)) return PALETTES.pressure
  if (['k', 'epsilon', 'omega', 'nut', 'nutilda'].includes(name)) return PALETTES.turbulence
  if (name === 't' || name === 'h' || name === 'he' || name === 'e' || name === 'alphat' || name.startsWith('t_')) return PALETTES.thermal
  if (name.startsWith('alpha') || name.startsWith('y') || ['ch4', 'o2', 'n2'].includes(name)) return PALETTES.phase
  return PALETTES.scalar
}

/**
 * Preserve the backend order while presenting fields in stable status groups.
 */
export function groupBoundaryFields(fields = []) {
  const items = Array.isArray(fields) ? fields : []
  return GROUPS
    .map(group => ({
      ...group,
      items: items.filter(field => field?.status === group.key),
    }))
    .filter(group => group.items.length)
}
