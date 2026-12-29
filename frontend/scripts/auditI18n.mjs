import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from '@vue/compiler-sfc'
import { parse as parseTemplate } from '@vue/compiler-dom'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const baseline=path.resolve(root, '../docs/i18n/deferred-ui.json')
export function audit() {
  const rows=[]
  for(const file of ['src/App.vue',...fs.readdirSync(path.join(root,'src/components')).filter(f=>f.endsWith('.vue')).map(f=>'src/components/'+f)]) {
    const {descriptor}=parse(fs.readFileSync(path.join(root,file),'utf8'))
    if(!descriptor.template)continue
    function add(text,kind){if(/[A-Za-z]{2}/.test(text))rows.push({file,kind,text:text.trim()})}
    function walk(node){
      if(node.type===2 && node.content.trim())add(node.content,'text')
      if(node.type===1)for(const prop of node.props)if(prop.type===6 && ['label','aria-label','title','placeholder'].includes(prop.name) && prop.value)add(prop.value.content,prop.name)
      for(const child of node.children || [])walk(child)
    }
    walk(parseTemplate(descriptor.template.content))
  }
  return [...new Map(rows.map(r=>[JSON.stringify(r),r])).values()]
}
const current=audit()
if(process.argv.includes('--record')){fs.mkdirSync(path.dirname(baseline),{recursive:true});fs.writeFileSync(baseline,JSON.stringify(current,null,2)+'\n')}
else {
  const known=new Set(JSON.parse(fs.readFileSync(baseline,'utf8')).map(r=>JSON.stringify(r)))
  const added=current.filter(r=>!known.has(JSON.stringify(r)))
  if(added.length){console.error('New untranslated UI literals; use semantic keys:',added);process.exitCode=1}
}
console.log(`Deferred/native UI literals: ${current.length}; inventory: docs/i18n/deferred-ui.json`)
