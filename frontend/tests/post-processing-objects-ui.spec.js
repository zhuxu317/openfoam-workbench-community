import {test,expect} from '@playwright/test'
import {createServer} from 'vite'
import vue from '@vitejs/plugin-vue'
import {mkdtempSync} from 'node:fs'
import {tmpdir} from 'node:os'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const evidence=mkdtempSync(path.join(tmpdir(),'wb-post-properties-'))
let server,url
test.beforeAll(async()=>{
  server=await createServer({configFile:false,envFile:false,root,cacheDir:path.join(evidence,'vite'),server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue(),{
    name:'post-object-properties-fixture',
    configureServer(s){s.middlewares.use('/__objects',(_req,res)=>{res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/@id/virtual:post-object-properties"></script>')})},
    resolveId:id=>id==='virtual:post-object-properties'?'\0virtual:post-object-properties':null,
    load(id){if(id!=='\0virtual:post-object-properties')return;return `import {createApp,h,reactive,watch} from 'vue';import Objects from '/src/components/PostProcessingObjects.vue';import '/src/style.css';
      const state=reactive({section:'locations',locationId:'slice',quantityId:'',visible:true,dirty:false,events:[],
        document:{locations:[{id:'slice',name:'Outlet section',kind:'plane',source_id:'case',region:'air',origin:[1.25,0,0],normal:[1,0,0],patches:[],mesh_basis:'mesh-a'},
          {id:'wall',name:'Heated wall',kind:'patch',source_id:'case',region:'air',origin:[0,0,0],normal:[1,0,0],patches:['wall'],mesh_basis:'mesh-a'}],
          quantities:[{id:'temperature',name:'Outlet temperature',location_id:'slice',field:'T',operation:'areaAverage',unit:'K',table_id:'temperature-table',series:'T_mean',native_object:'outletMean',notes:''},
            {id:'custom',name:'Unlinked force',location_id:'',field:'p',operation:'customNativeOperation',unit:'N',table_id:'',series:'',native_object:'forces',notes:'Original custom definition'}],scenes:[]},
        sources:[{id:'case',label:'Saved Case',current:true,regions:['air'],mesh_bases:{air:'mesh-a'},patches:[{name:'wall',region:'air'}],tables:[{id:'temperature-table',name:'Temperature',file:'surfaceFieldValue.dat'}]}]});
      watch(()=>state.document,()=>state.dirty=true,{deep:true});window.postFixture=state;
      createApp({render:()=>h('main',{style:'width:380px;padding:12px'},[h(Objects,{document:state.document,sources:state.sources,section:state.section,locationId:state.locationId,quantityId:state.quantityId,visible:state.visible,dirty:state.dirty,
        'onUpdate:locationId':value=>state.locationId=value,'onUpdate:quantityId':value=>state.quantityId=value,'onUpdate:visible':value=>state.visible=value,
        onLocate:value=>state.events.push(['locate',value]),onCurve:()=>state.events.push(['curve']),onRemoveQuantity:()=>{state.document.quantities=state.document.quantities.filter(q=>q.id!==state.quantityId)},onRemoveLocation:()=>{state.document.locations=state.document.locations.filter(l=>l.id!==state.locationId)}})])}).mount('#app');`},
  }]})
  await server.listen();url=`http://127.0.0.1:${server.httpServer.address().port}/__objects`
})
test.afterAll(async()=>{await server?.close()})

test('sampling definitions are direct while technical Properties preserve drafts and focus',async({page})=>{
  await page.goto(url)
  const editor=page.getByTestId('post-object-editor')
  await expect(editor.getByRole('spinbutton',{name:'Position X',exact:true})).toHaveValue('1.25')
  await expect(editor.getByRole('spinbutton',{name:'Normal X',exact:true})).toBeVisible()
  await expect(page.getByText('Advanced details and sources',{exact:true})).toHaveCount(0)
  await expect(page.getByText('Unlinked force',{exact:true})).toHaveCount(0)
  await expect(editor.getByText('Mesh binding',{exact:true})).toHaveCount(0)
  const before=await page.evaluate(()=>JSON.stringify(postFixture.document))
  const card=page.getByRole('button',{name:/Outlet section plane/})
  await card.click({button:'right'})
  await page.getByTestId('post-object-menu').getByRole('menuitem',{name:'Properties',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'Properties · Outlet section',exact:true})
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('mesh-a')
  await expect(dialog).toContainText('Location defined')
  expect(await page.evaluate(()=>JSON.stringify(postFixture.document))).toBe(before)
  expect(await page.evaluate(()=>postFixture.dirty)).toBe(false)
  await dialog.getByRole('button',{name:'Close',exact:true}).click()
  await expect(card).toBeFocused()
  await editor.getByRole('spinbutton',{name:'Position X',exact:true}).fill('2.75')
  await editor.getByRole('button',{name:'Properties',exact:true}).click()
  await page.keyboard.press('Escape')
  await expect(editor.getByRole('button',{name:'Properties',exact:true})).toBeFocused()
  await expect(editor.getByRole('spinbutton',{name:'Position X',exact:true})).toHaveValue('2.75')
  expect(await page.evaluate(()=>postFixture.dirty)).toBe(true)
  await editor.getByRole('button',{name:'Locate in geometry',exact:true}).click()
  expect(await page.evaluate(()=>postFixture.events)).toEqual([['locate','geometry']])
  await page.screenshot({path:path.join(evidence,'sampling-definitions.png')})
})

test('quantities show editable definitions and keep custom native details in keyboard Properties',async({page})=>{
  await page.goto(url)
  await page.evaluate(()=>postFixture.section='quantities')
  await expect(page.getByTestId('post-object-editor')).toHaveCount(0)
  await expect(page.getByRole('button',{name:/Outlet temperature T/})).toBeVisible()
  const card=page.getByRole('button',{name:/Unlinked force p/})
  await card.click()
  const editor=page.getByTestId('post-quantity-editor')
  await expect(editor.getByRole('combobox',{name:'Operation',exact:true})).toHaveValue('customNativeOperation')
  await expect(editor.getByRole('textbox',{name:'Native object',exact:true})).toHaveCount(0)
  const before=await page.evaluate(()=>JSON.stringify(postFixture.document))
  await card.press('Shift+F10')
  const menu=page.getByTestId('post-object-menu')
  await expect(menu.getByRole('menuitem',{name:'Properties',exact:true})).toBeFocused()
  await page.keyboard.press('Enter')
  const dialog=page.getByRole('dialog',{name:'Properties · Unlinked force',exact:true})
  await expect(dialog.getByRole('textbox',{name:'Native operation',exact:true})).toHaveValue('customNativeOperation')
  await expect(dialog.getByRole('textbox',{name:'Native object',exact:true})).toHaveValue('forces')
  expect(await page.evaluate(()=>JSON.stringify(postFixture.document))).toBe(before)
  await dialog.getByRole('textbox',{name:'Notes / limitations',exact:true}).fill('Reviewed custom operation')
  await page.keyboard.press('Escape')
  await expect(card).toBeFocused()
  expect(await page.evaluate(()=>postFixture.document.quantities[1].notes)).toBe('Reviewed custom operation')
  await page.getByRole('button',{name:/Outlet temperature T/}).click()
  await editor.getByRole('button',{name:'View linked curve',exact:true}).click()
  expect(await page.evaluate(()=>postFixture.events)).toEqual([['curve']])
})
