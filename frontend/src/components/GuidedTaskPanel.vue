<script setup>
import SettingsPage from './SettingsPage.vue'
import { computed, ref, watch } from 'vue'
import { BookOpen, Download, FileText, LocateFixed, Sparkles, X } from '@lucide/vue'
import { uiText } from '../i18n/index.js'
import PropertyGroup from './PropertyGroup.vue'

const props = defineProps({
  title: { type: String, required: true },
  casePath: String,
  actions: { type: Array, default: () => [] },
  actionGroup: String,
  templateRows: { type: Array, default: () => [] },
  currentRows: { type: Array, default: () => [] },
  revision: String,
  loading: Boolean,
})
const emit = defineEmits(['reference', 'inspect'])
const dialog = ref(null)
const advanced = ref(null)
function openAdvanced() {
  if (advanced.value) advanced.value.open = true
}
const documentKind = ref('template')
const t = key => uiText('project.guidedTask' + key)
const isCurrent = computed(() => documentKind.value === 'current')
const rows = computed(() => isCurrent.value ? props.currentRows : props.templateRows)
const documentTitle = computed(() => [props.title, t(isCurrent.value ? 'Current' : 'Template')].join(' · '))
const caseName = computed(() => props.casePath?.split(/[\\/]/).filter(Boolean).at(-1) || '')
const caption = computed(() => isCurrent.value
  ? [caseName.value, props.revision ? uiText('project.guidedTaskRevision', { revision: props.revision.slice(0, 12) }) : ''].filter(Boolean).join(' · ')
  : '')
const emptyMessage = computed(() => t(isCurrent.value && props.loading ? 'Loading' : 'Empty'))

watch([() => props.casePath, () => props.title], () => dialog.value?.close())

function request(action, event) {
  emit('reference', {
    target: 'recommendation', prompt: action.prompt, casePath: props.casePath, sourceElement: event.currentTarget,
    reference: { kind: action.kind || 'parameter', id: action.id, label: action.label,
      source: action.source || props.title, details: action.details || {} },
  })
}

function showDocument(kind) {
  documentKind.value = kind
  dialog.value?.show()
}

function inspect(row) {
  dialog.value?.close()
  emit('inspect', row)
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, symbol => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[symbol])
}

function downloadDocument() {
  const title = escapeHtml(documentTitle.value)
  const sections = rows.value.map(row => `<section><h2>${escapeHtml(row.label)}</h2><p>${escapeHtml(row.detail)}</p></section>`).join('')
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${title}</title><style>
    body{margin:auto;padding:2rem;max-width:58rem;color:#17263c;background:#fff;font:16px/1.5 system-ui,sans-serif}
    header,section{border-bottom:1px solid #dbe3ed;padding-bottom:1rem;margin-bottom:1rem}
    h1{font-size:1.7rem}h2{font-size:1.05rem}p{white-space:pre-wrap;overflow-wrap:anywhere}
  </style><main><header><h1>${title}</h1><p>${escapeHtml(caption.value)}</p></header>${sections || `<p>${escapeHtml(emptyMessage.value)}</p>`}</main>`
  const link = document.createElement('a')
  const file = URL.createObjectURL(new Blob([html], { type: 'text/html' }))
  link.href = file
  link.download = `workbench-${documentKind.value}.html`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(file), 1000)
}
</script>

<template>
  <section class="guided-task-panel" data-testid="guided-task-panel" :aria-label="title">
    <component :is="actionGroup ? PropertyGroup : 'div'" v-bind="actionGroup ? { title: actionGroup } : { class: 'contents' }">
      <div class="guided-actions">
        <template v-for="action in actions" :key="action.id">
          <slot name="action" :action="action" :request="request" :open-advanced="openAdvanced">
            <button type="button" :data-testid="'guided-' + action.id"
                    :disabled="!casePath || action.disabled" @click="request(action, $event)">
              <Sparkles :size="15" aria-hidden="true" />{{ action.label }}
            </button>
          </slot>
        </template>
      </div>
    </component>
    <div class="guided-documents">
      <button type="button" data-testid="guided-template" @click="showDocument('template')">
        <BookOpen :size="14" aria-hidden="true" />{{ t('Template') }}
      </button>
      <button type="button" data-testid="guided-current" :disabled="!casePath" @click="showDocument('current')">
        <FileText :size="14" aria-hidden="true" />{{ t('Current') }}
      </button>
    </div>
    <slot name="pending" />
    <details v-if="$slots.default" ref="advanced" class="guided-advanced" data-testid="guided-advanced">
      <summary>{{ t('Advanced') }}</summary>
      <div class="guided-advanced-content"><slot /></div>
    </details>
    <SettingsPage ref="dialog" :aria-label="documentTitle" class="guided-document" data-testid="guided-document">
      <header>
        <div><h2>{{ documentTitle }}</h2><p v-if="caption">{{ caption }}</p></div>
        <button type="button" autofocus :aria-label="uiText('common.close')" @click="dialog.close()">
          <X :size="17" aria-hidden="true" />
        </button>
      </header>
      <slot v-if="isCurrent" name="current-controls" />
      <article>
        <p v-if="!rows.length" role="status">{{ emptyMessage }}</p>
        <section v-for="(row,index) in rows" :key="row.id || index">
          <div><h3>{{ row.label }}</h3><p v-if="row.detail">{{ row.detail }}</p></div>
          <button v-if="isCurrent && row.inspect" type="button"
            :aria-label="row.inspectTitle || uiText('project.guidedTaskInspect', { name: row.label })"
            @click="inspect(row)">
            <LocateFixed :size="15" aria-hidden="true" />{{ row.inspectLabel || t('Show') }}
          </button>
        </section>
      </article>
      <footer>
        <button type="button" :disabled="isCurrent && loading" @click="downloadDocument">
          <Download :size="14" aria-hidden="true" />{{ t('Download') }}
        </button>
      </footer>
    </SettingsPage>
  </section>
</template>

<style scoped>
.guided-task-panel { display: grid; gap: 10px; min-width: 0; }
.guided-actions,.guided-documents { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.guided-task-panel button { display: inline-flex; align-items: center; gap: 6px; min-height: 28px; border: 1px solid #cbd6e6; border-radius: 5px; background: #fff; color: #253b57; padding: 4px 9px; text-align: start; }
.guided-documents button { gap: 4px; padding-inline: 6px; }
.guided-actions > button { background: #f4f7ff; border-color: #c6d6f5; color: #1e4b95; }
.guided-task-panel button:disabled { opacity: .5; }
.guided-task-panel button:is(:hover,:focus-visible):not(:disabled) { border-color: #789bda; background: #edf4ff; }
.guided-advanced { border-top: 1px solid #e3eaf2; padding-top: 8px; }
.guided-advanced > summary { cursor: pointer; color: #435773; }
.guided-advanced-content { padding-top: 9px; }
.guided-document { width: min(92vw, 700px); max-height: 84dvh; border: 1px solid #d3dde9; border-radius: 8px; background: white; color: #17263c; box-shadow: 0 16px 48px #17263c35; font: 14px/1.5 system-ui,sans-serif; }
.guided-document::backdrop { background: #14243750; }
.guided-document header,.guided-document footer { display: flex; align-items: start; justify-content: space-between; gap: 12px; padding: 14px 18px; }
.guided-document header { border-bottom: 1px solid #dbe3ed; }
.guided-document h2 { font-size: 18px; font-weight: 650; }
.guided-document p { color: #51647e; white-space: pre-wrap; overflow-wrap: anywhere; }
.guided-document article { padding: 4px 18px; }
.guided-document article > p { padding-block: 18px; }
.guided-document article section { display: flex; align-items: start; justify-content: space-between; gap: 12px; padding-block: 12px; border-bottom: 1px solid #e4eaf1; }
.guided-document h3 { font-weight: 650; }
.guided-document footer { justify-content: flex-end; }
</style>
