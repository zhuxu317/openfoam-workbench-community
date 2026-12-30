<script setup>
import SettingsPage from './SettingsPage.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
import { useSurfaces } from '../lib/surfaceSelection'
const s=useSurfaces()
const menu=computed(()=>s.menu)
const draft=computed(()=>s.edit?.drafts[s.edit.index])
const pop=ref(null), input=ref(null)
watch(menu,async m=>{
  if(!m)return
  await nextTick()
  if(!pop.value)return
  const r=pop.value.getBoundingClientRect()
  m.x=Math.max(6,Math.min(m.x,innerWidth-r.width-6))
  m.y=Math.max(6,Math.min(m.y,innerHeight-r.height-6))
  pop.value.querySelector('button')?.focus()
})
watch(draft,async d=>{if(d){await nextTick();input.value?.focus();input.value?.select()}})
function dismiss(){
  const target=menu.value?.trigger
  s.menu=null
  target?.focus({preventScroll:true})
}
function change(id){
  const ids=draft.value.member_ids
  if(ids.includes(id))ids.splice(ids.indexOf(id),1)
  else ids.push(id)
}
function menuAction(event){
  const fn=menu.value.settings
  dismiss()
  fn(event)
}
</script>

<template>
  <Teleport to="body">
    <div v-if="menu" class="fixed inset-0 z-[150]" @pointerdown.self="dismiss" @contextmenu.self.prevent="dismiss" @keydown.esc.stop.prevent="dismiss">
      <div ref="pop" data-surface-menu class="surface-dialog fixed overflow-auto" :style="{left:menu.x+'px',top:menu.y+'px'}">
        <strong class="block break-all px-1">{{ menu.group?.name || menu.id }} · {{ menu.ids.length }}</strong>
        <button v-if="menu.settings" @click="menuAction">{{ tr('Boundary actions','边界操作') }}</button>
        <template v-if="s.documentRevision && s.inventory.source!=='review'">
          <button v-if="!menu.group" @click="s.start(null,menu.ids)">{{ tr('New group','新建分组') }}</button>
          <button v-else @click="s.start(menu.group)">{{ tr('Rename or edit members','重命名或编辑成员') }}</button>
          <button v-if="s.inventory.peers.has(menu.id)" @click="s.select([menu.id,s.inventory.peers.get(menu.id)]);dismiss()">{{ tr('Select interface pair','选择接口两侧') }}</button>
          <template v-if="!menu.group">
            <button v-for="g in s.sets.filter(x=>!x.needsReview)" :key="g.group_id"
              @click="s.start(g,menu.ids.every(id=>g.member_ids.includes(id))?g.member_ids.filter(id=>!menu.ids.includes(id)):g.member_ids.concat(menu.ids))">
              {{ menu.ids.every(id=>g.member_ids.includes(id))?tr('Remove from','从组移除'):tr('Add to','加入分组') }} · {{ g.name }}
            </button>
            <button @click="s.ask($event.currentTarget,menu.ids)">{{ tr('Ask Codex','询问 Codex') }}</button>
          </template>
        </template>
        <template v-if="s.mapped && !menu.group?.needsReview">
          <button @click="s.visible(menu.ids,!menu.ids.every(id=>s.visibility[id]));dismiss()">
            {{ menu.ids.every(id=>s.visibility[id])?tr('Hide','隐藏'):tr('Show','显示') }}
          </button>
          <button @click="s.isolate(menu.ids);dismiss()">{{ s.isolation?tr('Restore','恢复显示'):tr('Isolate','隔离显示') }}</button>
        </template>
        <button v-if="menu.group" @click="s.remove(menu.group);dismiss()">{{ tr('Delete selection','删除选择集') }}</button>
        <button @click="dismiss">{{ tr('Cancel','取消') }}</button>
      </div>
    </div>
  </Teleport>
  <SettingsPage v-if="s.edit || s.request" auto-show panel-role="dialog"
    :resume-label="tr('Selection group','选择组')" :aria-label="tr('Selection group','选择组')"
    @close="!s.busy && s.close()">
    <div class="surface-dialog surface-form" data-surface-editor @keydown.esc.prevent.stop="!s.busy && s.close()">
      <template v-if="draft">
        <nav v-if="s.edit.drafts.length>1" class="flex flex-wrap gap-1">
          <button v-for="(row,i) in s.edit.drafts" :key="i" :aria-pressed="s.edit.index===i" @click="s.show(i)">{{ row.name }} · {{ row.member_ids.length }}</button>
        </nav>
        <label>{{ tr('Selection group','选择组') }} · {{ draft.member_ids.length }}
          <input ref="input" v-model="draft.name" maxlength="80" class="w-full border p-1" :disabled="s.busy" @keydown.enter.prevent="!$event.isComposing && s.save()" />
        </label>
        <p v-if="draft.basis" class="text-xs text-slate-600">{{ tr('Suggested basis','建议依据') }} · {{ draft.basis }}</p>
        <p v-if="draft.unresolved" class="text-xs text-amber-800">{{ tr('Unresolved','待核对') }} · {{ draft.unresolved }}</p>
        <label v-for="id in new Set([...s.inventory.index.keys(),...draft.member_ids])" :key="id" class="flex gap-1 items-center font-mono break-all">
          <input type="checkbox" :checked="draft.member_ids.includes(id)" :disabled="s.busy" @change="change(id)"/>
          {{ id }}
          <span v-if="!s.inventory.index.has(id)" class="text-amber-800">{{ tr('Missing','缺失') }}</span>
          <span v-else-if="s.inventory.index.get(id).issues.length" class="text-amber-800">{{ tr('Review','待核对') }}</span>
        </label>
      </template>
      <template v-else>
        <label>{{ tr('Paste proposed JSON for review','粘贴建议 JSON 进行核对') }}
          <textarea v-model="s.request.input" rows="4" maxlength="16384" class="block w-full border p-1" />
        </label>
        <small class="select-all break-all">{{ s.request.id }}</small>
      </template>
      <p v-if="s.error" class="text-amber-800" role="alert">{{ s.error }}</p>
      <div class="sticky bottom-0 bg-white flex justify-end gap-1 border-t pt-1">
        <button :disabled="s.busy" @click="s.close">{{ tr('Cancel','取消') }}</button>
        <button v-if="s.edit" :disabled="s.busy || !s.documentRevision || s.inventory.source==='review'" class="text-blue-700" @click="s.save">
          {{ s.edit.drafts.length>1?tr('Save all selections','保存所有选择组'):tr('Save selection','保存选择组') }}
        </button>
        <button v-else class="text-blue-700" @click="s.importReply">{{ tr('Preview','预览') }}</button>
      </div>
    </div>
  </SettingsPage>
</template>

<style scoped>
.surface-dialog{width:min(278px,94vw);max-height:70vh;background:white;border:1px solid #afc2da;border-radius:6px;padding:9px;color:#1e293b;font-size:13px;overflow-wrap:anywhere}
.surface-form{width:100%;max-height:none;border:0;padding:0}.surface-dialog label{min-height:25px}
.surface-dialog button{display:block;text-align:left;padding:5px 6px;min-height:30px}
.surface-dialog button:hover,.surface-dialog button[aria-pressed=true]{background:#eff6ff}
[data-surface-menu] button{width:100%}
</style>
