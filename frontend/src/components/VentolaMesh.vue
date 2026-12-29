<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { setupText as tr } from '../utils/guidedSetup'
import { formatCount } from '../i18n/index.js'

const props = defineProps({ workflow: Object, revision: String, blocked: Boolean })
const emit = defineEmits(['mesh-published', 'environment'])
const path = computed(() => props.workflow.geometry?.case_path)
const status = computed(() => props.workflow.caseStatus || {})
const mesh = computed(() => status.value.mesh_evidence)
const plan = ref(null), task = ref(null), confirming = ref(false), pending = ref(false), error = ref('')
let seq = 0, timer
const endpoint = '/api/case/study/ventola/'
const running = computed(() => task.value?.status === 'running')
const blockedText = computed(() => {
  if (props.blocked) return tr('Save or resolve current drafts first.', '请先保存草稿或解决冲突。')
  if (status.value.has_mesh) return tr('Existing mesh protected. Use a fresh template copy.', '已保护现有网格，请新建模板副本。')
  if (running.value) return tr('Regional mesh generation in progress.', '正在生成分区网格。')
  if (error.value) return error.value
  if (!plan.value || pending.value) return tr('Checking availability…','正在核对可用性…')
  if (plan.value.revision !== props.revision) return tr('Inputs changed. Reload the Case before continuing.', '输入已变化，请重新加载算例。')
  const code = plan.value.reason
  if (code === 'binding_required') return tr('Bind stock OpenCFD v2306 on this host first.', '请先在本机绑定 OpenCFD v2306。')
  if (code === 'host_review_required') return tr('A Linux operator must review the Ventola mesh service for this Case.', '需要 Linux 管理员审核此算例的 Ventola 网格服务。')
  if (code === 'runtime_mismatch') return tr('Review the bound stock v2306 installation and tools.', '请复核绑定的 v2306 安装和工具。')
  return plan.value.message || ''
})
const generation = computed(() => ({
  busy: pending.value || running.value, disabled: !!blockedText.value || !plan.value?.can_queue,
  needsEnvironment: !props.blocked && ['binding_required','runtime_mismatch'].includes(plan.value?.reason), reason: blockedText.value,
}))
function fail(e) {
  const detail = e?.response?.data?.detail
  return (typeof detail === 'string' ? detail : detail?.message) || tr('Could not read mesh status. Retry the check.', '读取网格状态失败，请重新核对。')
}
async function inspect(poll = false) {
  const id = ++seq
  clearTimeout(timer)
  error.value = ''
  if (!poll) { plan.value = null; task.value = null; confirming.value = false; pending.value = true }
  try {
    const options = { params: { case_path: path.value } }
    const { data } = await axios.get(endpoint + 'status', options)
    if (id !== seq) return
    task.value = data
    if (running.value) timer = setTimeout(() => inspect(true), 1500)
    else if (data.status === 'done' && !status.value.has_mesh && data.current) emit('mesh-published', { casePath: path.value })
    else if (!status.value.has_mesh) {
      const response = await axios.get(endpoint + 'preview', options)
      if (id === seq) plan.value = response.data
    }
  } catch (e) { if (id === seq) error.value = fail(e) }
  finally { if (id === seq) pending.value = false }
}
function review() { if (!generation.value.disabled) confirming.value = true }
async function start() {
  if (!confirming.value || generation.value.disabled) return
  const id = ++seq
  pending.value = true
  confirming.value = false
  try {
    await axios.post(endpoint + 'start', { case_path: path.value, expected_revision: plan.value.revision,
      preview_hash: plan.value.preview_hash, request_id: crypto.randomUUID(), confirm: true })
    if (id === seq) await inspect(true)
  } catch (e) { if (id === seq) error.value = fail(e) }
  finally { if (id === seq) pending.value = false }
}
watch([path, () => props.revision], () => { if (path.value) inspect() }, { immediate: true })
onBeforeUnmount(() => { seq++; clearTimeout(timer) })
defineExpose({ generation, review })
</script>

<template>
  <section class="space-y-2 text-xs" data-testid="ventola-mesh">
    <strong>{{ tr('Ventola · Regional mesh','Ventola · 分区网格') }}</strong>
    <p v-if="mesh?.preview" class="text-emerald-800">
      {{ mesh.source === 'independent_import' ? tr('Independent import','独立导入') : tr('Reviewed worker','已审核任务') }}
      · <output>{{ formatCount(mesh.cells) }} {{ tr('cells','单元') }}</output>
    </p>
    <p v-else-if="status.has_mesh" class="text-amber-800">{{ tr('Recheck native regional meshes. No current preview.', '请复核原生分区网格。暂无有效预览。') }}</p>
    <p v-else>{{ tr('Estimate','预计') }} · <output>{{ formatCount(status.boundary_review?.estimated_cells) }} {{ tr('cells','单元') }}</output> · {{ status.boundary_review?.regions.join(' + ') }}</p>
    <p v-for="region in mesh?.regional_checks || []" :key="region.region">{{ region.region }} · <output>{{ formatCount(region.cells) }}</output> · {{ region.check_mesh_ok ? 'Mesh OK' : tr('Review','待核对') }}</p>
    <p class="text-slate-600">{{ tr('Fixed v2306 template. Mesh only. Physics drafts and solver inputs stay unchanged.', '使用固定 v2306 模板，仅生成网格。保留物理草稿和原生求解输入。') }}</p>
    <div v-if="!status.has_mesh">
      <p v-if="blockedText" class="text-amber-800" role="status">{{ blockedText }}</p>
      <p v-if="running">{{ task.stage }}</p>
      <p v-if="task?.error" role="alert" class="text-rose-800">{{ task.error }}</p>
      <button v-if="generation.needsEnvironment" class="text-blue-700" @click="emit('environment')">{{ tr('Review environment','核对环境') }}</button>
      <details :open="confirming" class="my-2">
        <summary>{{ tr('Preview stages','预览步骤') }}</summary>
        <p v-for="command in plan?.commands" :key="command[0]" class="my-1 break-words font-mono text-[10px]">{{ command.join(' ') }}</p>
        <p v-if="plan?.limits">{{ plan.limits.ranks }} {{ tr('CPU core','个 CPU 核心') }} · {{ plan.limits.wall_seconds }} s · {{ plan.limits.address_space_mib }} {{ 'MiB' }}</p>
        <p v-if="plan?.reason === 'host_review_required'">{{ tr('Operator check','主机审核') }} · {{ 'Linux x86_64 · Landlock ABI ≥ 3 · seccomp · scripts/ventola_service.py --inspect' }}</p>
      </details>
      <div v-if="confirming" class="space-y-2 border p-2">
        <p>{{ tr('Install both regional meshes in this Case only after both pass checkMesh?', '两个区域均通过 checkMesh 后，将两套网格安装到当前算例？') }}</p>
        <code class="block break-all">{{ path }} · {{ plan?.revision.slice(0,12) }}</code>
        <button :disabled="generation.disabled" class="rounded bg-blue-700 p-1.5 text-white disabled:opacity-50" @click="start">{{ tr('Confirm generation','确认生成') }}</button>
        <button class="ml-2" @click="confirming=false">{{ tr('Cancel','取消') }}</button>
      </div>
      <div v-else class="flex flex-wrap gap-2">
        <button :disabled="generation.disabled" class="rounded bg-blue-700 p-1.5 text-white disabled:opacity-50" @click="review">{{ tr('Generate mesh','生成网格') }}</button>
        <button :disabled="pending" class="text-blue-700" @click="inspect()">{{ tr('Refresh','刷新') }}</button>
      </div>
    </div>
  </section>
</template>
