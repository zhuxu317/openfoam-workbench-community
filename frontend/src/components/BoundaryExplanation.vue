<script setup>
import { computed } from 'vue'
import { renderBoundaryMarkdown } from '../utils/boundaryExplanation.js'

const props = defineProps({ markdown: { type: String, default: '' } })
const html = computed(() => renderBoundaryMarkdown(props.markdown))
</script>

<template>
  <div v-if="html" class="boundary-explanation" data-testid="boundary-explanation" v-html="html" />
</template>

<style scoped>
.boundary-explanation { min-width: 0; font-size: 11px; line-height: 1.5; color: #475569; overflow-wrap: anywhere; }
.boundary-explanation :deep(p), .boundary-explanation :deep(ul), .boundary-explanation :deep(ol) { margin: 5px 0; }
.boundary-explanation :deep(ul), .boundary-explanation :deep(ol) { padding-left: 18px; }
.boundary-explanation :deep(img) { display: block; max-width: 100%; height: auto; margin: 6px 0; object-fit: contain; }
.boundary-explanation :deep(pre), .boundary-explanation :deep(table) { max-width: 100%; overflow-x: auto; }
.boundary-explanation :deep(pre) { white-space: pre-wrap; }
.boundary-explanation :deep(table) { display: block; }
.boundary-explanation :deep(h2), .boundary-explanation :deep(h3), .boundary-explanation :deep(h4) { font-size: 12px; margin: 6px 0; }
</style>
