<script setup>
import { computed, ref, watch } from 'vue'
import { Activity, CheckCircle2, ChevronDown, Clock3, AlertCircle, RefreshCw } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { clock, progressLabel, progressState } from '../lib/briefReview'

const props=defineProps({events:Array,now:Number,state:String,checking:Boolean,checked:Boolean,offline:Boolean})
defineEmits(['check'])
const expanded=ref(false)
const info=computed(()=>progressState(props.events,props.now))
const last=computed(()=>info.value?.last)
const attention=computed(()=>props.offline || info.value?.quiet || ['blocked','needs_input'].includes(last.value?.kind))
const title=computed(()=>{
  if(props.offline)return tr('Connection interrupted · keeping your draft','连接中断，已保留草稿')
  if(props.state==='expired')return tr('Link expired. Share again to continue.','本轮连接已失效，请重新发起讨论')
  if(last.value?.kind==='received')return progressLabel(last.value,tr)
  if(props.state==='chat'&&last.value?.kind==='shared')return tr('Copy the request to Codex below','未连接批注，请在下方复制需求到 Codex')
  if(props.state==='sent'&&last.value?.kind==='shared')return tr('Waiting for Codex to read the request','等待 Codex 读取，请确认批注已发送')
  return progressLabel(last.value,tr)||tr('Sharing this draft…','正在共享本页草稿…')
})
const extra=computed(()=>({
  needs_input:tr('Reply in Codex','请在 Codex 回复'),
  blocked:tr('Blocked','需要处理'),
})[last.value?.kind])
watch(()=>props.events[0]?.at,()=>{expanded.value=false})
</script>
<template>
  <div class="progress-box" :class="{attention}" data-testid="draft-activity">
    <div class="event">
      <component :is="attention ? AlertCircle : last?.kind==='received'?CheckCircle2:Activity" :size="17"/>
      <div class="message">
        <strong role="status" data-testid="draft-status"><template v-if="extra">{{extra}} · </template>{{title}}</strong>
        <span v-if="info" class="time"><Clock3 :size="13"/>{{tr('Elapsed','用时')}} {{clock(info.duration)}}
          <template v-if="info.quiet"> · {{clock(info.since)}} {{tr('since last update','未收到新进度')}}</template>
        </span>
        <span v-if="checked&&!offline" class="ok">{{tr('Page connected','页面连接正常')}}</span>
      </div>
      <button v-if="(attention||last?.kind==='shared')&&state!=='expired'" :disabled="checking" @click="$emit('check')" data-testid="check-discussion"><RefreshCw :size="14"/>{{tr('Check connection','检查连接')}}</button>
      <button v-if="events.length" @click="expanded=!expanded" :aria-expanded="expanded" data-testid="progress-history">{{tr('Activity','进度记录')}}<ChevronDown :size="15" :style="expanded?'transform:rotate(180deg)':''"/></button>
    </div>
    <ol v-if="expanded">
      <li v-for="(event,i) in events" :key="i">
        <time>{{clock(Math.max(0,Math.floor((event.at-events[0].at)/1000)))}}</time>
        <span>{{progressLabel(event,tr)}}</span>
      </li>
    </ol>
  </div>
</template>
<style scoped>
.progress-box{background:#f3f7fd;color:#244776;border:1px solid #d9e5f4;border-radius:6px;padding:8px 12px;overflow-wrap:anywhere}
.progress-box.attention{color:#7a4a10;background:#fff8ea;border-color:#f1d9ae}
.event,.message,.time,button,li{display:flex;align-items:center;gap:8px}
.event,.message{flex-wrap:wrap}.message{flex:1 1 210px;gap:4px 12px;min-width:0}
strong{font-weight:600}.time,time{font-variant-numeric:tabular-nums;font-size:12px}.time{gap:4px}.ok{color:#06765c;font-size:12px}
button{background:transparent;color:#2254ab;cursor:pointer;font-size:13px;gap:4px;padding:5px 0;min-height:30px}
button:hover{text-decoration:underline}svg{flex-shrink:0}
ol{margin:8px 0 0;list-style:none;border-top:1px solid #dbe4ef;padding:7px 0 0 24px;max-height:168px;overflow:auto}
li{align-items:baseline;font-size:13px;padding:4px 0;gap:15px}time{color:#52637c}
@media(pointer:coarse){button{min-height:44px}}
</style>
