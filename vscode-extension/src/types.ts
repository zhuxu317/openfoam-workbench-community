export type BackendStatus = 'checking' | 'online' | 'offline'

export interface ApiBody {
  kind: 'none' | 'text' | 'json' | 'base64' | 'form-data'
  value?: unknown
  data?: string
  entries?: Array<{
    name: string
    kind: 'text' | 'file'
    value?: string
    filename?: string
    contentType?: string
    data?: string
  }>
}

export interface ApiRequestMessage {
  type: 'prepfoam:api-request'
  id: string
  method: string
  url: string
  params?: Record<string, unknown> | null
  headers?: Record<string, unknown>
  body?: ApiBody
  responseType?: string
  timeout?: number
  caseScope?: { generation: number; caseKey: string }
}

export interface CaseFileChange {
  casePath: string
  paths: string[]
  changes?: Array<{ path: string; kind: 'created' | 'changed' | 'deleted' }>
  origin: 'api' | 'external' | 'manual'
}

export interface WorkspaceContextMessage {
  type: 'prepfoam:workspace-context'
  casePath: string
  candidates: string[]
  backendStatus: BackendStatus
  message: string
  startTemplate?: string
  caseName?: string
  workspaceTrusted?: boolean
}

export interface CreationTemplate {
  key: string
  name: string
  category: string
  solver: string
  casePath: string
  kind: string
}
