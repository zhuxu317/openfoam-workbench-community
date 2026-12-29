import { randomUUID } from 'node:crypto'
import { z } from 'zod'
import { BridgeError } from './connection.mjs'
import { requestId, revision, caseId, displayUrl, uiStatus, presentCase } from './toolProtocol.mjs'

export function registerSamplingQuestions(tool, host) {
  tool('workbench_sampling_questions', 'First tool after the user sends a Workbench Add point or Add section request without a location. Prompts for a placement method in the current chat without contacting Workbench. If the user supplied coordinates, a marked screenshot, or a model feature, use that information instead.', {
    kind: z.enum(['point', 'plane']), language: z.enum(['en', 'zh-CN']).default('en'),
    interactive: z.boolean().default(true).describe('Set false to return choices and host form availability without showing a form.'),
  }, async ({ kind, language, interactive }, extra) => {
    const zh = language === 'zh-CN'
    const point = kind === 'point'
    const message = zh ? (point ? '如何指定采样点？' : '如何指定截面？')
      : (point ? 'How should we locate the point?' : 'How should we locate the section?')
    const options = [
      { const: 'coordinates', title: zh ? '坐标' : 'Coordinates' },
      { const: 'screenshot', title: zh ? '截图' : 'Screenshot' },
      { const: 'feature', title: zh ? '模型特征' : 'Model feature' },
      { const: 'skip', title: zh ? '跳过' : 'Skip' },
    ]
    const requestedSchema = {
      type: 'object',
      properties: {
        method: { type: 'string', title: zh ? '定位方式' : 'Placement method', oneOf: options },
        location: {
          type: 'string', maxLength: 500, title: zh ? '位置（可选）' : 'Location (optional)',
          description: zh
            ? (point ? '可以填写坐标（米）或模型特征。' : '可以填写原点（米）及法向，或模型特征。')
            : (point ? 'Enter coordinates in metres or a feature on the model.' : 'Enter an origin in metres and a normal, or a feature on the model.'),
        },
      },
      required: ['method'],
    }
    const fallback = { status: 'choose_in_chat', kind, message, options }
    const hostForm = Boolean(host.getClientCapabilities()?.elicitation?.form)
    if (!interactive) return { ...fallback, host_form: hostForm }
    if (!hostForm) return fallback
    let answer
    try {
      answer = await host.elicitInput({ mode: 'form', message, requestedSchema }, {
        relatedRequestId: extra.requestId, signal: extra.signal, timeout: 300000,
      })
    } catch (error) {
      if (!extra.signal?.aborted && [-32601, -32602, -32603].includes(error.code)) return fallback
      throw error
    }
    const method = answer.content?.method
    if (answer.action !== 'accept' || method === 'skip') return { status: 'skipped', kind }
    if (!options.some(option => option.const === method)) return fallback
    const location = typeof answer.content?.location === 'string' ? answer.content.location.trim().slice(0, 500) : ''
    return { status: 'placement_selected', kind, method, location }
  })
}

export function registerDisplayTools(tool) {
  tool('workbench_read_reference', 'Resolve a Workbench WB- reference. Pass workspace_id and browser_origin from the conversation or annotation when present. Use the returned workspace_id and server_id for follow-up operations. Read only.', {
    browser_origin: z.string().max(500).optional(),
    reference: z.string().regex(/^WB-[A-Za-z0-9_-]{22}$/),
  }, ({ reference }, client) => client.request('execute', {
    case_id: reference, expected_revision: '0'.repeat(64), request_id: randomUUID(),
    preview: true, confirm: false, action: { kind: 'resolve_settings_reference', reference },
  }))
  tool('workbench_begin_interaction', 'Create/reuse an explicit task-scoped interaction, not a global active Case. Keep the returned client_session_id in this task. Choose a specific ui_session_id or open returned browser_url with the host browser. No screenshots or Case mutation.', {
    request_id: requestId(), label: z.string().min(1).max(100).default('Workbench task'), ui_session_id: z.string().optional(),
  }, async (args, client) => { const session = await client.request('interactions', args); return { ...session, browser_url: displayUrl(client, session.client_session_id) } }, false)
  tool('workbench_ui_status', 'Read this task display binding, current/saved/displayed revisions and pending/synced/conflict/offline/failed and follow mode, pending command and last verified selection. Stop on waiting, takeover, failure or revision mismatch. Without a task ID lists pages, including homepage tabs. Session IDs do not authorize access.', {
    client_session_id: z.string().optional(), wait_ms: z.number().int().min(0).max(5000).default(0),
  }, (args, client) => args.client_session_id ? uiStatus(client, args.client_session_id, args.wait_ms) : client.request('ui-sessions'))
  tool('workbench_present_case', 'Present an explicit Case in ONLY this task bound page. Use current binding_version and idempotent command_id. For supervised navigation provide step with current revision and intent. Use focus_section geometry/boundaries/mesh/solver, highlight_component with an exact component ID or focus_boundary with target=patch and optional step.field or step.expected_normal (axis-aligned CAD plane). before/after/evidence are proposal text only. Wait for matching displayed selection. No physics mutation. Open browser_url if no page is bound; never assume remote and forwarded ports match.', {
    client_session_id: z.string(), binding_version: z.number().int().nonnegative(), case_id: z.string(), command_id: requestId(),
    step: z.object({
      expected_normal: z.enum(['+X', '-X', '+Y', '-Y', '+Z', '-Z']).optional(),
      revision: revision(), intent: z.string().trim().min(1).max(200),
      field: z.string().regex(/^[a-zA-Z0-9_.-]{1,100}$/).optional(), evidence: z.string().max(300).optional(),
      before: z.string().max(160).optional(), after: z.string().max(160).optional(),
    }).strict().optional(),
    kind: z.enum(['present_case', 'focus_section', 'highlight_component', 'focus_boundary']).default('present_case'), target: z.string().max(100).optional(), wait_ms: z.number().int().min(0).max(5000).default(1500),
  }, (args, client) => presentCase(client, args), false)
  tool('workbench_open_workspace', 'Present an authorized Case in this task page and return a separate code-server tab for the SAME Case. Uses the owned stable SSH gateway. The host opens/reuses returned URLs; this MCP process cannot control Codex browser tabs. IDE login and WebSocket readiness require browser verification.', {
    case_id: caseId, client_session_id: z.string(),
    binding_version: z.number().int().nonnegative(), command_id: requestId(),
    editor: z.enum(['web', 'none']).default('web'),
  }, async (args, client) => {
    const started = Date.now()
    const saved = await client.request(`cases/${encodeURIComponent(args.case_id)}`)
    const validatedAt = Date.now()
    const { editor: editorMode, ...present } = args
    const displayed = await presentCase(client, { ...present, kind: 'present_case' })
    const workbenchAt = Date.now()
    let editor
    if (editorMode === 'none') editor = { status: 'not_requested' }
    else if (['conflict', 'paused', 'failed'].includes(displayed.ui_status))
      editor = { status: 'blocked', reason: displayed.ui_detail || displayed.ui_status }
    else {
      try {
        editor = await client.editorForCase(args.case_id)
        if (editor.status === 'service_reachable') {
          const url = new URL(editor.origin)
          url.searchParams.set('folder', editor.case_path)
          editor = { ...editor, browser_url: url.toString(), status: 'browser_validation_required' }
        }
      } catch (error) { editor = { status: 'unavailable', reason: error.code || error.message } }
    }
    return { case_id: args.case_id, case_name: editor.case_name || saved.name || null,
      revision: saved.revision, workbench: { browser_url: displayed.browser_url,
        ui_status: displayed.ui_status, displayed_case_id: displayed.displayed_case_id,
        displayed_revision: displayed.displayed_revision }, editor,
      timings_ms: { case_read: validatedAt - started, workbench_present: workbenchAt - validatedAt,
        editor_check_and_tunnel: Date.now() - workbenchAt },
      note: 'Workbench and editor use one server Case directory. The editor is optional and retains its own login. Browser host must open both URLs.' }
  })
  tool('workbench_views', 'List fresh browser sessions for a Case. Empty means unavailable, not an imaginary screenshot.', { case_id: z.string() }, ({ case_id }, client) => client.request(`views?case_id=${encodeURIComponent(case_id)}`))
  tool('workbench_get_viewport', 'Read one exact Case and view session. Never choose arbitrarily when multiple tabs exist.', {
    case_id: z.string(), view_id: z.string(),
  }, async ({ case_id, view_id }, client) => {
    const { image_data_url, ...meta } = await client.request(`views/${encodeURIComponent(view_id)}?case_id=${encodeURIComponent(case_id)}`)
    return { ...meta, _images: image_data_url ? [image_data_url.split(',')[1]] : [] }
  })
}
