import { lstatSync, readFileSync, realpathSync } from 'node:fs'
import { resolve, join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'

const requestPrefix = 'ofw-review-create-'
const operationPrefix = 'workbench-ui:' + requestPrefix
const requestPattern = new RegExp(`^[A-Za-z0-9_-]{1,${80 - requestPrefix.length}}$`)
const caseName = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/
const caseId = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const presets = new Set(['blank', 'clone-inputs', 'channel-teaching', 'backward-step-teaching',
  'fm-cartons-tutorial', 'datacenter-cooling-tutorial', 'car-aero-tutorial', 'cht-two-layer-tutorial'])

export function reviewCreationId(id) {
  return typeof id === 'string' && requestPattern.test(id) ? requestPrefix + id : null
}

export function reviewCreationRequest(data, sourceIds) {
  if (!data || typeof data !== 'object' || Array.isArray(data))
    return { status: 422, reason: 'Send a Case name and a supported template.' }
  const id = reviewCreationId(data.request_id)
  if (!id || typeof data.name !== 'string' || !caseName.test(data.name) || data.name === 'Templates')
    return { status: 422, reason: 'Use a valid Case name and creation request ID.' }
  if (!presets.has(data.preset) || data.interaction != null)
    return { status: 403, reason: 'The review site only creates Cases through its supported templates.' }
  if (data.preset === 'clone-inputs' && !sourceIds.has(data.source_case_id))
    return { status: 403, reason: 'Choose a source Case available on this review site.' }
  return { payload: { ...data, request_id: id } }
}

export function reviewCreationScope(caseRoot, databasePath) {
  const root = resolve(caseRoot)
  let committed
  return () => {
    const names = new Set(), ids = new Set()
    if (!databasePath) return { names, ids }
    let operations
    try {
      if (!committed) {
        const database = new DatabaseSync(databasePath, { readOnly: true })
        try {
          committed = database.prepare("SELECT key, value FROM records WHERE kind = 'operation' AND key GLOB ?")
        } catch (error) {
          database.close()
          throw error
        }
      }
      operations = committed.all(operationPrefix + '*')
    } catch {
      return { names, ids }
    }
    for (const row of operations) {
      try {
        const record = JSON.parse(row.value)
        const request = record.request
        if (record.status !== 'applied' || record.identity_id !== 'workbench-ui' ||
            row.key !== 'workbench-ui:' + request?.request_id || !presets.has(request?.preset) ||
            typeof request.name !== 'string' || !caseName.test(request.name) || request.name === 'Templates' ||
            record.name !== request.name || !caseId.test(record.case_id) || !caseId.test(record.operation_id)) continue
        const path = join(root, record.name)
        if (record.path !== path || !lstatSync(path).isDirectory() || realpathSync(path) !== path) continue
        const receipt = join(path, '.prepfoam/creation-receipt.json')
        const stat = lstatSync(receipt)
        if (!stat.isFile() || stat.size > 256 || realpathSync(receipt) !== receipt ||
            JSON.parse(readFileSync(receipt, 'utf8')).operation_id !== record.operation_id) continue
        names.add(record.name)
        ids.add(record.case_id)
      } catch {
        // Partial records and missing or replaced directories do not expand review access.
      }
    }
    return { names, ids }
  }
}
