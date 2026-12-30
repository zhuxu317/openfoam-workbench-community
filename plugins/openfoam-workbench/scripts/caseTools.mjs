import { z } from 'zod'
import { BridgeError } from './connection.mjs'
import { interactionFields, requestId, revision, caseId, serverId, mutate } from './toolProtocol.mjs'

const mutationFields = {
  ...interactionFields, case_id: z.string(), expected_revision: z.string().length(64), request_id: requestId(),
}
const geometryFields = {
  ...mutationFields, expected_revision: revision(), command: z.record(z.unknown()),
  preview: z.boolean().default(true), confirm: z.boolean().default(false),
}

export function registerCaseTools(tool) {
  const draftAddress = {
    workspace_id: z.string().uuid(), browser_origin: z.string().url(), page_id: z.string().uuid(),
  }
  tool('workbench_read_project_draft', 'Read a temporary pre-Case brief from this exact browser annotation. Read again before each round. For longer work, send factual updates via workbench_report_project_progress. If pending_review, wait for user review. Never create a Case or run jobs from a brief.', draftAddress,
    (args, client) => client.request('project-drafts/read', args))
  tool('workbench_report_project_progress', 'Report a short factual milestone for an active pre-Case discussion after reading the current revision. Do not send private reasoning, invented percentages, estimates or secrets. This never stages or confirms a plan.', {
    ...draftAddress, revision:z.string().uuid(), message:z.string().trim().min(1).max(160),
    state:z.enum(['working','needs_input','blocked']).default('working'),
  }, (args, client) => client.request('project-drafts/progress',args), false)
  tool('workbench_stage_project_draft', 'Return one complete proposal to the exact page and revision for browser review. Use stable IDs. Section points are normalized [x,y] relative to a positive length parameter (m, cm or mm). direction_deg references degrees from +X. Unknowns belong in questions. Planning only, no Case creation, files or jobs.', {
    ...draftAddress, revision: z.string().uuid(),
    plan: z.object({
      title:z.string(), dimension:z.enum(['2D','3D','unknown']),
      parameters:z.array(z.object({id:z.string(), label:z.string(), value:z.number().nullable(), unit:z.string(),
        group:z.enum(['geometry','flow','material','other'])}).strict()),
      section:z.object({label:z.string(), length:z.string(), points:z.array(z.array(z.number()).length(2)),
        speed:z.string().nullish(), direction_deg:z.string().nullish()}).strict().nullish(),
      boundaries:z.array(z.object({id:z.string(), label:z.string(), detail:z.string()}).strict()),
      targets:z.array(z.object({id:z.string(), label:z.string(), detail:z.string()}).strict()),
      questions:z.array(z.string()), next_step:z.string(),
    }).strict(),
  }, (args, client) => client.request('project-drafts/stage', args), false)

  function inputTool(name, description, kind, fields) {
    tool(name, description, {
      ...mutationFields, ...fields, preview: z.boolean().default(true), preview_id: z.string().optional(),
    }, (args, client) => {
      const { preview_id, ...payload } = args
      const action = { kind, ...(preview_id ? { preview_id } : {}) }
      for (const key of Object.keys(fields)) {
        action[key] = payload[key]
        delete payload[key]
      }
      return mutate(client, 'execute', { ...payload, action })
    }, false)
  }

  tool('workbench_list_cases', 'List authorized workspace Cases only.', {}, (_, client) => client.request('cases'))
  tool('workbench_open_case', 'Read an explicit saved Case. Does not switch other browser tabs. Keep this case_id for every subsequent action.', { case_id: z.string() }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}`))
  tool('workbench_open_geometry_studio', 'Return a Geometry Studio URL for an authorized Case. The host opens the returned URL as a separate browser/Codex tab; this tool does not modify geometry, create a revision, or invalidate a mesh.', {
    case_id: caseId,
  }, async ({ case_id }, client) => {
    const saved = await client.request(`cases/${encodeURIComponent(case_id)}`)
    if (!client.address?.web) throw new BridgeError('service_unavailable', 'Workbench browser URL is not available.')
    const url = new URL(client.address.web)
    url.searchParams.set('geometry-studio', '1')
    url.searchParams.set('case_path', saved.case_path)
    url.searchParams.set('case_id', saved.case_id || case_id)
    return { status: 'ready', case_id: saved.case_id || case_id, case_path: saved.case_path, browser_url: url.toString(), open_in: 'new_tab' }
  })
  tool('workbench_get_geometry_context', 'Read exact authorized Case geometry, optional draft session/version, original assets, named CAD faces, validation, changes, recoverable sessions, annotation IDs and actual configured kernel capabilities. No modeling, adoption, mesh or solver is started.', {
    case_id: z.string(), session_id: z.string().regex(/^gs_[a-f0-9]{32}$/).optional(),
  }, ({ case_id, session_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/geometry${session_id ? '?session_id=' + encodeURIComponent(session_id) : ''}`))
  tool('workbench_surface_regions', 'Inspect actual STL topology, coordinates and source hash; propose named boundary regions using deterministic plane/connected/spatial selectors. Read the command schema from the Case catalog. Review the colored geometry preview before apply with confirm=true and its preview_id. Full original triangles are selected: spatial boundaries approximate the requested limits along existing triangle edges. Inlet/outlet requires confirmed fluid-domain intent. Does not set field BCs, mesh or solve. Query request status after a lost apply response.', {
    ...geometryFields,
  }, ({ command, ...args }, client) => mutate(client, 'execute', { ...args, action: { kind: 'surface_regions', command } }), false)
  tool('workbench_geometry_draft', 'Preview then explicitly apply one exact Geometry Studio command using the schema returned by workbench_get_geometry_context/catalog. Open, operation, settings, source, undo, redo and Commit affect an isolated draft/revision only. Adopt is separate and invalidates changed mesh inputs. Preview checks syntax/revisions only; read the actual built draft and named-face review before Commit/adoption. Source uses the bounded build123d-safe-v1 CAD interpreter and declared numeric parameters, never arbitrary Python. Never meshes or solves. Apply needs confirm=true, preview_id and a NEW request_id; a lost apply response requires querying its original ID.', {
    ...geometryFields, preview_id: z.string().optional(),
  }, ({ command, preview_id, ...args }, client) => mutate(client, 'execute', { ...args, action: { kind: 'geometry_draft', command, ...(preview_id ? { preview_id } : {}) } }), false)
  tool('workbench_read_geometry_annotation', 'Read one explicitly selected immutable geometry annotation in its original Case. Returns editable marks, user intent, frozen camera/session/version and explicit face IDs. Optional original and marked PNGs are native MCP images; pixel marks are guidance, not inferred topology.', {
    case_id: z.string(), annotation_id: z.string().regex(/^ga_[a-f0-9]{32}$/), include_images: z.boolean().default(true),
  }, async ({ case_id, annotation_id, include_images }, client) => {
    const data = await client.request(`cases/${encodeURIComponent(case_id)}/geometry/annotations/${annotation_id}?include_images=${include_images}`)
    const packet = { ...data.packet }, images = []
    for (const key of ['original_image_data_url', 'image_data_url']) {
      if (packet[key]) { images.push(packet[key].split(',')[1]); delete packet[key] }
    }
    return { ...data, packet, _images: images }
  })
  tool('workbench_check_case', 'Read-only deterministic static inspection of an explicit saved case_id: stage, evidence, revision consistency, bounds, Harness and missing preparation. No AI, checkMesh, solver or repair. Explain findings in the current conversation language; do not claim runtime qualification.', {
    case_id: caseId,
  }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/check`))
  tool('workbench_create_case', 'Create an independent Case and register engineering-plan/setup-review and spatial-overview/project-explanation document tasks. Read returned documentation and current Harness. No results or old identity copied. Source clone needs current revision. No overwrite; query request_id after a lost response.', {
    ...interactionFields,
    name: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/), request_id: requestId(),
    preset: z.enum(['blank', 'clone-inputs', 'mesh-smoke', 'channel-teaching', 'backward-step-teaching', 'fm-cartons-tutorial', 'datacenter-cooling-tutorial', 'car-aero-tutorial', 'cht-two-layer-tutorial',
    'urban-heatwave-campus', 'electronics-cooling-ventola', 'simple-rotor-tutorial']).default('blank'),
    teaching_variant: z.enum(['constant_uniform', 'ramp_uniform', 'ramp_parabolic']).optional(),
    source_case_id: z.string().optional(), source_revision: z.string().length(64).optional(),
  }, (args, client) => mutate(client, 'cases', args), false)
  tool('workbench_get_harness', 'Read saved Case Harness, Simulation Plan, source-backed schematic and documentation tasks for engineering-plan and spatial-overview figures. Missing/stale drawings require document work; unknown roles/positions stay explicit. Drawing review is not native compatibility or authorization to run.', { case_id: z.string() }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/harness`))
  tool('workbench_open_plan', 'Read a specific Simulation Plan and obtain its online browser_url. Pass the exact workspace and server. Returns saved Plan and Case revisions, shared design, catalog, native evidence, existing studies and pending reviews. Optional change_id retrieves a pending suggestion. Opens no jobs and changes no files.', {
    workspace_id: z.string().uuid(), server_id: serverId, case_id: z.string().regex(/^[A-Za-z0-9_-]{1,128}$/),
    change_id: z.string().regex(/^[a-f0-9]{32}$/).optional(),
  }, async ({ case_id, change_id }, client) => {
    const plan = await client.request('cases/' + encodeURIComponent(case_id) + '/plan' + (change_id ? '?change_id=' + change_id : ''))
    if (plan.case_id !== case_id || !plan.case_path || !client.address?.web)
      throw new BridgeError('plan_target_missing', 'Check the Case and browser connection before opening the Plan.', 409)
    const url = new URL(client.address.web)
    url.search = ''
    url.hash = ''
    url.searchParams.set('flow_plan', plan.case_path)
    const link = { ...plan, browser_url: url.toString(), open_in: 'new_tab' }
    if (plan.capabilities?.guided_project) {
      url.searchParams.delete('flow_plan')
      url.searchParams.set('project_case', plan.case_path)
      url.searchParams.set('plan', 'guided')
      link.guided_url = url.toString()
    }
    return link
  })
  tool('workbench_stage_plan_change', 'Stage a review only. Keep the workspace_id and server_id from workbench_open_plan. Use text sections or a complete JSON string for design with stable IDs and catalog units. Include draft_revision if using a shared design. Stage external_flow as a separate JSON string. Only the user confirms in the browser. No input, mesh or solver changes.', {
    case_id: z.string(), expected_revision: revision(), request_id: requestId(),
    plan_revision: revision(), draft_revision: revision().optional(), summary: z.string().min(1).max(500),
    sections: z.record(z.enum(['title', 'summary', 'background', 'objectives', 'modeling_plan', 'validation_plan',
      'geometry_scope', 'external_geometry', 'external_flow', 'design']), z.string().max(16000)),
  }, ({ plan_revision, draft_revision, summary, sections, ...args }, client) => client.request('execute', { ...args, preview: false, confirm: false,
    action: { kind: 'stage_plan_change', proposal: { plan_revision, ...(draft_revision ? { draft_revision } : {}), summary, sections } } }), false)
  tool('workbench_get_action_catalog', 'Read defined vs implemented vs currently executable actions, authorization and preconditions, plus the versioned configuration schema. Catalog presence is not execution support.', { case_id: z.string().optional() }, ({ case_id }, client) => client.request(case_id ? `catalog?case_id=${encodeURIComponent(case_id)}` : 'catalog'))
  tool('workbench_get_solver_catalog', 'Read installed solver programs discovered inside the explicit saved Case environment binding. Preserves runtime version and RC label. Distinguishes installed programs, existing configuration/preflight adapters and actual run eligibility. No binding change, dictionary write, mesh or solver execution. Unbound, stale and unavailable installations remain explicit.', {
    case_id: caseId,
  }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/solver-catalog`))
  tool('workbench_get_settings_request', 'Read one exact durable settings or Solver physical decision request for the authorized Case, including saved configuration, bounded draft observations and supported settings. solver_review carries exact decision/hash, Plan/schematic basis and review/acceptance receipt. No global pending-task selection; stale context is explicit.', {
    case_id: z.string(), suggestion_request_id: requestId(),
  }, ({ case_id, suggestion_request_id }, client) => client.request(`suggestions/${encodeURIComponent(suggestion_request_id)}?case_id=${encodeURIComponent(case_id)}`))
  tool('workbench_stage_settings_proposal', 'Stage a provider-independent bounded settings proposal for explicit human choice in the current chat. Get the exact request and dynamic settings_proposal_schema first. Never approves, applies, saves Case inputs, meshes or solves. Existing workbench_execute stage_settings_proposal works with older clients. After exact explicit human confirmation only, query apply_settings_proposal schema and use generic execute with its synced clean interaction; no headless application.', {
    case_id: z.string(), expected_revision: z.string().length(64), request_id: requestId(),
    proposal: z.object({ schema_version: z.literal(1), suggestion_request_id: requestId(),
      case_id: z.string(), base_revision: revision(), draft_hash: revision(),
      target: z.object({ kind: z.enum(['mesh', 'solver', 'body', 'face', 'patch', 'surface_sample', 'parameter', 'dimension']), id: z.string().min(1).max(160), label: z.string().min(1).max(160) }).strict(),
      changes: z.array(z.object({ key: z.enum(['mesh.cells_x', 'mesh.cells_y', 'mesh.cells_z', 'solver.delta_t', 'solver.end_time', 'solver.write_interval']),
        before: z.number().finite(), after: z.number().finite(), unit: z.enum(['cells', 's', 'steps']), reason: z.string().min(1).max(500) }).strict()).max(6),
      advice: z.string().min(1).max(2000) }).strict(),
  }, ({ proposal, ...args }, client) => client.request('execute', { ...args, preview: false, confirm: false, action: { kind: 'stage_settings_proposal', proposal } }), false)
  tool('workbench_get_configuration', 'Read/export actual saved configuration v1 including unknown values, units, provenance and geometry. Not compiled physics dictionaries.', { case_id: z.string() }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/configuration`))
  tool('workbench_read_study_document', 'Read an exact authorized Case report draft, frozen report/history or Knowledge document with independent revisions and provenance. Read-only; source reports and reviewed entries do not authorize applying scientific settings.', {
    case_id: z.string(), kind: z.enum(['report-draft', 'knowledge', 'report-history', 'frozen-report']), report_id: z.string().regex(/^[a-f0-9]{32}$/).optional(),
  }, ({ case_id, kind, report_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/study?${new URLSearchParams({ kind, ...(report_id ? { report_id } : {}) })}`))
  tool('workbench_find_knowledge', 'Search authorized workspace Knowledge by applicability, observation, title or tags. Reviewed entries only by default. Results retain source report and evidence hashes; no settings are automatically applied.', {
    q: z.string().max(200).default(''), reviewed_only: z.boolean().default(true),
  }, (args, client) => client.request(`knowledge?${new URLSearchParams({ q: args.q, reviewed_only: String(args.reviewed_only) })}`))
  tool('workbench_assess_preparation', 'Read saved engineering intent, ask only missing/conflicting inputs, match actual installed profiles and implemented generators, and inspect layered rules. Read-only; installation presence is not runtime validation. No model, mesh or solver.', { case_id: z.string() }, ({ case_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/preparation`))
  inputTool('workbench_prepare_case', 'Preview/apply native dictionaries from the saved configuration using a supported version adapter. Assess first. Preview is required; apply the same revision with preview_id and a NEW request_id. Does not mesh, solve or infer missing physics. Existing unowned dictionaries are protected.', 'prepare_case', {})
  inputTool('workbench_save_configuration', 'Import/save versioned draft configuration. Get configuration_schema from the Catalog first. Replace the complete document, retaining other fields. Supported pimpleFoam-v2206 inlet_function uses structured patch, +X direction, uniform/parabolic_y profile and constant/table mean speed; no arbitrary expressions. Preview first, then apply exact configuration with preview_id and a NEW request_id. No nested AI or meshing.', 'save_case_configuration', { configuration: z.record(z.unknown()) })
  inputTool('workbench_edit_inputs', 'Preview/save bounded Case text inputs under 0/system/constant or freeform.scad. Reject scripts, metadata, polyMesh, symlinks and executable dictionary directives. Raw SCAD is storage only, never executed. Multi-file writes use a cooperative lock and compensating rollback, NOT crash atomicity. Marks computation unprepared. Apply exact preview with a NEW request_id.', 'edit_case_inputs', { files: z.record(z.string()) })
  tool('workbench_request_status', 'Query a persistent result by the original request_id after lost responses, including Case creation. started becomes unknown: never guess success or resubmit under a new ID.', { request_id: z.string() }, ({ request_id }, client) => client.request(`requests/${encodeURIComponent(request_id)}`))
  tool('workbench_snapshot', 'Read an owned before-image snapshot for an explicit Case operation; no restoration is performed.', { case_id: z.string(), operation_id: z.string() }, ({ case_id, operation_id }, client) => client.request(`cases/${encodeURIComponent(case_id)}/snapshots/${encodeURIComponent(operation_id)}`))
  tool('workbench_execute', 'Execute one registered operation or preview on an explicit Case and revision. Query availability first. Use workbench_read_reference for a WB- reference. Draft saves, input edits, native preparation and blockMesh have distinct preconditions. Applying a settings proposal requires exact chat confirmation and a synced clean interaction. The reviewed channel_verification action needs an explicit confirmed preview to start. No arbitrary scripts or general solver execution.', {
    ...mutationFields, action: z.record(z.unknown()), preview: z.boolean().default(false), confirm: z.boolean().default(false),
  }, (args, client) => mutate(client, 'execute', args), false)
  tool('workbench_operations', 'Read persisted applied/running/completed/failed/unknown operation status.', {}, (_, client) => client.request('operations'))
  tool('workbench_job', 'Read an owned task, bounded log tail and real result. Chat disconnection does not cancel the task.', { job_id: z.string() }, ({ job_id }, client) => client.request(`jobs/${encodeURIComponent(job_id)}`))
  tool('workbench_cancel_job', 'Cancel ONLY the named plugin-owned task.', { job_id: z.string() }, ({ job_id }, client) => client.request(`jobs/${encodeURIComponent(job_id)}/cancel`, {}), false)
  tool('workbench_read_input', 'Read a bounded saved CFD dictionary under 0/system/constant, geometry source freeform.scad or the mesh boundary. No arbitrary server paths.', { case_id: z.string(), name: z.string().max(200) },
    ({ case_id, name }, client) => client.request(`cases/${encodeURIComponent(case_id)}/input?name=${encodeURIComponent(name)}`))
}
