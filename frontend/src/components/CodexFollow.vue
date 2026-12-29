<script setup>
import { computed } from 'vue'
import { uiText } from '../i18n/index.js'
import { Pause, Play, StepForward, Hand, Info } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'

const props = defineProps({ interaction: Object, dirty: Boolean })
const emit = defineEmits(['decide'])
const binding = computed(() => props.interaction?.binding)
const follow = computed(() => binding.value?.follow)
const pending = computed(() => binding.value?.command)
const step = computed(() => pending.value?.step || follow.value?.shown?.step)
const selection = computed(() => follow.value?.shown?.selection || follow.value?.observed)
const active = computed(() => ['once', 'auto'].includes(follow.value?.mode))
const mismatch = computed(() => step.value && props.interaction?.saved && step.value.revision !== props.interaction.saved.revision)
const status = computed(() => {
  if (props.dirty) return tr('Draft retained', '草稿已保留')
  if (mismatch.value) return tr('Inputs changed · request a new step', '输入已变更，请重新请求此步')
  if (follow.value.mode === 'manual') return tr('You have control', '已接管')
  if (props.interaction.detail) return tr('Step stopped', '此步已停止')
  if (pending.value) return active.value ? tr('Locating', '定位中') : tr('Waiting', '待确认')
  if (selection.value) return tr('Displayed', '已显示')
  return active.value ? tr('Following Codex', '正在跟随 Codex') : tr('Paused', '已暂停')
})
const label = computed(() => {
  const key = pending.value?.target || selection.value?.patch || selection.value?.node
  return ({
    solver_select: tr('Solver', '求解器'), mesh_overview: tr('Mesh', '网格'),
    geom_params: tr('Geometry', '几何'), bc_overview: tr('Boundaries', '边界'),
  })[key] || key
})
const help = computed(() => tr('Only follows the view. Pausing keeps running jobs active. Changes still need separate approval.',
  '只跟随视图。暂停不会停止正在运行的计算，写入和执行仍需单独确认。'))
</script>

<template>
  <section v-if="follow" class="follow" data-testid="codex-follow" :aria-label="tr('Follow Codex', '跟随 Codex')">
    <div class="line">
      <strong>{{ uiText('project.inputChanges_codex') }}</strong>
      <span role="status">{{ status }}</span>
      <code v-if="pending || selection" class="target">{{ [label, step?.field].filter(Boolean).join(' › ') }}</code>
      <span v-if="selection?.face_ids?.length" class="count">{{ selection.face_ids.length }} {{ tr('faces','个面') }}</span>
      <button type="button" class="hint" :aria-label="help" :title="help"><Info :size="14" /></button>
      <div class="controls">
        <button v-if="active" type="button" @click="emit('decide', 'pause')"><Pause />{{ tr('Pause','暂停') }}</button>
        <template v-else>
          <button v-if="pending" type="button" :disabled="dirty || mismatch" @click="emit('decide','once')"><StepForward />{{ tr('Step','单步') }}</button>
          <button type="button" :disabled="dirty || (mismatch && !!pending)" @click="emit('decide','follow')">
            <Play />{{ follow.mode === 'manual' ? tr('Resume','恢复跟随') : tr('Follow Codex','跟随 Codex') }}
          </button>
        </template>
        <button v-if="follow.mode !== 'manual'" type="button" @click="emit('decide','takeover')"><Hand />{{ tr('Take over','接管') }}</button>
      </div>
    </div>
    <div v-if="step" class="line details">
      <span>{{ step.intent }}</span>
      <code v-if="step.before || step.after">{{ tr('Proposed', '拟修改') }} · {{ step.before || '—' }} → {{ step.after || '—' }}</code>
      <span v-if="selection?.normal && !pending">{{ tr('CAD normal', 'CAD 面法向') }} {{ selection.normal }}</span>
      <span v-if="selection?.path">{{ selection.path }} · {{ selection.patch_type }}</span>
      <details v-if="step.evidence || selection?.face_ids?.length">
        <summary>{{ tr('Evidence','核对依据') }}</summary>
        <div v-if="step.evidence">{{ step.evidence }}</div>
        <code v-for="face in selection?.face_ids" :key="face">{{ face }}</code>
      </details>
    </div>
    <div v-if="interaction.detail" role="alert">{{ interaction.detail }}</div>
  </section>
</template>

<style scoped>
.follow{flex:none;background:#f5f9ff;box-shadow:inset 3px 0 #2563eb;border-bottom:1px solid #cbdbed;color:#29496f;font-size:12px;padding:6px 14px;max-height:30vh;overflow:auto;overflow-wrap:anywhere}
.line,.controls,button{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.controls{margin-left:auto;gap:5px}
button{gap:4px;border:1px solid #bdcfea;border-radius:5px;background:white;padding:4px 7px;color:#1d4ed8;cursor:pointer}
button:hover{background:#e6efff}
button:disabled{opacity:.6;cursor:default}
button :deep(svg){width:14px;height:14px}
.hint{padding:1px;background:transparent;border:0;color:#637899}
.target,.details{color:#192c49}
.details{margin-top:3px}
details, .line>*{min-width:0}
summary{cursor:pointer;color:#235ea7}
details code{display:block}
[role=alert]{color:#9a3412}
</style>
