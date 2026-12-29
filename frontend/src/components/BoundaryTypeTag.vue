<script setup>
import { uiText } from '../i18n/index.js'

defineProps({ category: { type: String, required: true } })
</script>

<template>
  <span class="boundary-type-tag" :data-category="category">{{ uiText('boundary.category_' + category) }}</span>
</template>

<style scoped>
.boundary-type-tag {
  flex: none;
  padding: 1px 5px;
  border-radius: 3px;
  background: #eef2f6;
  color: #4a586e;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.25;
  white-space: nowrap;
}
.boundary-type-tag[data-category="inlet"] { background: #e6f6eb; color: #216544; }
.boundary-type-tag[data-category="outlet"] { background: #eaf1fe; color: #244f94; }
.boundary-type-tag[data-category="interface"] { background: #e3f5f4; color: #196468; }
.boundary-type-tag[data-category="symmetry"] { background: #f1ebfb; color: #69428e; }
.boundary-type-tag[data-category="unclassified"] {
  background: transparent;
  color: #576477;
  box-shadow: inset 0 0 0 1px #dbe3ee;
}
</style>
