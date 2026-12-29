import test from 'node:test'
import assert from 'node:assert/strict'
import { describeMetric, metricRequest, reviewMatches } from '../src/utils/metricDraft.js'

const rows = [{id:'a', name:'入口平均压力', unit:'Pa'}, {id:'b', name:'出口平均压力', unit:'Pa'}]
const item = {id:'dp', name:'压降', unit:'Pa'}
test('engineering quantity phrases require exact and unique operands', () => {
  const pair={left:'a',op:'-',right:'b'}
  const phrase='入口平均压力减出口平均压力'
  assert.deepEqual(describeMetric(phrase, rows, item),pair)
  assert.equal(describeMetric(phrase,[...rows,rows[1]],item),undefined)
  assert.equal(describeMetric('这两个量相乘',[...rows,item],{}),undefined)
  assert.deepEqual(describeMetric('这两个量相乘',rows,item),{...pair,op:'*'})
  assert.equal(describeMetric('1 + f(a)',rows,item),undefined)
})

test('window criteria reject ambiguous units, infinite thresholds and very short windows', () => {
  const describe=text=>describeMetric(text,[item],{},true)
  assert.deepEqual(describe('连续20个采样步，压降极差小于0.5 Pa'),
    {quantity_id:'dp',window:20,threshold:0.5,metric:'range',unit:'Pa'})
  assert.equal(describe('Last 20 samples, 压降 relative range below 0.5%').metric,'relative_range')
  for(const text of ['连续20次压降极差小于0.5 kPa','连续1次压降极差小于1Pa','连续20次压降极差小于1e900Pa'])
    assert.equal(describe(text),undefined)
})

test('a bounded Codex reference prioritises operands and refuses changed target drafts', () => {
  const draft={...item,expression:{left:'a',op:'-',right:'b'}}
  const many=Array.from({length:96},(_,i)=>({id:'id'+i, name:'量'.repeat(160),unit:'Pa'}))
  const {prompt,details}=metricRequest({row:draft,rows:[...many,...rows],draftId:'one',dirty:true,
    description:'点'.repeat(2000),revision:'base',input:'input',zh:true})
  assert.ok(Object.keys(details).length<=16 && Buffer.byteLength(JSON.stringify(details))<=8192)
  assert.ok(prompt.length<=4000 && details.browser_draft && details.omitted>0)
  assert.deepEqual(details.quantities.slice(0,2),rows)
  const review={status:'pending',draft_id:'one',item:draft}
  const ticket={draftId:'one',base:'base',input:'input',kind:'quantity',row:item}
  const matches=(target,base='base')=>reviewMatches(review,ticket,[target],base,'input','quantity')
  assert.ok(matches(item))
  assert.ok(!matches({...item,name:'Edited'}) && !matches(item,'new'))
  assert.ok(!reviewMatches(review,ticket,[item],'base','new','quantity'))
})
