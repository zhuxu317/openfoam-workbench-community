<script setup>
import { computed, ref } from 'vue'
import { ArrowRight, BookOpen, Check, ChevronRight, ScanEye } from '@lucide/vue'
import { projectTutorials, tutorialFor } from '../lib/projectTutorials.js'
import { setupText as tr } from '../utils/guidedSetup.js'

const props = defineProps({ activeId: { type: String, default: '' } })
const emit = defineEmits(['choose'])
const selected = ref(projectTutorials[0].id)
const current = computed(() => tutorialFor(props.activeId || selected.value))
</script>

<template>
  <section v-if="current" class="project-lessons" :class="{ compact: activeId }" data-testid="project-tutorials"
    :aria-label="tr('Project tutorials', '项目教程')">
    <template v-if="!activeId">
      <h2><BookOpen :size="17" />{{ tr('Start with a tutorial', '从教程开始') }}</h2>
      <div class="choices" role="group" :aria-label="tr('Choose a tutorial', '选择教程')">
        <button v-for="lesson in projectTutorials" :key="lesson.id" type="button" class="choice"
          :data-tutorial="lesson.id" :aria-pressed="lesson.id === selected" @click="selected = lesson.id">
          <svg viewBox="0 0 240 136" fill="none" stroke-linejoin="round" stroke-linecap="round"
            aria-hidden="true" :class="lesson.model">
            <g v-if="lesson.model === 'cooling'">
              <path d="M39 81 135 38 215 80 121 126Z" fill="#d2e1eb" />
              <path d="M49 73 134 34 205 69 120 109Z" fill="#a2b8ca" />
              <path d="M49 73V82L120 118V109Z" fill="#637e99" />
              <path d="M205 69V78L120 118V109Z" fill="#476582" />
              <path d="M73 94 103 109V114L73 99Z" fill="#f6813a" />
              <g v-for="n in 14" :key="n" :transform="'translate(' + (135 - 6*n) + ' ' + (33 + 2.76*n) + ')'">
                <path d="M0 0V-26L71 9V35Z" fill="#779bb7" />
                <path d="M71 35V9L74 7.6V33.6Z" fill="#3a668b" />
                <path d="M0 -26 3 -27.4 74 7.6 71 9Z" fill="#daeaf5" stroke="#54809e" stroke-width=".5" />
              </g>
              <g v-for="i in 3" :key="i" :transform="'translate(' + (16*i - 10) + ' ' + (32 - 6*i) + ')'">
                <path d="M0 0 26 13M24 7 27 13 20 14" stroke="#028686" stroke-width="2.3" />
              </g>
              <path d="M168 98 201 115m-3-7 4 7-8 1M186 90l33 17m-3-7 4 7-8 1" stroke="#208ca0" stroke-width="2.3" />
              <path d="M72 109v12m11-8v12m11-7v12" stroke="#d46521" stroke-width="2.6" />
            </g>
            <g v-else-if="lesson.model === 'mixer'" transform="translate(120 68)">
              <circle r="57" fill="#d7e5fc" stroke="#496c9f" stroke-width="2"/>
              <circle r="40" fill="#f3f8ff" stroke="#4684bd" stroke-width="1.5" stroke-dasharray="4 4"/>
              <g v-for="i in 4" :key="i" :transform="'rotate(' + (i*90 + 28) + ')'">
                <path d="M0 -4H32V4H0Z" fill="#4975ac" stroke="#265286" stroke-width="1.3" />
                <path d="M9 -2H30" stroke="#a3bee5" stroke-width="1.2" />
              </g>
              <circle r="9.1" fill="#264975" /><circle r="4" fill="#bbcfea" />
              <path d="M-46 -15A48 48 0 0 1 22 -43M46 15A48 48 0 0 1 -22 43" stroke="#1769bb" stroke-width="2.4"/>
              <path d="M24 -42 17 -50 14 -41Z M-24 42 -17 50 -14 41Z" fill="#1769bb" />
            </g>
            <g v-else-if="lesson.model === 'backward_step'">
              <path d="M14 27H226V109H90V78H14Z" fill="#d5ecf3" />
              <path d="M14 27H226M14 78H90V109H226" stroke="#406785" stroke-width="4" />
              <path d="M14 78H90V109H14Z" fill="#7294ad" fill-opacity=".35" />
              <g stroke="#1c819c" stroke-width="2.2">
                <path d="M18 41H90Q115 41 144 45T218 49M18 53H80C158 53 141 68 218 68M18 65H78C155 65 145 89 218 89"/>
                <path v-for="y in [49,68,89]" :key="y" :transform="'translate(218 '+y+')'" d="M-6 -5 0 0 -6 5"/>
              </g>
              <path d="M101 86C110 73 149 94 138 99C130 103 106 100 101 93L108 92M101 93 104 99" stroke="#dc823b" stroke-width="2.3" />
            </g>
            <g v-else-if="lesson.model === 'car_aero'">
              <path d="M30 103H209L225 115H17Z" fill="#dae2ef" />
              <g stroke="#488fc3" stroke-width="1.8">
                <path d="M13 49C76 49 69 24 115 24S180 46 225 46M13 62C80 62 70 34 115 34S160 59 225 59M14 76H35M14 87H29"/>
                <path d="M218 42 225 46 218 50 M218 55 225 59 218 63" />
              </g>
              <path d="M35 93V84Q35 72 47 70L71 65 93 48Q97 45 106 45H134Q144 45 153 53L170 67 194 72Q201 73 201 83V99H35Z" fill="#417aae" stroke="#225782" stroke-width="1.4" />
              <path d="M77 65 98 50H117V65ZM122 50H135Q143 50 158 65H122Z" fill="#d8f0f6" />
              <path d="M39 91H197V99H39Z" fill="#2e557e"/>
              <path d="M118 68V90M78 70H161M129 74H138" stroke="#96b6d9" stroke-width="1.5"/>
              <path d="M36 82 46 81V76L38 77Z" fill="#ffe8a4"/>
              <path d="M194 78H201V84H194Z" fill="#d06032"/>
              <g v-for="x in [69,169]" :key="x" :transform="'translate('+x+' 94)'">
                <circle r="15" fill="#253953"/><circle r="9" fill="#aac2d8"/><circle r="4.5" fill="#496884"/>
              </g>
            </g>
            <g v-else-if="lesson.model === 'channel'" transform="translate(0 5)">
              <path d="M37 43 70 27 208 69 174 86Z" fill="#d1e5f7" stroke="#57739e"/>
              <path d="M37 43 174 86V103L37 60Z" fill="#91b5d5" stroke="#57739e"/>
              <path d="M174 86 208 69V86L174 103Z" fill="#3c76ae"/>
              <path d="M37 43 70 27V44L37 60Z" fill="#17877d" fill-opacity=".7"/>
              <g v-for="i in 3" :key="i" :transform="'translate('+ (i*9)+' '+(9-i*4.6)+')'" stroke="#047e79" stroke-width="2">
                <path d="M5 39 71 59 M66 52 71 59 63 62"/>
              </g>
              <path d="M98 54 162 74 M98 62 162 82" stroke="#318aa7" stroke-width="1.5"/>
              <path d="M187 85 220 95 M212 88 220 95 210 98" stroke="#305f9a" stroke-width="2.5"/>
            </g>
            <g v-else transform="translate(18 0)">
              <path d="M15 109 72 81 191 105 125 134Z" fill="#e6dccc"/>
              <g v-for="i in 4" :key="i" :transform="'translate(' + (i%2 ? 30 : 95) + ' ' + (i>2 ? 80 : 24) + ')'">
                <path d="M0 0 26 -13 76 -3 50 10Z" fill="#ecc79c" />
                <path d="M50 10 76 -3V31L50 44Z" fill="#a56b43" />
                <path d="M0 0 50 10V44L0 34Z" fill="#d99558" />
                <path d="M23 5 49 -8 54 -7 28 6V39L23 38Z" fill="#f4d5a6" />
              </g>
              <path d="M94 112C75 100 81 83 86 76Q86 84 93 86C104 69 87 60 101 41C102 60 118 69 110 82L121 71C130 95 119 112 106 115Z" fill="#e95422" />
              <path d="M101 114C87 105 91 96 94 92L99 98Q108 88 105 77C122 95 111 112 101 114Z" fill="#ffce66" />
            </g>
          </svg>
          <span class="label"><strong>{{ lesson.title }}</strong><span>{{ lesson.scope }}</span></span>
          <Check v-if="selected === lesson.id" class="selected-mark" :size="16" aria-hidden="true"/>
        </button>
      </div>
      <div class="example" aria-live="polite">
        <p>{{ current.brief }}</p>
        <button type="button" class="choose" data-testid="use-project-tutorial" @click="emit('choose',current)">
          {{ tr('Plan with this tutorial','用此教程规划') }} <ArrowRight :size="16"/>
        </button>
      </div>
    </template>
    <details :key="activeId" class="guide">
      <summary>
        <ChevronRight :size="15" aria-hidden="true" />
        {{ activeId ? current.title : tr('Steps and checks','操作步骤与核对要点') }}
        <span v-if="activeId">{{ current.scope }}</span>
      </summary>
      <ol>
        <li v-for="(step,i) in current.steps" :key="i"><span>{{ i+1 }}</span>{{ step }}</li>
      </ol>
      <p class="check"><ScanEye :size="17" /> {{ current.check }}</p>
    </details>
  </section>
</template>

<style scoped>
.project-lessons{container-type:inline-size;font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:#1d3552;min-width:0}
.project-lessons *{box-sizing:border-box;min-width:0}
.project-lessons h2,.project-lessons p{margin:0}
.project-lessons h2{display:flex;align-items:center;gap:7px;font-size:16px;font-weight:600;margin-bottom:13px}
.project-lessons h2 svg{color:#3969ab}
.choices{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px}
.project-lessons button,.guide summary{cursor:pointer}
.choice{display:flex;position:relative;flex-direction:column;align-items:stretch;padding:0;line-height:1.45;text-align:left;background:white;color:#1b334c;border:1px solid #cdd8e6;border-radius:8px;font:inherit;overflow:hidden}
.choice:hover{border-color:#7196c8}
.choice[aria-pressed=true]{border-color:#2c65cf;box-shadow:inset 0 0 0 1px #2c65cf;color:#174baa}
.choice svg:first-child{display:block;width:100%;height:auto;background:#f1f6fb}
.choice[aria-pressed=true] svg:first-child{background:#ecf4ff}
.choice .label{display:flex;flex-direction:column;gap:3px;font-size:13px;color:#536782;padding:10px 12px}
.choice .label strong{font-size:14px;color:#1d3552;font-weight:600}
.choice[aria-pressed=true] .label strong{color:#194ea7}
.selected-mark{position:absolute;top:8px;right:8px;color:#fff;border-radius:50%;background:#225ec5;padding:2px;width:19px;height:19px;stroke-width:3}
.example{display:flex;justify-content:space-between;align-items:center;gap:18px;padding:15px 0 11px}
.choose{display:inline-flex;justify-content:center;align-items:center;gap:8px;flex:none;color:white;font:inherit;font-weight:500;padding:8px 15px;border-radius:6px;border:1px solid #275fc3;background:#275fc3}
.choose:hover{background:#1d4fa8}
.guide{border-top:1px solid #dfe6ef}
.compact .guide{border:1px solid #dfe6ef;border-radius:6px}
.guide summary{display:flex;align-items:center;gap:6px;list-style:none;font-size:13px;font-weight:550;color:#28578c;padding:9px 0}
.compact .guide summary{padding:9px 12px;background:#f7f9fc;border-radius:6px}
.guide summary::-webkit-details-marker{display:none}
.guide[open] summary svg{transform:rotate(90deg)}
.guide summary span{margin-left:auto;font-weight:400;color:#516580;text-align:right}
.guide ol{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 18px;list-style:none;padding:8px 10px 12px;margin:0}
.guide li,.check{display:flex;align-items:flex-start;gap:8px;line-height:1.6;font-size:13px}
.guide li span{flex:none;display:inline-grid;place-items:center;border-radius:50%;background:#edf3fe;color:#204f94;width:21px;height:21px;font-weight:600}
.guide svg{flex:none}
.check{padding:8px 10px 12px;color:#45627c}
.check svg{color:#27665c;margin:2px}
.project-lessons button:focus-visible,.guide summary:focus-visible{outline:2px solid #2760d0;outline-offset:3px}
@container(max-width:930px){
  .choices{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  .choice{flex-direction:row;align-items:center}
  .choice svg:first-child{width:32%;flex:none;min-height:74px}
  .choice .label{padding:7px 9px;gap:1px}
  .choice .label strong{font-size:13px}
  .selected-mark{top:5px;left:5px;width:16px;height:16px}
}
@container(max-width:740px){
  .choices{grid-template-columns:repeat(2,minmax(0,1fr))}
  .guide ol{grid-template-columns:1fr}
}
@container(max-width:560px){
  .example{flex-direction:column;align-items:stretch;gap:12px}
  .choices{grid-template-columns:1fr}
  .choice svg:first-child{width:86px;min-height:0;height:56px}
  .choice .label{padding:5px 10px;flex-wrap:wrap}
  .choice .label strong{font-size:14px}
  .guide summary{min-height:42px}
}
</style>
