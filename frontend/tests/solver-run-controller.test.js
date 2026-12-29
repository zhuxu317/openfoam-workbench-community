import assert from 'node:assert/strict'
import { effectScope, reactive, ref } from 'vue'
import { test } from 'node:test'
import { useSolverRunController } from '../src/lib/solverRunController.js'

function makeController(overrides = {}) {
  const workflow = {
    geometry: { case_path: '/cases/demo' },
    externalHeatFluxes: [],
    monitors: { cross_sections: [], patch_monitors: [], probes: [] },
  }
  const controlDict = { end_time: 10, start_from: 'latestTime' }
  const solverProfile = ref('profile-a')
  const capabilityBundle = ref('steady')
  const firePhase = ref('free_burn')
  const executionConfig = ref({
    target: 'remote',
    working_directory: '/scratch/demo',
    cpu_processes: 4,
    double_precision: true,
    gpu_enabled: true,
  })
  const nProcs = ref(1)
  const bootstrapTemplate = ref(true)
  const calls = []
  const emitted = []
  const solverClient = {
    residualsByCase: async () => ({ data: { job_id: null, n_steps: 0 } }),
    validationStatus: async () => ({ data: { export_ready: true } }),
    run: async payload => {
      calls.push({ method: 'run', payload })
      return { data: { job_id: 'job-1', status: 'starting' } }
    },
    prepare: async payload => {
      calls.push({ method: 'prepare', payload })
      return { data: { job_id: 'job-2', status: 'starting' } }
    },
    status: async () => ({ data: { status: 'done', return_code: 0, log_tail: 'done' } }),
    residuals: async () => ({ data: { timesteps: [] } }),
    pause: async payload => {
      calls.push({ method: 'pause', payload })
      return { data: { status: 'accepted' } }
    },
    applyExternalHeatFlux: async payload => {
      calls.push({ method: 'applyExternalHeatFlux', payload })
      return { data: { status: 'applied' } }
    },
    applyAirflow: async payload => {
      calls.push({ method: 'applyAirflow', payload })
      return { data: { status: 'applied' } }
    },
    applyMonitors: async payload => {
      calls.push({ method: 'applyMonitors', payload })
      return { data: { status: 'applied' } }
    },
  }
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useSolverRunController({
      workflow,
      session: null,
      solverClient,
      buildSolverRequest: options => ({ ...options }),
      pickError: error => error.message,
      emit: (...args) => emitted.push(args),
      controlDict,
      patchTypeMap: () => ({ inlet: 'patch' }),
      solverProfile,
      capabilityBundle,
      firePhase,
      executionConfig,
      nProcs,
      bootstrapTemplate,
      ...overrides,
    })
  })
  return { controller, workflow, calls, emitted, scope }
}

test('validation reads cannot replace the current Case with an obsolete response', async () => {
  const workflow = reactive({ geometry:{case_path:'/cases/A'} })
  const resolvers = []
  const {controller,scope} = makeController({workflow,solverClient:{
    residualsByCase:async()=>({data:{job_id:null,n_steps:0}}),
    validationStatus:()=>new Promise(resolve=>resolvers.push(resolve)),
  }})
  const old = controller.loadCaseValidation()
  workflow.geometry.case_path='/cases/B'
  assert.equal(controller.caseValidation.value,null)
  const fresh = controller.loadCaseValidation()
  resolvers[1]({data:{export_ready:false,case_path:'/cases/B'}})
  await fresh
  resolvers[0]({data:{export_ready:true,case_path:'/cases/A'}})
  await old
  assert.deepEqual(controller.caseValidation.value,{export_ready:false,case_path:'/cases/B'})
  controller.stopPoll();scope.stop()
})

test('solver run controller builds and launches the shared execution request', async () => {
  const { controller, calls, emitted, scope } = makeController()
  await controller.runSolver()
  assert.equal(calls[0].method, 'run')
  assert.equal(calls[0].payload.casePath, '/cases/demo')
  assert.equal(calls[0].payload.execution.target, 'remote')
  assert.equal(calls[0].payload.nProcs, 4)
  assert.deepEqual(calls[0].payload.patchTypes, { inlet: 'patch' })
  assert.deepEqual(emitted, [['update', { jobId: 'job-1' }]])
  assert.equal(controller.job.value.job_id, 'job-1')
  controller.stopPoll()
  scope.stop()
})

test('solver run controller routes pre-run inputs through the solver client boundary', async () => {
  const { controller, workflow, calls, scope } = makeController()
  workflow.externalHeatFluxes = [{ patch: 'burner', value: 50 }]
  workflow.airflow = { forced_boundaries: [{ patch: 'inlet', flow: 2 }], porous_cell_zones: [] }
  workflow.monitors = { probes: [{ name: 'p', field: 'T' }] }
  await controller.prepareAndValidate()
  assert.deepEqual(calls.slice(0, 4).map(call => call.method), [
    'applyExternalHeatFlux',
    'applyAirflow',
    'applyMonitors',
    'prepare',
  ])
  scope.stop()
})

test('solver run controller exposes residual presentation and pause/resume state', async () => {
  const { controller, calls, scope } = makeController()
  controller.residuals.value = [
    { time: 1, max_T: 420, residuals: { Ux: { initial: 0.1 } } },
  ]
  assert.equal(controller.residualSeries.value[0].label, 'Ux')
  assert.equal(controller.tMaxSeries.value[0].points[0].v, 420)
  assert.equal(controller.progressPct.value, 10)
  await controller.pauseRun()
  assert.equal(calls.at(-1).method, 'pause')
  controller.stopPoll()
  scope.stop()
})
