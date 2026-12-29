<script setup>
import { computed, ref } from 'vue'
import {useCustomSystems} from '../lib/customSystems.js'
import CustomSystemPanel from './CustomSystemPanel.vue'
import SolverSystemDialog from './SolverSystemDialog.vue'
import { solverStages, solverWorkspace, useSolverSystems } from '../lib/solverSystems.js'
import { openWorkspaceTab } from '../lib/workspaceNavigation.js'
import { planUrl } from '../utils/caseGuide.js'
import { uiText, labelById } from '../i18n/index.js'
const props=defineProps({casePath:String,instanceId:String,initialStage:String,saved:Object,createReviewRequest:Function})
const emit=defineEmits(['inputs-changed'])
const library=useCustomSystems(()=>props.casePath)
const instance=computed(()=>library.state.document.instances.find(row=>row.id===props.instanceId))
const solver=computed(()=>instance.value?.type_id==='workbench.solver-plan')
const observed=useSolverSystems(()=>props.casePath,()=>library.state.revision,()=>solver.value)
const manager=ref(false),stage=ref(props.initialStage || 'Setup')
function openStage(cell){
  stage.value=cell
  const workspace=solverWorkspace(observed.systems.value[props.instanceId],cell)
  if(!workspace){manager.value=true;return}
  openTarget(workspace)
}
function openTarget(workspace){
  if(workspace.cell==='Plan')window.open(planUrl(workspace.targetCasePath),'_blank','noopener')
  else openWorkspaceTab(window,workspace.targetCasePath,workspace)
}
async function changed(){await library.load();await observed.refresh()}
function projectUrl(){const url=new URL(window.location.href);url.search='';url.hash='';if(props.casePath)url.searchParams.set('project_case',props.casePath);return url.href}
</script>
<template><section class="system-workspace"><header><a :href="projectUrl()">← Project</a><strong>{{solver?instance.title:'Custom System'}}</strong><span>{{casePath?.split('/').at(-1)}}</span></header><main>
  <template v-if="solver"><button type="button" class="solver-manage" @click="manager=true">{{uiText('project.solverManage')}}</button><nav class="solver-stages"><button v-for="cell in solverStages" :key="cell" type="button" @click="openStage(cell)"><strong>{{labelById('project','cell_'+cell,cell)}}</strong><span>{{observed.systems.value[instanceId]?.stages?.[cell]?.label || uiText('project.solverManage')}}</span></button></nav>
    <SolverSystemDialog v-if="manager" :open="manager" :case-path="casePath" :instance-id="instanceId" :application="instance.values.application" :stage="stage" :library="library" :observed="observed.systems.value[instanceId]" @close="manager=false" @changed="changed" @open-workspace="openTarget" />
  </template>
  <CustomSystemPanel v-else :saved="saved" :create-review-request="createReviewRequest" :library="library" :case-path="casePath" :instance-id="instanceId" :initial-tab="initialStage === 'Files' ? 'files' : 'settings'" @inputs-changed="emit('inputs-changed', $event)"/>
</main></section></template>
<style scoped>.system-workspace{height:100%;display:flex;flex-direction:column;background:#f8fafc}.system-workspace header{display:flex;align-items:center;gap:22px;border-bottom:1px solid #e2e8f0;padding:14px 22px;background:white}.system-workspace a{color:#2456a0}.system-workspace header span{color:#64748b;font-size:12px}.system-workspace main{overflow:auto;padding:24px;flex:1}</style>
<style scoped>.solver-stages{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-top:20px}.solver-stages button,.solver-manage{padding:14px;text-align:left;border:1px solid #d8e0eb;background:white;border-radius:5px}.solver-stages strong,.solver-stages span{display:block}.solver-stages span{margin-top:8px;font-size:12px;color:#64748b}.solver-stages button:focus-visible,.solver-manage:focus-visible{outline:2px solid #2563eb}</style>
