// Agent dispatcher — executes the action stream returned by /copilot/plan
// against the live workflow state. Each action is a function that mutates
// the same reactive objects Properties.vue mutates, so the existing UI
// rendering plumbing is reused unchanged.
//
// The dispatcher is *imperative* rather than functional because the
// underlying actions are imperative (calling backend endpoints, mutating
// state). A future version could batch UI-only mutations.
import axios from 'axios'
import { sceneValidationMessage } from './sceneGeneration.js'
import { invalidateCaseAssets } from '../stores/caseAssets.js'
import { blockMeshDimensionPayload, blockMeshGenerationPayload } from '../utils/blockMeshAgent.js'
import actionCatalogDocument from '../generated/actionCatalog.json'
import { mergeBoundaryLabels } from '../utils/boundaryLabels.js'
import { llmHeaders, llmSelection } from '../stores/llmSelection.js'
import { meshPartitionedSurface } from './surfacePartitions.js'

export const ACTION_METADATA = Object.freeze(Object.fromEntries(
  actionCatalogDocument.actions.map(action => [action.type, Object.freeze(action)]),
))

const SECTION_OF_KIND = Object.freeze(Object.fromEntries(
  actionCatalogDocument.actions.map(action => [action.type, action.section]),
))

const NODE_OF_KIND = Object.freeze(Object.fromEntries(
  actionCatalogDocument.actions.map(action => [action.type, action.node_type]),
))

// Minimum time each step is visible so the user can read the narration
// and the spinner makes sense.
const MIN_STEP_MS = 600

// Max number of LLM-driven recovery rounds before giving up.
const MAX_RECOVERIES = 3

// `which` log to fetch when an action of this kind fails. Anything not
// listed falls back to 'auto' (most-recently-modified log.* in the case).
const LOG_OF_KIND = {
  generate_geometry: 'snappy',
  pick_template:     'snappy',
  run_solver:        'solver',
  resume_solver:     'solver',
  pause_solver:      'solver',
}

// Soft-stuck heuristic for the solver poll: if `n_steps` doesn't advance
// for this many ms we assume the run is hung and throw so the recovery
// loop can ask the LLM to diagnose from the log.
const SOLVER_STALL_MS = 5 * 60 * 1000

// Human-readable one-liner for a pending action — shown in the chat's
// "confirm step" card and in the agent's chat log when a step starts.
export function describeAction(a) {
  if (!a || !a.kind) return '(empty action)'
  switch (a.kind) {
    case 'narrate':                return a.text || '(narrate)'
    case 'navigate':               return `Navigate to ${a.node}`
    case 'pick_template':          return `Load template "${a.key}"`
    case 'add_example_case':       return `Add ${a.source_type || 'case'} to Example Cases${a.title ? ` as "${a.title}"` : ''}`
    case 'set_example_case_favorite': return `${a.favorite === false ? 'Remove' : 'Add'} Example Cases favorite "${a.entry_key || a.source_path}"`
    case 'remove_example_case':    return `Remove Example Cases entry "${a.entry_key || a.source_path}" (files retained)`
    case 'set_geometry_param':     return `Geometry param: ${a.param} = ${a.value}`
    case 'set_openscad_parameters':return `OpenSCAD parameters: ${Object.entries(a.values || {}).map(([name, value]) => `${name} = ${value}`).join(', ')}`
    case 'remove_openscad_module': return `Remove OpenSCAD module "${a.module_name}"`
    case 'edit_openscad_geometry': return `Edit OpenSCAD geometry: ${a.instruction}`
    case 'cad.translate':          return `Translate CAD entity "${a.entity_id}" by ${(a.delta_m || []).join(', ')} m`
    case 'cad.rotate':             return `Rotate CAD entity "${a.entity_id}" ${a.angle_deg}° around ${(a.axis || []).join(', ')}`
    case 'cad.rename':             return `Rename CAD entity "${a.entity_id}" to "${a.name}"`
    case 'cad.set_visibility':     return `${a.visible ? 'Show' : 'Hide'} ${a.entity_ids?.length || 0} CAD entities`
    case 'cad.validate':           return 'Validate current CAD geometry and patch readiness'
    case 'cad.inspect':            return `Inspect ${a.entity_ids?.length || 'all'} CAD entities`
    case 'cad.measure':            return `Measure ${a.target_ids?.length || 0} CAD target(s)`
    case 'cad.select_entities':    return `Select ${a.entity_ids?.length || 0} CAD entities`
    case 'cad.select_faces':       return `Select ${a.face_ids?.length || 0} CAD faces`
    case 'cad.assign_patch':       return `Assign ${a.face_ids?.length || 0} CAD faces to ${a.patch_name}`
    case 'cad.undo':               return 'Restore the parent CAD geometry revision'
    case 'cad.diff':               return `Compare CAD revisions ${a.left_revision_id} and ${a.right_revision_id}`
    case 'cad.create_primitive':   return `Create ${a.primitive?.kind || 'CAD'} primitive "${a.primitive?.name || ''}"`
    case 'cad.boolean_preview':    return `Preview CAD ${a.operation} as "${a.result_name}"`
    case 'cad.boolean_apply':      return `Apply validated CAD preview ${a.preview_id}`
    case 'cad.extract_fluid_domain': return `Preview fluid-domain extraction as "${a.result_name}"`
    case 'cad.export':             return `Export CAD revision ${a.revision_id || 'current'} as ${a.format || 'fcstd'}`
    case 'cad.edit_parameter':     return `Preview ${a.parameter_name} = ${a.value_m} m on ${a.entity_id}`
    case 'cad.apply_parameter_edit': return `Apply CAD parameter preview ${a.preview_id}`
    case 'set_blockmesh_dimensions':return `blockMesh dimensions: ${Object.entries(a.values || {}).map(([name, value]) => `${name} = ${value}`).join(', ')}`
    case 'generate_blockmesh':      return `Validate and regenerate the formal blockMesh`
    case 'set_case_name':          return `Rename case → "${a.case_name}"`
    case 'set_mesh_method':        return `Mesh method → ${a.method}`
    case 'generate_geometry':      return `Generate geometry + mesh`
    case 'auto_label_bcs':         return `Label unresolved boundary patches`
    case 'load_ic_defaults':       return `Load IC defaults for current solver`
    case 'add_ic_region':          return `Add IC region "${a.name}" (${a.role || 'custom'} · ${a.target_region || 'region0'})`
    case 'enable_volume_snapshots':return `Save full volume every ${a.interval} steps`
    case 'add_cross_section':      return `Cross-section "${a.name}" at ${(a.origin||[]).join(',')}`
    case 'add_probe':              return `Probe "${a.name}" at ${(a.position || []).join(',')}`
    case 'update_probe':           return `Update probe "${a.name}"`
    case 'remove_probe':           return `Remove probe "${a.name}"`
    case 'add_volume_monitor':     return `Volume monitor "${a.name}" (${a.operation})`
    case 'add_cloud_monitor':      return `Cloud monitor "${a.name}" → ${a.cloud}`
    case 'set_solver':             return `Solver → ${a.application}`
    case 'set_physics_mesh_plan':  return `Physics mesh plan → ${a.zones?.length || 0} zones`
    case 'evaluate_free_burn_gate': return 'Evaluate source-off free-burn gate'
    case 'add_sprinkler':          return `Add sprinkler "${a.name}" at ${(a.position || []).join(',')}`
    case 'update_sprinkler':       return `Update sprinkler "${a.name}"`
    case 'remove_sprinkler':       return `Remove sprinkler "${a.name}"`
    case 'prepare_surface_film':   return a.use_harness_profile
      ? 'Prepare harness-selected surface film'
      : `Prepare surface film on ${(a.patches || []).join(', ')}`
    case 'add_burner_source':      return `Add burner source "${a.name}" (${a.target_hrr} W)`
    case 'remove_burner_source':   return `Remove burner source "${a.name}"`
    case 'assign_material':        return `Assign ${a.material_id} to "${a.target}"`
    case 'auto_assign_materials':  return `Auto-assign materials to ${a.targets?.length || 'all'} geometry target${a.targets?.length === 1 ? '' : 's'}`
    case 'build_material_regions': return `Build missing pyrolysis solid regions`
    case 'create_pyrolysis_validation_case': return `Create active PMMA pyrolysis case “${a.case_name}”`
    case 'set_controldict':        return `controlDict: ${a.field} = ${a.value}`
    case 'set_n_procs':            return `Decompose to ${a.n} cores`
    case 'run_solver':             return `Run solver (blocks until done)`
    case 'report_patch_temperature': return `Write temperature report for ${a.patch}`
    case 'pause_solver':           return `Pause solver`
    case 'resume_solver':          return `Resume solver`
    case 'set_colormap':           return `Colormap → ${a.name}`
    case 'set_field':              return `Field → ${a.field}`
    case 'toggle_flame':           return `Toggle flame iso-surfaces`
    case 'set_viewport_mode':      return `Viewport → ${a.mode}`
    default:                       return a.kind
  }
}

export class AgentDispatcher {
  /**
   * @param {object} api
   *   - getWorkflow()  → reactive workflow object (read-only access)
   *   - updateWorkflow(patch)  → equivalent to emit('update', patch)
   *   - setCurrentNode(nodeId)  → navigate the tree
   *   - setAgentSection(section)  → light up a tree section ("geometry", "bcs", …)
   *   - say(speaker, text)  → append a message to the chat panel
   *   - requestConfirm(action, idx, total) → Promise<'continue'|'skip'|'stop'>
   *       Called in 'step' mode before each action's _execute. Resolved by
   *       the CoPilot UI when the user clicks continue/skip/stop or hits
   *       Enter / S / Esc.
   *   - clientRefs: { getCdRef, getNProcsRef, getGeomRef, getColormapRef,
   *                   getFieldRef, getFlameToggleFn, ... }
   *                  Pull-style accessors to per-component refs maintained
   *                  outside Properties — used by the few actions that
   *                  need to drive component-local state.
   * @param {object} [opts]
   *   - mode: 'auto' (default — run straight through) or 'step' (await
   *           per-step confirmation via api.requestConfirm)
   */
  constructor(api, opts = {}) {
    this.api = api
    this.cancelled = false
    this.mode = opts.mode || 'auto'
    // All in-flight axios calls share this signal. On cancel() we abort it
    // so even mid-flight requests reject immediately instead of waiting
    // out their 60-600s timeout.
    this.abortController = new AbortController()
  }

  get signal() { return this.abortController.signal }

  cancel() {
    if (this.cancelled) return
    this.cancelled = true
    // Tear down every awaited axios call + abortable sleep at once.
    try { this.abortController.abort() } catch {}
    // If a solver is in flight, ask it to stop cleanly via controlDict.
    // Fire-and-forget — we don't await this so stop stays snappy.
    this._maybePauseSolverOnStop().catch(() => {})
  }

  async _maybePauseSolverOnStop() {
    const wf = this.api.getWorkflow?.()
    const casePath = wf?.geometry?.case_path
    if (!casePath || !wf?.jobId) return
    // Need a fresh controller — our main one just aborted.
    try {
      await axios.post('/api/solver/pause', {
        case_path: casePath, mode: 'writeNow',
      }, { timeout: 8000 })
      this.api.say?.('agent', '⏸ Sent pause to solver (stopAt = writeNow).')
    } catch { /* solver may already be done; not fatal */ }
  }

  setMode(mode) { this.mode = mode }

  async run(actions) {
    // Use a mutable queue so the recovery path can prepend / replace the
    // remaining work without restarting the loop.
    let queue = [...actions]
    let completed = 0
    let total = actions.length
    let recoveryAttempt = 0
    let stepIdx = 0   // 1-based, what to show in the confirm card
    const completedActions = []

    while (queue.length > 0) {
      if (this.cancelled) break
      const action = queue.shift()
      stepIdx++
      const section = action.highlight_section ?? SECTION_OF_KIND[action.kind] ?? null
      const node = NODE_OF_KIND[action.kind] ?? null
      const t0 = performance.now()

      this.api.setAgentSection(section)
      if (node) this.api.setCurrentNode(node)
      this.api.setPhase?.(`Running step ${stepIdx}/${completed + queue.length + 1} · ${describeAction(action)}`)

      if (action.narration && action.narration.trim()) {
        this.api.say('agent', action.narration.trim())
      }

      if (this.mode === 'step' && this.api.requestConfirm) {
        const decision = await this.api.requestConfirm(action, stepIdx, completed + queue.length + 1)
        if (decision === 'stop') {
          this.cancelled = true
          break
        }
        if (decision === 'skip') {
          this.api.say('agent', `↷ skipped: ${describeAction(action)}`)
          continue
        }
      }

      try {
        await this._execute(action)
        completed++
        completedActions.push(action)
      } catch (err) {
        // User clicked stop / Esc → axios is cancelled & this.cancelled is
        // set. Don't enter the recovery loop, just exit cleanly.
        if (this.cancelled || isAbortError(err)) {
          this.api.setAgentSection(null)
          return { stopped: true, completed, total, error: null, completedActions }
        }
        const msg = errMessage(err)
        // Out of recovery budget — surface the error and stop.
        if (recoveryAttempt >= MAX_RECOVERIES) {
          this.api.say('agent',
            `[error] ${action.kind} failed: ${msg}\n` +
            `(no recovery budget left — used ${MAX_RECOVERIES}/${MAX_RECOVERIES})`)
          this.api.setAgentSection(null)
          return { stopped: true, completed, total, error: msg, completedActions }
        }

        recoveryAttempt++
        this.api.setPhase?.(`Recovering ${action.kind} · attempt ${recoveryAttempt}/${MAX_RECOVERIES}`)
        this.api.say('agent',
          `↻ Recovery ${recoveryAttempt}/${MAX_RECOVERIES} — ${action.kind} failed: ${msg.slice(0, 200)}\n` +
          `Inspecting logs…`)

        // Fetch the relevant log tail so the LLM has concrete evidence.
        const logTail = await this._fetchLogTail(action)

        // Ask the backend (which calls the LLM) for a new mini-plan.
        let recovery = null
        try {
          recovery = await this.api.requestReplan?.({
            failed_action: action,
            error: msg,
            log_tail: logTail,
            remaining_actions: queue,
            attempt: recoveryAttempt,
            max_attempts: MAX_RECOVERIES,
          })
        } catch (e) {
          this.api.say('agent', `Recovery request failed: ${errMessage(e)}`)
        }

        if (!recovery || !Array.isArray(recovery.actions) || recovery.actions.length === 0) {
          this.api.say('agent',
            `Recovery gave up${recovery?.narration ? `: ${recovery.narration}` : '.'} Plan stopped.`)
          this.api.setAgentSection(null)
          return { stopped: true, completed, total, error: msg, completedActions }
        }

        if (recovery.narration) this.api.say('agent', `${recovery.narration}`)
        // Replace remaining queue with the recovery plan. The LLM may
        // include the original-remaining actions in its response if it
        // wants to resume after fixing; or just send a small retry.
        queue = recovery.actions
        total = completed + queue.length
        stepIdx = completed   // next step renumbers from here
        this.api.setPlanSize?.(total)
        continue
      }
      const dt = performance.now() - t0
      if (dt < MIN_STEP_MS) await sleep(MIN_STEP_MS - dt)
    }
    this.api.setAgentSection(null)
    return { stopped: this.cancelled, completed, total, completedActions }
  }

  async _fetchLogTail(action) {
    const wf = this.api.getWorkflow()
    const casePath = wf.geometry?.case_path
    if (!casePath) return null
    const which = LOG_OF_KIND[action.kind] || 'auto'
    try {
      const { data } = await axios.get('/api/case/log_tail', {
        params: { case_path: casePath, which, n: 200 },
        timeout: 10000, signal: this.signal,
      })
      return data
    } catch {
      return null
    }
  }

  async _execute(a) {
    const wf = this.api.getWorkflow()
    switch (a.kind) {
      case 'narrate':
        return  // narration already said before _execute

      case 'navigate':
        this.api.setCurrentNode(a.node)
        return

      // --- Geometry ----------------------------------------------------
      case 'pick_template': {
        // Hit the geometry endpoint with the template's params block.
        const { data: tpls } = await axios.get('/api/geometry/templates', { signal: this.signal })
        const tpl = (tpls.templates || []).find(t => t.key === a.key)
        if (!tpl) throw new Error(`unknown template '${a.key}'`)
        const params = { ...tpl.params, case_name: `${tpl.key}_case` }
        const { data } = await axios.post('/api/geometry/generate', params, { timeout: 600_000, signal: this.signal })
        this.api.updateWorkflow({ caseName: params.case_name, geometry: data, labels: null })
        return
      }

      case 'add_example_case': {
        const sourcePath = a.source_path === 'current_case'
          ? wf.geometry?.case_path
          : a.source_path
        if (!sourcePath) throw new Error('no Case path is available to register')
        await axios.post('/api/case/gallery', {
          source_type: a.source_type || 'case',
          source_path: sourcePath,
          title: a.title || null,
          favorite: a.favorite === true,
        }, { timeout: 30_000, signal: this.signal })
        window.dispatchEvent(new CustomEvent('prepfoam:gallery-changed'))
        return
      }

      case 'set_example_case_favorite': {
        const sourcePath = a.source_path === 'current_case' ? wf.geometry?.case_path : a.source_path
        if (!a.entry_key && !sourcePath) throw new Error('no Example Cases entry reference is available')
        await axios.post('/api/case/gallery/favorite', {
          entry_key: a.entry_key || null,
          source_type: a.source_type || 'case',
          source_path: sourcePath || null,
          favorite: a.favorite !== false,
          builtin: a.builtin === true,
        }, { timeout: 10_000, signal: this.signal })
        window.dispatchEvent(new CustomEvent('prepfoam:gallery-changed'))
        return
      }

      case 'remove_example_case': {
        const sourcePath = a.source_path === 'current_case' ? wf.geometry?.case_path : a.source_path
        if (!a.entry_key && !sourcePath) throw new Error('no Example Cases entry reference is available')
        await axios.post('/api/case/gallery/remove', {
          entry_key: a.entry_key || null,
          source_type: a.source_type || 'case',
          source_path: sourcePath || null,
          builtin: a.builtin === true,
        }, { timeout: 10_000, signal: this.signal })
        window.dispatchEvent(new CustomEvent('prepfoam:gallery-changed'))
        return
      }

      case 'set_geometry_param': {
        const geom = this.api.clientRefs.getGeomRef()
        if (!geom) throw new Error('geometry form not mounted')
        if (!(a.param in geom)) throw new Error(`unknown param '${a.param}'`)
        geom[a.param] = a.value
        return
      }

      case 'set_openscad_parameters': {
        const geometry = wf.geometry
        const params = geometry?.params || {}
        if (!geometry?.case_path || params.source !== 'openscad') {
          throw new Error('current geometry is not an AI Freeform/OpenSCAD case')
        }
        const available = new Set(
          (params.geometry_parameters || []).map(parameter => parameter.name),
        )
        const entries = Object.entries(a.values || {})
        if (!entries.length) throw new Error('no OpenSCAD parameter values supplied')
        const unknown = entries
          .map(([name]) => name)
          .filter(name => !available.has(name))
        if (unknown.length) {
          throw new Error(`unknown OpenSCAD parameter(s): ${unknown.join(', ')}`)
        }
        const caseName = geometry.case_path.split('/').filter(Boolean).at(-1)
        const values = Object.fromEntries(
          entries.map(([name, value]) => [name, Number(value)]),
        )
        if (Object.values(values).some(value => !Number.isFinite(value))) {
          throw new Error('OpenSCAD parameter values must be finite numbers')
        }
        const { data } = await axios.post('/api/openscad/parameters', {
          case_name: caseName,
          case_path: geometry.case_path,
          expected_revision: wf.pluginRevision || null,
          values,
        }, { timeout: 60_000, signal: this.signal })
        wf.pluginRevision = data.saved_revision || wf.pluginRevision
        const stack = data.bbox_min.map((value, index) => data.bbox_max[index] - value)
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow({
          geometry: {
            ...geometry,
            case_path: data.case_path,
            mesh_path: '',
            nodes: 0,
            tets: 0,
            stack,
            domain: [
              stack[0] + 2 * Number(params.pad_xy ?? 1.5),
              stack[1] + 2 * Number(params.pad_xy ?? 1.5),
              stack[2]
                + Number(params.pad_z_bottom ?? 0.5)
                + Number(params.pad_z_top ?? 2.0),
            ],
            patches: data.modules.map(module => module.name),
            params: {
              ...params,
              modules: data.modules,
              module_count: data.modules.length,
              geometry_parameters: data.parameters,
              preview_bounds: { min: data.bbox_min, max: data.bbox_max },
              mesh_pending: true,
            },
          },
          labels: null,
          labelsViewUrl: null,
          jobId: null,
        })
        return
      }

      case 'remove_openscad_module': {
        const removeModule = this.api.freeformTools?.removeModule
        if (typeof removeModule !== 'function') {
          throw new Error('OpenSCAD module removal is not connected')
        }
        return removeModule(a.module_name, { signal: this.signal })
      }

      case 'edit_openscad_geometry': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'openscad') {
          throw new Error('current geometry is not an AI Freeform/OpenSCAD case')
        }
        const editGeometry = this.api.freeformTools?.editGeometry
        if (typeof editGeometry !== 'function') {
          throw new Error('OpenSCAD conversational editing is not connected')
        }
        const instruction = String(a.instruction || '').trim()
        if (!instruction) throw new Error('OpenSCAD edit instruction is empty')
        return editGeometry(instruction, { signal: this.signal })
      }

      case 'cad.translate': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        if (!(geometry.params.modules || []).some(module => module.name === a.entity_id || module.entity_id === a.entity_id)) {
          throw new Error(`CAD entity '${a.entity_id}' does not exist`)
        }
        const { data } = await axios.post('/api/freecad/transform', {
          case_path: geometry.case_path,
          base_revision_id: geometry.params.cad_revision_id || null,
          actor: 'AI',
          transforms: {
            [a.entity_id]: {
              mode: 'relative',
              translation_m: a.delta_m,
            },
          },
        }, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.rotate': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        if (!(geometry.params.modules || []).some(module => module.name === a.entity_id || module.entity_id === a.entity_id)) {
          throw new Error(`CAD entity '${a.entity_id}' does not exist`)
        }
        const { data } = await axios.post('/api/freecad/transform', {
          case_path: geometry.case_path,
          base_revision_id: geometry.params.cad_revision_id || null,
          actor: 'AI',
          transforms: {
            [a.entity_id]: {
              mode: 'relative',
              rotation: {
                axis: a.axis,
                angle_deg: a.angle_deg,
                center_m: a.center_m || [0, 0, 0],
              },
            },
          },
        }, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.rename': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/entities/rename', {
          case_path: geometry.case_path,
          entity_id: a.entity_id,
          name: a.name,
          base_revision_id: geometry.params.cad_revision_id || null,
          actor: 'AI',
        }, { timeout: 60_000, signal: this.signal })
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.set_visibility': {
        const geometry = wf.geometry
        if (geometry?.params?.source !== 'freecad') throw new Error('current geometry is not a FreeCAD case')
        const known = new Set((geometry.params.modules || []).map(module => module.entity_id || module.name))
        if ((a.entity_ids || []).some(id => !known.has(id))) throw new Error('one or more requested CAD entities do not exist')
        window.dispatchEvent(new CustomEvent('prepfoam:cad-visibility', {
          detail: { entity_ids: a.entity_ids, visible: a.visible },
        }))
        return
      }

      case 'cad.validate': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/validate', {
          case_path: geometry.case_path,
        }, { timeout: 60_000, signal: this.signal })
        this.api.say('agent', `CAD validation\n\n\`\`\`json\n${JSON.stringify(data, null, 2)}\n\`\`\``)
        return data
      }

      case 'cad.inspect': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/inspect', {
          case_path: geometry.case_path,
        }, { timeout: 60_000, signal: this.signal })
        const requested = new Set(a.entity_ids || [])
        const bodies = (data.bodies || []).filter(body => !requested.size || requested.has(body.entity_id) || requested.has(body.name))
        if (requested.size && bodies.length !== requested.size) {
          throw new Error('one or more requested CAD entities do not exist')
        }
        const lines = bodies.map(body => (
          `${body.entity_id || body.name}: ${body.volume_m3?.toPrecision?.(6) || body.volume_m3} m³`
          + `${a.include_faces === false ? '' : ` · ${body.faces?.length || 0} faces`}`
        ))
        this.api.say('agent', lines.join('\n') || 'No CAD entities were found.')
        return
      }

      case 'cad.measure': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/inspect', {
          case_path: geometry.case_path,
        }, { timeout: 60_000, signal: this.signal })
        const records = new Map()
        for (const body of data.bodies || []) {
          records.set(body.entity_id || body.name, body)
          records.set(body.name, body)
          for (const face of body.faces || []) records.set(face.face_id, face)
        }
        const result = {}
        for (const targetId of a.target_ids || []) {
          const record = records.get(targetId)
          if (!record) throw new Error(`CAD target '${targetId}' does not exist`)
          result[targetId] = Object.fromEntries((a.quantities || []).map(quantity => {
            const field = {
              area: record.area_m2 !== undefined ? 'area_m2' : 'surface_area_m2', centroid: 'centroid_m', normal: 'normal',
              bounds: 'bbox_min', volume: 'volume_m3',
            }[quantity]
            if (quantity === 'bounds') return [quantity, { min: record.bbox_min, max: record.bbox_max }]
            return [quantity, record[field] ?? null]
          }))
        }
        this.api.say('agent', `CAD measurements\n\n\`\`\`json\n${JSON.stringify(result, null, 2)}\n\`\`\``)
        return
      }

      case 'cad.select_entities':
        if (wf.geometry?.params?.source !== 'freecad') throw new Error('current geometry is not a FreeCAD case')
        if ((a.entity_ids || []).some(id => !(wf.geometry.params.modules || []).some(module => (module.entity_id || module.name) === id))) {
          throw new Error('one or more requested CAD entities do not exist')
        }
        window.dispatchEvent(new CustomEvent('prepfoam:cad-selection', {
          detail: { kind: 'body', ids: a.entity_ids, replace: a.replace !== false },
        }))
        return

      case 'cad.select_faces':
        if (wf.geometry?.params?.source !== 'freecad') throw new Error('current geometry is not a FreeCAD case')
        if ((a.face_ids || []).some(id => !(wf.geometry.params.modules || []).some(module => (module.faces || []).some(face => face.face_id === id)))) {
          throw new Error('one or more requested CAD faces do not exist')
        }
        window.dispatchEvent(new CustomEvent('prepfoam:cad-selection', {
          detail: { kind: 'face', ids: a.face_ids, replace: a.replace !== false },
        }))
        return

      case 'cad.assign_patch': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/patches/upsert', {
          case_path: geometry.case_path,
          patch_id: a.patch_id || null,
          name: a.patch_name,
          semantic: a.semantic,
          face_ids: a.face_ids,
          selectors: a.selectors || [],
          base_revision_id: geometry.params.cad_revision_id || null,
          actor: 'AI',
        }, { timeout: 60_000, signal: this.signal })
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.undo': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/revisions/undo', {
          case_path: geometry.case_path,
          base_revision_id: geometry.params.cad_revision_id || null,
        }, { timeout: 60_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.diff': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/revisions/diff', {
          case_path: geometry.case_path,
          left_revision_id: a.left_revision_id,
          right_revision_id: a.right_revision_id,
        }, { timeout: 60_000, signal: this.signal })
        this.api.say('agent', `CAD revision diff\n\n\`\`\`json\n${JSON.stringify(data, null, 2)}\n\`\`\``)
        return
      }

      case 'cad.create_primitive': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/primitives', {
          case_path: geometry.case_path,
          primitive: a.primitive,
          base_revision_id: geometry.params.cad_revision_id || null,
          actor: 'AI',
        }, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.boolean_preview': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/booleans/preview', {
          case_path: geometry.case_path,
          kind: a.operation,
          operand_entity_ids: a.operand_entity_ids,
          result_name: a.result_name,
          base_revision_id: geometry.params.cad_revision_id,
        }, { timeout: 300_000, signal: this.signal })
        this.api.updateWorkflow({
          geometry: {
            ...geometry,
            params: { ...geometry.params, freecad_boolean_preview: data, freecad_boolean_preview_modules: data.preview_modules },
          },
        })
        this.api.say('agent', `CAD boolean preview ${data.preview_id}: ${data.before.solid_count} -> ${data.after.solid_count} solids; apply ${data.apply_allowed ? 'allowed' : 'blocked pending geometry or patch review'}.`)
        return
      }

      case 'cad.extract_fluid_domain': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/fluid-domain/preview', {
          case_path: geometry.case_path,
          enclosure_entity_id: a.enclosure_entity_id,
          obstacle_entity_ids: a.obstacle_entity_ids,
          result_name: a.result_name,
          base_revision_id: geometry.params.cad_revision_id,
        }, { timeout: 300_000, signal: this.signal })
        this.api.updateWorkflow({
          geometry: {
            ...geometry,
            params: { ...geometry.params, freecad_boolean_preview: data, freecad_boolean_preview_modules: data.preview_modules },
          },
        })
        this.api.say('agent', `Fluid-domain preview ${data.preview_id}: volume ${data.after.volume_m3} m³; apply ${data.apply_allowed ? 'allowed' : 'blocked pending geometry or patch review'}.`)
        return
      }

      case 'cad.boolean_apply': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const activePreview = geometry.params.freecad_boolean_preview
        if (activePreview?.preview_id !== a.preview_id) throw new Error('CAD preview is not active in the current workflow')
        const { data } = await axios.post('/api/freecad/booleans/apply', {
          case_path: geometry.case_path,
          preview_id: a.preview_id,
          base_revision_id: geometry.params.cad_revision_id,
          rematch_confirmations: a.rematch_confirmations || {},
          actor: 'AI',
        }, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'cad.export': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const { data } = await axios.post('/api/freecad/export', {
          case_path: geometry.case_path,
          revision_id: a.revision_id || geometry.params.cad_revision_id || null,
          format: a.format || 'fcstd',
        }, { timeout: 60_000, signal: this.signal })
        this.api.say('agent', `CAD working copy ${data.working_copy_id} is ready for explicit download. External edits must be re-imported to create a new revision.`)
        return data
      }

      case 'cad.edit_parameter': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const module = (geometry.params.modules || []).find(item => (item.entity_id || item.name) === a.entity_id)
        if (!module || module.cad_model_type !== 'editable_primitive') {
          throw new Error('named parameter editing is limited to a Workbench-created primitive')
        }
        const { data } = await axios.post('/api/freecad/parameters/preview', {
          case_path: geometry.case_path,
          base_revision_id: geometry.params.cad_revision_id,
          edit: { entity_id: a.entity_id, parameter_name: a.parameter_name, value_m: a.value_m },
        }, { timeout: 300_000, signal: this.signal })
        this.api.updateWorkflow({
          geometry: {
            ...geometry,
            params: { ...geometry.params, freecad_parameter_preview: data, freecad_boolean_preview_modules: data.preview_modules },
          },
        })
        this.api.say('agent', `CAD parameter preview ${data.preview_id}: ${data.old_value_m} -> ${data.new_value_m} m; apply ${data.apply_allowed ? 'allowed' : 'blocked pending geometry or patch review'}.`)
        return
      }

      case 'cad.apply_parameter_edit': {
        const geometry = wf.geometry
        if (!geometry?.case_path || geometry.params?.source !== 'freecad') {
          throw new Error('current geometry is not a FreeCAD case')
        }
        const activePreview = geometry.params.freecad_parameter_preview
        if (activePreview?.preview_id !== a.preview_id) throw new Error('CAD parameter preview is not active in the current workflow')
        const { data } = await axios.post('/api/freecad/parameters/apply', {
          case_path: geometry.case_path,
          preview_id: a.preview_id,
          base_revision_id: geometry.params.cad_revision_id,
          rematch_confirmations: a.rematch_confirmations || {},
          actor: 'AI',
        }, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        this.api.updateWorkflow(data.workflow_patch)
        return
      }

      case 'set_blockmesh_dimensions': {
        const geometry = wf.geometry
        const payload = blockMeshDimensionPayload(geometry, a.values)
        await axios.post('/api/blockmesh/dimensions', payload, { timeout: 120_000, signal: this.signal })
        const { data } = await axios.post('/api/case/load', {
          case_path: geometry.case_path,
        }, { timeout: 30_000, signal: this.signal })
        this.api.updateWorkflow(data.workflow_patch || {})
        return
      }

      case 'generate_blockmesh': {
        const geometry = wf.geometry
        const payload = blockMeshGenerationPayload(geometry)
        await axios.post('/api/blockmesh/generate', payload, { timeout: 300_000, signal: this.signal })
        invalidateCaseAssets(geometry.case_path)
        const { data } = await axios.post('/api/case/load', {
          case_path: geometry.case_path,
        }, { timeout: 30_000, signal: this.signal })
        this.api.updateWorkflow(data.workflow_patch || {})
        this.api.setCurrentNode?.('mesh_overview')
        return
      }

      case 'set_case_name': {
        const geom = this.api.clientRefs.getGeomRef()
        if (!geom) throw new Error('geometry form not mounted')
        geom.case_name = a.case_name
        return
      }

      case 'set_mesh_method': {
        const geom = this.api.clientRefs.getGeomRef()
        if (!geom) throw new Error('geometry form not mounted')
        geom.mesh_method = a.method
        return
      }

      case 'generate_geometry': {
        if (wf.geometry?.params?.surface_partition_revision) {
          const casePath = wf.geometry.case_path
          const geometry = await meshPartitionedSurface(wf, this.signal)
          if (this.api.getWorkflow().geometry?.case_path !== casePath) throw new Error('Case changed during meshing')
          invalidateCaseAssets(casePath)
          this.api.updateWorkflow({ geometry, labels: null, labelsViewUrl: null })
          this.api.setCurrentNode?.('mesh_overview')
          return
        }
        const geom = this.api.clientRefs.getGeomRef()
        if (!geom) throw new Error('geometry form not mounted')
        const { data } = await axios.post('/api/geometry/generate', geom, { timeout: 600_000, signal: this.signal })
        this.api.updateWorkflow({ caseName: geom.case_name, geometry: data, labels: null })
        return
      }

      // --- BCs ---------------------------------------------------------
      case 'auto_label_bcs': {
        if (!wf.geometry) throw new Error('no geometry yet')
        const casePath = wf.geometry.case_path
        const requestedLabels = JSON.parse(JSON.stringify(wf.labels || []))
        const { data } = await axios.post('/api/vision/auto-label', {
          case_path: casePath, view: a.view || 'three_quarter',
          strategy: a.strategy || 'auto', existing_labels: requestedLabels,
        }, { timeout: 720_000, signal: this.signal, headers: llmSelection.provider === 'codex' ? llmHeaders() : {} })
        const current = this.api.getWorkflow()
        if (current.geometry?.case_path !== casePath) throw new Error('Case changed during boundary labeling')
        this.api.updateWorkflow({
          labels: mergeBoundaryLabels(data.labels, requestedLabels, current.labels),
          labelsViewUrl: data.view_url ? `${data.view_url}?t=${Date.now()}` : null,
        })
        for (const warning of data.warnings || []) this.api.say('agent', warning)
        const reviewCount = (data.labels || []).filter(row => row.review_status === 'needs_review').length
        if (reviewCount) this.api.say('agent', `${reviewCount} boundary label(s) need review; no field boundary conditions were changed.`)
        return
      }

      // --- IC ----------------------------------------------------------
      case 'load_ic_defaults': {
        const cd = this.api.clientRefs.getCdRef()
        const solver = wf.solverConfig?.application || cd?.application || 'fireFoam'
        const { data } = await axios.get('/api/initial/defaults', { params: { solver }, signal: this.signal })
        const next = { ...(wf.initial || {}), uniform_defaults: data.uniform_defaults || [] }
        this.api.updateWorkflow({ initial: next })
        return
      }

      case 'add_ic_region': {
        const ic = wf.initial || { uniform_defaults: [], regions: [] }
        const region = {
          name: a.name, role: a.role || 'custom', target_region: a.target_region || 'region0', shape: a.shape || 'box',
          sphere_center: a.sphere_center ?? null,
          sphere_radius: a.sphere_radius ?? null,
          box_min: a.box_min ?? null,
          box_max: a.box_max ?? null,
          field_values: a.field_values || [],
        }
        this.api.updateWorkflow({ initial: { ...ic, regions: [...(ic.regions || []), region] } })
        return
      }

      // --- Monitor -----------------------------------------------------
      case 'enable_volume_snapshots': {
        this.api.updateWorkflow({
          snapshots: { enabled: true, interval: Number(a.interval) || 100 },
        })
        return
      }

      case 'add_cross_section': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        const cs = {
          name: a.name,
          origin: [...a.origin],
          normal: [...a.normal],
          fields: Array.isArray(a.fields) ? a.fields : ['T', 'U'],
        }
        this.api.updateWorkflow({ monitors: { ...ms, cross_sections: [...(ms.cross_sections || []), cs] } })
        return
      }

      case 'add_probe': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        if ((ms.probes || []).some(item => item.name === a.name)) {
          throw new Error(`probe '${a.name}' already exists`)
        }
        this.api.updateWorkflow({
          monitors: {
            ...ms,
            probes: [...(ms.probes || []), {
              name: a.name,
              position: [...a.position],
              fields: Array.isArray(a.fields) ? a.fields : ['T', 'U'],
            }],
          },
        })
        return
      }

      case 'update_probe': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        const existing = ms.probes || []
        const index = existing.findIndex(item => item.name === a.name)
        if (index < 0) throw new Error(`probe '${a.name}' does not exist`)
        const probe = {
          ...existing[index],
          ...(Array.isArray(a.position) ? { position: [...a.position] } : {}),
          ...(Array.isArray(a.fields) ? { fields: [...a.fields] } : {}),
        }
        this.api.updateWorkflow({
          monitors: {
            ...ms,
            probes: existing.map((item, itemIndex) => itemIndex === index ? probe : item),
          },
        })
        return
      }

      case 'remove_probe': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        const existing = ms.probes || []
        if (!existing.some(item => item.name === a.name)) {
          throw new Error(`probe '${a.name}' does not exist`)
        }
        this.api.updateWorkflow({
          monitors: {
            ...ms,
            probes: existing.filter(item => item.name !== a.name),
          },
        })
        return
      }

      case 'add_volume_monitor': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        if ((ms.volume_monitors || []).some(item => item.name === a.name)) {
          throw new Error(`volume monitor '${a.name}' already exists`)
        }
        this.api.updateWorkflow({
          monitors: {
            ...ms,
            volume_monitors: [...(ms.volume_monitors || []), {
              name: a.name,
              operation: a.operation || 'volIntegrate',
              fields: Array.isArray(a.fields) ? a.fields : ['Qdot'],
              region_type: a.region_type || 'all',
              region_name: a.region_name || '',
              weight_field: a.weight_field || '',
              write_interval: Number(a.write_interval) || 1,
            }],
          },
        })
        return
      }

      case 'add_cloud_monitor': {
        const ms = wf.monitors || {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], probes: [], iso_surfaces: [],
        }
        if ((ms.cloud_monitors || []).some(item => item.name === a.name)) {
          throw new Error(`cloud monitor '${a.name}' already exists`)
        }
        this.api.updateWorkflow({
          monitors: {
            ...ms,
            cloud_monitors: [...(ms.cloud_monitors || []), {
              name: a.name,
              cloud: a.cloud || 'reactingCloud1',
              write_interval: Number(a.write_interval) || 1,
            }],
          },
        })
        return
      }

      // --- Solver ------------------------------------------------------
      case 'set_solver': {
        const cd = this.api.clientRefs.getCdRef()
        if (!cd) throw new Error('controlDict form not mounted')
        cd.application = a.application
        // mirror the solver-config side-effect Properties does on change
        const list = await axios.get('/api/solver/list', { signal: this.signal }).then(r => r.data.solvers || [])
        const s = list.find(x => x.key === a.solver_profile)
          || list.find(x => x.application === a.application && x.default_for_fire)
          || list.find(x => x.application === a.application)
        if (s) {
          cd.end_time = s.default_end_time
          cd.delta_t = s.default_delta_t
          cd.write_interval = s.default_write_interval
          cd.max_co = s.default_max_co
          cd.max_di = s.default_max_di ?? cd.max_di
          cd.max_delta_t = s.default_max_delta_t ?? cd.max_delta_t
          this.api.updateWorkflow({
            solverConfig: {
              application: a.application,
              profile: s.key,
              openfoam_version: s.openfoam_version,
              capability_bundle: a.capability_bundle || null,
              fire_phase: a.fire_phase || null,
              transient: s.transient,
              description: s.description,
            },
          })
        }
        return
      }

      case 'set_physics_mesh_plan': {
        const casePath = wf.geometry?.case_path
        if (!casePath) throw new Error('Generate or load a case before applying a physics mesh plan')
        const zones = a.zones || []
        const { data } = await axios.post('/api/solver/physics-mesh-plan', {
          case_path: casePath,
          zones,
        }, { signal: this.signal })
        const params = wf.geometry?.params || {}
        const baseCell = Number(params.cell_size) || 0.2
        const existing = (params.refinement_boxes || []).filter(
          box => !String(box.name || '').startsWith('physics_'),
        )
        const physicsBoxes = zones
          .filter(zone => Array.isArray(zone.bounds) && zone.bounds.length === 2)
          .map(zone => ({
            name: `physics_${String(zone.name).replace(/[^A-Za-z0-9_]/g, '_')}`,
            min_corner: zone.bounds[0].map(Number),
            max_corner: zone.bounds[1].map(Number),
            level: Math.max(1, Math.min(8, Math.ceil(Math.log2(baseCell / Number(zone.target_cell_size_m))))),
            physics_zone_type: zone.zone_type,
          }))
        this.api.updateWorkflow({
          geometry: {
            ...wf.geometry,
            params: { ...params, refinement_boxes: [...existing, ...physicsBoxes] },
          },
          physicsMeshPlan: data,
        })
        return
      }

      case 'evaluate_free_burn_gate': {
        const casePath = wf.geometry?.case_path
        if (!casePath) throw new Error('Load the suppression case before evaluating its free-burn gate')
        const { data } = await axios.post('/api/solver/free-burn-gate', {
          suppression_case_path: casePath,
          free_burn_case_path: a.free_burn_case_path,
          pilot_off_time_s: a.pilot_off_time_s,
          evaluation_end_time_s: a.evaluation_end_time_s,
          minimum_mean_hrr_w: a.minimum_mean_hrr_w,
          minimum_final_hrr_w: a.minimum_final_hrr_w,
          minimum_retention_fraction: a.minimum_retention_fraction,
          provenance: a.provenance,
        }, { signal: this.signal })
        this.api.updateWorkflow({ freeBurnGate: data })
        return
      }

      case 'add_sprinkler': {
        const suppression = wf.suppression || { enabled: true, sprinklers: [] }
        if ((suppression.sprinklers || []).some(head => head.name === a.name)) {
          throw new Error(`sprinkler '${a.name}' already exists`)
        }
        const head = {
          name: a.name, enabled: true,
          position: [...a.position], direction: [...(a.direction || [0, 0, -1])],
          activation_mode: a.activation_mode || 'scheduled',
          activation_time: Number(a.activation_time) || 0,
          response_time_index: Number(a.response_time_index) || 50,
          activation_temperature: Number(a.activation_temperature) || 341.15,
          ambient_temperature: Number(a.ambient_temperature) || 293.15,
          conduction_factor: Number(a.conduction_factor) || 0,
          predicted_activation_time: a.predicted_activation_time ?? null,
          feedback_interval: Number(a.feedback_interval) || 1,
          triggered_activation_time: null,
          duration: Number(a.duration) || 30,
          flow_input_mode: a.flow_input_mode || 'mass_flow',
          operating_pressure_bar: a.operating_pressure_bar ?? null,
          k_factor_lpm_bar_sqrt: a.k_factor_lpm_bar_sqrt ?? null,
          mass_flow_rate: Number(a.mass_flow_rate) || 0.1,
          injection_velocity: Number(a.injection_velocity) || 8,
          cone_inner_angle: Number(a.cone_inner_angle) || 0,
          cone_outer_angle: Number(a.cone_outer_angle) || 55,
          droplet_min_diameter: Number(a.droplet_min_diameter) || 0.0002,
          droplet_mean_diameter: Number(a.droplet_mean_diameter) || 0.0005,
          droplet_max_diameter: Number(a.droplet_max_diameter) || 0.0012,
          volume_median_diameter: a.volume_median_diameter ?? null,
          distribution_spread: Number(a.distribution_spread) || 2.5,
          parcels_per_injector: Number(a.parcels_per_injector) || 4000,
          water_temperature: Number(a.water_temperature) || 300,
          parameter_status: a.parameter_status || 'unknown',
          profile_id: a.profile_id || '',
          profile_provenance: a.profile_provenance || '',
        }
        if (
          head.flow_input_mode === 'k_factor'
          && head.operating_pressure_bar
          && head.k_factor_lpm_bar_sqrt
        ) {
          head.mass_flow_rate = (
            head.k_factor_lpm_bar_sqrt * Math.sqrt(head.operating_pressure_bar) / 60
          )
        }
        if (head.volume_median_diameter) {
          head.droplet_mean_diameter = Number(head.volume_median_diameter)
          head.droplet_min_diameter = Number(head.volume_median_diameter) * 0.35
          head.droplet_max_diameter = Number(head.volume_median_diameter) * 3
        }
        const endpoints = [head.droplet_min_diameter, head.droplet_max_diameter].sort((x, y) => x - y)
        head.droplet_min_diameter = endpoints[0]
        head.droplet_max_diameter = endpoints[1]
        head.droplet_mean_diameter = Math.min(
          head.droplet_max_diameter,
          Math.max(head.droplet_min_diameter, head.droplet_mean_diameter),
        )
        this.api.updateWorkflow({
          suppression: { ...suppression, enabled: true, sprinklers: [...(suppression.sprinklers || []), head] },
        })
        return
      }

      case 'update_sprinkler': {
        const suppression = wf.suppression || { enabled: true, sprinklers: [] }
        const existing = suppression.sprinklers || []
        const index = existing.findIndex(head => head.name === a.name)
        if (index < 0) throw new Error(`sprinkler '${a.name}' does not exist`)
        const allowed = [
          'enabled', 'position', 'direction', 'activation_mode', 'activation_time',
          'response_time_index', 'activation_temperature', 'ambient_temperature',
          'conduction_factor', 'predicted_activation_time', 'feedback_interval', 'duration',
          'flow_input_mode', 'operating_pressure_bar', 'k_factor_lpm_bar_sqrt',
          'mass_flow_rate', 'injection_velocity', 'cone_inner_angle',
          'cone_outer_angle', 'droplet_min_diameter', 'droplet_mean_diameter',
          'droplet_max_diameter', 'volume_median_diameter', 'distribution_spread',
          'parcels_per_injector', 'water_temperature', 'parameter_status',
          'profile_id', 'profile_provenance',
        ]
        const patch = Object.fromEntries(
          allowed
            .filter(field => a[field] !== null && a[field] !== undefined)
            .map(field => [field, Array.isArray(a[field]) ? [...a[field]] : a[field]]),
        )
        const head = {
          enabled: true,
          direction: [0, 0, -1],
          activation_mode: 'scheduled',
          activation_time: 0,
          duration: 30,
          mass_flow_rate: 0.1,
          injection_velocity: 8,
          cone_inner_angle: 0,
          cone_outer_angle: 55,
          distribution_spread: 2.5,
          parcels_per_injector: 4000,
          water_temperature: 300,
          ...existing[index],
          ...patch,
        }
        if (
          head.flow_input_mode === 'k_factor'
          && head.operating_pressure_bar
          && head.k_factor_lpm_bar_sqrt
        ) {
          head.mass_flow_rate = (
            head.k_factor_lpm_bar_sqrt * Math.sqrt(head.operating_pressure_bar) / 60
          )
        }
        if (patch.volume_median_diameter) {
          head.droplet_mean_diameter = Number(patch.volume_median_diameter)
          head.droplet_min_diameter = Number(patch.volume_median_diameter) * 0.35
          head.droplet_max_diameter = Number(patch.volume_median_diameter) * 3
        }
        const minimum = Number(head.droplet_min_diameter) || 0.0002
        const mean = Number(head.droplet_mean_diameter) || 0.0005
        const maximum = Number(head.droplet_max_diameter) || 0.0012
        const endpoints = [minimum, maximum].sort((x, y) => x - y)
        head.droplet_min_diameter = endpoints[0]
        head.droplet_max_diameter = endpoints[1]
        head.droplet_mean_diameter = Math.min(endpoints[1], Math.max(endpoints[0], mean))
        const sprinklers = existing.map((item, itemIndex) => itemIndex === index ? head : item)
        this.api.updateWorkflow({
          suppression: { ...suppression, enabled: true, sprinklers },
        })
        return
      }

      case 'remove_sprinkler': {
        const suppression = wf.suppression || { enabled: true, sprinklers: [] }
        const existing = suppression.sprinklers || []
        if (!existing.some(head => head.name === a.name)) {
          throw new Error(`sprinkler '${a.name}' does not exist`)
        }
        this.api.updateWorkflow({
          suppression: {
            ...suppression,
            sprinklers: existing.filter(head => head.name !== a.name),
          },
        })
        return
      }

      case 'prepare_surface_film': {
        const casePath = wf.geometry?.case_path
        if (!casePath) throw new Error('load a Case before scheduling surface film')
        const currentPatches = (wf.geometry?.patches || [])
          .map(patch => typeof patch === 'string' ? patch : (patch?.name || patch?.patch || ''))
          .filter(Boolean)
        const requestedPatches = [...new Set(a.patches || [])]
        const unknown = requestedPatches.filter(patch => !currentPatches.includes(patch))
        if (!requestedPatches.length && !a.use_harness_profile) {
          throw new Error('surface film requires at least one mesh patch or an active harness profile')
        }
        if (unknown.length) {
          throw new Error(`surface-film patch is not in the current mesh: ${unknown.join(', ')}`)
        }
        const suppression = wf.suppression || { enabled: true, sprinklers: [] }
        this.api.updateWorkflow({
          suppression: {
            ...suppression,
            enabled: suppression.enabled !== false,
            surface_film: true,
            surface_film_profile_id: a.profile_id || null,
          },
        })
        this.api.say?.(
          'agent',
          'Surface film is included in the next Generate/Regenerate Mesh job; its blockMesh/extrusion and checkMesh logs will appear in the Mesh progress panel.',
        )
        return
      }

      case 'add_burner_source': {
        const sources = wf.sources || []
        if (sources.some(source => source.name === a.name)) {
          throw new Error(`burner source '${a.name}' already exists`)
        }
        this.api.updateWorkflow({
          sources: [...sources, {
            name: a.name,
            enabled: true,
            source_mode: a.source_mode || 'fuel',
            delivery_mode: a.delivery_mode || 'surface_patch',
            patch_name: a.patch_name || null,
            patch_creation: a.patch_creation ? {
              ...a.patch_creation,
              center: [...a.patch_creation.center],
              normal: [...a.patch_creation.normal],
            } : null,
            shape: a.shape || 'sphere',
            position: [...(a.position || [0, 0, 0.2])],
            radius: Number(a.radius) || 0.15,
            box_min: a.box_min ? [...a.box_min] : null,
            box_max: a.box_max ? [...a.box_max] : null,
            start_time: Number(a.start_time),
            duration: Number(a.duration),
            target_hrr: a.target_hrr ?? null,
            fuel_species: a.fuel_species,
            heat_of_combustion: a.heat_of_combustion ?? null,
            fuel_mass_flow_rate: a.fuel_mass_flow_rate ?? null,
            inlet_temperature: Number(a.inlet_temperature),
            time_series: Array.isArray(a.time_series) ? a.time_series.map(point => ({ ...point })) : [],
            profile_storage: a.profile_storage || 'inline_table',
            pilot_power: Number(a.pilot_power) || 0,
            parameter_status: a.parameter_status || 'unknown',
            profile_id: a.profile_id || '',
            profile_provenance: a.profile_provenance || '',
            note: a.note || '',
          }],
        })
        return
      }

      case 'remove_burner_source': {
        const sources = wf.sources || []
        if (!sources.some(source => source.name === a.name)) {
          throw new Error(`burner source '${a.name}' does not exist`)
        }
        this.api.updateWorkflow({
          sources: sources.filter(source => source.name !== a.name),
        })
        return
      }

      case 'assign_material': {
        const materials = wf.materials || { assignments: [], library_schema: 4 }
        const row = {
          target: a.target,
          material_id: a.material_id,
          region: a.region || null,
          thickness: a.thickness ?? null,
          layers: a.layers ?? null,
          ...Object.fromEntries([
            'rho', 'cp', 'kappa', 'char_rho', 'char_cp', 'char_kappa',
            'pre_exponential_factor', 'activation_energy', 'activation_temperature',
            'critical_temperature', 'reaction_order', 'heat_of_pyrolysis',
            'char_heat_of_combustion', 'pyrolysate_heat_of_combustion',
            'virgin_heat_of_combustion', 'absorptivity', 'emissivity',
            'reaction_equation', 'calibration_note',
          ].filter(field => a[field] !== null && a[field] !== undefined)
            .map(field => [field, a[field]])),
        }
        const existing = materials.assignments || []
        const next = existing.some(item => item.target === a.target)
          ? existing.map(item => item.target === a.target ? { ...item, ...row } : item)
          : [...existing, row]
        if (!wf.geometry?.case_path) {
          this.api.updateWorkflow({ materials: { assignments: next, library_schema: 4 } })
          return
        }
        const { data } = await axios.post('/api/materials/apply', {
          case_path: wf.geometry.case_path,
          assignments: next,
        }, { signal: this.signal })
        this.api.updateWorkflow({
          materials: { assignments: data.assignments || next, library_schema: 4 },
        })
        return
      }

      case 'auto_assign_materials': {
        if (!wf.geometry?.case_path) throw new Error('generate or load a case before assigning materials')
        const moduleTargets = (wf.geometry.params?.modules || [])
          .map(module => typeof module === 'string' ? module : module.name)
          .filter(Boolean)
        const targets = Array.isArray(a.targets) && a.targets.length
          ? a.targets
          : (moduleTargets.length ? moduleTargets : (wf.geometry.patches || []))
        const { data } = await axios.post('/api/materials/auto-assign', {
          case_path: wf.geometry.case_path,
          targets,
        }, { signal: this.signal })
        this.api.updateWorkflow({
          materials: { assignments: data.assignments || [], library_schema: 4 },
        })
        return
      }

      case 'build_material_regions': {
        if (!wf.geometry?.case_path) throw new Error('generate or load a case before building material regions')
        const assignments = wf.materials?.assignments || []
        if (!assignments.length) throw new Error('assign materials before building pyrolysis regions')
        const { data } = await axios.post('/api/materials/build-regions', {
          case_path: wf.geometry.case_path,
          assignments,
          overwrite_regions: Boolean(a.overwrite_regions),
        }, { timeout: 900_000, signal: this.signal })
        this.api.updateWorkflow({
          materials: { assignments: data.assignments || assignments, library_schema: 4 },
        })
        return
      }

      case 'create_pyrolysis_validation_case': {
        const { data } = await axios.post('/api/solver/pyrolysis/validation-case', {
          case_name: a.case_name || 'pyrolysis_pmma_validation',
          end_time: Number(a.end_time) || 120,
          overwrite: false,
        }, { timeout: 300_000, signal: this.signal })
        this.api.updateWorkflow({
          caseName: 'ui_case',
          geometry: null,
          labels: null,
          labelsViewUrl: null,
          jobId: null,
          solverConfig: null,
          bcOverrides: [],
          monitors: {
            cross_sections: [], patch_monitors: [], volume_monitors: [],
            cloud_monitors: [], probes: [], iso_surfaces: [],
          },
          initial: { uniform_defaults: [], regions: [] },
          suppression: { enabled: true, sprinklers: [] },
          snapshots: { enabled: false, interval: 100 },
          ...data.workflow_patch,
        })
        this.api.say?.('agent', `Prepared ${data.case_name} with an active panelRegion. Run fireFoam to validate mass loss.`)
        return
      }

      case 'set_controldict': {
        const cd = this.api.clientRefs.getCdRef()
        if (!cd) throw new Error('controlDict form not mounted')
        if (!(a.field in cd)) throw new Error(`unknown controlDict field '${a.field}'`)
        cd[a.field] = a.value
        return
      }

      case 'set_n_procs': {
        const r = this.api.clientRefs.getNProcsRef()
        if (!r) throw new Error('nProcs ref not mounted')
        r.value = Math.max(1, Number(a.n) || 1)
        return
      }

      case 'run_solver': {
        const startFn = this.api.clientRefs.getRunSolverFn()
        if (!startFn) throw new Error('runSolver not exposed')
        // runSolver sets workflow.jobId; then we poll until status=done
        await startFn()
        return await this._waitForSolverDone()
      }

      case 'report_patch_temperature': {
        if (!wf.geometry?.case_path) throw new Error('no case for temperature report')
        const { data } = await axios.post('/api/results/patch_temperature_report', {
          case_path: wf.geometry.case_path,
          monitor_name: a.monitor_name,
          patch: a.patch,
        }, { timeout: 120_000, signal: this.signal })
        this.api.say?.(
          'agent',
          `Peak ${a.patch} temperature: ${Number(data.peak_temperature_K).toFixed(1)} K at t=${Number(data.peak_time_s).toFixed(3)} s.\nReport: ${data.markdown_path}\nPlot: ${data.png_path}`,
        )
        this.api.updateWorkflow?.({
          resultArtifacts: {
            ...(wf.resultArtifacts || {}),
            patch_temperature: {
              ...(wf.resultArtifacts?.patch_temperature || {}),
              [data.monitor_name]: data,
            },
          },
        })
        return data
      }

      case 'pause_solver': {
        if (!wf.geometry?.case_path) throw new Error('no case to pause')
        await axios.post('/api/solver/pause', {
          case_path: wf.geometry.case_path, mode: 'writeNow',
        }, { signal: this.signal })
        return
      }

      case 'resume_solver': {
        const resumeFn = this.api.clientRefs.getResumeFn()
        if (!resumeFn) throw new Error('resume not exposed')
        await resumeFn()
        return await this._waitForSolverDone()
      }

      // --- Results -----------------------------------------------------
      // These four touch component-internal state in VtkResultViewer /
      // Viewport. The viewer is lazy-loaded the first time the user
      // switches to results mode, so the refs may not exist yet when
      // the AI tries to drive it. We degrade gracefully by:
      //  - navigating the user to results_vtk (so the viewer mounts)
      //  - posting a friendly note instead of throwing
      // and pencil in a fuller wiring as a follow-up.
      case 'set_colormap': {
        this.api.setCurrentNode('results_vtk')
        const r = this.api.clientRefs.getColormapRef?.()
        if (r) { r.value = a.name; return }
        this.api.say('agent', `(open the results viewer and pick "${a.name}" from the colormap dropdown — auto-control not wired yet)`)
        return
      }

      case 'set_field': {
        this.api.setCurrentNode('results_vtk')
        const r = this.api.clientRefs.getFieldRef?.()
        if (r) { r.value = a.field; return }
        this.api.say('agent', `(open the results viewer and pick field "${a.field}" — auto-control not wired yet)`)
        return
      }

      case 'toggle_flame': {
        this.api.setCurrentNode('results_vtk')
        const fn = this.api.clientRefs.getFlameToggleFn?.()
        if (fn) { await fn(); return }
        this.api.say('agent', `(open the results viewer and click 🔥 flame — auto-control not wired yet)`)
        return
      }

      case 'set_viewport_mode': {
        const r = this.api.clientRefs.getViewerModeRef?.()
        if (r) { r.value = a.mode; return }
        // Fall back to navigating to a tree node whose Viewport mode matches
        const nodeForMode = { geometry: 'geom_params', mesh: 'mesh_overview', results: 'results_vtk' }
        this.api.setCurrentNode(nodeForMode[a.mode] || 'geom_params')
        return
      }

      default:
        throw new Error(`unhandled action kind: ${a.kind}`)
    }
  }

  async _waitForSolverDone() {
    // Poll residuals_by_case until status is no longer 'running'/'starting'.
    // Two failure modes the recovery loop wants to surface:
    //  (a) status='failed' → hard fail, throw with hint to look at log
    //  (b) n_steps doesn't advance for SOLVER_STALL_MS → soft hang
    const wf = this.api.getWorkflow()
    const casePath = wf.geometry?.case_path
    if (!casePath) return
    const start = Date.now()
    const MAX_MS = 60 * 60 * 1000
    let lastNSteps = -1
    let lastAdvanceAt = Date.now()
    let lastTime = 0
    while (Date.now() - start < MAX_MS) {
      if (this.cancelled) throw new DOMException('cancelled', 'AbortError')
      try {
        const { data } = await axios.get('/api/solver/residuals_by_case', {
          params: { case_path: casePath }, timeout: 5000, signal: this.signal,
        })
        if (data.status === 'done') return
        if (data.status === 'failed') {
          throw new Error(`solver reported failed at t=${data.current_time ?? '?'} (n_steps=${data.n_steps ?? 0})`)
        }
        const nSteps = Number(data.n_steps ?? 0)
        if (nSteps > lastNSteps) {
          lastNSteps = nSteps
          lastTime = Number(data.current_time ?? lastTime)
          lastAdvanceAt = Date.now()
        } else if (Date.now() - lastAdvanceAt > SOLVER_STALL_MS && lastNSteps > 0) {
          throw new Error(
            `solver stalled — no timestep advance for ${(SOLVER_STALL_MS/60000).toFixed(0)} min ` +
            `(stuck at t=${lastTime}, n_steps=${lastNSteps})`)
        }
      } catch (e) {
        // Cancellation propagates up so completed isn't incremented for
        // a run_solver that the user stopped mid-way.
        if (this.cancelled || isAbortError(e)) throw new DOMException('cancelled', 'AbortError')
        if (e.message?.startsWith('solver ')) throw e
      }
      // Abortable sleep — wakes within ms of cancel() instead of waiting 5s.
      try { await abortableSleep(3000, this.signal) }
      catch { throw new DOMException('cancelled', 'AbortError') }
    }
    throw new Error('solver did not finish within 1 hour')
  }
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }

// Sleep that wakes up immediately when the dispatcher's AbortSignal fires.
// Resolves on timeout, rejects with AbortError on cancellation.
function abortableSleep(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'))
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    const onAbort = () => {
      clearTimeout(timer)
      reject(new DOMException('aborted', 'AbortError'))
    }
    signal?.addEventListener('abort', onAbort)
  })
}

function isAbortError(e) {
  return e?.name === 'AbortError' || e?.name === 'CanceledError'
      || e?.code === 'ERR_CANCELED' || axios.isCancel?.(e)
}

function errMessage(err) {
  const detail = err?.response?.data?.detail
  const sceneMessage = sceneValidationMessage(detail || err?.sceneDetail)
  if (sceneMessage) return sceneMessage
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return err?.message || String(err)
}
