import { computed, getCurrentInstance, onUnmounted, ref, watch } from 'vue'
import { createCaseRequestGate } from '../utils/caseScope.js'

const PLOT_EQUATIONS = [
  ['Ux', '#2563eb'],
  ['Uy', '#3b82f6'],
  ['Uz', '#60a5fa'],
  ['p_rgh', '#dc2626'],
  ['h', '#f59e0b'],
  ['k', '#10b981'],
  ['CH4', '#a855f7'],
  ['O2', '#14b8a6'],
]

/**
 * Own the solver job lifecycle while Properties keeps the solver form and
 * rendering concerns. Network details are passed in so the controller can
 * be exercised without mounting the full Properties component.
 */
export function useSolverRunController({
  workflow,
  session,
  solverClient,
  buildSolverRequest,
  pickError,
  emit,
  controlDict,
  patchTypeMap,
  solverProfile,
  capabilityBundle,
  firePhase,
  executionConfig,
  nProcs,
  bootstrapTemplate,
}) {
  const job = ref(null)
  const jobTail = ref('')
  const polling = ref(false)
  const jobKind = ref('')
  const caseValidation = ref(null)
  const residuals = ref([])
  const showRawLog = ref(false)
  const pausing = ref(false)
  const pauseError = ref('')
  const resuming = ref(false)
  const reattaching = ref(false)
  const taskScope = createCaseRequestGate()

  let pollTimer = null
  let reattachSequence = 0
  let validationSequence = 0

  function casePath() {
    return workflow.geometry?.case_path || ''
  }

  async function loadCaseValidation() {
    const path = casePath()
    const sequence = ++validationSequence
    const token = taskScope.capture(path)
    if (!path) {
      caseValidation.value = null
      return
    }
    try {
      const { data } = await solverClient.validationStatus(path)
      if (sequence !== validationSequence || !taskScope.accepts(token, casePath())) return
      caseValidation.value = data
    } catch {
      if (sequence === validationSequence && taskScope.accepts(token, casePath())) caseValidation.value = null
    }
  }

  const residualSeries = computed(() => {
    const series = []
    for (const [equation, color] of PLOT_EQUATIONS) {
      const points = []
      for (const step of residuals.value) {
        const residual = step.residuals?.[equation]
        if (residual && Number.isFinite(residual.initial) && residual.initial > 0) {
          points.push({ t: step.time, v: residual.initial })
        }
      }
      if (points.length) series.push({ label: equation, color, points })
    }
    return series
  })

  const tMaxSeries = computed(() => {
    const points = residuals.value
      .filter(step => Number.isFinite(step.max_T))
      .map(step => ({ t: step.time, v: step.max_T }))
    return points.length
      ? [{ label: 'max T', color: '#dc2626', points }]
      : []
  })

  const latestStep = computed(() => residuals.value[residuals.value.length - 1] || null)
  const progressPct = computed(() => {
    const time = latestStep.value?.time ?? 0
    const end = controlDict.end_time || 1
    return Math.min(100, Math.max(0, (time / end) * 100))
  })

  function stopPoll() {
    polling.value = false
    if (pollTimer) clearInterval(pollTimer)
    pollTimer = null
  }

  function startPoll() {
    stopPoll()
    polling.value = true
    pollTimer = setInterval(async () => {
      if (!job.value) return
      try {
        const [statusRes, residualRes] = await Promise.all([
          solverClient.status(job.value.job_id),
          solverClient.residuals(job.value.job_id, 1200),
        ])
        jobTail.value = statusRes.data.log_tail || ''
        job.value.status = statusRes.data.status
        job.value.return_code = statusRes.data.return_code
        job.value.execution = statusRes.data.execution ?? null
        residuals.value = residualRes.data.timesteps || []
        if (statusRes.data.status === 'done' || statusRes.data.status === 'failed') {
          stopPoll()
          if (jobKind.value === 'prepare') void loadCaseValidation()
        }
      } catch {
        // A transient status/log failure should not stop the next poll.
      }
    }, 2000)
  }

  async function applyPreRunInputs(path, { includeEmptyMonitors = false } = {}) {
    if (workflow.externalHeatFluxes?.length) {
      await solverClient.applyExternalHeatFlux({
        case_path: path,
        boundaries: workflow.externalHeatFluxes,
      })
    }
    const airflow = workflow.airflow
    if (airflow?.forced_boundaries?.length || airflow?.porous_cell_zones?.length) {
      await solverClient.applyAirflow({
        case_path: path,
        airflow,
      })
    }
    if (includeEmptyMonitors || (workflow.monitors && (
      workflow.monitors.cross_sections?.length
      || workflow.monitors.patch_monitors?.length
      || workflow.monitors.probes?.length
    ))) {
      await solverClient.applyMonitors({
        case_path: path,
        monitors: workflow.monitors || {},
      })
    }
  }

  async function runSolver() {
    const path = casePath()
    if (!path) return
    job.value = null
    jobTail.value = ''
    try {
      await applyPreRunInputs(path)
    } catch (error) {
      const reason = 'Run preparation failed before solver launch: ' + pickError(error)
      caseValidation.value = { export_ready: false, reason }
      jobTail.value = reason
      throw new Error(reason)
    }
    const response = await solverClient.run(buildSolverRequest({
      casePath: path,
      controlDict,
      workflow,
      patchTypes: patchTypeMap(),
      solverProfile: solverProfile.value,
      capabilityBundle: capabilityBundle.value,
      firePhase: firePhase.value,
      nProcs: executionConfig.value.cpu_processes || nProcs.value,
      execution: executionConfig.value,
      bootstrapTemplate: bootstrapTemplate.value,
    }))
    job.value = response.data
    jobKind.value = 'solver'
    emit('update', { jobId: response.data.job_id })
    startPoll()
  }

  async function prepareAndValidate() {
    const path = casePath()
    if (!path || polling.value) return
    job.value = null
    jobTail.value = ''
    caseValidation.value = null
    try {
      await applyPreRunInputs(path, { includeEmptyMonitors: true })
      const response = await solverClient.prepare(buildSolverRequest({
        casePath: path,
        controlDict,
        workflow,
        patchTypes: patchTypeMap(),
        solverProfile: solverProfile.value,
        capabilityBundle: capabilityBundle.value,
        firePhase: firePhase.value,
        nProcs: nProcs.value,
        bootstrapTemplate: bootstrapTemplate.value,
      }))
      job.value = response.data
      jobKind.value = 'prepare'
      startPoll()
    } catch (error) {
      caseValidation.value = {
        status: 'failed',
        export_ready: false,
        reason: pickError(error),
      }
    }
  }

  async function pauseRun() {
    const path = casePath()
    if (!path) return
    pausing.value = true
    pauseError.value = ''
    try {
      await solverClient.pause({ case_path: path, mode: 'writeNow' })
    } catch (error) {
      pauseError.value = pickError(error)
    } finally {
      pausing.value = false
    }
  }

  async function resumeRun() {
    const path = casePath()
    if (!path || resuming.value || polling.value) return
    resuming.value = true
    const resumeControlDict = { ...controlDict, start_from: 'latestTime' }
    try {
      const response = await solverClient.run(buildSolverRequest({
        casePath: path,
        controlDict: resumeControlDict,
        workflow,
        patchTypes: patchTypeMap(),
        solverProfile: solverProfile.value,
        capabilityBundle: capabilityBundle.value,
        firePhase: firePhase.value,
        nProcs: nProcs.value,
        bootstrapTemplate: false,
        resume: true,
        includePhysicalModel: false,
      }))
      job.value = response.data
      emit('update', { jobId: response.data.job_id })
      residuals.value = []
      startPoll()
    } catch (error) {
      pauseError.value = pickError(error)
    } finally {
      resuming.value = false
    }
  }

  const isResumable = computed(() => {
    if (!job.value || polling.value || resuming.value) return false
    const lastTime = latestStep.value?.time ?? 0
    return lastTime > 0 && lastTime < (controlDict.end_time ?? 0) - 1e-6
  })

  async function reattachToCase({ reset = false } = {}) {
    const path = casePath()
    if (!path) return
    if (reset) {
      stopPoll()
      job.value = null
      jobTail.value = ''
      residuals.value = []
    }
    const token = taskScope.capture(path)
    const request = ++reattachSequence
    reattaching.value = true
    try {
      const { data } = await solverClient.residualsByCase(path, 1200)
      if (!taskScope.accepts(token, casePath()) || request !== reattachSequence) return
      if (!data.job_id && !data.n_steps) return
      job.value = {
        job_id: data.job_id || ('reattached:' + path.split('/').pop()),
        status: data.status,
        return_code: data.return_code ?? null,
        error: data.error || null,
        execution: data.execution ?? null,
        started_at: data.started_at ?? null,
        application: data.application || null,
        n_procs: data.n_procs ?? null,
        recovered_at: data.recovered_at ?? null,
      }
      residuals.value = data.timesteps
      jobTail.value = data.log_tail || ''
      if (data.job_id) emit('update', { jobId: data.job_id })
      if (['starting', 'running', 'postprocess_pending'].includes(data.status)) {
        stopPoll()
        polling.value = true
        pollTimer = setInterval(async () => {
          try {
            const { data: update } = await solverClient.residualsByCase(path, 1200)
            if (!taskScope.accepts(token, casePath()) || request !== reattachSequence) return
            residuals.value = update.timesteps || []
            jobTail.value = update.log_tail || ''
            if (job.value) {
              job.value.status = update.status
              job.value.return_code = update.return_code ?? null
              job.value.error = update.error || null
              job.value.execution = update.execution ?? null
            }
            if (update.status === 'done' || update.status === 'failed') stopPoll()
          } catch {
            // Keep the reattach poll alive across transient API failures.
          }
        }, 2000)
      }
    } catch {
      // Reattach is best effort; a Case without a persisted job stays idle.
    } finally {
      if (taskScope.accepts(token, casePath()) && request === reattachSequence) {
        reattaching.value = false
      }
    }
  }

  watch(
    [() => workflow.geometry?.case_path, () => session?.identity?.generation],
    ([path]) => {
      taskScope.begin(path)
      caseValidation.value = null
      reattachSequence += 1
      reattaching.value = false
      if (!path) {
        stopPoll()
        job.value = null
        jobTail.value = ''
        residuals.value = []
        return
      }
      void reattachToCase({ reset: true })
    },
    { immediate: true, flush: 'sync' },
  )

  if (getCurrentInstance()) {
    onUnmounted(() => {
      taskScope.begin('')
      reattachSequence += 1
      stopPoll()
    })
  }

  return {
    job,
    jobTail,
    polling,
    jobKind,
    caseValidation,
    residuals,
    showRawLog,
    residualSeries,
    tMaxSeries,
    latestStep,
    progressPct,
    pausing,
    pauseError,
    resuming,
    isResumable,
    reattaching,
    loadCaseValidation,
    runSolver,
    prepareAndValidate,
    pauseRun,
    resumeRun,
    reattachToCase,
    stopPoll,
  }
}
