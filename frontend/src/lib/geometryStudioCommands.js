import {computed,ref} from 'vue'
import {geometryStudioClient} from './geometryStudioClient.js'
import { uiMessages } from '../i18n/index.js'

export function useGeometryStudioCommands({session,busy,selectedBodyId,booleanOperands,perform,requestPayload,parameterDirty,notice}) {
const transformDraft=ref(null),transformSnapshot=ref('')
const transformDirty=computed(()=>!!transformDraft.value && JSON.stringify(transformDraft.value)!==transformSnapshot.value)
const selectedBody=computed(()=>session.value?.preview?.bodies?.find(body=>body.id===selectedBodyId.value))
function resetTransform(){
  const bounds=selectedBody.value?.bounds
  transformDraft.value={target:selectedBodyId.value,type:'translate',translation:[0,0,0],axis:[0,0,1],angle:0,
    factors:[1,1,1],origin:bounds ? bounds.min.map((value,index)=>(value+bounds.max[index])/2) : [0,0,0]}
  transformSnapshot.value=JSON.stringify(transformDraft.value)
}
function transformOperation(){
  const draft=transformDraft.value
  if(!draft || !selectedBody.value || draft.target!==selectedBodyId.value)throw new Error(uiMessages.geometry.noTarget)
  const vectors=[draft.origin,draft.axis,draft.translation,draft.factors]
  if(vectors.some(vector=>!Array.isArray(vector)||vector.length!==3||vector.some(value=>value===''||!Number.isFinite(Number(value))))
    ||draft.angle===''||!Number.isFinite(Number(draft.angle))
    ||(draft.type==='scale'&&draft.factors.some(value=>Number(value)<=0||Number(value)>100))
    ||(draft.type==='rotate'&&!draft.axis.some(value=>Number(value)!==0)))throw new Error(uiMessages.geometry.invalidTransform)
  const operation={id:nextId(draft.type),type:draft.type,target:draft.target,origin:draft.origin.map(Number)}
  if(draft.type==='translate')operation.vector=draft.translation.map(Number)
  else if(draft.type==='rotate'){operation.axis=draft.axis.map(Number);operation.angle=Number(draft.angle)}
  else if(draft.type==='scale')operation.vector=draft.factors.map(Number)
  else throw new Error(uiMessages.geometry.invalidTransform)
  return operation
}
async function applyTransform(){
  if(busy.value||parameterDirty.value){notice.value={key:'geometry.pendingEdits'};return}
  let operation
  try{operation=transformOperation()}catch(error){notice.value=error.message;return}
  const result=await perform(()=>geometryStudioClient.operation(requestPayload({operation})),'Transform applied to draft',true)
  if(result)resetTransform()
}
function nextId(prefix) {
  const existing = new Set([...(session.value?.spec?.operations || []),...(session.value?.preview?.bodies || []),...(session.value?.spec?.assets || [])].map(item=>item.id))
  let index = 1
  while (existing.has(`${prefix}_${index}`)) index += 1
  return `${prefix}_${index}`
}

function addPrimitive(type) {
  const id = nextId(type)
  const operation = type === 'box'
    ? { type, id, size: [1, 1, 1] }
    : type === 'cylinder'
      ? { type, id, radius: .5, height: 1, direction: [0, 0, 1] }
      : type === 'sphere'
        ? { type, id, radius: .5 }
        : { type, id, teeth: 20, module: 1, pressure_angle: 20, height: 1, bore_radius: .2 }
  perform(() => geometryStudioClient.operation(requestPayload({ operation })), `${type} added`)
}

function applyBoolean(type) {
  if (booleanOperands.value.length < 2) return
  const id = nextId(type)
  perform(() => geometryStudioClient.operation(requestPayload({ operation: { type, id, operands: booleanOperands.value } })), `${type} draft applied`)
}

function editBody(type) {
  const target = selectedBodyId.value
  if (!target || busy.value) return
  perform(() => geometryStudioClient.operation(requestPayload({ operation: { type, id: nextId(type), target } })),
    type === 'clean' ? 'Redundant CAD splitters removed; source asset retained' : 'Body removed from the draft')
}

function toggleBoolean(id) {
  booleanOperands.value = booleanOperands.value.includes(id)
    ? booleanOperands.value.filter(item => item !== id)
    : [...booleanOperands.value, id]
}

return {nextId,addPrimitive,applyBoolean,editBody,toggleBoolean,transformDraft,transformDirty,resetTransform,applyTransform}
}
