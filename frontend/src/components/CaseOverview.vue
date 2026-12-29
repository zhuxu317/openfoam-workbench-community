<script setup>
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import {caseGuideUrl} from '../utils/caseGuide.js'
import { uiMessages } from '../i18n/index.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  casePath: { type: String, default: '' },
  caseName: { type: String, default: '' },
  focusPath: { type: String, default: '' },
  standalone: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'open-folder'])

const busy = ref(false)
const error = ref('')
const payload = ref(null)
const copied = ref(false)
let generation = 0

function flatten(node, depth = 0, rows = []) {
  if (!node) return rows
  if (depth > 0) rows.push({ ...node, depth })
  for (const child of node.children || []) flatten(child, depth + 1, rows)
  return rows
}

const rows = computed(() => flatten(payload.value?.tree))

function sizeLabel(bytes) {
  if (!Number.isFinite(bytes)) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

function pickError(err) {
  const detail = err?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : (err?.message || String(err))
}

async function loadTree() {
  const stamp = ++generation
  if (!props.open || !props.casePath) return
  busy.value = true
  error.value = ''
  payload.value = null
  try {
    const { data } = await axios.post('/api/case/tree', {
      case_path: props.casePath,
      max_depth: 3,
      max_entries: 500,
    })
    if (stamp === generation) payload.value = data
  } catch (err) {
    if (stamp === generation) error.value = pickError(err)
  } finally {
    if (stamp === generation) busy.value = false
  }
}

async function copyPath() {
  try {
    await navigator.clipboard.writeText(props.casePath)
    copied.value = true
    window.setTimeout(() => { copied.value = false }, 1200)
  } catch {
    error.value = 'Clipboard access is unavailable in this browser context.'
  }
}

watch(() => [props.open, props.casePath], loadTree)
</script>

<template>
  <div v-if="open" role="dialog" :aria-modal="!standalone" aria-label="Case files" class="fixed inset-0 z-[90] flex items-center justify-center" :class="standalone ? 'bg-white' : 'bg-slate-950/45 p-6 backdrop-blur-sm'" @mousedown.self="$emit('close')">
    <section class="flex flex-col overflow-hidden border border-slate-300 bg-white" :class="standalone ? 'h-full w-full' : 'h-[min(720px,88vh)] w-[min(860px,92vw)] rounded-lg shadow-2xl'">
      <header class="flex h-12 shrink-0 items-center gap-3 border-b border-slate-200 bg-gray-50 px-4">
        <div class="min-w-0 flex-1">
          <div class="text-xs font-semibold text-slate-900">OpenFOAM Case · {{ caseName || payload?.case_name }}</div>
          <div class="truncate font-mono text-[10px] text-slate-500" :title="casePath">{{ casePath }}</div>
        </div>
        <button type="button" class="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] text-slate-700 hover:bg-slate-100" @click="copyPath">{{ copied ? 'copied' : 'copy path' }}</button>
        <a v-if="casePath" :href="caseGuideUrl(casePath)" target="_blank" rel="noopener" class="rounded border border-blue-300 px-2 py-1 text-[10px] text-blue-700">{{ uiMessages.caseGuide.title }}</a>
        <button type="button" class="rounded border border-blue-400 bg-blue-50 px-3 py-1 text-[10px] font-semibold text-blue-700 hover:bg-blue-100" @click="$emit('open-folder')">open folder</button>
        <button type="button" aria-label="Close Case files" class="h-7 w-7 rounded border border-slate-300 text-slate-600 hover:border-rose-400 hover:text-rose-700" @click="$emit('close')">×</button>
      </header>

      <div class="border-b border-slate-200 bg-blue-50 px-4 py-2 text-[10px] leading-snug text-blue-800">
        This is the actual server/workspace case used by OpenFOAM. The tree is read-only and limited to three levels; generated fields and large result directories may be summarized.
      </div>
      <div v-if="error" class="border-b border-rose-200 bg-rose-50 px-4 py-2 text-[11px] text-rose-700">{{ error }}</div>
      <div v-if="focusPath" class="px-4 py-2 text-xs bg-amber-50 text-amber-900 break-all">Evidence file: {{ focusPath }}</div>
      <div v-if="busy" class="flex flex-1 items-center justify-center text-xs text-slate-400">Reading case structure…</div>
      <div v-else class="flex-1 overflow-auto bg-[#10151d] px-3 py-3 font-mono text-[11px] text-slate-200">
        <div class="mb-2 flex items-center gap-2 rounded bg-slate-800 px-2 py-1.5 text-slate-100">
          <span class="text-amber-300">▾</span><span class="font-semibold">{{ caseName || payload?.case_name }}</span>
        </div>
        <div v-for="row in rows" :key="row.relative_path"
             class="flex min-h-6 items-center gap-2 rounded px-2 py-0.5 hover:bg-slate-800"
             :style="{ paddingLeft: `${8 + (row.depth - 1) * 18}px` }"
             :title="row.relative_path">
          <span :class="row.type === 'directory' ? 'text-amber-300' : row.type === 'symlink' ? 'text-violet-300' : 'text-slate-400'">{{ row.type === 'directory' ? '▾' : row.type === 'symlink' ? '↗' : '·' }}</span>
          <span class="min-w-0 flex-1 truncate" :class="row.relative_path === focusPath ? 'font-bold text-amber-300' : row.type === 'directory' ? 'font-semibold text-slate-100' : ''">{{ row.name }}</span>
          <span v-if="row.size_bytes != null" class="shrink-0 text-[9px] text-slate-500">{{ sizeLabel(row.size_bytes) }}</span>
          <span v-if="row.truncated" class="shrink-0 text-[9px] text-amber-400">…</span>
        </div>
        <div v-if="payload?.truncated" class="mt-3 rounded border border-amber-700/50 bg-amber-950/30 px-2 py-1.5 text-[10px] text-amber-300">
          Tree limited to {{ payload.entries_returned }} entries. Use Open Folder for the complete case.
        </div>
      </div>
    </section>
  </div>
</template>
