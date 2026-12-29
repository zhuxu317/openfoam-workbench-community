import axios from 'axios'
import { Box3 } from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { patchColor } from '../utils/patchColors'

export async function getNativeGeometryPreview(casePath, signal, { onDownloadProgress, onBuilding, retry }) {
  let response
  do {
    response = await axios.get('/api/geometry/native-preview', {
      params: { case_path: casePath, prefer_source: true, ...(retry ? { retry: true } : {}) }, responseType: 'arraybuffer', signal,
      onDownloadProgress(progress) {
        if (progress.event?.target?.status !== 200) return
        onBuilding(false)
        onDownloadProgress(progress)
      },
    })
    retry = false
    if (response.status === 202) {
      onBuilding(true)
      await new Promise(resolve => setTimeout(resolve, 2000))
    }
  } while (response.status === 202)
  onBuilding(false)
  const { data } = response
  const { scene, parser } = await new GLTFLoader().parseAsync(data, '')
  const bounds = new Box3().setFromObject(scene)
  const patches = []
  scene.updateMatrixWorld(true)
  scene.traverse(mesh => {
    if (!mesh.isMesh) return
    const material = mesh.material
    try {
      const index = parser.associations.get(mesh)?.meshes
      const name = parser.json.meshes[index]?.name || mesh.name
      const positions = mesh.geometry.getAttribute('position').clone()
      positions.applyMatrix4(mesh.matrixWorld)
      patches.push({
        name, patch_id: name, body_id: name,
        vertices: positions.array,
        indices: mesh.geometry.index.array,
        color: patchColor(name),
      })
    } finally {
      mesh.geometry.dispose()
      material.dispose()
    }
  })
  if (!patches.length || bounds.isEmpty()) throw new Error('The geometry preview has no surface data.')
  return {
    patches,
    bounds: { min: bounds.min.toArray(), max: bounds.max.toArray() },
    source: scene.userData.workbenchGeometrySource === 'mesher-input' ? 'mesher-input' : 'native-mesh',
  }
}
