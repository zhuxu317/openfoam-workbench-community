<script setup>
import { uiText } from '../i18n/index.js'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { RefreshCw, X } from '@lucide/vue'
import { monitorFrontendBuild, updatedFrontendUrl } from '../lib/frontendUpdate.js'

const props = defineProps({ project: Boolean, casePath: { type: String, default: '' } })
const available = ref(''), dismissed = ref('')
const destination = computed(() => updatedFrontendUrl(window.location.href, props))
let monitor
onMounted(() => { monitor = monitorFrontendBuild({ onChange: value => { available.value = value } }) })
onUnmounted(() => monitor?.dispose())
defineExpose({ check: () => monitor?.check() })
</script>

<template>
  <aside v-if="available && available !== dismissed" class="frontend-update" role="status" :aria-label="uiText('project.updateAvailable')">
    <RefreshCw :size="17" aria-hidden="true" />
    <div><strong>{{ uiText('project.updateAvailable') }}</strong><p>{{ uiText('project.draftsStay') }}</p>
      <a :href="destination" target="_blank" rel="noopener noreferrer">{{ uiText('project.openUpdated') }}</a>
    </div>
    <button type="button" :aria-label="uiText('project.dismissUpdate')" @click="dismissed = available"><X :size="15" /></button>
  </aside>
</template>

<style scoped>
.frontend-update{position:fixed;z-index:120;right:16px;bottom:16px;display:flex;align-items:flex-start;gap:10px;max-width:min(350px,calc(100vw - 32px));padding:13px;border:1px solid #b9cae2;border-radius:7px;background:#fff;color:#1e3557;box-shadow:0 4px 20px #162c491f;font-size:12px}
strong{font-weight:600}p{margin:4px 0 8px;color:#52627a;font-size:11px}a{color:#205bc3;text-decoration:underline;text-underline-offset:2px}button{border:0;padding:0;background:transparent;color:#65748a}
</style>
