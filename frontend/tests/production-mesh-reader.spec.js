import { expect, test } from '@playwright/test'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const dist = new URL('../dist/', import.meta.url)
const manifest = new URL('.vite/manifest.json', dist)

test('production VTK reader loads a triangle with the bundled XML dependencies', async ({ page }) => {
  test.skip(!existsSync(manifest), 'Run npm run build first to test the compiled production chunks.')
  const chunks = Object.values(JSON.parse(readFileSync(manifest, 'utf8')))
  const reader = chunks.find(item => item.src?.endsWith('/IO/XML/XMLPolyDataReader.js'))
  expect(reader).toBeDefined()
  const files = new Set(chunks.flatMap(chunk => [chunk.file, ...(chunk.css || [])]))
  await page.route('**/*', route => {
    const file = new URL(route.request().url()).pathname.slice(1)
    if (!file) return route.fulfill({ contentType:'text/html', body:'<div id="app"></div>' })
    if (files.has(file)) return route.fulfill({ path:fileURLToPath(new URL(file, dist)) })
    return route.fulfill({ status:404, json:{} })
  })
  await page.goto('http://workbench.test/')
  const counts = await page.evaluate(async path => {
    const { newInstance } = await import(path)
    const source = newInstance()
    const xml = `<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian">
      <PolyData><Piece NumberOfPoints="3" NumberOfVerts="0" NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="1">
        <PointData/><CellData/>
        <Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0</DataArray></Points>
        <Polys>
          <DataArray type="Int32" Name="connectivity" format="ascii">0 1 2</DataArray>
          <DataArray type="Int32" Name="offsets" format="ascii">3</DataArray>
        </Polys>
      </Piece></PolyData></VTKFile>`
    source.parseAsArrayBuffer(new TextEncoder().encode(xml).buffer)
    const mesh = source.getOutputData()
    return [mesh.getNumberOfPoints(), mesh.getNumberOfPolys()]
  }, '/' + reader.file)
  expect(counts).toEqual([3, 1])
})
