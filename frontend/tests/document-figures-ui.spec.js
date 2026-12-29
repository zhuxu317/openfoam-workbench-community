import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { nodePolyfills } from 'vite-plugin-node-polyfills'
import { mkdtempSync, writeFileSync, mkdirSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const evidence = process.env.PREPFOAM_DOCUMENT_EVIDENCE || mkdtempSync(path.join(tmpdir(), 'wb-document-'))
mkdirSync(path.join(evidence,'vite'),{recursive:true})
symlinkSync(path.join(root,'node_modules'),path.join(evidence,'vite','node_modules'),'dir')
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root,
    cacheDir: path.join(evidence, 'vite'), server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), nodePolyfills({ include: ['events','url','util','stream','buffer','process'], globals: { Buffer:true,global:true,process:true } }), {
      name: 'document-capture-fixture',
      configureServer(s) { s.middlewares.use('/__document', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<div id="app"></div><script type="module" src="/@id/virtual:document-capture"></script>')
      });s.middlewares.use('/api/fixture.vtp', (_req,res) => {
        res.setHeader('Content-Type','application/xml');res.end('<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData><Piece NumberOfPoints="3" NumberOfPolys="1"><Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0</DataArray></Points><Polys><DataArray type="Int32" Name="connectivity" format="ascii">0 1 2</DataArray><DataArray type="Int32" Name="offsets" format="ascii">3</DataArray></Polys></Piece></PolyData></VTKFile>')
      }) },
      resolveId: id => id === 'virtual:document-capture' ? '\0virtual:document-capture' : null,
      load(id) {
        if (id !== '\0virtual:document-capture') return
        return `import {createApp,h,ref,onMounted} from 'vue'; import * as THREE from 'three';import Vtk from '/src/components/VtkMeshViewer.vue';
          import {captureThreeDocumentFigures} from '/src/utils/documentFigures.js';
          if(new URLSearchParams(location.search).get('source')==='mesh'){
            createApp({setup(){const viewer=ref(null);onMounted(()=>{window.meshFixture={ready:()=>viewer.value.confirmDisplayed('/fixture'),
              capture:()=>viewer.value.captureDocumentFigures({plane:'xy',sourceBasis:{engineering_plan:'a'.repeat(64),spatial_overview:'b'.repeat(64)},
                schematic:{markers:[{id:'wall',patch:'wall',role:'wall'}]}}),scene:()=>viewer.value.captureSceneSettings()}});
              return ()=>h('div',{style:'width:1000px;height:700px'},h(Vtk,{ref:viewer,active:true,workflow:{caseStatus:{has_mesh:true},geometry:{case_path:'/fixture',
                params:{temporary_mesh_preview:{patches:[{name:'wall',static_url:'/fixture.vtp'}]}},patches:['wall']}}}))}}).mount('#app');
          }else{
          const mesh = new THREE.Mesh(new THREE.ConeGeometry(1,3,12), new THREE.MeshLambertMaterial({color:'#94a3b8'}));
          mesh.rotation.x=Math.PI/2; mesh.userData={bodyId:'hull',patchId:'hull-wall'};
          const camera = new THREE.PerspectiveCamera(); camera.position.set(6,-8,5);
          const before=JSON.stringify({camera:camera.position,transform:mesh.matrixWorld.elements,color:mesh.material.color});
          window.documentFixture={before,after:'',figures:null};
          createApp({setup(){const figures=ref(null);return ()=>h('main',[
            h('button',{onClick(){figures.value=captureThreeDocumentFigures([mesh],{plane:'xz',sourceBasis:{engineering_plan:'a'.repeat(64),spatial_overview:'b'.repeat(64)},
              schematic:{domain_m:{min:[-2,-2,-2],max:[2,2,2]},markers:[{id:'wall',patch:'hull-wall',role:'wall'},{id:'unknown',role:'outlet'}]}});
              window.documentFixture.figures=figures.value; window.documentFixture.after=JSON.stringify({camera:camera.position,transform:mesh.matrixWorld.elements,color:mesh.material.color});}},'Generate'),
              ...Object.entries(figures.value || {}).map(([view,figure])=>h('img',{alt:view,src:figure.image_data_url,style:'width:600px'}))])}}).mount('#app');}`
      },
    }],
  })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/__document`
})

test('mesh document capture uses its own renderer and retains the original scene', async ({ page }) => {
  const failures=[];page.on('pageerror',error=>failures.push(error.message))
  await page.goto(url+'?source=mesh')
  await expect.poll(async()=>page.evaluate(async()=>window.meshFixture ? (await window.meshFixture.ready()).status : 'pending'),{timeout:30000}).toBe('ready')
  const result=await page.evaluate(async()=>{
    const before=window.meshFixture.scene(), figures=await window.meshFixture.capture(), after=window.meshFixture.scene()
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
    return {before,after,figures,ready:await window.meshFixture.ready()}
  })
  expect(result.before).toEqual(result.after);expect(result.ready.status).toBe('ready')
  for(const view of Object.values(result.figures)) {
    expect(view.renderer).toBe('vtk');expect(view.annotations[0].kind).toBe('patch_surface')
    expect(view.image_data_url.startsWith('data:image/png;base64,')).toBe(true)
  }
  expect(failures).toEqual([])
})
test.afterAll(async () => { await server?.close() })

test('real-surface figures retain scene state and bind labels to rendered triangles', async ({ page }) => {
  const failures=[];page.on('pageerror',error=>failures.push(error.message))
  await page.goto(url);await page.getByRole('button',{name:'Generate',exact:true}).click()
  await expect(page.getByAltText('spatial_overview')).toBeVisible()
  const state=await page.evaluate(()=>{
    const fixture=window.documentFixture
    const images=[...document.querySelectorAll('img')].map(img=>{
      const canvas=document.createElement('canvas');canvas.width=img.naturalWidth;canvas.height=img.naturalHeight
      const context=canvas.getContext('2d');context.drawImage(img,0,0)
      const bytes=context.getImageData(0,0,canvas.width,canvas.height).data
      let nonwhite=0;for(let i=0;i<bytes.length;i+=4)if(bytes[i]<245 || bytes[i+1]<245 || bytes[i+2]<245)nonwhite++
      return {width:canvas.width,height:canvas.height,nonwhite}
    })
    return {...fixture,images}
  })
  // matrixWorld is refreshed for a transformed mesh; the local geometry and camera stay unchanged.
  expect(JSON.parse(state.after).camera).toEqual(JSON.parse(state.before).camera)
  expect(JSON.parse(state.after).color).toEqual(JSON.parse(state.before).color)
  for(const [view,figure] of Object.entries(state.figures)) {
    expect(figure.annotations.map(row=>row.marker_id)).toEqual(['wall'])
    expect(figure.annotations[0].kind).toBe('patch_surface')
    writeFileSync(path.join(evidence,view+'.png'),Buffer.from(figure.image_data_url.split(',')[1],'base64'))
  }
  expect(state.figures.engineering_plan.image_data_url).not.toBe(state.figures.spatial_overview.image_data_url)
  expect(state.images.every(img=>img.width===1200 && img.height===820 && img.nonwhite>1000)).toBe(true)
  expect(failures).toEqual([])
})
