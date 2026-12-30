<script setup>
import SettingsPage from './SettingsPage.vue'
import { uiText, formatDate } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup'
import SectionHelp from './SectionHelp.vue'
import SavedGoals from './SavedGoals.vue'
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import { CheckCircle2, ChevronDown, Copy, RefreshCw, X } from '@lucide/vue'
import { caseReadiness, findingDestination } from '../utils/caseReadiness'
import { findingAction, findingSummary, findingTitle, inspectionPresentation } from '../utils/inspectionPresentation'
import { observedDisplayRevision } from '../lib/workbenchInteraction'
const props = defineProps({ session: Object, workflow: Object, saved: Object, details: Object, connection: Object, dirty: Boolean, interaction: Object, serviceVersion: String })
const emit = defineEmits(['navigate', 'file', 'checked', 'draft'])
const identityDialog = ref(null), checkDialog = ref(null), report = ref(null)
const reportStatus = ref('not_checked')
const busy = ref(false), error = ref(''), copied = ref(false)
const draftDirty = computed(() => Boolean(props.dirty || props.session?.draft.dirty))
const externalCad = computed(() => props.workflow.geometry?.params?.source === 'geometry-studio')
const name = computed(() => props.saved?.name || props.workflow.caseName || 'No Case selected')
const id = computed(() => props.session?.identity.caseId ?? props.saved?.case_id ?? '')
const status = computed(() => caseReadiness(props.session?.saved || props.saved, draftDirty.value, props.connection?.error))
const mismatch = computed(() => props.interaction?.binding
  ? (id.value && props.interaction.binding.case_id && props.interaction.binding.case_id !== id.value ? [props.interaction.binding] : [])
  : (props.connection?.targets || []).filter(t => id.value && t.case_id && t.case_id !== id.value))
const checking = computed(()=>props.connection?.pendingCheck || props.connection?.timedOut)
const mismatchHelp = computed(()=>tr(
  'Compare the Case ID in each tab with the requested target. Switch to the matching tab or copy this Case ID to Codex. Drafts stay here.',
  '请对照目标算例 ID，切到匹配的标签页，或把本页算例 ID 复制给 Codex。草稿保留在原页。'))
const views = computed(() => (props.connection?.view_sessions || []).filter(v => v.case_id === id.value))
const stale = computed(() => report.value && (report.value.input_revision !== props.saved?.revision || draftDirty.value || reportStatus.value === 'stale'))
const presentation = computed(() => inspectionPresentation(report.value, Boolean(stale.value)))
const findingGroups = computed(()=>{
  const {priority,observations}=presentation.value
  return [
    {id:'priority',label:'Priority findings',rows:priority.slice(0,3)},
    {id:'more',label:tr('More findings to review','更多待核对项'),rows:priority.slice(3)},
    {id:'notes',label:tr('Other observations','其他记录'),rows:observations},
  ]
})
const checklist = computed(()=>{
  const r=report.value
  if(!r)return []
  const items=[
    [tr('Mesh','网格'),'mesh_overview',presentation.value.facts[0]],
    [tr('Boundaries','边界'),'bc_overview',r.boundaries?.length ? r.boundaries.length+' '+tr('recorded','项记录') : tr('Review mapping','核对映射')],
    [tr('Validation','验证'),'mesh_validation',r.recorded_validation?.status==='current' ? tr('Record current','记录有效') :
      r.recorded_validation?.status==='stale' ? tr('Record stale','记录已过期') : tr('No record','暂无记录')],
  ]
  return items.map(([label,node,value])=>({label,node,value:stale.value?tr('Recheck','需重新检查'):value}))
})
const headers = { 'X-Workbench-UI': '1' }
let generation = 0, requestSequence = 0
watch([() => props.workflow.geometry?.case_path, id, () => props.session?.identity.generation], () => { generation++; requestSequence++; report.value = null; reportStatus.value = 'not_checked'; error.value = ''; busy.value = false }, { flush: 'sync' })
watch(() => props.saved?.case_status?.checked_at, () => {
  if (checkDialog.value?.open && !busy.value) void inspect(false, false)
})
async function inspect(run = false, show = true) {
  if (show && !checkDialog.value.open) checkDialog.value.show()
  if (!id.value) return { status: 'failed', detail: 'No Case is selected for inspection.' }
  const key = id.value, stamp = generation, request = ++requestSequence
  busy.value = true; error.value = ''
  try {
    const { data } = await axios.get(`/api/codex-bridge/cases/${encodeURIComponent(key)}/${run ? 'check' : 'inspection'}`, { headers, timeout: 60000 })
    if (stamp !== generation || request !== requestSequence || key !== id.value) return { status: 'pending' }
    report.value = run ? data : data.report
    reportStatus.value = run ? 'current' : data.status
    if (run) emit('checked', data)
    return { status: 'ready' }
  } catch (e) {
    if (stamp !== generation || request !== requestSequence || key !== id.value) return { status: 'pending' }
    const detail = e.response?.data?.detail
    const message = typeof detail === 'string' ? detail : detail?.message || detail?.code
    error.value = [e.response?.status && 'HTTP ' + e.response.status, message || e.message,
      message === 'case file path escapes the active case' ? uiText('project.checkCasePath') : uiText('project.checkRetry')]
      .filter(Boolean).join(' · ')
    if (report.value) reportStatus.value = 'stale'
    return { status: 'failed', detail: detail?.code || error.value }
  } finally { if (stamp === generation && request === requestSequence) busy.value = false }
}
async function copyIdentity() {
  const { workspace_id, revision } = props.saved || {}
  if (!workspace_id || !id.value || !revision) return
  try {
    const request = uiText('project.codexCheckExact', { name: name.value })
    await navigator.clipboard.writeText(request + '\n' + JSON.stringify({ workspace_id, case_id: id.value, revision }, null, 2))
    copied.value = true
  } catch { error.value = 'Clipboard unavailable; select the identity text below.' }
}
function navigate(node) { checkDialog.value.close(); emit('navigate', node) }
function file(source) { checkDialog.value.close(); emit('file', source) }
function openFinding(finding) {
  if (finding.location?.file) file(finding.location)
  else navigate(findingDestination(finding))
}
function reviewDraft() {
  if (externalCad.value) return navigate('mesh_controls')
  checkDialog.value.close()
  emit('draft')
}
function openIdentity() { copied.value = false; identityDialog.value?.showModal() }
defineExpose({ openIdentity, openReport: () => inspect(false), checkCase: () => inspect(true), busy })
</script>
<template>
  <div class="case-readiness" data-testid="case-readiness">
    <div class="identity-line">
      <button class="case-name" :title="name" aria-label="Case identity" @click="openIdentity"><span>{{ name }}</span><ChevronDown :size="12" /></button>
    </div>
    <div v-if="checking || connection?.error || mismatch.length" class="header-alerts" role="status">
      <span v-if="checking">{{connection?.timedOut?tr('Check timed out','核对超时'):tr('Checking connection…','正在核对连接…')}}</span>
      <span v-else-if="connection?.error" title="Connection unavailable; saved status is unverified">Offline</span>
      <button v-else-if="mismatch.length" type="button" :title="mismatchHelp" @click="openIdentity">{{tr('Case mismatch','算例不一致')}}</button>
    </div>
    <Teleport to="body">
    <dialog ref="identityDialog" class="case-dialog" aria-label="Case identity details">
      <header><h3>Case identity</h3><button aria-label="Close identity" @click="identityDialog.close()"><X :size="16" /></button></header>
      <strong class="full-name">{{ name }}</strong>
      <p v-if="!checking && !connection?.error && mismatch.length" class="attention">{{ mismatchHelp }}<br>{{tr('Requested','请求目标')}} · {{mismatch.map(t=>t.case_id).join(', ')}}</p>
      <button :disabled="!id || !saved?.workspace_id || !saved?.revision" @click="copyIdentity"><component :is="copied ? CheckCircle2 : Copy" :size="14" />{{ uiText(copied ? 'project.codexCheckCopied' : 'project.codexCheckCopy') }}</button>
      <dl><dt>Host</dt><dd>{{ saved?.host || 'Unavailable' }}</dd><dt>Workspace</dt><dd>{{ saved?.workspace_id || 'Unavailable' }}</dd>
        <dt>{{ uiText('project.workbenchVersion') }}</dt><dd>{{ serviceVersion ? 'v' + serviceVersion : '—' }}</dd>
        <dt>{{ uiText('project.caseVersion') }}</dt><dd>{{ saved?.openfoam_version || '—' }}</dd>
        <dt>Case ID</dt><dd>{{ id || 'Not bound' }}</dd><dt>Path</dt><dd>{{ saved?.case_path || workflow.geometry?.case_path || 'None' }}</dd>
        <dt>Saved revision</dt><dd>{{ saved?.revision || 'Unavailable' }}</dd>
        <dt>Task display</dt><dd>{{ interaction?.binding ? interaction.status : 'No task bound to this page' }}</dd>
        <dt>Displayed revision</dt><dd>{{ observedDisplayRevision(interaction, id, draftDirty) || 'Not confirmed' }}</dd>
        <dt>Shared viewport</dt><dd>{{ views.length ? views.length + ' explicit shared session(s)' : 'View unavailable (optional)' }}</dd></dl>
      <details><summary>Case files and status</summary><dl>
        <dt>Disk size</dt><dd>{{ Number.isFinite(details?.bytes_on_disk) ? `${(details.bytes_on_disk / 1e6).toFixed(1)} MB` : 'Unavailable' }}</dd>
        <dt>Metadata</dt><dd>{{ details?.metadata_source || 'Unavailable' }}</dd>
        <dt>Schema</dt><dd>{{ details?.schema_version ? `v${details.schema_version}` : 'Unavailable' }}</dd>
        <dt>Compatibility</dt><dd>{{ details?.compatibility || 'Not assessed' }}</dd>
        <dt>{{ uiText('mesh.title') }}</dt><dd>{{ status.mesh }}</dd>
        <dt>{{ uiText('results.title') }}</dt><dd>{{ details?.has_results ? `${details.n_time_dirs || 0} snapshots` : 'No saved results' }}</dd>
        <dt>Inspection</dt><dd>{{ status.check }}{{ status.result ? ` · ${status.result}` : '' }}</dd>
      </dl></details>
      <details v-if="views.length"><summary>View sessions</summary><pre>{{ views }}</pre></details>
      <h4>Recent Codex targets</h4><p v-if="!connection?.targets?.length">No recent requests. A workspace connection does not select this Case.</p>
      <div v-for="target in connection?.targets || []" :key="target.identity_id + target.case_id" class="target">
        <code>{{ target.case_id }}</code><span>{{ target.operation }} · {{ formatDate(target.at * 1000) }}</span>
        <span :class="target.case_id === id ? '' : 'attention'">{{ target.case_id === id ? 'Same Case ID' : 'Different Case ID' }}</span>
      </div>
    </dialog>
    </Teleport>
    <SettingsPage ref="checkDialog" panel-role="dialog" class="case-dialog inspection" aria-label="Case inspection">
      <div class="inspection-shell">
        <header class="inspection-header">
          <div class="inspection-heading"><h3>Check Case</h3><span :title="name">{{ name }}</span></div>
          <div class="inspection-actions">
            <button :disabled="busy || !id" :aria-label="busy ? 'Checking saved inputs' : 'Run static check'" title="Read saved inputs only; does not run a solver" @click="inspect(true)"><RefreshCw :size="14" :class="busy ? 'animate-spin' : ''" /><span class="check-label">{{ busy ? 'Checking…' : 'Run static check' }}</span></button>
            <button aria-label="Close inspection" @click="checkDialog.close()"><X :size="16" /></button>
          </div>
        </header>
        <div class="inspection-content">
          <p v-if="draftDirty" class="notice attention">This check reads saved server inputs, not your unsaved edits.</p>
          <p v-if="connection?.error" class="notice attention">Connection unavailable; the saved state cannot be verified.</p>
          <p v-if="stale" class="notice attention" role="status">This report is outdated relative to the current Case or local edits. Run a new static check before relying on it.</p>
          <p v-if="error" role="alert" class="notice attention">{{ error }}. No successful check is claimed.</p>
          <p v-if="busy && !report" class="empty-inspection">Checking saved inputs…</p>
          <p v-else-if="!report" class="empty-inspection">No current inspection is available. Files or mesh alone do not establish readiness.</p>
          <template v-if="report && presentation">
            <section class="inspection-overview" aria-label="Inspection summary">
              <div class="headline"><h4>{{ presentation.headline }}</h4>
                <SectionHelp :label="tr('Study checklist','算例检查清单')" :summary="tr('This read-only check does not run or certify a full simulation. It reads saved inputs and existing records.','只检查已保存的输入和已有记录。静态检查不会执行求解，也无法证明仿真结果有效。')"/>
              </div>
              <p>{{ report.overall?.errors || 0 }} {{ tr('blocking findings','项阻塞') }} · {{ report.overall?.warnings || 0 }} {{ tr('warnings','项警告') }}</p>
              <nav :aria-label="tr('Study checklist','算例检查清单')" class="checklist">
                <button type="button" v-for="item of checklist" :key="item.node" @click="navigate(item.node)">
                  <strong>{{ item.label }} ›</strong><span>{{ item.value }}</span>
                </button>
              </nav>
              <ul class="fact-list"><li v-for="fact in presentation.facts.slice(1)" :key="fact">{{ fact }}</li></ul>
              <SavedGoals :key="report.checked_at" :path="workflow.geometry?.case_path" :revision="saved?.revision"/>
              <p class="next-step"><strong>{{ tr('Next step','下一步') }}</strong><span>{{ presentation.next }}</span></p>
            </section>
            <template v-for="group in findingGroups" :key="group.id">
              <component v-if="group.rows.length" :is="group.id==='priority'?'section':'details'" :class="{'secondary-findings':group.id!=='priority'}" :aria-label="group.label">
                <h4 v-if="group.id==='priority'">{{ tr('Review first','优先检查') }}</h4>
                <summary v-else>{{ group.label }} ({{ group.rows.length }})</summary>
                <article v-for="finding in group.rows" :key="finding.id" class="finding">
                  <span class="severity" :class="finding.severity">{{ finding.severity }}</span>
                  <div>
                    <div class="headline">
                      <h5>{{ findingTitle(finding) }}</h5>
                      <SectionHelp v-if="group.id!=='notes'&&finding.severity!=='error'" :label="findingTitle(finding)" :summary="findingSummary(finding)" />
                    </div>
                    <p v-if="group.id==='notes'||finding.severity==='error'">{{ findingSummary(finding) }}</p>
                    <p v-if="group.id!=='notes' && (finding!==presentation.priority[0] || stale)" class="finding-action">{{ findingAction(finding) }}</p>
                    <details>
                      <summary>{{ tr('Technical details and evidence','技术细节与依据') }}</summary>
                      <code>{{ finding.id }}</code>
                      <p v-if="finding.location">{{ finding.location.file }} {{ finding.location.line }} · {{ finding.location.field }} {{ finding.location.entity }}</p>
                      <pre>{{ finding.observed }}</pre><p>{{ finding.basis }}</p>
                      <p v-if="finding.impact">{{ finding.impact }}</p><p>{{ finding.suggested_action }}</p>
                      <div v-for="evidence in finding.evidence || []" :key="evidence.source" class="evidence">
                        <button @click="file(evidence.source)">{{ evidence.source }}</button>
                        <small>{{ evidence.status || evidence.hash_scope }} · {{ evidence.modified_at }}</small>
                        <code class="hash">{{ evidence.sha256 }}</code>
                      </div>
                    </details>
                  </div>
                  <button v-if="group.id!=='notes'" class="resolve" @click="openFinding(finding)">
                    {{ finding.location?.file ? tr('Open input file','打开输入文件') : tr('View settings','查看设置') }}
                  </button>
                </article>
              </component>
            </template>
            <details class="technical-report"><summary>Technical details and evidence scope</summary>
              <dl><dt>Preparation stage</dt><dd>{{ report.preparation_stage }}</dd><dt>Reported status</dt><dd>{{ report.overall?.status }}</dd><dt>Case ID</dt><dd>{{ report.case_id }}</dd><dt>Input revision</dt><dd>{{ report.input_revision }}</dd><dt>Checked</dt><dd>{{ report.checked_at }}</dd><dt>Scope</dt><dd>{{ report.scope }}</dd></dl>
              <h5>Mesh and validation records</h5><pre>{{ report.mesh }}</pre><pre>{{ report.recorded_validation }}</pre>
              <h5>Not checked or unsupported</h5><pre>{{ report.not_checked }}</pre>
              <details v-if="report.boundaries?.length"><summary>Boundary mapping ({{ report.boundaries.length }})</summary><p>Semantic roles, mesh patch types and field conditions are separate evidence.</p><div v-for="patch in report.boundaries" :key="patch.name" class="evidence"><strong>{{ patch.name }}</strong><pre>{{ patch }}</pre></div></details>
            </details>
          </template>
        </div>
        <footer class="inspection-footer"><button :disabled="!id" @click="reviewDraft">{{ externalCad ? uiText('mesh.controlsTitle') : 'Review engineering draft' }}</button></footer>
      </div>
    </SettingsPage>
  </div>
</template>
<style scoped>
.case-readiness { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; font-size: 11px; }
.identity-line { display: flex; align-items: center; min-width: 0; flex: 1; }
.case-name { min-width: 0; max-width: 100%; border: 0; font-weight: 600; padding-left: 0; justify-content: flex-start; }
.case-name span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.header-alerts { display: flex; gap: 6px; flex: none; color: #92400e; white-space: nowrap; font-size: 10px; }
button { display: inline-flex; align-items: center; gap: 5px; background: white; border: 1px solid #cbd5e1; border-radius: 4px; padding: 5px 7px; color: #334155; white-space: nowrap; }
button:disabled { opacity: .45; }
.attention { color: #92400e; } .error { color: #be123c; }
.case-dialog { margin: auto; width: min(760px, calc(100vw - 24px)); max-height: calc(100vh - 32px); overflow: auto; padding: 16px; border: 1px solid #cbd5e1; border-radius: 6px; color: #334155; font-size: 12px; }
.case-dialog::backdrop { background: #0006; } header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
h3 { font-size: 15px; font-weight: 600; } h4 { margin-top: 16px; font-weight: 600; }
.full-name, dd, code { overflow-wrap: anywhere; } .full-name { display: block; margin-bottom: 12px; }
dl { display: grid; grid-template-columns: 100px minmax(0, 1fr); gap: 8px; margin: 12px 0; } dt { color: #64748b; }
p { margin: 10px 0; } pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 220px; overflow: auto; margin: 8px 0; font-size: 11px; }
details { margin: 12px 0; } summary { cursor: pointer; color: #475569; } small, .hash { display: block; color: #64748b; font-size: 10px; }
.target { border-top: 1px solid #e2e8f0; padding: 12px 0; display: grid; gap: 6px; }
.inspection { width: min(760px, calc(100vw - 24px)); padding: 0; overflow: hidden; }
.inspection-shell { max-height: calc(100vh - 32px); min-height: 0; display: flex; flex-direction: column; }
.inspection-header, .inspection-footer { flex: none; margin: 0; padding: 12px 18px; background: white; }
.inspection-header { border-bottom: 1px solid #e2e8f0; }
.inspection-heading { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.inspection-heading span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #64748b; }
.inspection-actions { flex: none; display: flex; align-items: center; gap: 6px; }
.inspection-content { flex: 1; min-height: 0; max-height: min(590px, calc(100vh - 150px)); overflow-y: auto; padding: 18px; }
.inspection-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; border-top: 1px solid #e2e8f0; color: #64748b; font-size: 11px; }
.inspection-footer button { color: #1d4ed8; }
.inspection-overview { padding-bottom: 10px; border-bottom: 1px solid #e2e8f0; }
.headline { display:flex; align-items:center; gap:5px; }
.checklist { display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:6px }
.checklist button { display:flex;flex-direction:column;align-items:start;justify-content:start;text-align:left;height:auto;gap:2px;white-space:normal;padding:7px;color:#475569 }
.checklist strong { color:#1d4ed8 }
.checklist button:hover { background:#eff6ff }
.inspection-overview h4 { margin: 0; font-size: 16px; color: #0f172a; }
.inspection-overview > p { color: #475569; }
.fact-list { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0; padding: 0; list-style: none; }
.fact-list li { padding: 5px 8px; border: 1px solid #dbe3ea; border-radius: 4px; background: #f8fafc; }
.next-step { display: flex; flex-direction: column; gap: 4px; margin: 14px 0 0; }
.next-step strong { color: #0f172a; }
.notice { padding: 8px 10px; background: #fffbeb; border-left: 3px solid #d97706; }
.empty-inspection { color: #475569; }
.finding { display: grid; grid-template-columns: 60px minmax(0, 1fr) auto; gap: 8px; padding: 9px 0; border-top: 1px solid #e2e8f0; }
.finding details { margin: 3px 0 0; }
.finding .resolve { align-self:start; color:#1d4ed8 }
.finding h5 { font-size: 13px; font-weight: 600; }
.finding p { margin: 6px 0; }
.finding-action { color: #475569; }
.severity { align-self: start; text-transform: capitalize; font-weight: 600; }
.severity.error { color: #be123c; } .severity.warning { color: #92400e; } .severity.info { color: #475569; }
.secondary-findings, .technical-report { margin: 16px 0; padding-top: 12px; border-top: 1px solid #e2e8f0; }
.secondary-findings > summary, .technical-report > summary { font-weight: 600; }
.technical-report h5 { margin-top: 12px; font-weight: 600; }
.evidence { padding: 8px 0; border-top: 1px solid #e2e8f0; }
@media(max-width: 520px) { .finding{grid-template-columns:56px minmax(0,1fr)} .resolve{grid-column:2;justify-self:start} .header-alerts { max-width: 90px; overflow: hidden; text-overflow: ellipsis; } .inspection-header, .inspection-footer { padding: 10px; } .inspection-content { padding: 12px; } .inspection-footer span, .check-label { display: none; } .inspection-actions button:first-child { width: 32px; height: 32px; justify-content: center; } }
</style>
