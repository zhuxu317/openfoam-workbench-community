import test from 'node:test'
import assert from 'node:assert/strict'
import { computed } from 'vue'
import { setLanguage } from '../src/i18n/index.js'
import { candidates, suggestLesson, scopeMismatch, setMaximum } from '../src/lib/projectIntent.js'
import { samePlan } from '../src/lib/planDesign.js'
import { projectTutorials, tutorialFor } from '../src/lib/projectTutorials.js'

test('A direction relative to the observer needs review before setting a signed speed', () => {
  for(const brief of ['转子反转 90 转/分','Reverse the rotor at 90 rpm','90 rpm clockwise','朝顺时针 90 rpm']) {
    const proposed=candidates(brief,'mixer')
    assert.deepEqual(proposed.result,{})
    assert.deepEqual(proposed.ambiguous,['omega_rad_s'])
    assert.ok(Math.abs(proposed.directionMagnitude-3*Math.PI)<1e-12)
  }
  assert.equal(candidates('Reverse the rotor','mixer').directionMagnitude,null)
  assert.deepEqual(candidates('Reverse from 60 to 90 rpm','mixer').ambiguous,['omega_rad_s'])
  assert.ok(candidates('Reverse at −60 rpm','mixer').result.omega_rad_s<0)
})

test('Project suggests a single unambiguous teaching scenario without changing the brief', () => {
  for (const [i, text] of ['帮我看散热器的温升', 'Four-blade rotor', '后向台阶的回流', 'car aero', '纸箱火灾'].entries())
    assert.equal(suggestLesson(text),projectTutorials[i].id)
  for (const text of ['散热器起火和汽车', 'Rotor 37', 'Francis-99 叶轮', '不确定案例'])
    assert.equal(suggestLesson(text),null)
})

test('Do not confuse a temperature ceiling with air temperature or ranges with a single input', () => {
  const {result,ambiguous} = candidates('散热器 70 瓦，入口 3 米每秒，最高温度低于 85 摄氏度','cooling')
  assert.deepEqual(result,{heat_source_power_w:70,inlet_speed_m_s:3,threshold:85})
  assert.deepEqual(ambiguous,[])
  assert.equal(candidates('入口保持不变低于85°C','cooling').result.inlet_temperature_k,undefined)
  assert.equal(candidates('进风温度改为 24°C','cooling').result.inlet_temperature_k,297.15)
  assert.deepEqual(candidates('比较50 W 和 60 W','cooling').ambiguous,['heat_source_power_w'])
  for(const text of ['30–60 W', '30 ~ 60 瓦','40 or 60 W','30 至 60 W','30 W / m²']) {
    assert.equal(candidates(text,'cooling').result.heat_source_power_w,undefined)
  }
  assert.deepEqual(candidates('40 to 60 rpm','mixer').ambiguous,['omega_rad_s'])
  assert.equal(candidates('转子 -60 转/分','mixer').result.omega_rad_s,-60*Math.PI/30)
  assert.deepEqual(candidates('汽车车长 4.7 米，座舱高 0.75 m，22 m/s','car_aero').result,
    {body_length_m:4.7,cabin_height_m:.75,inlet_speed_m_s:22})
  assert.deepEqual(candidates('纸箱火灾，环境温度为 25℃','fire').result,{ambient_c:25})
})

test('Plan equality ignores JSON key order but keeps scope, precision and sequence',()=>{
  assert.ok(samePlan({goals:[{mode:'lt',limit:85}]},{goals:[{limit:85,mode:'lt'}]}))
  assert.ok(!samePlan({a:[1,2]},{a:[2,1]}))
  assert.ok(!samePlan({a:1.00001},{a:1}))
  assert.ok(!samePlan({a:null},{}))
})

test('Project selection resolves only exact supported template IDs', () => {
  assert.deepEqual(projectTutorials.map(t => [t.id, t.model]), [
    ['electronics-cooling-ventola', 'cooling'],
    ['simple-rotor-tutorial', 'mixer'],
    ['backward-step-teaching', 'backward_step'],
    ['car-aero-tutorial', 'car_aero'],
    ['fm-cartons-tutorial', 'fire'],
    ['channel-teaching', 'channel'],
  ])
  for (const item of projectTutorials) assert.equal(tutorialFor(item.id), item)
  for (const id of ['', undefined, 'cooling', 'mixer', 'fm-cartons', 'toString']) assert.equal(tutorialFor(id), undefined)
})

test('switching language keeps the selected ID, values, units and review boundaries', () => {
  const selected = computed(() => projectTutorials.map(({ title, brief, steps, check, scope }) =>
    ({ title, brief, steps, check, scope })))
  setLanguage('en')
  const en = selected.value
  try {
    setLanguage('zh-CN')
    const zh = selected.value
    for (const [i, row] of zh.entries()) {
      assert.equal(row.steps.length, 4)
      assert.equal(en[i].steps.length, row.steps.length)
      for (const key of ['title', 'brief', 'scope', 'check']) {
        assert.match(row[key], /[\u4e00-\u9fff]/)
        assert.notEqual(row[key], en[i][key])
      }
      assert.ok(row.steps.every(text => /[\u4e00-\u9fff]/.test(text)))
      assert.ok(en[i].steps.every(text => /[a-z]/i.test(text)))
    }
    for (const rows of [en, zh]) {
      assert.match(rows[0].brief, /70 W.*85 °C/)
      assert.match(rows[1].brief, /-60 rpm/)
      assert.match(rows[2].brief, /12.7 mm.*35 m\/s/)
      assert.match(rows[3].brief, /22 m\/s/)
      assert.match(rows[4].brief, /Plan only|仅规划/)
      assert.match(rows[4].check, /FM FireFOAM/)
    }
  } finally {
    setLanguage('en')
  }
})

test('tutorial briefs fill the same intended fields in both languages', () => {
  try {
    for (const language of ['en', 'zh-CN']) {
      setLanguage(language)
      const rows = projectTutorials.map(t => candidates(t.brief, t.model))
      for (const row of rows) assert.deepEqual(row.ambiguous, [])
      assert.deepEqual(rows[0].result, { heat_source_power_w: 70, threshold: 85, target: 0 })
      assert.ok(Math.abs(rows[1].result.omega_rad_s + 2 * Math.PI) < 1e-12)
      assert.deepEqual(rows[2].result, { inlet_speed_m_s: 35 })
      assert.deepEqual(rows[3].result, { inlet_speed_m_s: 22 })
      assert.deepEqual(rows[4].result, {})
      assert.equal(candidates(projectTutorials[5].brief,'channel',{width_m:.04,height_m:.01}).result.flow_m3_s,.00001)
    }
  } finally {
    setLanguage('en')
  }
})

test('Ventola transition sentences distinguish the power source and the temperature scope',()=>{
  const brief='将加热面的总功率从 56.64 W 改为 70 W，沿用入口风速。选整个铝件的最高温度，将上限设为 85 °C。'
  const res=candidates(brief,'cooling',{heat_source_power_w:56.64})
  assert.deepEqual(res.result,{heat_source_power_w:70,threshold:85,target:0})
  assert.deepEqual(res.ambiguous,[])
  assert.deepEqual(candidates(brief,'cooling',{heat_source_power_w:60}).ambiguous,['heat_source_power_w'])
  const plan={brief,model:'cooling'}
  setMaximum(plan,1,85)
  assert.equal(scopeMismatch(plan),0)
  setMaximum(plan,0,85)
  assert.equal(scopeMismatch(plan),null)
  assert.equal(candidates('铝件最高温度和加热面最高温度低于 85°C','cooling').result.target,undefined)
})

test('channel input uses the current section and does not choose among competing flow values',()=>{
  assert.equal(suggestLesson('rectangular channel'), 'channel-teaching')
  assert.equal(suggestLesson('通道流'), 'channel-teaching')
  const base={width_m:.04,height_m:.01}
  assert.equal(candidates('0.015 m/s','channel',base).result.flow_m3_s,.000006)
  assert.equal(candidates('0.025 m/s','channel').result.flow_m3_s,undefined)
  assert.equal(candidates('0.60 L/min','channel').result.flow_m3_s,.00001)
  for(const input of ['0.01 m/s vs 0.02 m/s','0.48 L/min and 0.025 m/s','0.01–0.02 m/s']){
    const parsed=candidates(input,'channel',base)
    assert.ok(parsed.ambiguous.length)
    assert.equal(parsed.result.flow_m3_s,undefined)
  }
})
