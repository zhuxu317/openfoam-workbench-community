import { createApp, h, ref } from 'vue'
import ReferenceLabel from '../src/components/ReferenceLabel.vue'
import SuggestionReference from '../src/components/SuggestionReference.vue'
const saved={case_id:'case-a',revision:'a'.repeat(64)}
const reference={...saved,input_revision:saved.revision,case_path:'/tmp/dimension-reference-fixture',case_name:'Temporary dimension fixture',kind:'dimension',id:'length_x',label:'Length X',value:2,unit:'m'}
window.__dimensionRequests=[]
createApp({setup(){
  const controller=ref(null)
  return()=>h('main',[
    h(ReferenceLabel,{reference,onReference:({reference,sourceElement})=>controller.value.start(reference,sourceElement)},{default:()=> 'Length X: 2 m'}),
    h(SuggestionReference,{ref:controller,saved,casePath:reference.case_path,createRequest:async(reference,question,requestId)=>{
      window.__dimensionRequests.push({reference,question,requestId});return {suggestion_request_id:requestId}
    }})
  ])
}}).mount('#app')
