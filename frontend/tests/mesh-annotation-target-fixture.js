import { createApp, h, ref, shallowRef } from 'vue'
import MeshAnnotation from '../src/components/SuggestionReference.vue'
const saved = { case_id: 'case-a', revision: 'a'.repeat(64) }
const reference = { ...saved, input_revision: saved.revision, case_path: '/tmp/mesh-remount-fixture',
  case_name: 'Temporary Mesh fixture', kind: 'mesh', id: 'mesh_overview', label: 'Mesh overview' }
window.__remountRequests = []
createApp({ setup() {
  const visible = ref(true), menu = ref(false), source = shallowRef(null), annotation = ref(null)
  const openMenu = event => { event.preventDefault(); source.value = event.currentTarget; menu.value = true }
  return () => h('main', [
    visible.value ? h('button', { type: 'button', onContextmenu: openMenu }, 'Mesh overview') : null,
    h('button', { type: 'button', onClick: () => { visible.value = !visible.value } }, visible.value ? 'Unmount Mesh row' : 'Mount Mesh row'),
    menu.value ? h('button', { type: 'button', onClick: () => { annotation.value.start(reference, source.value); menu.value = false } }, 'AI suggestion') : null,
    h(MeshAnnotation, { ref: annotation, saved, casePath: reference.case_path,
      createRequest: async (row, question, requestId) => { window.__remountRequests.push({ requestId, question }); return { suggestion_request_id: requestId } } }),
  ])
} }).mount('#app')
