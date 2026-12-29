<script setup>
import { Link, Sparkles } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { uiText } from '../i18n/index.js'
defineProps({ nodeReference: Boolean, suggestion: { type: Boolean, default: true } })
defineEmits(['choose'])
</script>
<template>
  <div class="border-t border-slate-200 py-1" role="group" :aria-label="nodeReference ? uiText('project.targetActions') : tr('AI suggestion','AI 建议')">
    <button v-if="nodeReference" type="button" class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[11px] hover:bg-blue-50 focus-visible:ring-2"
      @click="$emit('choose', 'reference')"><Link :size="13" aria-hidden="true" />{{ uiText('project.referenceInCodex') }}</button>
    <button v-if="suggestion" type="button" class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[11px] hover:bg-blue-50 focus-visible:ring-2" @click="$emit('choose', 'suggestion')"><Sparkles :size="13" aria-hidden="true" />{{ tr('AI suggestion','AI 建议') }}</button>
  </div>
</template>
