<script setup>
import { computed, ref } from 'vue'
import { formatDate, uiText } from '../i18n/index.js'

const props = defineProps({ observation: Object, dirty: Boolean, reviewDraft: Boolean })
const emit = defineEmits(['review-draft'])
const dialog = ref(null)
const events = computed(() => props.observation?.events || [])
const latest = computed(() => events.value[0])
const checkpointOnly = computed(() => {
  const change = latest.value
  return !props.dirty && !props.reviewDraft && change?.omitted === 0 && change.files.length === 1
    && change.files[0].path === '.viscfd_metadata.json' && change.files[0].origin === 'workbench'
    && change.files[0].status !== 'removed'
})
const t = (key, params) => uiText('project.inputChanges_' + key, params)
</script>

<template>
  <div v-if="latest" class="case-input-notice" data-testid="case-input-changes">
    <button type="button" @click="dialog.showModal()">{{ t('title') }}</button>
    <span v-if="!checkpointOnly" role="status" :title="latest.files.map(file => file.path).join(', ')">
      {{ t('count', { count: latest.files.length + latest.omitted }) }}
      · {{ t(dirty ? 'draftKept' : 'previewStale') }}
    </span>
  </div>
  <dialog v-if="latest" ref="dialog" class="case-input-dialog" :aria-label="t('title')">
    <header>
      <h2>{{ t('title') }}</h2>
      <button type="button" autofocus @click="dialog.close()">{{ uiText('common.close') }}</button>
    </header>
    <p v-if="dirty" role="status">{{ t('draftKept') }}. {{ t('previewStale') }}.</p>
    <button v-if="reviewDraft" type="button" class="review-draft"
      @click="dialog.close(); emit('review-draft')">{{ uiText('mesh.editorReviewDiff') }}</button>
    <details v-for="(event, index) in events" :key="event.before_revision + ':' + event.revision + ':' + event.at"
      :open="index === 0" class="case-input-event">
      <summary>
        {{ formatDate(event.at * 1000) }}
        <code>{{ event.before_revision.slice(0, 7) }} → {{ event.revision.slice(0, 7) }}</code>
      </summary>
      <ul>
        <li v-for="file in event.files" :key="file.path">
          <details v-if="file.diff">
            <summary class="file-row"><code>{{ file.path }}</code><span>{{ t(file.status) }} · {{ t(file.origin) }}</span></summary>
            <pre>{{ file.diff }}</pre>
            <p v-if="file.truncated">{{ t('truncated') }}</p>
          </details>
          <div v-else class="file-row"><code>{{ file.path }}</code>
            <span>{{ t(file.status) }} · {{ t(file.origin) }} · {{ t('metadataOnly') }}</span>
          </div>
        </li>
      </ul>
      <p v-if="event.omitted">{{ t('omitted', { count: event.omitted }) }}</p>
    </details>
  </dialog>
</template>

<style scoped>
.case-input-notice { display:flex; align-items:center; gap:8px; padding:4px 12px; background:#f2f6fc; border-top:1px solid #dbe5f2; color:#334155; font-size:11px; flex:none; }
.case-input-notice button, .case-input-dialog button { padding:3px 8px; border:1px solid #c5d4e7; border-radius:4px; color:#20477d; background:white; }
.case-input-notice button { flex:none; }
.case-input-dialog { width:min(720px, 95vw); max-height:86vh; padding:14px; border:1px solid #c5d4e7; border-radius:8px; background:#fff; color:#172637; box-shadow:0 14px 35px #182b4944; }
.case-input-dialog::backdrop { background:#182b4933; }
.case-input-dialog header { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; }
.case-input-dialog h2 { font-weight:650; }
.case-input-dialog summary { cursor:pointer; padding:5px 0; }
.case-input-dialog p, .case-input-dialog summary { font-size:12px; }
.case-input-dialog .review-draft { margin-top:6px; }
.case-input-event { border-top:1px solid #e2e8f0; margin-top:8px; padding-top:4px; }
.file-row { display:flex; justify-content:space-between; flex-wrap:wrap; gap:4px 12px; padding:5px 0; overflow-wrap:anywhere; }
.file-row > span { font-size:11px; color:#475569; }
details > .file-row::before { content:'▸'; color:#526b8b; }
details[open] > .file-row::before { content:'▾'; }
.case-input-dialog pre { background:#f4f7fb; border-radius:4px; padding:8px; overflow:auto; font-size:11px; max-height:13rem; }
</style>
