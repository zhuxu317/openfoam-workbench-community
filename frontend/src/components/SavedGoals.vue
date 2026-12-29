<script setup>
import { ref, watch } from 'vue'
import axios from 'axios'
import EngineeringGoals from './EngineeringGoals.vue'
import { planUrl } from '../utils/caseGuide'
import { setupText as tr } from '../utils/guidedSetup'
const props=defineProps({path:String,revision:String})
const opened=ref(false), plan=ref(null), failed=ref(false)
watch([opened,()=>props.path,()=>props.revision], async ([show,path],_,cleanup)=>{
  failed.value=false
  plan.value=null
  if(!show || !path)return
  const controller=new AbortController()
  cleanup(()=>controller.abort())
  try {
    const {data}=await axios.get('/api/case/plan',{params:{case_path:path},signal:controller.signal,timeout:15000})
    if(!controller.signal.aborted){
      if(data?.status==='invalid'||!data?.document)failed.value=true
      else plan.value=data
    }
  }catch{if(!controller.signal.aborted)failed.value=true}
})
</script>
<template>
  <details v-if="path" class="saved-goals" @toggle="opened=$event.target.open">
    <summary>{{ tr('Plan goals','方案目标') }}</summary>
    <template v-if="opened">
      <span v-if="failed" role="alert">{{ tr('Could not read the saved Plan.','无法读取已保存的方案。') }}</span>
      <span v-else-if="!plan">{{ tr('Reading…','读取中…') }}</span>
      <EngineeringGoals v-else-if="plan.document.design?.goals?.length" :design="plan.document.design" :path="path" :revision="revision" readonly/>
      <span v-else>{{ tr('No saved goals','暂无已保存的目标') }}</span>
      <a :href="planUrl(path)" target="_blank" rel="noopener">{{ tr('Open Plan','打开方案') }} ↗</a>
    </template>
  </details>
</template>
<style scoped>
.saved-goals{margin:6px 0;color:#344967;font-size:14px}
summary{cursor:pointer;font-weight:600}
a{display:inline-block;color:#2058ac;margin:4px}
</style>
