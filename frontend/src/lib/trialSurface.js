import { BufferAttribute, BufferGeometry, Color } from 'three'

export const ramp = ['#223c8c', '#147cc0', '#15abad', '#91d277', '#f8ce50', '#ed7838', '#b32b43']

// Each face gets its owner's single value. Sharing vertices would interpolate
// between adjacent cells and make the color picker disagree with the solver.
export function trialSurface(data, kind) {
  const {points, faces, values} = data
  if (kind !== data.kind || !Array.isArray(points) || !Array.isArray(faces) || !Array.isArray(values)
    || !faces.length || faces.length > 50000 || faces.length !== values.length || points.length > 100000
    || !points.every(p => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite))
    || !values.every(v => Number.isFinite(v) && v >= 0)
    || !faces.every(face => Array.isArray(face) && [3, 4].includes(face.length)
      && face.every(i => Number.isInteger(i) && i >= 0 && i < points.length))) {
    throw Error('Invalid trial surface')
  }
  const low = Math.min(...values), high = Math.max(...values)
  const count = faces.reduce((n, face) => n + face.length - 2, 0)
  const position = new Float32Array(count * 9), color = new Float32Array(count * 9)
  const faceValues = new Float64Array(count)
  const colors = ramp.map(c => new Color(c))
  let t = 0
  faces.forEach(([a,b,c,d], i) => {
    const u = (high === low ? .5 : (values[i]-low)/(high-low)) * (colors.length-1)
    const j = Math.min(colors.length-2, Math.floor(u))
    const shade = colors[j].clone().lerp(colors[j+1], u-j)
    for (const tri of d == null ? [[a,b,c]] : [[a,b,c],[a,c,d]]) {
      tri.forEach((v, k) => {
        position.set(points[v], t*9 + k*3)
        shade.toArray(color, t*9 + k*3)
      })
      faceValues[t++] = values[i]
    }
  })
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new BufferAttribute(position, 3))
  geometry.setAttribute('color', new BufferAttribute(color, 3))
  return { geometry, low, high, faceValues }
}
