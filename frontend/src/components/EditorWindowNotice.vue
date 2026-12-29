<script setup>
import { X } from '@lucide/vue'
import { uiText } from '../i18n/index.js'

defineProps({ href: { type: String, required: true } })
defineEmits(['dismiss'])
</script>

<template>
  <div class="editor-window-notice" data-testid="editor-window-notice">
    <p role="alert">{{ uiText('project.editorWindowBlocked') }}</p>
    <a :href="href" target="_blank" rel="noopener noreferrer">{{ uiText('project.editorWindowManualOpen') }}</a>
    <button type="button" :aria-label="uiText('common.close')" @click="$emit('dismiss')"><X :size="14" aria-hidden="true" /></button>
  </div>
</template>

<style scoped>
.editor-window-notice { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; padding: 7px 10px; background: #fff4e5; color: #713f12; font-size: 12px; }
.editor-window-notice p { flex: 1 1 210px; }
.editor-window-notice a { color: #2453a3; text-decoration: underline; }
.editor-window-notice button { display: inline-flex; padding: 4px; border-radius: 4px; }
</style>
