import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import template from '../generated/parameterStudySystem.json' with { type: 'json' }
import { copySystem, systemError } from './customSystems.js'
export const parameterStudySystem = () => copySystem(template)
export const studyType = template.manifest.id
export const studyEqual = value => JSON.stringify(value)
export function studyCsv(definition, rows) {
  const cell = value => {
    if (typeof value === 'number') return Number.isFinite(value) ? String(value) : ''
    let text = String(value ?? '')
    if (/^[=+\-@\t\r]/.test(text)) text = "'" + text
    return '"' + text.replaceAll('"', '""') + '"'
  }
  const metricHeader = m => m.name + (m.unit ? ' (' + m.unit + ')' : '')
  const header = ['Design point', ...definition.parameters.map(metricHeader), 'State', 'Case', ...definition.metrics.flatMap(m => [metricHeader(m), m.name + ' coordinate']), 'Comparable', 'Output evidence', 'Screening only', 'Task', 'Feasible']
  return [header, ...rows.map(row => [row.name, ...definition.parameters.map(p => row.values[p.id]), row.state, row.case_path,
    ...definition.metrics.flatMap(m => [row.metrics?.[m.id]?.value, row.metrics?.[m.id]?.coordinate]), row.comparable ? 'yes' : 'no', row.output_evidence, row.screening_only == null ? '' : row.screening_only ? 'yes' : 'no', row.task?.job_id, row.comparable && row.feasible != null ? (row.feasible ? 'yes' : 'no') : ''])].map(row => row.map(cell).join(',')).join('\r\n')
}
export function studyPlot(definition, rows, parameterId, metricId) {
  const points = rows.filter(row => row.comparable).map(row => ({ id: row.id, name: row.name, x: row.values[parameterId], y: row.metrics?.[metricId]?.value }))
    .filter(row => typeof row.x === 'number' && Number.isFinite(row.x) && typeof row.y === 'number' && Number.isFinite(row.y))
  const coordinates = new Set(rows.filter(row => row.comparable && row.metrics?.[metricId]?.value != null).map(row => JSON.stringify([row.metrics[metricId].axis,row.metrics[metricId].coordinate])))
  if (coordinates.size > 1) return []
  const xs = points.map(p => p.x), ys = points.map(p => p.y)
  const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys)
  return points.map(p => ({ ...p, px: 60 + 300 * (p.x - xmin) / (xmax - xmin || 1), py: 180 - 150 * (p.y - ymin) / (ymax - ymin || 1) }))
}
export function useParameterStudies(casePath, revision, enabled, client = axios) {
  const states = ref({}), error = ref('')
  let generation = 0, timer = null, disposed = false
  async function refresh() {
    clearTimeout(timer)
    if (disposed) return
    const stamp = ++generation, path = casePath()
    if (!path || !enabled()) { states.value = {}; return }
    try {
      const { data } = await client.get('/api/systems/study-state', { params: { case_path: path }, timeout: 30000 })
      if (stamp !== generation || path !== casePath()) return
      if (data.requested_case_path !== path) throw new Error('Study observations do not match this Project')
      states.value = data.studies; error.value = ''
      if (Object.values(data.studies).some(row => row.summary?.active)) timer = setTimeout(refresh, 5000)
    } catch (cause) { if (stamp === generation) { states.value = {}; error.value = systemError(cause) } }
  }
  watch(() => [casePath(), revision(), enabled()], (value, old) => { if (value[0] !== old?.[0]) states.value = {}; void refresh() }, { immediate: true })
  onMounted(() => window.addEventListener('focus', refresh))
  onBeforeUnmount(() => { disposed = true; generation++; clearTimeout(timer); window.removeEventListener('focus', refresh) })
  return { states, error, refresh }
}
