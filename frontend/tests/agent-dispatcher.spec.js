import { expect, test } from '@playwright/test'

async function authenticate(page) {
  const username = process.env.PREPFOAM_DEMO_USERNAME
  const password = process.env.PREPFOAM_DEMO_PASSWORD
  if (username && password) {
    await page.setExtraHTTPHeaders({
      Authorization: `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`,
    })
  }
}

test('OpenSCAD module removal refreshes in place without navigating away', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const nodes = []
    const removals = []
    const workflow = {
      caseName: 'rack_case',
      geometry: {
        case_path: '/data/cases/rack_case',
        params: { source: 'openscad' },
      },
    }
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => workflow,
      updateWorkflow: () => {},
      setCurrentNode: node => nodes.push(node),
      setAgentSection: () => {},
      say: () => {},
      clientRefs: {},
      freeformTools: {
        removeModule: async moduleName => {
          removals.push(moduleName)
          return { removed_module: moduleName }
        },
      },
    })

    const result = await dispatcher.run([{
      kind: 'remove_openscad_module',
      module_name: 'Solid_Steel_LinerArray',
    }])
    return { result, nodes, removals, workflow }
  })

  expect(state.result.completed).toBe(1)
  expect(state.removals).toEqual(['Solid_Steel_LinerArray'])
  expect(state.nodes).toEqual([])
  expect(state.workflow.caseName).toBe('rack_case')
  expect(state.workflow.geometry.case_path).toBe('/data/cases/rack_case')
})

test('unknown action is reported as an explicit dispatcher failure', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher, describeAction } = await import('/src/lib/agent_dispatcher.js')
    const messages = []
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => ({}),
      updateWorkflow: () => {},
      setCurrentNode: () => {},
      setAgentSection: () => {},
      say: (speaker, message) => messages.push({ speaker, message }),
      clientRefs: {},
    })
    const action = { kind: 'characterization_unknown_action' }
    try {
      await dispatcher.run([action])
      return { threw: false, description: describeAction(action), messages }
    } catch (error) {
      return { threw: true, description: describeAction(action), error: String(error), messages }
    }
  })

  expect(state.threw).toBe(true)
  expect(state.description).toBe('characterization_unknown_action')
  expect(state.error).toContain('unhandled action kind')
})

test('conversational OpenSCAD edit uses the compiled geometry refresh path', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const edits = []
    const nodes = []
    const workflow = {
      caseName: 'rack_case',
      geometry: {
        case_path: '/data/cases/rack_case',
        params: { source: 'openscad' },
      },
    }
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => workflow,
      updateWorkflow: () => {},
      setCurrentNode: node => nodes.push(node),
      setAgentSection: () => {},
      say: () => {},
      clientRefs: {},
      freeformTools: {
        editGeometry: async instruction => {
          edits.push(instruction)
          return { modules: 4 }
        },
      },
    })

    const instruction = 'Join box pairs only along x and preserve the y flue.'
    const result = await dispatcher.run([{
      kind: 'edit_openscad_geometry',
      instruction,
    }])
    return { result, edits, nodes }
  })

  expect(state.result.completed).toBe(1)
  expect(state.edits).toEqual(['Join box pairs only along x and preserve the y flue.'])
  expect(state.nodes).toEqual(['geom_params'])
})

test('surface-film action schedules the harness profile for the next mesh job', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const nodes = []
    const updates = []
    const messages = []
    const workflow = {
      caseName: 'rack_case',
      geometry: {
        case_path: '/data/cases/rack_case',
        mesh_path: '/data/cases/rack_case/constant/polyMesh',
        patches: ['Floor', 'Fuel_Cardboard_BoxArray'],
      },
      caseStatus: { has_mesh: true },
      suppression: { enabled: true, surface_film: false, sprinklers: [] },
    }
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => workflow,
      updateWorkflow: patch => updates.push(patch),
      setCurrentNode: node => nodes.push(node),
      setAgentSection: () => {},
      setPhase: () => {},
      say: (speaker, message) => messages.push({ speaker, message }),
      clientRefs: {},
    })

    const result = await dispatcher.run([{
      kind: 'prepare_surface_film',
      patches: [],
      use_harness_profile: true,
      profile_id: 'fm-v2306-rack-surface-film-v1',
    }])
    return { result, nodes, updates, messages }
  })

  expect(state.result.completed).toBe(1)
  expect(state.nodes).toEqual(['geom_sprinklers'])
  expect(state.updates.at(-1).suppression.surface_film).toBe(true)
  expect(state.updates.at(-1).suppression.surface_film_profile_id).toBe('fm-v2306-rack-surface-film-v1')
  expect(state.messages.at(-1).message).toContain('next Generate/Regenerate Mesh job')
  expect(state.messages.at(-1).message).toContain('Mesh progress panel')
})

test('probe update and removal mutate monitors by exact stable name', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const nodes = []
    const workflow = {
      monitors: {
        cross_sections: [], patch_monitors: [], volume_monitors: [],
        cloud_monitors: [], iso_surfaces: [],
        probes: [
          { name: 'probe_left', position: [1, 2, 3], fields: ['T'] },
          { name: 'probe_right', position: [4, 5, 6], fields: ['T', 'O2'] },
        ],
      },
    }
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => workflow,
      updateWorkflow: patch => Object.assign(workflow, patch),
      setCurrentNode: node => nodes.push(node),
      setAgentSection: () => {},
      say: () => {},
      clientRefs: {},
    })

    const result = await dispatcher.run([
      { kind: 'update_probe', name: 'probe_left', position: [1, 2, 3.5] },
      { kind: 'remove_probe', name: 'probe_right' },
    ])
    return { result, nodes, probes: workflow.monitors.probes }
  })

  expect(state.result.completed).toBe(2)
  expect(state.nodes).toEqual(['monitor_probes', 'monitor_probes'])
  expect(state.probes).toEqual([
    { name: 'probe_left', position: [1, 2, 3.5], fields: ['T'] },
  ])
})

test('burner action preserves a Co-Pilot wall-face inlet selection', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')

  const state = await page.evaluate(async () => {
    const { AgentDispatcher } = await import('/src/lib/agent_dispatcher.js')
    const updates = []
    const nodes = []
    const workflow = {
      geometry: {
        case_path: '/data/cases/rack_case',
        patches: ['Floor', 'Fuel_Cardboard_BoxArray'],
      },
      sources: [],
    }
    const dispatcher = new AgentDispatcher({
      getWorkflow: () => workflow,
      updateWorkflow: patch => updates.push(patch),
      setCurrentNode: node => nodes.push(node),
      setAgentSection: () => {},
      say: () => {},
      clientRefs: {},
    })

    const result = await dispatcher.run([{
      kind: 'add_burner_source',
      name: 'rack_pilot',
      source_mode: 'fuel',
      delivery_mode: 'surface_patch',
      patch_name: 'RackPilot_Inlet',
      patch_creation: {
        parent_patch: 'Floor',
        center: [1, 2, 0],
        normal: [0, 0, 1],
        radius: 0.0127,
        half_thickness: 0.01,
      },
      start_time: 0,
      duration: 30,
      target_hrr: 22500,
      heat_of_combustion: 46400000,
      fuel_species: 'CH4',
      inlet_temperature: 293.15,
      pilot_power: 0,
    }])
    return { result, source: updates.at(-1).sources[0], nodes }
  })

  expect(state.result.completed).toBe(1)
  expect(state.source.delivery_mode).toBe('surface_patch')
  expect(state.nodes).toEqual(['geom_ignitors'])
  expect(state.source.duration).toBe(30)
  expect(state.source.patch_creation).toEqual({
    parent_patch: 'Floor',
    center: [1, 2, 0],
    normal: [0, 0, 1],
    radius: 0.0127,
    half_thickness: 0.01,
  })
})
