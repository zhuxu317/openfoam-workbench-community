<script setup>
import { computed, nextTick, ref, shallowRef } from 'vue'
import { Download, X } from '@lucide/vue'
import { i18n, languages, locale } from '../i18n/index.js'
import { renderTutorialHtml, templateTutorial } from '../utils/tutorialGuides.js'

const dialog = ref(null)
const template = shallowRef(null)
const language = ref('en')
const translate = key => i18n.global.t(key, {}, { locale: language.value })
const guide = computed(() => templateTutorial(template.value, language.value, translate))

async function open(item) {
  language.value = locale.value === 'zh-CN' ? 'zh-CN' : 'en'
  template.value = item
  await nextTick()
  if (template.value === item && !dialog.value.open) dialog.value.showModal()
}

function close() {
  if (dialog.value?.open) dialog.value.close()
  template.value = null
}

function download() {
  const current = guide.value
  const file = new Blob([renderTutorialHtml(current)], { type: 'text/html;charset=utf-8' })
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = `workbench-tutorial-${current.id}-${current.language}.html`
  dialog.value.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

defineExpose({ open, close })
</script>

<template>
  <dialog ref="dialog" class="template-guide" aria-labelledby="template-guide-title" :lang="language"
    @cancel.stop.prevent="close" @click.self="close">
    <article v-if="guide" class="guide-shell">
      <header class="guide-header">
        <div>
          <h2 id="template-guide-title">{{ guide.title }}</h2>
          <p>{{ guide.entry }}</p>
          <p>{{ guide.scope }}</p>
        </div>
        <button type="button" class="guide-close" :aria-label="translate('tutorials.close')" autofocus @click="close">
          <X :size="19" aria-hidden="true" />
        </button>
      </header>
      <div class="guide-body">
        <section v-for="section in guide.sections" :key="section.id">
          <h3>{{ section.title }}</h3>
          <component :is="section.id === 'steps' ? 'ol' : 'ul'" v-if="section.items">
            <li v-for="item in section.items" :key="item">{{ item }}</li>
          </component>
          <p v-else>{{ section.text }}</p>
        </section>
      </div>
      <footer class="guide-actions">
        <label>
          {{ translate('tutorials.language') }}
          <select v-model="language">
            <option v-for="item in languages.filter(item => item.available)" :key="item.code"
                    :value="item.code" :lang="item.code">{{ item.name }}</option>
          </select>
        </label>
        <button type="button" class="guide-download" @click="download">
          <Download :size="15" aria-hidden="true" />{{ translate('tutorials.download') }}
        </button>
      </footer>
    </article>
  </dialog>
</template>

<style scoped>
.template-guide { width: min(680px, calc(100vw - 24px)); max-width: none; max-height: min(86vh, 760px); padding: 0; border: 1px solid #cbd5e1; border-radius: 10px; color: #0f172a; }
.template-guide::backdrop { background: #0f172a66; }
.guide-shell { display: flex; flex-direction: column; max-height: min(86vh, 760px); }
.guide-header, .guide-actions { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; background: #f8fafc; padding: 14px 20px; }
.guide-header { border-bottom: 1px solid #e2e8f0; }
.guide-header h2 { margin: 0 0 5px; font-size: 20px; font-weight: 650; }
.guide-header p { color: #475569; font-size: 12px; line-height: 1.5; }
.guide-close { padding: 5px; border-radius: 5px; }
.guide-body { overflow: auto; display: grid; gap: 14px; padding: 16px 20px; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.guide-body h3 { margin: 0 0 3px; font-weight: 650; }
.guide-body ol, .guide-body ul { padding-inline-start: 1.25em; }
.guide-body ol { list-style-type: decimal; }
.guide-body ul { list-style-type: disc; }
.guide-body li + li { margin-top: 3px; }
.guide-actions { flex-wrap: wrap; align-items: center; border-top: 1px solid #e2e8f0; font-size: 12px; }
.guide-actions label, .guide-download { display: inline-flex; gap: 7px; align-items: center; }
.guide-actions select, .guide-download { border: 1px solid #cbd5e1; border-radius: 5px; padding: 6px 9px; background: #fff; }
.guide-download { color: #1e40af; font-weight: 600; }
button:hover { background: #eff6ff; }
button:focus-visible, select:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
</style>
