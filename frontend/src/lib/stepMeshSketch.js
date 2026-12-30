import reference from '../../../harness/common/backward_step_reference.json' with { type: 'json' }
import { exterior } from './blockDomain.js'
import { cellCount } from './meshResolution.js'

// Same teaching adaptation as rans_step.example_configuration and step_files.
// Dimensions below stay in units of H, independently of the drawing scale.
const templateCells = [4, 44, 32, 42, 16, 8]

export function stepPreview(design, counts) {
  if (design?.model !== 'backward_step') return null
  const cells = counts ?? templateCells
  const total = cellCount('step', cells)
  if (!total || total > 100000 || cells.some(n => n > 200)) return null
  const [a,b,c,d,u,l] = cells
  const cuts = [[a,u,1], [b,u,1], [c,l,1], [d,l,1], [c,u,1], [d,u,1]]
  const domain = exterior(reference.vertices_h,
    reference.blocks.map((vertex_ids, i) => ({ vertex_ids, cell_counts: cuts[i] })),
    reference.patches.map(({name,type,faces}) => ({ name, type, source_faces: faces })))
  if (!domain) return null
  const blocks = domain.blocks.map(({vertex_ids: ids, cell_counts: subdivisions}, i) => ({
    name: 'B'+(i+1), subdivisions, count: cellCount('box', subdivisions),
    corners: ids.slice(4).map(id => domain.vertices[id].slice(0, 2)),
  }))
  const patches = domain.patches.map(({name,type,source_faces}) => {
    const faces = domain.surface.filter(f => f.patch.name === name)
    const count = faces.reduce((sum, f) => sum + f.grid[0] * f.grid[1], 0)
    const segments = type === 'empty' ? [] : source_faces.map(ids => ids
      .map(id => domain.vertices[id]).filter(p => p[2] === 1).map(p => p.slice(0, 2)))
    return { name, type, count, segments }
  })
  const h = design.values?.step_height_m
  const height = Number.isFinite(h) && h > 0 && h <= 10 ? h : null
  return { blocks, patches, total, height, template: counts == null,
    size: height ? domain.size.map(k => k * height) : null }
}

function lerp(p, q, f) {
  return [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]
}

export function gridSegments(block) {
  // Straight hex edges and simpleGrading (1 1 1) allow uniform interpolation
  // on opposite edges, including the two trapezoids at the outlet.
  const [a,b,c,d] = block.corners
  const [nx,ny] = block.subdivisions
  const lines = []
  for (let i = 1; i < nx; i++) lines.push([lerp(a,b,i/nx), lerp(d,c,i/nx)])
  for (let j = 1; j < ny; j++) lines.push([lerp(a,d,j/ny), lerp(b,c,j/ny)])
  return lines
}

export function stepWindow(detail) {
  // 540×162 viewport. The domain extends from −130H to +50H and 0 to 9H.
  const left = detail ? -8 : -130
  const right = detail ? 22 : 50
  const sx = 540 / (right - left), sy = 162 / 9
  const project = ([x,y]) => [(x-left)*sx, (9-y)*sy]
  return { left, right, project, stretch: sy/sx }
}
