import type { ComputedRef, Ref } from 'vue'
export interface CaseToken { generation: number; caseKey: string }
export interface CaseLoadToken extends CaseToken { evidenceEpoch: number; loadSequence: number }
export interface CaseSessionOptions {
  api: { get: (...args: any[]) => Promise<any>; post: (...args: any[]) => Promise<any> }
  storage?: Storage
  setRequestScope?: (token: CaseToken) => void
  configurationEditor?: () => { saveCurrent: () => Promise<any> } | null
  checkpointWorkflow: (label: string) => Promise<any>
  cancelCheckpoint?: () => void
  resetView?: (path: string, previous: string) => void
  beforeRecoveryRestore?: () => void
  sourceReviewMessage?: () => string
  pickError: (error: unknown) => string
  message: string
}
export interface SavedCaseEvidence {
  case_id: string; case_path: string; revision: string; workspace_id?: string
  configuration?: { configuration?: Record<string, any>; preparation?: Record<string, any> }
  workflow?: Record<string, any>; case_status?: Record<string, any>
  [key: string]: any
}
export interface CaseSessionView {
  identity: { casePath: string; caseId: string; generation: number; loading: boolean }
  saved: SavedCaseEvidence | null
  draft: { dirty: boolean; workflowDirty: boolean; sourceDirty: boolean; configurationDirty: boolean;
    recoveryReview: boolean; conflict: boolean; configuration: Record<string, any> | null }
  evidence: { source: 'saved-server-inputs' | 'server-case-load' | 'unverified-workflow-observation'; revision: string | null;
    observation: { source: 'server-case-load'; casePath: string; generation: number; inputRevision: null; freshness: 'observed-on-load' } | null;
    caseStatus: Record<string, any>; preparation: Record<string, any> | null;
    geometryReview: { casePath: string; revision: string } | null;
    nativeFilesPending: boolean | null; inspectionStatus: string; draftChecked: false; qualifiedToRun: false }
}
export interface CaseSessionController {
  workflow: Record<string, any>
  caseGate: { begin(path?: string): CaseToken; capture(path?: string): CaseToken;
    accepts(token: CaseToken, path?: string): boolean; adopt(path: string, token: CaseToken): boolean;
    readonly generation: number; readonly caseKey: string }
  caseGeneration: Ref<number>; caseLoading: Ref<boolean>; caseScopeKey: ComputedRef<string>
  caseDetails: Ref<any>; savedCaseEvidence: Ref<SavedCaseEvidence | null>; codexSavedRevision: Ref<string | null>
  workflowDirty: Ref<boolean>; sourceDraft: Ref<boolean>; configurationDirty: Ref<boolean>; configurationConflict: Ref<boolean>
  draftRecoveryReview: Ref<boolean>; workflowDirtyReason: Ref<string>; workflowDirtyKeys: Ref<string[]>
  saveBusy: Ref<boolean>; saveError: Ref<string>; savedAt: Ref<string>; savedRevisionReview: Ref<any>
  geometryRevisionReview: Ref<any>
  noteGeometryRevision(update: { casePath: string; revision: string }): void
  acknowledgeGeometryRevision(update: { casePath: string; revision: string }): void
  workflowRecovery: Ref<any>; workflowRecoveryError: Ref<string>; workflowRecoveryStored: Ref<boolean>
  unsavedSources: ComputedRef<string[]>; manualFilesPending: ComputedRef<boolean>
  workflowRecoveryRows: ComputedRef<any[]>; workflowRecoveryBlock: ComputedRef<string>
  saveView: ComputedRef<any>; saveStatus: ComputedRef<string>; saveStatusDetail: ComputedRef<string>
  sessionView: ComputedRef<CaseSessionView>; readonly restoredWorkflowDraft: boolean
  setCaseScope(token: CaseToken): void; beginCaseTransition(path?: string): CaseToken
  finishCaseTransition(token: CaseToken, path?: string): boolean
  captureCaseLoadEvidence(token?: CaseToken): CaseLoadToken
  onCaseLoadEvidence(loaded: any, token: CaseLoadToken): boolean
  onCaseEvidence(saved: SavedCaseEvidence, token?: CaseToken): boolean
  onStaticCheck(report: any, token?: CaseToken): boolean | void
  workflowSnapshot(): Record<string, any>; saveCase(): Promise<void>; saveVersionedWorkflow(): Promise<any>
  clearDraftRecoveryReview(): void; resetWorkflowRecovery(): void; inspectWorkflowRecovery(saved: SavedCaseEvidence): void
  persistWorkflowRecovery(): void; acknowledgeWorkflowRecovery(snapshot: any, revision: string, fields?: string[]): void
  restoreLocalWorkflowDraft(): void; discardStoredWorkflowDraft(): void; dispose(): void
}
export function emptyWorkflow(caseName?: string): Record<string, any>
export function useCaseSession(options: CaseSessionOptions): CaseSessionController
