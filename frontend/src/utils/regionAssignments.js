export function assignBodyToRegion(configuration, scope, name) {
  if (!configuration?.region_model || scope?.selection?.kind !== 'body' || !scope.revision)
    throw new Error('Select a current CAD body and create a physical region first.')
  const model = JSON.parse(JSON.stringify(configuration.region_model))
  const target = model.regions.find(region => region.name === name)
  if (!target) throw new Error('The target region changed. Select it again.')
  const bodyId = scope.selection.id
  if (target.body_ids?.some(id => id !== bodyId) && target.geometry_revision && target.geometry_revision !== scope.revision)
    throw new Error('Review the region’s existing body mappings before binding another CAD revision.')
  for (const region of model.regions) region.body_ids = (region.body_ids || []).filter(id => id !== bodyId)
  target.body_ids.push(bodyId); target.geometry_revision = scope.revision
  return model
}
