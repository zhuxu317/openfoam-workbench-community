import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { systemError } from './customSystems.js'

export const solverStages = ['Plan', 'Geometry', 'Mesh', 'Setup', 'Solution', 'Results']
export function solverWorkspace(observed, cell = 'Setup') {
  if (observed?.status !== 'bound' || !observed.case_path || !solverStages.includes(cell)) return null
  const id = observed.application === 'simpleFoam' ? 'simplefoam' : observed.application === 'fireFoam' ? 'firefoam' : 'foam-generic'
  return { id, bound: true, cell, targetCasePath: observed.case_path }
}

export function useSolverSystems(casePath, revision, hasSolvers, client = axios) {
  const systems = ref({}), error = ref('')
  let generation = 0, timer = null, disposed = false
  async function refresh() {
    clearTimeout(timer)
    if (disposed) return
    const stamp = ++generation, path = casePath()
    if (!path || !hasSolvers()) { systems.value = {}; error.value = ''; return }
    try {
      const { data } = await client.get('/api/systems/solver-state', { params: { case_path: path }, timeout: 20000 })
      if (stamp !== generation || path !== casePath()) return
      if (data.requested_case_path !== path || !data.systems || typeof data.systems !== 'object') throw new Error('Solver Case observations do not match this Project.')
      systems.value = data.systems
      error.value = ''
      if (Object.values(data.systems).some(row => row.native_task?.blocking)) timer = setTimeout(refresh, 3000)
    } catch (cause) {
      if (stamp === generation) { systems.value = {}; error.value = systemError(cause) }
    }
  }
  watch(() => [casePath(), revision(), hasSolvers()], (value, old) => {
    if (value[0] !== old?.[0]) systems.value = {}
    void refresh()
  }, { immediate: true })
  onMounted(() => window.addEventListener('focus', refresh))
  onBeforeUnmount(() => { disposed = true; generation++; clearTimeout(timer); window.removeEventListener('focus', refresh) })
  return { systems, error, refresh }
}

export function migrationRequestText(review, audit) {
  return [
    '请协助完成目标求解器的设置，仅操作目标 Case；保留原 Case，不启动网格或求解。',
    `目标 Case: ${review.case_path || ''}`,
    `目标: ${review.application} / ${review.version}`,
    `源 Case: ${review.source_case_path}`,
    `当前输入修订: ${review.input_revision}`,
    '旧物理输入参考位于 .prepfoam/solver-source/。请逐项核对材料、物理模型、压力单位、初始场、每个网格边界、数值与时间控制；缺失物理条件先询问用户。',
    ...(audit?.issues || []).map(issue => `- ${issue.message}`),
    '保存后重新 Check；由用户确认 Solver change review，再使用已有的受控求解入口。'
  ].join('\n')
}
