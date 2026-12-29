<script setup>
import WorkspaceIcon from './WorkspaceIcon.vue'
import { Check, TriangleAlert } from '@lucide/vue'
import { computed, onBeforeUnmount } from 'vue'
import { ChevronDown, ChevronRight, Ellipsis, Eye, EyeOff, Plus } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { useSurfaces } from '../lib/surfaceSelection'

const props = defineProps({
  place: {type:String, required:true}, overviewLabel:String, overviewActive:Boolean,
})
const emit = defineEmits(['settings','overview','source'])
const s = useSurfaces()
const tree = computed(() => props.place === 'tree')
const focused = computed(() => !tree.value || !!s.preview || s.inventory.index.has(s.current))
const active = computed(() => new Set(focused.value ? s.shown : []))
const source = computed(() => s.mapped ? tr('Mesh surfaces','网格表面')
  : s.inventory.source === 'plan' ? tr('Planned surfaces','计划表面') : tr('Mapping needs review','映射待核对'))
const sections = computed(() => {
  const result = new Map()
  for (const row of s.inventory.rows) {
    if (!result.has(row.region)) result.set(row.region, [])
    result.get(row.region).push(row)
  }
  return [...result]
})
let press, suppressed = false
function patchLabel(row) {
  const peer = s.inventory.peers.get(row.id)
  return [row.id, row.mesh_face_count && row.mesh_face_count + tr(' faces',' 个面'), peer,
    ...(row.issues || [])].filter(Boolean).join(' · ')
}
function cancel() {
  if (press) { clearTimeout(press.timer); press.events.abort() }
  press = null
}
function begin(event) {
  cancel()
  suppressed = false
  if (event.button || !event.isPrimary) return
  const target = event.currentTarget
  const events = new AbortController()
  for (const type of ['scroll','wheel','blur','dragstart','pointercancel']) {
    window.addEventListener(type,cancel,{capture:true, signal:events.signal})
  }
  press = {events, x:event.clientX, y:event.clientY, timer:setTimeout(() => {
    const {x,y} = press
    cancel()
    if (!target.contains(document.elementFromPoint(x,y))) return
    suppressed = true
    target.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true, cancelable:true, clientX:x,clientY:y}))
  },500)}
}
function moved(event) {
  if (press && Math.hypot(event.clientX-press.x,event.clientY-press.y) >= 8) { suppressed = true; cancel() }
}
onBeforeUnmount(cancel)
function choose(event, id) {
  if (suppressed && event.detail) { suppressed = false; return }
  s.select([id], s.multi || event.ctrlKey || event.metaKey)
}
function open(event, id) {
  cancel()
  s.menuFor(event,id)
  if (tree.value && s.menu) s.menu.settings = e => emit('settings', e, id)
}
function fold(key) {
  s.collapsed = s.collapsed.includes(key) ? s.collapsed.filter(x=>x!==key) : [...s.collapsed,key]
}
function toggle(ids) {
  s.visible(ids, !ids.every(k=>s.visibility[k]))
}
function drop(event,group) {
  const id=event.dataTransfer.getData('application/x-ofw-surface')
  if (s.inventory.index.has(id) && !group.needsReview)
    s.start(group,group.member_ids.concat(s.chosen.includes(id)?s.chosen:[id]))
}
</script>

<template>
  <div class="surface-list" :data-surfaces="place" :data-focused="focused" @keydown.esc="cancel"
       @keydown.meta.g.prevent="s.start()" @keydown.ctrl.g.prevent="s.start()">
    <div class="surface-tools">
      <button v-if="tree" class="overview" :title="overviewLabel+' · '+source" :aria-label="overviewLabel"
        :aria-current="overviewActive?'page':undefined" @click="emit('overview')" @dblclick.stop.prevent="emit('source')"
        :class="{'text-amber-800':s.inventory.source==='review'}">{{ source }}</button>
      <span v-else class="mr-auto" :class="{'text-amber-800':s.inventory.source==='review'}">{{ source }}</span>
      <button v-if="s.isolation" @click="s.isolate([])">{{ tr('Show previous','恢复显示') }}</button>
      <button v-if="s.undo" :disabled="s.busy" @click="s.undoLast">{{ tr('Undo','撤销') }}</button>
      <button v-if="tree && s.inventory.source!=='review'" class="multi" :aria-pressed="s.multi"
        :title="tr('Select multiple surfaces','选择多个表面')" @click="s.multi=!s.multi">
        {{ tr('Multi','多选') }}
      </button>
      <button v-if="!tree && s.documentRevision && s.inventory.source!=='review'" data-new-set
        :title="tr('Create selection group','新建选择组')" :aria-label="tr('Create selection group','新建选择组')"
        :disabled="s.busy || !!s.edit || !!s.request" @click="s.start()"><Plus :size="14" /></button>
    </div>
    <div v-for="[region, rows] in sections" :key="region">
      <div class="region-line" :class="{path:rows.some(row=>active.has(row.id))}">
        <button class="grow min-w-0 gap-1" :title="region" :aria-expanded="!s.collapsed.includes(region)" @click="fold(region)">
          <component :is="s.collapsed.includes(region)?ChevronRight:ChevronDown" :size="13" />
          <WorkspaceIcon :name="region" />
          <span class="truncate">{{ region }}</span>
          <span v-if="s.collapsed.includes(region) && rows.some(r=>r.issues?.length)" class="text-amber-700">!</span>
        </button>
        <button v-if="s.mapped" :aria-label="tr('Toggle region ','切换区域显示 ')+region" @click="toggle(rows.map(r=>r.id))">
          <component :is="rows.some(p=>s.visibility[p.id])?Eye:EyeOff" :size="13"/>
        </button>
      </div>
      <template v-if="!s.collapsed.includes(region)">
        <div v-for="row in rows" :key="row.id" class="surface-row" :class="{chosen:active.has(row.id)}">
          <button v-if="s.mapped && !tree" role="checkbox" :aria-checked="!!s.visibility[row.id]"
            :aria-label="tr('Show ','显示 ')+row.id" @click="toggle([row.id])">
            <component :is="s.visibility[row.id]?Eye:EyeOff" :size="13"/>
          </button>
          <button :data-testid="tree?'reviewed-boundary':undefined" :data-region="region" :data-patch-name="row.name"
            :title="patchLabel(row)" :aria-label="row.id" aria-haspopup="menu"
            :aria-pressed="s.shown.includes(row.id)" :aria-current="tree && s.current===row.id?'page':undefined"
            class="flex-1 min-w-0 text-xs" :draggable="!!s.documentRevision"
            @pointerdown="begin($event)" @pointermove="moved" @pointerup="cancel" @pointercancel="cancel"
            @dragstart="cancel(); $event.dataTransfer.setData('application/x-ofw-surface',row.id)"
            @click="choose($event,row.id)" @contextmenu.prevent.stop="open($event,row.id)"
            @keydown.shift.f10.prevent.stop="open($event,row.id)">
            <WorkspaceIcon v-if="tree" :name="s.inventory.peers.has(row.id) ? 'interface' : row.mesh_patch_type === 'wall' ? 'wall' : row.name" />
            <span class="truncate">{{ row.name }}</span>
            <span v-if="row.issues.length" class="review-mark" :title="patchLabel(row)" :aria-label="tr('Review','待核对')"><TriangleAlert :size="13" /></span>
            <Check v-if="tree && active.has(row.id)" :size="13" aria-hidden="true"/>
          </button>
          <button class="dots" :aria-label="tr('More ','更多 ')+row.id" @click="open($event,row.id)"><Ellipsis :size="14"/></button>
        </div>
      </template>
    </div>
    <div v-if="s.sets.length" class="my-groups">
      <button class="group-label gap-1" :aria-expanded="!s.collapsed.includes('/my')" @click="fold('/my')">
        <component :is="s.collapsed.includes('/my')?ChevronRight:ChevronDown" :size="13"/>{{ tr('My Groups','我的分组') }}
      </button>
      <template v-if="!s.collapsed.includes('/my')">
        <div v-for="g in s.sets" :key="g.group_id" data-surface-group class="flex items-center gap-1"
             @dragover.prevent @drop.prevent="drop($event,g)" @contextmenu.prevent.stop="s.menuFor($event,null,g)">
          <button class="min-w-0 flex-1 gap-1" :title="g.member_ids.join(' · ')"
            @keydown.shift.f10.prevent.stop="s.menuFor($event,null,g)"
            @pointerdown="begin" @pointermove="moved" @pointerup="cancel" @pointercancel="cancel"
            @click="!($event.detail && suppressed) && (g.needsReview?s.start(g):s.select(g.member_ids))">
            <span class="truncate">{{ g.name }}</span><span class="text-slate-500">{{ g.member_ids.length }}</span>
            <span v-if="g.needsReview" class="text-amber-700">{{ tr('Review','待核对') }}</span>
          </button>
          <button :aria-label="tr('Edit ','编辑 ')+g.name" @click="s.menuFor($event,null,g)"><Ellipsis :size="14"/></button>
        </div>
      </template>
    </div>
    <p v-if="s.error && !s.edit && !s.request" role="alert" class="text-amber-800">{{ s.error }}</p>
  </div>
</template>

<style scoped>
.surface-list {
  --row:var(--tree-target,26px);
  --key:var(--tree-key,25px);
  --left:0px;
  min-width:0; max-width:100%; font-size:12px; color:#506279;
}
.surface-list[data-surfaces=tree] { --left:13px; font-size:13px; color:inherit }
.surface-list:not([data-surfaces=tree]) { width:218px; max-width:min(46vw,100%) }
.surface-list button { display:flex; align-items:center; min-height:var(--row); text-align:left; line-height:1.32 }
.surface-list button:not(.grow,.flex-1,.overview) { justify-content:center; min-width:var(--key) }
.region-line,.surface-row,.surface-tools { display:flex; align-items:center; padding:0 4px 0 var(--left) }
.surface-tools { flex-wrap:wrap; color:#506279; font-size:12px; gap:0 5px }
.multi { border-radius:3px; padding:0 4px }
.multi[aria-pressed=true] { color:#184eb5; background:#dce8ff; font-weight:600 }
.overview { flex:auto; padding-left:12px; min-width:0 }
.region-line,.group-label { font-size:12px; font-weight:500; color:#506279; margin-top:2px }
.region-line button,.group-label { min-height:max(26px,var(--key)) }
.region-line svg,.group-label svg { width:15px; margin:0 3px; flex:none }
.region-line.path { color:#184eb5; font-weight:650 }
.surface-row { padding-left:20px }
[data-surfaces=tree] .surface-row { padding-left:36px; background-image:linear-gradient(#dbe5f0,#dbe5f0); background-size:1px 100%; background-position:24px; background-repeat:no-repeat }
.surface-row button,[data-surface-group] button { touch-action:pan-y; user-select:none; -webkit-touch-callout:none }
.review-mark { margin-left:auto; flex:none; width:18px; color:#8a5000; font-weight:700; text-align:center }
.my-groups { padding:2px 4px 0 var(--left); margin-top:5px; border-top:1px solid #dce3eb }
[data-surface-group] { padding-left:25px }
.surface-tools button:hover,.group-label:hover,.region-line:hover,[data-surface-group]:hover,
.surface-row:is(:hover,:focus-within) { background:var(--tree-hover,#e5ebf3) }
.surface-row.chosen,.surface-tools:has([aria-current=page]) {
  color:#184eb5; background:var(--tree-selected,#e4f1ff); font-weight:600;
}
.surface-row [data-region] { gap:5px }
.surface-row [data-region] svg { flex:none }
.surface-row .review-mark { color:#9a5100 }
.surface-tools [aria-current=page] { color:inherit }
.surface-list .surface-tools:has([aria-current=page]) button:hover,.surface-row.chosen button:not([data-region]):hover { background:#cddfff }
.surface-list .chosen button:focus-visible,.surface-tools [aria-current=page]:focus-visible { outline:2px solid #245acf; outline-offset:-3px }
@container simulation-tree (max-width:225px) {
  .surface-list[data-surfaces=tree] { --left:7px }
  [data-surfaces=tree] .surface-row { padding-left:34px }
}
@media (hover:hover) {
  .surface-row:not(:hover,:focus-within,.chosen) .dots { opacity:0 }
}
@media (pointer:coarse) {
  .surface-list { --row:44px; --key:44px }
}
</style>
