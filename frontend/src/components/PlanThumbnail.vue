<script setup>
import {computed,ref,watch} from 'vue'
import axios from 'axios'
import {setupText as tr} from '../utils/guidedSetup'
import {sourceLabel} from '../lib/planGallery'
const props=defineProps({context:Object,id:String,index:Number,readonly:Boolean})
defineEmits(['edit'])
const row=ref(null),error=ref(false)
const marks=computed(()=>row.value?.packet.annotation_document?.marks?.length??0)
watch(()=>[props.context.case_path,props.context.case_revision,props.id],async ([path,,id],_,onCleanup)=>{
  const controller=new AbortController()
  onCleanup(()=>controller.abort())
  row.value=null;error.value=false
  try{
    const {data}=await axios.get('/api/case/plan/sketch',{params:{case_path:path,annotation_id:id},
      signal:controller.signal,headers:{'X-Workbench-UI':'1'}})
    if(!controller.signal.aborted)row.value={packet:{view_source:data.packet.view_source,annotation_document:data.packet.annotation_document,image_data_url:data.packet.image_data_url},current:data.base_is_current}
  }catch{if(!controller.signal.aborted)error.value=true}
},{immediate:true})
</script>
<template>
  <component :is="readonly?'div':'button'" type="button" class="plan-picture" data-testid="plan-picture" @click="!readonly&&$emit('edit',id)">
    <template v-if="row">
      <img :src="row.packet.image_data_url" alt=""/>
      <span>{{ index+1 }} · {{sourceLabel(row.packet.view_source)}} · {{marks}} {{tr('marks','处标注')}}
        <small v-if="!row.current">{{tr('Inputs changed · recheck position','算例输入已变，请复核位置')}}</small>
        <small v-else-if="!readonly">{{tr('Edit drawing','编辑图稿')}}</small>
      </span>
    </template>
    <span v-else>{{error?tr('Drawing unavailable','图稿无法读取'):tr('Loading drawing…','读取图稿中…')}}</span>
  </component>
</template>
<style scoped>
.plan-picture{display:inline-flex;align-items:center;gap:10px;max-width:100%;text-align:left;background:#fff;border:1px solid #d6e2ef;border-radius:5px;padding:5px 9px;color:#203a5a;font-size:13px}
.plan-picture img{width:94px;height:58px;object-fit:contain}
small{display:block;color:#586d87;font-size:12px}
</style>
