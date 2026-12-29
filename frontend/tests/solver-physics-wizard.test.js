import test from 'node:test'
import assert from 'node:assert/strict'
import { inferSolverWizardState, resolveSolverWizard, rankSolverCandidates } from '../src/utils/solverPhysicsWizard.js'

test('wizard infers the old simpleFoam Case without changing its profile identity', () => {
  const workflow = {
    solver: { application: 'simpleFoam', version: 'v2206', distribution: 'openfoam-com', profile: 'simpleFoam-v2206' },
    solverConfig: { application: 'simpleFoam', transient: false },
    physics: { enabledModels: ['transport.newtonian', 'turbulence.kOmegaSST'], settings: {} },
  }
  const state = inferSolverWizardState(workflow)
  assert.equal(state.flowMode, 'steady')
  assert.equal(state.compressibility, 'incompressible')
  assert.equal(state.turbulence, 'ras')
  const result = resolveSolverWizard(state, workflow, [{ key: 'simpleFoam-v2206', application: 'simpleFoam', available: true, openfoam_version: 'v2206', distribution: 'openfoam-com' }])
  assert.equal(result.solver.application, 'simpleFoam')
  assert.equal(result.solver.profile, 'simpleFoam-v2206')
  assert.equal(result.resolvedPhysicsContext.needsReview, false)
})

test('wizard adds energy dependencies and flags frontend-only models', () => {
  const workflow = { solver: { application: 'simpleFoam', profile: 'simpleFoam-v2206' } }
  const state = {
    ...inferSolverWizardState(workflow),
    flowMode: 'transient',
    compressibility: 'compressible',
    combustion: true,
    radiation: true,
    energy: true,
    rotation: true,
  }
  const result = resolveSolverWizard(state, workflow, [])
  assert.equal(result.solver.application, 'fireFoam')
  assert.ok(result.physics.enabledModels.includes('thermo.heRhoThermo'))
  assert.ok(result.physics.enabledModels.includes('combustion.edm'))
  assert.ok(result.uncertain.some(message => message.includes('rotation.mrf')))
  assert.equal(result.resolvedPhysicsContext.source, 'frontend-wizard')
})

test('wizard state is local until the caller explicitly applies its result', () => {
  const workflow = { solverConfig: { application: 'simpleFoam', profile: 'simpleFoam-v2206' } }
  const state = inferSolverWizardState(workflow)
  state.flowMode = 'transient'
  assert.equal(workflow.solverConfig.application, 'simpleFoam')
  assert.equal(resolveSolverWizard(state, workflow, []).solver.application, 'pimpleFoam')
})

test('ranked candidates prioritize physics over installation and expose conflicting decisions', () => {
  const state = inferSolverWizardState({})
  const profiles = [
    { key: 'pimple', application: 'pimpleFoam', available: true },
    { key: 'simple', application: 'simpleFoam', available: false },
  ]
  const before = JSON.stringify({ state, profiles })
  const result = rankSolverCandidates(state, {}, profiles)
  assert.equal(result[0].key, 'simple')
  assert.equal(result[0].compatible, true)
  assert.equal(result[0].supported, false)
  assert.ok(result.find(row => row.key === 'pimple').conflicts.some(row => row.key === 'flowMode'))
  assert.equal(JSON.stringify({ state, profiles }), before)
  state.flowMode = 'transient'
  assert.equal(rankSolverCandidates(state, {}, profiles)[0].key, 'pimple')
})

test('same application profiles remain separate and runtime breaks equal physics ties', () => {
  const state = { ...inferSolverWizardState({}), flowMode: 'transient', compressibility: 'compressible', energy: true, combustion: true }
  const rows = rankSolverCandidates(state, { solverConfig: { profile: 'fm' } }, [
    { key: 'fm', application: 'fireFoam', available: false, openfoam_version: 'v2306' },
    { key: 'stock', application: 'fireFoam', available: true, openfoam_version: 'v2206' },
  ])
  assert.equal(rows[0].key, 'stock')
  assert.equal(rows[1].key, 'fm')
  assert.equal(rows.filter(row => row.application === 'fireFoam').length, 2)
  const selected = resolveSolverWizard(state, {}, rows.filter(row => row.key), 'profile:fm')
  assert.equal(selected.solver.profile, 'fm')
  assert.ok(selected.uncertain.length)
})

test('heat and multiphase decisions reorder candidates without inventing profile identity or optional capabilities', () => {
  const state = { ...inferSolverWizardState({}), flowMode: 'transient', compressibility: 'compressible', energy: true }
  const rows = rankSolverCandidates(state, {}, [
    { key: 'heat', application: 'buoyantPimpleFoam', available: true },
    { key: 'flow', application: 'rhoPimpleFoam', available: true },
    { key: 'fire', application: 'fireFoam', available: true },
  ])
  assert.deepEqual(new Set(rows.slice(0, 2).map(row => row.application)), new Set(['rhoPimpleFoam', 'buoyantPimpleFoam']))
  const phase = resolveSolverWizard({ ...inferSolverWizardState({}), flowMode: 'transient', phaseModel: 'multiphase', lagrangian: true },
    { solver: { profile: 'old-simple', version: 'v9999' } }, [])
  assert.equal(phase.candidate.application, 'interFoam')
  assert.equal(phase.solver.profile, null)
  assert.equal(phase.solver.version, 'not resolved')
  assert.ok(phase.candidate.unknown.some(row => row.key === 'lagrangian'))
  assert.equal(phase.resolvedPhysicsContext.needsReview, true)
})

test('custom version capabilities can be advertised explicitly and unknown families are not declared compatible', () => {
  const state = inferSolverWizardState({})
  const profiles = [{ key: 'unknown', application: 'foamRun', available: true },
    { key: 'module', application: 'foamRun', available: true, decision_features: {
      flowMode: 'steady', compressibility: 'incompressible', phaseModel: 'single', energy: false, combustion: false,
    } }]
  const rows = rankSolverCandidates(state, {}, profiles)
  assert.equal(rows[0].key, 'module')
  assert.equal(rows.find(row => row.key === 'unknown').matchLabel, 'Capabilities unspecified')
})
