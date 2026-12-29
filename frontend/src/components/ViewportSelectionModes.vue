<script setup>
import { MousePointer2, Box, Square } from '@lucide/vue'

defineProps({ mode: { type: String, required: true } })
defineEmits(['choose'])
const modes = [
  { value: 'pointer', label: 'Pointer', icon: MousePointer2 },
  { value: 'body', label: 'Body', icon: Box },
  { value: 'face', label: 'Surface', icon: Square },
]
</script>

<template>
  <div class="border-b border-slate-100 pb-1 mb-1" role="group" aria-label="Selection mode">
    <button v-for="item in modes" :key="item.value" type="button"
            class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50"
            :class="mode === item.value ? 'bg-blue-50 text-blue-800' : 'text-slate-700'"
            :aria-pressed="mode === item.value" @click="$emit('choose', item.value)">
      <component :is="item.icon" :size="14" />{{ item.label }}
    </button>
  </div>
</template>
