import assert from 'node:assert/strict'
import test from 'node:test'
import { boxConfiguration, boxFormFromConfiguration, nativeFilesPending, starterBoxForm, changeBoxSetting } from '../src/utils/nativeBoxSetup.js'

test('Properties box changes stage canonical scalar and vector values without changing the source form', () => {
  const form = { ...starterBoxForm(), profile: 'pimpleFoam-v2206' }
  const changed = changeBoxSetting(changeBoxSetting(form, 'deltaT', 0.004), 'initialU:2', -0.03)
  assert.equal(form.deltaT, 0.001)
  assert.deepEqual(form.initialU, [0, 0, 0])
  const configuration = boxConfiguration(changed)
  assert.equal(configuration.parameters.delta_t.value, 0.004)
  assert.deepEqual(configuration.parameters.initial_velocity.value, [0, 0, -0.03])
  assert.throws(() => changeBoxSetting(form, 'profile', 'another-version'), /dedicated editor/)
})

test('manual box identity and native status do not depend on editable notes', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  const configuration = { ...boxConfiguration(form), notes: [] }
  assert.equal(configuration.editor_origin, 'manual_box_v1')
  assert.equal(boxFormFromConfiguration(configuration)?.profile, form.profile)
  assert.equal(nativeFilesPending({ configuration, preparation: { status: 'not_prepared' } }), true)
  assert.equal(nativeFilesPending({ configuration: { ...configuration, notes: ['translated'] }, preparation: { status: 'stale' } }), true)
  assert.equal(nativeFilesPending({ configuration, preparation: { status: 'native_generated' } }), false)
})

test('manual form refuses configuration fields it cannot preserve', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  const configuration = boxConfiguration(form)
  assert.equal(boxFormFromConfiguration({ ...configuration, parameters: {
    ...configuration.parameters, custom_coefficient: { value: 2, unit: '1', status: 'user' },
  } }), null)
  assert.equal(boxFormFromConfiguration({ ...configuration, materials: [{ name: 'solid' }] }), null)
  assert.equal(boxFormFromConfiguration({ ...configuration, intent: {
    ...configuration.intent, fluid: { ...configuration.intent.fluid, source: 'external', status: 'paper' },
  } }), null)
})

test('adopted native value stays editable and keeps evidence across another manual save', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  const configuration = boxConfiguration(form)
  const inlet = configuration.boundaries.find(row => row.target === 'xmin')
  inlet.parameters.velocity = { ...inlet.parameters.velocity, value: [0.028, 0, 0], status: 'user',
    source: 'Adopted from native input 0/U:boundaryField/boundary_xmin/value',
    note: 'Native file value adopted after hash-bound review.' }
  const loaded = boxFormFromConfiguration(configuration)
  assert.equal(loaded?.inletSpeed, 0.028)
  const unchanged = boxConfiguration(loaded, configuration)
  assert.deepEqual(unchanged.boundaries.find(row => row.target === 'xmin').parameters.velocity, inlet.parameters.velocity)
  loaded.inletSpeed = 0.03
  const changed = boxConfiguration(loaded, configuration)
  const velocity = changed.boundaries.find(row => row.target === 'xmin').parameters.velocity
  assert.deepEqual(velocity.value, [0.03, 0, 0])
  assert.equal(velocity.status, 'user')
  assert.equal(velocity.source, 'Workbench manual form')
  assert.equal(boxFormFromConfiguration(changed)?.inletSpeed, 0.03)
})

test('legacy scalar inlet velocity round-trips as an X vector, including zero', () => {
  const form = { ...starterBoxForm(), profile: 'pimpleFoam-v2206' }
  const configuration = boxConfiguration(form)
  const inlet = configuration.boundaries.find(row => row.target === 'xmin')
  inlet.parameters.velocity = { ...inlet.parameters.velocity, value: 0 }
  const loaded = boxFormFromConfiguration(configuration)
  assert.deepEqual(loaded?.inletVector, [0, 0, 0])
  assert.equal(loaded?.inletSpeed, 0)
  assert.deepEqual(boxConfiguration(loaded).boundaries.find(row => row.target === 'xmin').parameters.velocity.value, [0, 0, 0])
})

test('manual form declines a native domain or boundary combination it cannot represent', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  const configuration = boxConfiguration(form)
  configuration.geometry.domain_min_m = [1, 0, 0]
  assert.equal(boxFormFromConfiguration(configuration), null)
  configuration.geometry.domain_min_m = [0, 0, 0]
  configuration.boundaries.find(row => row.target === 'xmin').parameters.velocity.value = [0.02, 1, 0]
  assert.deepEqual(boxFormFromConfiguration(configuration)?.inletVector, [0.02, 1, 0])
  configuration.boundaries.find(row => row.target === 'xmin').parameters.velocity.value = [0.02, 1]
  assert.equal(boxFormFromConfiguration(configuration), null)
})

test('channel inlet schedule remains editable and round-trips without dropping the function', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  form.width = 0.04
  form.endTime = 0.04
  form.inletMode = 'ramp_parabolic'
  form.inletSchedule = [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]]
  const configuration = boxConfiguration(form)
  assert.equal(configuration.inlet_function.spatial_profile, 'parabolic_y')
  assert.equal(configuration.inlet_function.height_m, 0.04)
  assert.equal(boxFormFromConfiguration(configuration)?.inletMode, 'ramp_parabolic')
  const loaded = boxFormFromConfiguration(configuration)
  assert.deepEqual(boxConfiguration(loaded, configuration).inlet_function, configuration.inlet_function)
  loaded.inletSchedule[2][1] = 0.03
  loaded.inletSchedule[3][1] = 0.03
  const changed = boxConfiguration(loaded, configuration)
  assert.deepEqual(changed.boundaries.find(row => row.target === 'xmin').parameters.velocity.value, [0.03, 0, 0])
  assert.deepEqual(changed.inlet_function.time_values_s_mps[2], [0.02, 0.03])
  assert.equal(boxFormFromConfiguration(changed)?.inletMode, 'ramp_parabolic')
})

test('manual form refuses unsupported inlet functions rather than dropping them', () => {
  const form = starterBoxForm()
  form.profile = 'pimpleFoam-v2206'
  form.inletMode = 'ramp_uniform'
  form.endTime = 0.04
  form.inletSchedule = [[0, 0], [0.02, 0.02]]
  const configuration = boxConfiguration(form)
  assert.equal(boxFormFromConfiguration(configuration)?.inletMode, 'ramp_uniform')
  configuration.inlet_function.patch = 'boundary_ymin'
  assert.equal(boxFormFromConfiguration(configuration), null)
})

test('unrelated manual box edits preserve enabled and disabled field-output settings and seconds', () => {
  const form = { ...starterBoxForm(), profile: 'pimpleFoam-v2206' }
  for (const enabled of [true, false]) {
    const baseline = { ...boxConfiguration(form), field_output: { enabled, interval_steps: 25 } }
    const reopened = boxFormFromConfiguration(baseline)
    reopened.inletSpeed = 0.03
    const changed = boxConfiguration(reopened, baseline)
    assert.deepEqual(changed.field_output, baseline.field_output)
    assert.deepEqual(changed.parameters.write_interval, baseline.parameters.write_interval)
  }
})


test('human-reviewed AI provenance stays manually editable and survives unchanged Save', () => {
  const configuration = boxConfiguration({ ...starterBoxForm(), profile: 'pimpleFoam-v2206' })
  configuration.parameters.mesh_cells = { ...configuration.parameters.mesh_cells, status: 'user', source: 'Workbench AI suggestion exact-request; human reviewed', note: 'Accepted suggestion: Compare resolution.', page: null }
  configuration.notes.push('Preserved prior evidence in AI acceptance record')
  const form = boxFormFromConfiguration(configuration)
  assert.ok(form)
  const unchanged = boxConfiguration(form, configuration)
  assert.deepEqual(unchanged.parameters.mesh_cells, configuration.parameters.mesh_cells)
})


test('manual geometry edits retain saved execution resources', () => {
  const form = { ...starterBoxForm(), profile: 'pimpleFoam-v2206' }
  const baseline = { ...boxConfiguration(form), run_execution: { target: 'local', cpu_processes: 2 } }
  const loaded = boxFormFromConfiguration(baseline)
  assert.ok(loaded)
  assert.deepEqual(boxConfiguration({ ...loaded, length: 2 }, baseline).run_execution, baseline.run_execution)
})
