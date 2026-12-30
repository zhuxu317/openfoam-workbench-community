<script setup>
import { formatCount, uiText } from '../i18n/index.js'
import { computed } from 'vue'
import SettingsPage from './SettingsPage.vue'
import { Check, CircleHelp, Layers3, Sparkles, X } from '@lucide/vue'
import { SOLVER_MODEL_OPTIONS } from '../utils/solverPhysicsWizard.js'
import { solverReviewDecision, useSolverReview } from '../lib/solverReview.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  canApply: { type: Boolean, default: true },
  draft: { type: Object, required: true },
  result: { type: Object, required: true },
  selectedProfile: { type: Object, default: null },
  hasGeometry: { type: Boolean, default: false },
  capabilityBusy: { type: Boolean, default: false },
  capabilityStatus: { type: Object, default: null },
  capabilityError: { type: String, default: '' },
  reviewSaved: { type: Object, default: null },
  prepareReview: { type: Function, default: null },
  casePath: { type: String, default: '' },
  caseName: { type: String, default: '' },
})
const emit = defineEmits(['cancel', 'set-value', 'toggle-model', 'select-candidate', 'apply', 'audit'])

const open = computed(() => props.open)
const solverWizardDraft = computed(() => props.draft)
const solverWizardResult = computed(() => props.result)
const selectedWizardProfile = computed(() => props.selectedProfile)
const hasGeometry = computed(() => props.hasGeometry)
const capabilityBusy = computed(() => props.capabilityBusy)
const capabilityStatus = computed(() => props.capabilityStatus)
const capabilityError = computed(() => props.capabilityError)
const decision = computed(() => solverReviewDecision(props.draft, props.result))
const review = useSolverReview({ open: () => props.open, decision: () => decision.value,
  saved: () => props.reviewSaved, prepareRequest: () => props.prepareReview,
  casePath: () => props.casePath, caseName: () => props.caseName })
const { row: reviewRow, phase: reviewPhase, error: reviewError, transport, prompt: reviewPrompt,
  accepted: reviewAccepted, current: reviewCurrent, busy: reviewBusy } = review

function cancelSolverWizard() {
  emit('cancel')
}

function setWizardValue(key, value) {
  emit('set-value', { key, value })
}

function toggleWizardModel(key) {
  emit('toggle-model', key)
}

function applySolverWizard() {
  emit('apply')
}

function refreshCapabilityStatus() {
  emit('audit')
}
</script>

<template>
  <SettingsPage v-if="open" auto-show panel-role="dialog" data-testid="solver-physics-wizard" class="solver-decision"
    aria-labelledby="solver-physical-decision-title" @close="open && cancelSolverWizard()">
    <section class="flex h-full min-h-0 flex-col overflow-hidden bg-white">
          <header class="flex shrink-0 items-start gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2.5 sm:px-4">
            <Layers3 :size="15" class="mt-0.5 shrink-0 text-slate-600" aria-hidden="true" />
            <div class="min-w-0 flex-1">
              <h2 id="solver-physical-decision-title" class="font-semibold text-slate-800">Solver physical decision</h2>
              <div class="text-[10px] leading-snug text-slate-500">A local draft. Apply only after reviewing the inferred solver.</div>
            </div>
            <button type="button" class="rounded p-1 text-slate-500 hover:bg-white hover:text-slate-900" aria-label="Close solver physical decision dialog" title="Close" @click="cancelSolverWizard">
              <X :size="15" aria-hidden="true" />
            </button>
          </header>
          <div class="min-h-0 flex-1 overflow-y-auto p-3 sm:p-5">
            <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div class="text-[11px] font-semibold text-slate-800">Select the physical context</div>
                <div class="text-[10px] leading-snug text-slate-500">All decisions are visible together. The candidate solver and derived physics update as you make changes.</div>
              </div>
              <div class="rounded-full border border-blue-200 bg-blue-50 px-2 py-1 text-[9px] font-medium text-blue-700">
                Draft only · no files written
              </div>
            </div>

            <div class="grid gap-3 lg:grid-cols-[minmax(0,1.55fr)_minmax(250px,.8fr)]">
              <div class="grid content-start gap-2 sm:grid-cols-2">
                <section data-testid="solver-decision-flow" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                  <div class="mb-2 flex items-center gap-2">
                    <span class="flex h-6 w-6 items-center justify-center rounded-md bg-blue-100 text-[11px] font-bold text-blue-700">1</span>
                    <div>
                      <h3 class="text-[11px] font-semibold text-slate-800">Flow treatment</h3>
                      <p class="text-[9px] text-slate-500">Steady or time-dependent</p>
                    </div>
                  </div>
                  <div class="grid grid-cols-2 gap-1.5">
                    <button v-for="option in [{ key: 'steady', label: 'Steady', detail: 'SIMPLE / steady state' }, { key: 'transient', label: 'Transient', detail: 'PIMPLE / time dependent' }]" :key="option.key" type="button"
                            class="rounded-md border px-2 py-2 text-left transition-colors"
                            :class="solverWizardDraft.flowMode === option.key ? 'border-blue-500 bg-blue-50 text-blue-900 shadow-sm' : 'border-slate-200 bg-white hover:border-blue-300'"
                            :aria-pressed="solverWizardDraft.flowMode === option.key"
                            @click="setWizardValue('flowMode', option.key)">
                      <span class="block text-[11px] font-semibold">{{ option.label }}</span>
                      <span class="text-[9px] text-slate-500">{{ option.detail }}</span>
                    </button>
                  </div>
                </section>

                <section data-testid="solver-decision-compressibility" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                  <div class="mb-2 flex items-center gap-2">
                    <span class="flex h-6 w-6 items-center justify-center rounded-md bg-violet-100 text-[11px] font-bold text-violet-700">2</span>
                    <div>
                      <h3 class="text-[11px] font-semibold text-slate-800">Compressibility</h3>
                      <p class="text-[9px] text-slate-500">Pressure and density family</p>
                    </div>
                  </div>
                  <div class="grid grid-cols-2 gap-1.5">
                    <button v-for="option in [{ key: 'incompressible', label: 'Incompressible', detail: 'Constant-density family' }, { key: 'compressible', label: 'Compressible', detail: 'rho / thermodynamic family' }]" :key="option.key" type="button"
                            class="rounded-md border px-2 py-2 text-left transition-colors"
                            :class="solverWizardDraft.compressibility === option.key ? 'border-violet-500 bg-violet-50 text-violet-900 shadow-sm' : 'border-slate-200 bg-white hover:border-violet-300'"
                            :aria-pressed="solverWizardDraft.compressibility === option.key"
                            @click="setWizardValue('compressibility', option.key)">
                      <span class="block text-[11px] font-semibold">{{ option.label }}</span>
                      <span class="text-[9px] text-slate-500">{{ option.detail }}</span>
                    </button>
                  </div>
                </section>

                <section data-testid="solver-decision-phase" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                  <div class="mb-2 flex items-center gap-2">
                    <span class="flex h-6 w-6 items-center justify-center rounded-md bg-cyan-100 text-[11px] font-bold text-cyan-700">3</span>
                    <div>
                      <h3 class="text-[11px] font-semibold text-slate-800">Phase model</h3>
                      <p class="text-[9px] text-slate-500">Continuous phase treatment</p>
                    </div>
                  </div>
                  <div class="grid grid-cols-2 gap-1.5">
                    <button v-for="option in [{ key: 'single', label: 'Single phase', detail: 'One continuous phase' }, { key: 'multiphase', label: 'Multiphase', detail: 'Interface / phase coupling' }]" :key="option.key" type="button"
                            class="rounded-md border px-2 py-2 text-left transition-colors"
                            :class="solverWizardDraft.phaseModel === option.key ? 'border-cyan-500 bg-cyan-50 text-cyan-900 shadow-sm' : 'border-slate-200 bg-white hover:border-cyan-300'"
                            :aria-pressed="solverWizardDraft.phaseModel === option.key"
                            @click="setWizardValue('phaseModel', option.key)">
                      <span class="block text-[11px] font-semibold">{{ option.label }}</span>
                      <span class="text-[9px] text-slate-500">{{ option.detail }}</span>
                    </button>
                  </div>
                </section>

                <section data-testid="solver-decision-turbulence" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                  <div class="mb-2 flex items-center gap-2">
                    <span class="flex h-6 w-6 items-center justify-center rounded-md bg-amber-100 text-[11px] font-bold text-amber-700">4</span>
                    <div>
                      <h3 class="text-[11px] font-semibold text-slate-800">Turbulence closure</h3>
                      <p class="text-[9px] text-slate-500">Choose the closure family</p>
                    </div>
                  </div>
                  <div class="grid grid-cols-3 gap-1">
                    <button v-for="option in [{ key: 'laminar', label: 'Laminar' }, { key: 'ras', label: 'RAS · SST' }, { key: 'les', label: 'LES' }]" :key="option.key" type="button"
                            class="rounded-md border bg-white px-1.5 py-1.5 text-[10px] transition-colors"
                            :class="solverWizardDraft.turbulence === option.key ? 'border-amber-500 bg-amber-50 text-amber-900 shadow-sm' : 'border-slate-200 hover:border-amber-300'"
                            :aria-pressed="solverWizardDraft.turbulence === option.key"
                            @click="setWizardValue('turbulence', option.key)">
                      {{ option.label }}
                    </button>
                  </div>
                </section>

                <section data-testid="solver-decision-models" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5 sm:col-span-2">
                  <div class="mb-2 flex items-center gap-2">
                    <span class="flex h-6 w-6 items-center justify-center rounded-md bg-emerald-100 text-[11px] font-bold text-emerald-700">5</span>
                    <div>
                      <h3 class="text-[11px] font-semibold text-slate-800">Additional physics models</h3>
                      <p class="text-[9px] text-slate-500">Toggle the models that should participate in the case</p>
                    </div>
                  </div>
                  <div class="grid gap-1.5 sm:grid-cols-2">
                    <button v-for="model in SOLVER_MODEL_OPTIONS.slice(1)" :key="model.key" type="button"
                            class="flex min-h-[52px] items-start gap-2 rounded-md border bg-white px-2 py-1.5 text-left transition-colors"
                            :class="solverWizardDraft[model.key] ? 'border-emerald-300 bg-emerald-50/70 shadow-sm' : 'border-slate-200 hover:border-emerald-300'"
                            :aria-pressed="Boolean(solverWizardDraft[model.key])"
                            @click="toggleWizardModel(model.key)">
                      <span class="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border"
                            :class="solverWizardDraft[model.key] ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300 bg-white'">
                        <Check v-if="solverWizardDraft[model.key]" :size="10" aria-hidden="true" />
                      </span>
                      <span class="min-w-0">
                        <span class="block text-[10px] font-semibold text-slate-700">{{ model.label }}</span>
                        <span class="block text-[9px] leading-snug text-slate-500">{{ model.description }}</span>
                      </span>
                    </button>
                  </div>
                </section>
              </div>

              <aside data-testid="solver-decision-summary" class="flex flex-col gap-2">
                <section class="rounded-lg border border-blue-200 bg-blue-50 p-2.5">
                  <div class="flex items-center gap-1.5 text-[10px] font-semibold text-blue-900">
                    <Sparkles :size="13" aria-hidden="true" /> Solver candidates
                  </div>
                  <p class="mt-1 text-[9px] text-slate-600">Physics fit first; runtime availability breaks ties. Select a candidate to review it.</p>
                  <div role="group" aria-label="Solver candidates" class="mt-2 max-h-72 space-y-1.5 overflow-y-auto pr-1">
                    <button v-for="(candidate, index) in solverWizardResult.candidates" :key="candidate.id" type="button"
                      data-testid="solver-candidate" :data-candidate="candidate.id" :data-match="candidate.matchLabel"
                      :aria-pressed="solverWizardResult.candidate.id === candidate.id" :aria-label="`Select ${candidate.application} ${candidate.key || 'reference family'}`"
                      class="block w-full rounded border bg-white p-2 text-left text-[10px]"
                      :class="solverWizardResult.candidate.id === candidate.id ? 'border-blue-600 ring-1 ring-blue-500' : 'border-slate-200 hover:border-blue-400'"
                      @click="emit('select-candidate', candidate.id)">
                      <span class="flex items-center gap-1"><span class="text-[9px] text-slate-500">{{ index + 1 }}</span><strong class="font-mono">{{ candidate.application }}</strong><Check v-if="solverWizardResult.candidate.id === candidate.id" :size="12" class="ml-auto text-blue-700" /></span>
                      <span class="mt-1 block text-[9px] text-slate-500">{{ candidate.openfoam_version || 'version unverified' }} · {{ candidate.distribution || 'distribution unverified' }}</span>
                      <span class="mt-1 block font-medium" :class="candidate.conflicts.length ? 'text-amber-800' : 'text-slate-700'">{{ candidate.matchLabel }} · {{ candidate.matched }}/{{ candidate.checks.length }} matched</span>
                      <span v-for="check in candidate.conflicts" :key="check.key" class="block text-[9px] text-amber-800">{{ check.label }}: {{ check.observed }} → {{ check.expected }}</span>
                      <span v-if="candidate.unknown.length" class="block text-[9px] text-slate-500">Unverified: {{ candidate.unknown.map(row => row.label).join(', ') }}</span>
                      <span class="mt-1 block text-[9px]" :class="candidate.supported ? 'text-emerald-700' : 'text-slate-500'">{{ candidate.referenceOnly ? 'Reference family · no registered profile' : candidate.supported ? 'Runtime available' : candidate.available === false ? 'Runtime unavailable' : 'Runtime unverified' }}</span>
                    </button>
                  </div>
                  <p class="mt-2 text-[9px] text-slate-500">Ranking describes selected physics, not native preparation or run qualification.</p>
                </section>

                <section class="rounded-lg border border-slate-200 bg-white p-2.5 text-[10px]">
                  <h3 class="mb-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500">{{ reviewAccepted ? 'Current selections' : 'Proposed selections' }}</h3>
                  <p v-if="reviewAccepted" role="status" class="mb-2 text-emerald-800">Confirmed in Codex · context review only</p>
                  <dl class="grid grid-cols-2 gap-x-2 gap-y-1.5">
                    <div><dt class="text-[9px] text-slate-500">Flow</dt><dd class="font-medium text-slate-800">{{ solverWizardDraft.flowMode }}</dd></div>
                    <div><dt class="text-[9px] text-slate-500">Compressibility</dt><dd class="font-medium text-slate-800">{{ solverWizardDraft.compressibility }}</dd></div>
                    <div><dt class="text-[9px] text-slate-500">Phase</dt><dd class="font-medium text-slate-800">{{ solverWizardDraft.phaseModel }}</dd></div>
                    <div><dt class="text-[9px] text-slate-500">Turbulence</dt><dd class="font-medium text-slate-800">{{ solverWizardDraft.turbulence }}</dd></div>
                    <div class="col-span-2 border-t border-slate-100 pt-1.5">
                      <dt class="text-[9px] text-slate-500">Enabled models</dt>
                      <dd class="mt-0.5 break-words font-mono text-[9px] text-slate-700">{{ solverWizardResult.physics.enabledModels.join(', ') }}</dd>
                    </div>
                  </dl>
                </section>

                <section aria-label="Codex physical review" class="rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-[10px]">
                  <h3 class="font-semibold text-slate-800">Review in Codex</h3>
                  <p class="mt-1 text-slate-600">Send this exact draft to Codex. Review the reasoning there and confirm it before treating these choices as reviewed. Native preparation and validation remain separate.</p>
                  <p v-if="reviewPhase === 'preparing'" role="status">Preparing durable review reference…</p>
                  <p v-if="reviewRow && !reviewCurrent" role="status" class="mt-2 text-amber-800">Choices or saved inputs changed, or the Plan/sketch was updated. Request a new review.</p>
                  <p v-if="reviewRow?.draft_dirty || reviewRow?.source_dirty" role="status" class="mt-2 text-amber-800">Other unsaved edits were captured. Save those edits, then request a new review.</p>
                  <template v-if="reviewPhase === 'ready'">
                    <p class="mt-2 break-all font-mono">{{ reviewRow?.reference }}</p>
                    <p v-if="transport === 'accepted'">Browser annotation opened. The host controls submission to Codex.</p>
                    <p v-else-if="transport === 'copied'">Reference copied. Paste it into Codex.</p>
                    <p v-else>Use Add reference in Codex, or copy this reference into the Codex conversation.</p>
                    <div class="mt-2 flex gap-2"><button v-if="reviewCurrent" class="rounded border bg-white px-2 py-1" type="button" @click="review.copy">Copy reference</button><button v-if="reviewCurrent" class="rounded border bg-white px-2 py-1" type="button" @click="review.addReference">Add reference</button><button class="rounded border bg-white px-2 py-1" type="button" @click="review.refresh">Refresh review</button></div>
                    <details class="mt-2"><summary>Message to Codex</summary><p class="mt-1 select-text break-words">{{ reviewPrompt }}</p></details>
                  </template>
                  <div v-if="reviewCurrent && reviewRow.solver_review?.review" class="mt-2 space-y-1 border-t pt-2">
                    <strong>{{ reviewRow.solver_review.review.verdict === 'needs_changes' ? 'Changes requested' : reviewAccepted ? 'Human confirmed' : 'Awaiting your confirmation in Codex' }}</strong>
                    <p>{{ reviewRow.solver_review.review.rationale }}</p>
                    <ul class="list-disc pl-4"><li v-for="line in reviewRow.solver_review.review.checks" :key="line">{{ line }}</li></ul>
                    <p v-for="line in reviewRow.solver_review.review.limitations" :key="line" class="text-amber-800">{{ line }}</p>
                  </div>
                  <p v-if="reviewError" role="alert" class="mt-2 text-rose-700">{{ reviewError }}</p>
                  <button v-if="reviewPhase === 'failed'" type="button" class="mt-2 rounded border px-2 py-1" @click="review.retry">Retry preparation</button>
                </section>

                <div v-if="solverWizardResult.uncertain.length" class="space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[9px] text-amber-800">
                  <div class="flex items-center gap-1 font-semibold"><CircleHelp :size="11" aria-hidden="true" /> Review before native preparation</div>
                  <div v-for="warning in solverWizardResult.uncertain" :key="warning">{{ warning }}</div>
                </div>

                <div v-if="selectedWizardProfile" class="rounded border border-slate-200 bg-slate-50 px-2 py-1.5 text-[9px] text-slate-500">
                  Current profile: <span class="font-mono">{{ selectedWizardProfile.key }}</span> · {{ selectedWizardProfile.description }}
                </div>

                <div class="rounded border border-slate-200 bg-slate-50 px-2 py-1.5 text-[9px] leading-snug text-slate-500">
                  Applying updates workflow context only. Native dictionaries remain unchanged until an explicit preparation/apply action.
                </div>

                <button v-if="hasGeometry" type="button" @click="refreshCapabilityStatus"
                        :disabled="capabilityBusy || !solverWizardResult.candidate.key"
                        class="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-[10px] font-semibold text-slate-700 hover:border-blue-500 disabled:opacity-50">
                  {{ capabilityBusy ? 'Auditing…' : 'Audit selected profile' }}
                </button>
                <div v-if="capabilityStatus" class="border-l-2 pl-2 text-[10px] leading-snug"
                     :class="capabilityStatus.bundle_audit?.passed === false ? 'border-rose-500 text-rose-700' : 'border-emerald-500 text-emerald-700'">
                  <div>{{ capabilityStatus.profile }} · {{ capabilityStatus.openfoam_version }} · {{ capabilityStatus.available ? 'runtime available' : 'runtime unavailable' }}</div>
                  <div v-if="capabilityStatus.bundle_audit">
                    {{ capabilityStatus.bundle_audit.passed ? 'Atomic bundle complete' : capabilityStatus.bundle_audit.failures.length + ' blocking bundle gap(s)' }}
                  </div>
                  <div v-if="capabilityStatus.bundle_audit?.mesh?.solidFuelRegion?.cells">
                    gas {{ formatCount(capabilityStatus.bundle_audit.mesh.gas.cells) }} ·
                    film {{ formatCount(capabilityStatus.bundle_audit.mesh.filmRegion.cells) }} ·
                    solid {{ formatCount(capabilityStatus.bundle_audit.mesh.solidFuelRegion.cells) }} cells
                  </div>
                </div>
                <div v-if="capabilityError" class="text-[10px] text-rose-700">{{ capabilityError }}</div>
              </aside>
            </div>

          </div>
            <footer class="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-white px-4 py-3">
              <span v-if="!canApply" class="mr-auto text-xs text-slate-600">{{ uiText('project.solverUseProjectChange') }}</span>
              <button type="button" class="rounded border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50" @click="cancelSolverWizard">Cancel</button>
              <button type="button" data-testid="apply-solver-context" :disabled="!canApply" class="rounded border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-50" :title="reviewAccepted ? 'Adopt the reviewed context into the workflow draft; saving and native preparation stay separate' : 'Manual context adoption; no Codex review is claimed'" @click="applySolverWizard">{{ reviewAccepted ? 'Apply reviewed context' : 'Apply context' }}</button>
              <button type="button" data-testid="request-solver-review" :disabled="reviewBusy || !reviewSaved?.case_id || !prepareReview" class="rounded bg-blue-600 px-3 py-1.5 text-[10px] font-semibold text-white disabled:opacity-50" @click="review.request($event.currentTarget)">Review in Codex</button>
            </footer>
    </section>
  </SettingsPage>
</template>
<style>
dialog.solver-decision { width:min(1120px,96vw); height:min(810px,94vh); margin:auto; border-radius:8px; padding:0; }
dialog.solver-decision::backdrop { background:#0f172a73; }
.settings-pages > section.settings-page.solver-decision:not([hidden]) { padding:0; }
</style>
