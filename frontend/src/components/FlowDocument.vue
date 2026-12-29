<script setup>
import { computed, defineAsyncComponent, provide, shallowRef, ref, watch } from 'vue'
import axios from 'axios'
import { caseGuideUrl } from '../utils/caseGuide'
import { flowKey, useExternalFlow, hasCad } from '../lib/externalFlow'
import { setupText as tr } from '../utils/guidedSetup'
import ExternalFlowEditor from './ExternalFlowEditor.vue'
import InteractiveDesign from './InteractiveDesign.vue'

const FlowPreview = defineAsyncComponent(() => import('./FlowPreview.vue'))
const path = new URLSearchParams(location.search).get('flow_plan')
const geometry = shallowRef(null)
const context = shallowRef(null)
const editing = ref(false)
const error = ref('')
const flow = useExternalFlow(computed(()=>geometry.value))
provide(flowKey, flow)
document.title = 'Simulation Plan · ' + path.split('/').pop()
async function read() {
  try {
    const {data}=await axios.get('/api/case/plan/interactive',{params:{case_path:path}})
    if(data.plan.status==='invalid')throw Error(data.plan.detail)
    context.value=data
    if(data.observed.cad_revision && (['general','car_aero'].includes(data.observed.initial.model)||data.plan.document.external_flow) && !geometry.value) {
      const result=await axios.get('/api/geometry-studio/flow-context',{params:{case_path:path}})
      if(hasCad(result.data))geometry.value={case_path:path,params:result.data}
    }
  }catch(e){error.value=String(e.response?.data?.detail || e.message)}
}
function saved(data) {
  context.value=data
  if(geometry.value&&!flow.dirty)flow.reload()
}
watch(()=>flow.saved?.revision,rev=>{
  if(rev && context.value && rev!==context.value.plan.revision)read()
})
read()
</script>
<template>
  <main>
    <header>
      <h1>{{ tr('Simulation Plan','仿真方案') }} · {{ path.split('/').pop() }}</h1>
      <a :href="caseGuideUrl(path)+'&download=true'">{{ tr('Download read-only HTML','下载只读 HTML') }}</a>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <article v-if="geometry" :inert="editing&&!flow.dirty">
      <ExternalFlowEditor />
      <FlowPreview v-if="flow.box" />
    </article>
    <section v-if="context">
      <InteractiveDesign :context="context" :locked="flow.dirty||flow.busy" @editing="editing=$event" @saved="saved"/>
    </section>
    <iframe :key="context?.plan.revision" v-if="context||error" :title="tr('Saved Simulation Plan','已保存的仿真方案')" :src="caseGuideUrl(path)"/>
  </main>
</template>
<style scoped>
main{height:100dvh;overflow:auto;background:#edf2f8;padding:14px;color:#243750}
header,article,main>section,iframe,main>p{display:block;width:100%;max-width:1120px;margin:0 auto 12px;border:1px solid #dfe7ef;background:white;border-radius:10px}
header{display:flex;gap:10px;justify-content:space-between;align-items:center;padding:12px 18px;flex-wrap:wrap}
h1{font-size:17px;font-weight:600;overflow-wrap:anywhere}
a{color:#215bb3;font-size:13px}
article{display:grid;grid-template-columns:minmax(280px,32%) minmax(0,1fr);padding:14px;gap:16px}
article>*{min-width:0}article[inert]{opacity:.64}
main>section,p{padding:18px}
p{color:#913a25}
.flow-view{min-height:320px;position:sticky;top:10px;max-height:80vh}
iframe{height:85vh}
@media(max-width:720px){article{grid-template-columns:minmax(0,1fr)}main{padding:6px}main>section{padding:12px}}
</style>
