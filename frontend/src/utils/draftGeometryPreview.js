export function savedBoxPreviewModules(workflow) {
  const geometry = workflow?.geometry
  if (!geometry?.case_path || (geometry.params?.source && geometry.params.source !== 'openscad')) return []
  if (geometry.params?.modules?.length) return []
  const boxes = workflow.configurationDraft?.geometry?.boxes
  if (!Array.isArray(boxes)) return []
  return boxes.flatMap(box => {
    const position = box.position_m
    const size = box.size_m
    if (!box.name || !Array.isArray(position) || !Array.isArray(size)
        || position.length !== 3 || size.length !== 3
        || !position.every(Number.isFinite) || !size.every(value => Number.isFinite(value) && value > 0)) return []
    const [x, y, z] = position
    return [{
      name: box.name,
      entity_id: box.name,
      role: box.purpose || 'visual',
      bbox_min: position,
      bbox_max: position.map((value, axis) => value + size[axis]),
      primitives: [{ kind: 'cube', size, center: false,
        matrix: [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1] }],
    }]
  })
}
