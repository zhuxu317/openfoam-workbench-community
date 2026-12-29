import test from 'node:test'
import assert from 'node:assert/strict'
import {caseGuideUrl} from '../src/utils/caseGuide.js'

test('Case guide uses the current gateway and only the explicit saved Case path',()=>{
  const url=new URL(caseGuideUrl('/cases/A & B/#case','http://127.0.0.1:8771'))
  assert.equal(url.origin,'http://127.0.0.1:8771')
  assert.equal(url.pathname,'/api/case/guide')
  assert.equal(url.searchParams.get('case_path'),'/cases/A & B/#case')
  assert.equal(url.hash,'')
  assert.equal(caseGuideUrl('','http://127.0.0.1:8771'),'')
})
