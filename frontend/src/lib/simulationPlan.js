import axios from 'axios'

export const planFields = [
  ['background', 'Project background', 'Engineering context, problem and scope.'],
  ['objectives', 'Study objectives', 'Questions, quantities of interest, comparisons and acceptance criteria.'],
  ['modeling_plan', 'Modeling plan', 'Physical assumptions, geometry simplifications, solver, boundaries and mesh approach.'],
  ['validation_plan', 'Verification & validation plan', 'Conservation checks, mesh/time sensitivity and experimental or literature comparisons.'],
  ['geometry_scope', 'Simple geometry edits', 'Available dimensions and body operations, dependencies and parts that must stay unchanged.'],
  ['external_geometry', 'External CAD handoff', 'Native source, available CAD tool/control interface, STEP exchange and reimport checks.'],
]

export function emptyPlan() {
  return { title: '', summary: '', ...Object.fromEntries(planFields.map(([key]) => [key, ''])), references: [], schematic: null, external_flow: null, design: null }
}

export const simulationPlanClient = Object.freeze({
  cases: () => axios.get('/api/case/plan/cases'),
  read: casePath => axios.get('/api/case/plan', { params: { case_path: casePath } }),
  save: (casePath, revision, document) => axios.put('/api/case/plan', {
    case_path: casePath, expected_revision: revision, document,
  }),
  changes: (casePath, offset = 0) => axios.get('/api/case/plan/changes', { params: { case_path: casePath, offset } }),
  change: (casePath, id) => axios.get('/api/case/plan/changes', { params: { case_path: casePath, change_id: id } }),
  decide: (casePath, change, decision) => axios.put('/api/case/plan/changes', {
    case_path: casePath, change_id: change.id, change_revision: change.revision, decision,
  }, { headers: { 'X-Workbench-UI': '1' } }),
})
