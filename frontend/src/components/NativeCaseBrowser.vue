<script setup>
import { ref, onMounted, nextTick } from 'vue'
import { ArrowLeft, ChevronRight, Copy, Folder, FileText, X } from '@lucide/vue'
import axios from 'axios'
import { uiText } from '../i18n/index.js'

const props = defineProps({ source: { type: Object, required: true } })
const emit = defineEmits(['back', 'close'])
const content = ref(null)
const directory = ref('')
const listing = ref({})
const file = ref(null)
const error = ref('')
const busy = ref(false)
const copying = ref(false)
const copyName = ref(props.source.name.slice(0, 58) + '_copy')

function message(e) {
  const d = e.response?.data?.detail
  return d?.msg || d?.message || (typeof d === 'string' ? d : e.message)
}
async function read(path = '', folder = true) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { data } = await axios.get('/api/case/native-preview', { params: { case_path: props.source.path, entry: path } })
    if (folder) {
      listing.value = data
      directory.value = path
      file.value = null
    } else file.value = { ...data, path }
  } catch (e) { error.value = message(e) }
  finally {
    busy.value = false
    // The chosen row is replaced. Keep keyboard events in the dialog.
    nextTick(() => content.value?.focus({ preventScroll: true }))
  }
}
function back() {
  error.value = ''
  if (copying.value) copying.value = false
  else if (file.value) { file.value = null; nextTick(() => content.value?.focus()) }
  else if (directory.value) read(directory.value.split('/').slice(0, -1).join('/'))
  else emit('back')
}
async function createCopy() {
  if (!copyName.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { data } = await axios.post('/api/case/tutorial/initialize', { source_case_path: props.source.path, case_name: copyName.value })
    emit('back', data.case_name)
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
onMounted(() => read())
</script>

<template>
  <section class="flex h-[min(74dvh,38rem)] flex-col text-sm" tabindex="-1" data-testid="native-case-browser">
    <header class="flex flex-wrap items-center gap-2 border-b bg-slate-50 p-3">
      <button type="button" class="p-1" :aria-label="uiText('project.browseBack')" :disabled="busy" @click="back"><ArrowLeft :size="17" /></button>
      <h2 class="min-w-0 flex-1 truncate font-semibold" id="native-case-title">{{ source.name }}</h2>
      <span class="text-xs text-slate-500">{{ uiText('project.nativeReadOnly') }}</span>
      <button type="button" class="p-1" :aria-label="uiText('common.close')" @click="emit('close')"><X :size="16" /></button>
    </header>
    <p v-if="error" role="alert" class="break-words px-4 py-2 text-red-700">{{ error }}</p>
    <div v-if="directory || file" class="break-all border-b px-4 py-2 font-mono text-xs">{{ file?.path || directory }}</div>
    <div ref="content" tabindex="-1" class="min-h-0 flex-1 overflow-auto" :key="file?.path || directory" :aria-busy="busy">
      <template v-if="file">
        <p v-if="file.binary" class="p-4">{{ uiText('project.binaryNative') }} · {{ file.size }} B</p>
        <pre v-else class="p-4 text-xs leading-5" tabindex="0">{{ file.text }}</pre>
      </template>
      <template v-else>
        <button v-for="row in listing.entries" :key="row.name" type="button"
          class="flex w-full items-center gap-2 border-b border-slate-100 px-4 py-2 text-left hover:bg-blue-50"
          :disabled="busy" @click="read([directory, row.name].filter(Boolean).join('/'), row.directory)">
          <Folder v-if="row.directory" :size="16" class="shrink-0 text-blue-600" />
          <FileText v-else :size="16" class="shrink-0 text-slate-500" />
          <span class="break-all font-mono">{{ row.name }}</span>
          <ChevronRight v-if="row.directory" :size="14" class="ml-auto shrink-0" />
        </button>
        <p v-if="!busy && !listing.entries?.length && !error" class="p-4 text-slate-500">{{ uiText('project.noNativeFiles') }}</p>
      </template>
      <p v-if="(file || listing).truncated" class="p-3 text-amber-800">{{ uiText('project.nativeTruncated') }}</p>
    </div>
    <footer class="border-t p-3">
      <form v-if="copying" @submit.prevent="createCopy" class="flex flex-wrap items-center gap-2">
        <input v-model.trim="copyName" required maxlength="64" :aria-label="uiText('common.name')" class="min-w-0 flex-1 rounded border p-1" />
        <button type="button" :disabled="busy" @click="back">{{ uiText('common.cancel') }}</button>
        <button class="rounded bg-blue-600 px-2 py-1 text-white" :disabled="busy || !copyName">{{ uiText('project.copyNativeInputs') }}</button>
      </form>
      <button v-else type="button" class="flex items-center gap-2 text-blue-700" :disabled="busy" @click="copying = true">
        <Copy :size="14" />{{ uiText('project.copyNativeInputs') }}
      </button>
    </footer>
  </section>
</template>
