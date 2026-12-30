<script setup>
import { computed, ref } from 'vue'
import { ArrowUpRight, BookOpen, FolderOpen, ClipboardList } from '@lucide/vue'
import { locale, uiText } from '../i18n/index.js'
import { isVsCodeMode } from '../lib/apiTransport'

defineEmits(['templates', 'load', 'plan'])
const speed = ref(0.02)
const flow = computed(() => (speed.value * 0.04 * 0.01 * 60000).toFixed(2))
</script>

<template>
  <div class="first-project">
    <h2>{{ uiText('project.start') }}</h2>
    <div class="choices">
      <button type="button" class="create" data-testid="start-project-plan" @click="$emit('plan')">
        <ClipboardList :size="16" />{{ locale === 'zh-CN' ? '新建仿真方案' : 'Start a plan' }}
      </button>
      <button type="button" @click="$emit('templates')">
        <BookOpen :size="16" />{{ uiText('project.chooseTemplate') }}
      </button>
      <button type="button" @click="$emit('load')">
        <FolderOpen :size="16" />{{ uiText('project.openCase') }}
      </button>
    </div>
    <div class="example">
      <div class="label-row">
        <h3>{{ uiText('project.tryChannel') }}</h3>
        <span>{{ uiText('project.channelSection', {width:40, height:10}) }}</span>
      </div>
      <svg class="channel" viewBox="0 0 340 76" aria-hidden="true">
        <rect x="2" y="4" width="336" height="68" fill="#eaf5ff" />
        <path d="M2 4H338 M2 72H338" stroke="#6686a9" stroke-width="3"/>
        <g v-for="i in 3" :key="i" :transform="`translate(14 ${i * 17 + 4})`">
          <path :d="`M0 0H${speed * 3000}m-5 -4l5 4-5 4`" fill="none" stroke="#087f86" stroke-width="2" />
        </g>
        <text x="315" y="44" text-anchor="end" fill="#154875" font-size="19" font-weight="600">{{ uiText('project.flowValue', {flow}) }}</text>
      </svg>
      <label class="label-row" for="first-inlet-speed">
        {{ uiText('project.demoSpeed') }} <strong>{{ speed.toFixed(3) }} m/s</strong>
      </label>
      <input id="first-inlet-speed" v-model.number="speed" type="range" min="0.005" max="0.04" step="0.005"
             :aria-valuetext="`${speed.toFixed(3)} m/s, ${flow} L/min`" />
      <div class="label-row">
        <output for="first-inlet-speed" class="sr-only">{{ uiText('project.flowValue', {flow}) }}</output>
        <span>{{ uiText('project.demoScope') }}</span>
        <a v-if="!isVsCodeMode" :href="`./demos.html?lang=${locale}&speed=${speed}#channel`" target="_blank" rel="noopener">
          {{ uiText('project.allDemos') }}<ArrowUpRight :size="14" />
        </a>
      </div>
    </div>
  </div>
</template>

<style scoped>
.first-project { margin:auto; width:min(100%, 400px); color:#162e4b; background:white; border:1px solid #d9e3ee; border-radius:10px; overflow:hidden; }
h2 { font-size:20px; font-weight:650; margin:22px 18px 16px; }
.choices { display:flex; flex-wrap:wrap; justify-content:center; gap:8px; padding:0 16px 22px; }
button, a { display:inline-flex; align-items:center; justify-content:center; gap:6px; font-weight:550; }
button { min-height:36px; border-radius:5px; border:1px solid #c5d4e7; padding:6px 12px; font-size:13px; }
button:hover { background:#eff6ff; }
.create { background:#245ccc; color:white; border-color:#245ccc; }
.create:hover { background:#1749b1; }
.example { padding:16px 21px; border-top:1px solid #e1e9f1; background:#fafcfe; }
h3 { font-weight:600; font-size:14px; }
.label-row { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; color:#334760; text-align:left; font-size:12px; }
.label-row span { color:#536984; }
.channel { width:100%; margin:10px 0; font-variant-numeric:tabular-nums; }
input { width:100%; margin:2px 0 9px; height:24px; accent-color:#245ccc; cursor:pointer; }
strong { font-variant-numeric:tabular-nums; font-weight:600; }
a { color:#1d55b5; gap:2px; padding:4px 0; }
a:hover { text-decoration:underline; }
</style>
