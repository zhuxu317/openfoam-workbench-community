import {buildGeometryBrowser,draftSurfaceGroups} from './geometryBrowser.js'

export const GEOMETRY_BOUNDARY_ROLES = Object.freeze([
  {value:'wall',label:'Wall'}, {value:'inlet',label:'Inlet'}, {value:'outlet',label:'Outlet'},
  {value:'symmetry',label:'Symmetry'}, {value:'movingWall',label:'Moving wall'},
])

export function geometryBoundaryScope(workflow, selection) {
  if (workflow.geometry?.params?.source !== 'geometry-studio' || !/^r\d{6}$/.test(workflow.geometry.params.studio_revision || ''))
    throw new Error('Adopt a CAD revision in Geometry Studio before assigning surface roles.')
  const revision=workflow.geometry.params.studio_revision
  const bodies=buildGeometryBrowser(workflow).flatMap(source=>source.bodies)
  let selected=bodies, name='All geometry surfaces'
  if(selection.kind==='group') {
    const group=draftSurfaceGroups(workflow).find(item=>item.group_id===selection.id)
    if(!group || group.missing_ids?.length)throw new Error('This surface group has missing or obsolete members. Review it first.')
    selected=group.bodies;name=group.displayName
  } else if(selection.kind==='body' || selection.kind==='face') {
    selected=bodies.filter(body=>selection.kind==='body' ? body.stableId===selection.id : body.faces.some(face=>face.stableId===selection.id))
    name=selection.kind==='body' ? selected[0]?.displayName : selected[0]?.faces.find(face=>face.stableId===selection.id)?.displayName
  } else if(selection.kind!=='all')throw new Error('Choose a surface group, body or CAD face.')
  if(selected.some(body=>!body.faces.length || body.metadata.source_kind!=='cad'))
    throw new Error('This selection includes reference or mesh bodies without editable CAD face topology.')
  const faces=selected.flatMap(body=>body.faces.filter(face=>selection.kind!=='face'||face.stableId===selection.id)
    .map(face=>({id:face.stableId,bodyId:body.stableId,bodyName:body.displayName,name:face.displayName,nativeRole:face.cfdRole || ''})))
  if(!name || !faces.length || new Set(faces.map(face=>face.id)).size!==faces.length)
    throw new Error('The selection has no distinct CAD faces to assign.')
  if(faces.length>10000)throw new Error('Select at most 10000 CAD faces per boundary set.')
  return {casePath:workflow.geometry.case_path,revision,selection:{...selection},name,faces}
}

export function geometryBoundaryPreview(configuration, scope, role, replace=false) {
  if(configuration?.schema_version!==2 || configuration.editor_origin)
    throw new Error('Surface roles require a versioned CAD Case; managed box and step boundaries use their dedicated editors.')
  if(!GEOMETRY_BOUNDARY_ROLES.some(option=>option.value===role))throw new Error('Choose a supported boundary role.')
  const sets=(configuration.geometry_boundary_sets || []).filter(item=>item.geometry_revision===scope.revision)
  const rows=scope.faces.map(face=>{
    const existing=sets.filter(item=>item.face_ids.includes(face.id))
    const previous=existing[0]?.role || face.nativeRole
    return {...face,previous,change:replace || !previous}
  })
  return {rows,changed:rows.filter(face=>face.change),kept:rows.filter(face=>!face.change),
    staleSets:(configuration.geometry_boundary_sets || []).filter(item=>item.geometry_revision!==scope.revision).length}
}

export function assignGeometryBoundarySets(configuration, scope, role, replace=false) {
  const preview=geometryBoundaryPreview(configuration,scope,role,replace)
  if(!preview.changed.length)throw new Error('No unassigned faces remain. Select Replace existing assignments to change them.')
  const affected=new Set(preview.changed.map(face=>face.id))
  const sets=(configuration.geometry_boundary_sets || []).flatMap(item=>{
    if(item.geometry_revision!==scope.revision)return [{...item,face_ids:[...item.face_ids]}]
    const face_ids=item.face_ids.filter(id=>!affected.has(id))
    return face_ids.length ? [{...item,face_ids}] : []
  })
  if(sets.length>=100)throw new Error('This Case already has the maximum number of surface boundary sets.')
  if(sets.reduce((count,item)=>count+item.face_ids.length,0)+affected.size>20000)throw new Error('Surface boundary assignments exceed the Case limit.')
  sets.push({set_id:'surface_'+crypto.randomUUID().replaceAll('-',''),name:scope.name.slice(0,80),
    geometry_revision:scope.revision,face_ids:[...affected].sort(),role})
  return {sets,count:affected.size,kept:preview.kept.length}
}
