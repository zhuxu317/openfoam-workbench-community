<script setup>
import { ref } from 'vue'
import { Image } from '@lucide/vue'

defineProps({ src: { type: String, default: '' } })
const failed = ref('')
</script>

<template>
  <span class="case-thumbnail" aria-hidden="true">
    <img v-if="src && failed !== src" :key="src" :src="src" alt=""
      loading="lazy" decoding="async" @error="failed = $event.currentTarget.getAttribute('src')" />
    <Image v-else :size="24" data-testid="case-thumbnail-placeholder" />
  </span>
</template>

<style scoped>
.case-thumbnail { display: grid; place-items: center; overflow: hidden; aspect-ratio: 1; width: 100%; background: #edf2f7; color: #94a3b8; }
.case-thumbnail img { width: 100%; height: 100%; object-fit: contain; }
</style>
