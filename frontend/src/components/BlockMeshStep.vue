<script setup>
import { computed } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
const props=defineProps({workflow:Object,editor:Object,generation:Object,managed:Boolean,draft:Boolean,stale:Boolean,present:Boolean,nativeError:String})
const emit=defineEmits(['navigate','environment','prepare','generate','source'])
const context=computed(()=>props.editor?.boundaryContext)
const step=computed(()=>{
  const editor=props.editor, info=props.workflow.caseStatus, params=props.workflow.geometry.params
  const assessment=editor?.meshAssessment
  const config=props.workflow.configurationDraft
  const proof=info?.managed_mesh
  const evidence=info?.mesh_evidence
  const verified=proof?.status==='current' && proof.check_mesh?.mesh_ok===true ||
    params.checked_mesh?.mesh_ok===true || evidence?.freshness==='recorded_inputs_current' && evidence.check_mesh_ok===true
  const review={label:tr('Review mesh inputs','核对网格输入'),action:'prepare'}
  if(props.managed){
    if(!context.value?.case_id || context.value.case_path!==props.workflow.geometry.case_path)
      return {label:tr('Mesh overview','网格概览'),node:'mesh_overview',reason:tr('Waiting for saved settings','等待已保存配置')}
    if(editor.meshBlocking || editor.meshError || editor.meshJob?.status==='unknown')
      return {label:tr('Mesh task','网格任务'),node:'mesh_overview',reason:editor.meshError || editor.meshStateText(editor.meshJob.status)}
    if(editor.setupRequired){
      const gate=assessment.environment
      const reason=gate.status==='remote_workbench_required' ? tr('Verify the remote Workbench','请先核验远端 Workbench') :
        gate.status==='needs_review' ? tr('Binding requires review','环境绑定待核对') :
        gate.status!=='unbound' ? tr('Review location and solver','请核对算例位置和求解器') :
        editor.runtimeMissing ? tr('Installation unavailable','未找到可用安装') : tr('Not bound','未绑定')
      return {label:tr('Configure environment','配置计算环境'),action:'environment',reason:config.solver_profile+' · '+reason}
    }
    if(context.value.incoming || props.draft || editor.stepDirty)
      return {...review,reason:tr('Review unsaved edits before generating','生成前请核对未保存的编辑')}
    if(editor.runtimeMissing)
      return {label:tr('Configure environment','配置计算环境'),action:'environment',
        reason:config.solver_profile+' · '+tr('Installation unavailable','未找到可用安装')}
    if(assessment?.unavailable)return {...review,reason:tr('Could not assess saved inputs','无法评估已保存输入')}
    if(context.value.preparation?.status!=='native_generated' || info?.has_blockmesh===false)
      return {label:tr('Prepare mesh inputs','准备网格输入'),action:'prepare',
        reason:assessment?.can_generate===false?tr('Review preparation findings','请核对准备检查项'):tr('Preview and confirm files','预览并确认文件')}
    if(!props.present || props.stale){
      if(props.generation?.disabled || editor.meshBlockReason || !assessment || !props.generation)
        return {...review,reason:editor.meshBlockReason || props.generation?.reason || tr('Checking inputs','正在检查输入')}
      return {label:props.present?tr('Regenerate Mesh','重新生成网格'):tr('Generate Mesh','生成网格'),action:'generate',
        reason:props.present?tr('Mesh outdated','网格已过期'):tr('Inputs ready','输入已准备')}
    }
  } else if(!props.present){
    return {label:'blockMeshDict',action:'source',
      reason:props.nativeError || tr('Imported dictionary · generate externally','导入的字典 · 请在外部生成网格')}
  } else if(props.stale){
    return {label:tr('Check Mesh','检查网格'),node:'mesh_quality',
      reason:tr('polyMesh · dictionary match unverified','polyMesh · 与字典的对应关系待核对')}
  }
  if(!verified || evidence?.check_mesh_ok===false || proof?.check_mesh?.mesh_ok===false || params.checked_mesh?.mesh_ok===false)
    return {label:tr('Check Mesh','检查网格'),node:'mesh_quality',reason:tr('Review checkMesh evidence','核对 checkMesh 记录')}
  return {label:tr('Go to Solver','前往求解器'),node:'run_execution',reason:tr('checkMesh passed · review run settings','网格检查通过 · 请核对求解设置')}
})
function act(){
  const {action,node}=step.value
  if(node)emit('navigate',node)
  else emit(action)
}
</script>
<template>
  <div data-testid="block-mesh-step" class="mesh-step">
    <span role="status">{{ step.reason }}</span>
    <button type="button" :disabled="step.action==='prepare' && context?.busy" @click="act">{{ step.label }}</button>
  </div>
</template>
<style scoped>
.mesh-step{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:6px 14px;padding:6px 12px;background:#f7faff;border-bottom:1px solid #dae4f1;font-size:13px}
span{overflow-wrap:anywhere;max-height:3.2em;overflow:auto;color:#425775}
button{background:#205dc8;color:white;border-radius:6px;font-weight:600;padding:6px 12px}
button:hover{background:#194797}button:disabled{opacity:.6}
</style>
